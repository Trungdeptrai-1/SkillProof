import base64
import sqlite3
from server.database.schema import create_all_tables
from server.network import handlers


def test_application_documents_are_snapshot_and_role_scoped():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    create_all_tables(conn)
    create_all_tables(conn)  # migration safe on existing DB
    ids, tokens = {}, {}
    try:
        for name, role in (("company","company"),("other_company","company"),("candidate","candidate"),("other_candidate","candidate"),("expert","expert")):
            uid = conn.execute("INSERT INTO users(username,email,password,full_name,role,is_active) VALUES(?,?,?,?,?,1)",
                               (name,name+"@docs.test","unused",name,role)).lastrowid
            ids[name] = uid
            tokens[name] = handlers._sessions.create_session(uid,name+"@docs.test",name,role)
        job = conn.execute("INSERT INTO job_postings(company_id,title,status) VALUES(?,'Job','published')",(ids["company"],)).lastrowid
        second = conn.execute("INSERT INTO job_postings(company_id,title,status) VALUES(?,'Second','published')",(ids["company"],)).lastrowid
        conn.commit()
        def call(actor, action, reject=False, **fields):
            data,error = handlers.dispatch(action,{"session_token":tokens[actor],**fields},connection=conn,bind_host="127.0.0.1",bind_port=5055)
            assert bool(error)==reject,(action,error,data)
            return data
        def upload(kind, content, **kw):
            call("candidate","PROFILE_DOCUMENT_UPLOAD",kind=kind,filename=kind+".pdf",
                 content_b64=base64.b64encode(content).decode("ascii"),**kw)
        cv = b"%PDF-1.4 old CV"
        new_cv = b"%PDF-1.4 updated CV"
        transcript = b"%PDF-1.4 transcript"
        upload("cv",cv)
        upload("transcript",transcript)
        assert len(call("candidate","PROFILE_DOCUMENT_LIST")["documents"])==2
        call("company","PROFILE_DOCUMENT_LIST",True)
        call("other_candidate","PROFILE_DOCUMENT_DOWNLOAD",True,kind="cv")
        call("candidate","PROFILE_DOCUMENT_UPLOAD",True,kind="cv",filename="x.pdf",content_b64="invalid!")
        upload("cv",b"not a pdf",reject=True)
        upload("cv",b"%PDF-"+b"x"*(2*1024*1024),reject=True)
        app_id = call("candidate","MARKETPLACE_APPLY",job_id=job,share_documents=True)["application_id"]
        other = call("candidate","MARKETPLACE_APPLY",job_id=second)["application_id"]
        detail = call("company","MARKETPLACE_APPLICATION_DETAIL",application_id=app_id)
        assert len(detail["documents"])==2
        assert "content_b64" not in str(detail)
        assert not call("company","MARKETPLACE_APPLICATION_DETAIL",application_id=other)["documents"]
        for actor in ("other_company","other_candidate","expert"):
            call(actor,"MARKETPLACE_APPLICATION_DETAIL",True,application_id=app_id)
            call(actor,"MARKETPLACE_APPLICATION_DOWNLOAD",True,application_id=app_id,kind="cv")
        call("company","MARKETPLACE_SHARE_DOCUMENTS",True,application_id=app_id,share=True)
        call("candidate","MARKETPLACE_SHARE_DOCUMENTS",application_id=other,share=True)
        assert len(call("company","MARKETPLACE_APPLICATION_DETAIL",application_id=other)["documents"])==2
        upload("cv",new_cv)
        assert base64.b64decode(call("company","MARKETPLACE_APPLICATION_DOWNLOAD",application_id=app_id,kind="cv")["content_b64"])==cv
        call("candidate","MARKETPLACE_SHARE_DOCUMENTS",application_id=app_id,share=True)
        assert base64.b64decode(call("company","MARKETPLACE_APPLICATION_DOWNLOAD",application_id=app_id,kind="cv")["content_b64"])==new_cv
        call("company","MARKETPLACE_SCREENING_NOTE",application_id=app_id,note="Review CV")
        assert call("company","MARKETPLACE_APPLICATION_DETAIL",application_id=app_id)["screening_note"]=="Review CV"
        assert call("candidate","MARKETPLACE_APPLICATION_DETAIL",application_id=app_id)["screening_note"]==""
        call("other_company","MARKETPLACE_SCREENING_NOTE",True,application_id=app_id,note="no")
        call("candidate","PROFILE_DOCUMENT_DELETE",kind="cv")
        assert base64.b64decode(call("company","MARKETPLACE_APPLICATION_DOWNLOAD",application_id=app_id,kind="cv")["content_b64"])==new_cv
        call("candidate","MARKETPLACE_SHARE_DOCUMENTS",application_id=app_id,share=False)
        call("company","MARKETPLACE_APPLICATION_DOWNLOAD",True,application_id=app_id,kind="cv")
        call("candidate","MARKETPLACE_WITHDRAW",application_id=other)
        call("company","MARKETPLACE_APPLICATION_DETAIL",True,application_id=other)
        call("company","MARKETPLACE_APPLICATION_DOWNLOAD",True,application_id=other,kind="transcript")
    finally:
        for token in tokens.values():
            handlers._sessions.destroy_session(token)
        conn.close()


def test_pdf_transfer_over_two_tcp_connections():
    import socket
    from threading import Thread
    from client.network.tcp_client import TCPClient
    from server.network.tcp_server import ClientHandler
    conn=sqlite3.connect(":memory:",check_same_thread=False)
    conn.row_factory=sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    create_all_tables(conn)
    tokens={}
    workers=[]
    with socket.socket() as listener:
        listener.bind(("127.0.0.1",0))
        listener.listen(2)
        port=listener.getsockname()[1]
        listener.settimeout(5)
        try:
            ids={}
            for role in ("candidate","company"):
                uid=conn.execute("INSERT INTO users(username,email,password,full_name,role,is_active) VALUES(?,?,?,?,?,1)",
                    (role,role+"@tcp-pdf.test","unused",role,role)).lastrowid
                ids[role]=uid
                tokens[role]=handlers._sessions.create_session(uid,role+"@tcp-pdf.test",role,role)
            job=conn.execute("INSERT INTO job_postings(company_id,title,status) VALUES(?,'TCP PDF','published')",(ids["company"],)).lastrowid
            conn.commit()
            with TCPClient("127.0.0.1",port) as candidate, TCPClient("127.0.0.1",port) as company:
                for _ in range(2):
                    sock,addr=listener.accept()
                    worker=Thread(target=ClientHandler(sock,addr,conn,"127.0.0.1",port).run,daemon=True)
                    workers.append(worker)
                    worker.start()
                # Exercise maximum supported file size through the existing 4-byte framing.
                pdf=b"%PDF-1.4"+b"x"*(2*1024*1024-8)
                encoded=base64.b64encode(pdf).decode("ascii")
                response=candidate.send("PROFILE_DOCUMENT_UPLOAD",{"session_token":tokens["candidate"],"kind":"cv","filename":"CV.pdf","content_b64":encoded})
                assert response.success,response.error
                application=candidate.send("MARKETPLACE_APPLY",{"session_token":tokens["candidate"],"job_id":job,"share_documents":True})
                assert application.success,application.error
                response=company.send("MARKETPLACE_APPLICATION_DOWNLOAD",{"session_token":tokens["company"],"application_id":application.data["application_id"],"kind":"cv"})
                assert response.success,response.error
                assert base64.b64decode(response.data["content_b64"])==pdf
        finally:
            for worker in workers:
                worker.join(6)
            for token in tokens.values():
                handlers._sessions.destroy_session(token)
            conn.close()
