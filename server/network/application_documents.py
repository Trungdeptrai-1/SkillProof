"""PDF documents owned by candidates and explicitly shared on an application."""
from __future__ import annotations

import base64
import binascii
import sqlite3
from pathlib import PurePosixPath

MAX_PDF_BYTES = 2 * 1024 * 1024
KINDS = ("cv", "transcript")


def migrate_application_documents(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS candidate_documents (
            candidate_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK(kind IN ('cv','transcript')),
            filename TEXT NOT NULL,
            content BLOB NOT NULL CHECK(length(content) BETWEEN 1 AND 2097152),
            updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            PRIMARY KEY(candidate_id,kind)
        );
        CREATE TABLE IF NOT EXISTS application_document_consent (
            application_id INTEGER PRIMARY KEY REFERENCES job_applications(id) ON DELETE CASCADE,
            shared_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS application_screening_notes (
            application_id INTEGER PRIMARY KEY REFERENCES job_applications(id) ON DELETE CASCADE,
            note TEXT NOT NULL CHECK(length(note)<=2000),
            updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS application_documents (
            application_id INTEGER NOT NULL REFERENCES job_applications(id) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK(kind IN ('cv','transcript')),
            filename TEXT NOT NULL,
            content BLOB NOT NULL CHECK(length(content) BETWEEN 1 AND 2097152),
            shared_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            PRIMARY KEY(application_id,kind)
        );
    """)


def share_documents(conn, application_id, candidate_id):
    """Copy the current PDFs, in the caller's transaction, not live profile pointers."""
    conn.execute("DELETE FROM application_documents WHERE application_id=?", (application_id,))
    conn.execute("INSERT INTO application_document_consent(application_id) VALUES(?) ON CONFLICT(application_id) DO UPDATE SET shared_at=datetime('now','localtime')", (application_id,))
    conn.execute("""
        INSERT INTO application_documents(application_id,kind,filename,content)
        SELECT ?,kind,filename,content FROM candidate_documents WHERE candidate_id=?
    """, (application_id, candidate_id))


def _pdf_payload(row):
    return {"filename": row["filename"], "content_b64": base64.b64encode(row["content"]).decode("ascii")}


def _valid_id(value):
    return type(value) is int and value > 0


def handle(action, payload, conn, actor):
    role, uid = actor.role, actor.user_id
    kind = payload.get("kind")
    app_id = payload.get("application_id")
    try:
        if action.startswith("PROFILE_DOCUMENT_"):
            if role != "candidate":
                return {}, "Chỉ ứng viên được quản lý tài liệu cá nhân."
            if action == "PROFILE_DOCUMENT_LIST":
                rows = conn.execute("""
                    SELECT kind,filename,length(content) AS size,updated_at
                    FROM candidate_documents WHERE candidate_id=? ORDER BY kind
                """, (uid,)).fetchall()
                return {"documents": [dict(row) for row in rows]}, None
            if kind not in KINDS:
                return {}, "Loại tài liệu không hợp lệ."
            if action == "PROFILE_DOCUMENT_UPLOAD":
                filename = payload.get("filename")
                encoded = payload.get("content_b64")
                if not isinstance(filename, str) or not isinstance(encoded, str):
                    return {}, "Tài liệu không hợp lệ."
                filename = PurePosixPath(filename.replace(chr(92), "/")).name
                if not filename.lower().endswith(".pdf") or len(filename) > 180 or any(ord(c)<32 for c in filename):
                    return {}, "Tên tài liệu PDF không hợp lệ."
                if len(encoded) > ((MAX_PDF_BYTES+2)//3)*4:
                    return {}, "PDF vượt quá 2 MB."
                try:
                    data = base64.b64decode(encoded, validate=True)
                except (ValueError, binascii.Error):
                    return {}, "Dữ liệu PDF không hợp lệ."
                if not data.startswith(b"%PDF-") or len(data)>MAX_PDF_BYTES:
                    return {}, "Chỉ chấp nhận PDF tối đa 2 MB."
                with conn:
                    conn.execute("""
                        INSERT INTO candidate_documents(candidate_id,kind,filename,content)
                        VALUES(?,?,?,?) ON CONFLICT(candidate_id,kind) DO UPDATE SET
                            filename=excluded.filename,content=excluded.content,updated_at=datetime('now','localtime')
                    """, (uid, kind, filename, data))
                return {"message": "Đã lưu tài liệu trên máy chủ."}, None
            if action == "PROFILE_DOCUMENT_DOWNLOAD":
                row = conn.execute("SELECT filename,content FROM candidate_documents WHERE candidate_id=? AND kind=?", (uid,kind)).fetchone()
                return (_pdf_payload(row), None) if row else ({}, "Chưa có tài liệu.")
            if action == "PROFILE_DOCUMENT_DELETE":
                with conn:
                    conn.execute("DELETE FROM candidate_documents WHERE candidate_id=? AND kind=?", (uid, kind))
                return {"message": "Đã xóa tài liệu khỏi hồ sơ cá nhân."}, None
        if not _valid_id(app_id):
            return {}, "Mã hồ sơ ứng tuyển không hợp lệ."
        if role not in ("candidate", "company"):
            return {}, "Bạn không có quyền truy cập hồ sơ ứng tuyển."
        owner = "ja.candidate_id" if role == "candidate" else "jp.company_id"
        app = conn.execute(f"""
            SELECT ja.id, ja.candidate_id, ja.status, ja.cover_letter, ja.applied_at,
                   jp.id AS job_id,jp.title AS job_title,jp.company_id,u.full_name,u.email,
                   cp.headline,cp.bio,cp.portfolio_url,cp.years_experience
              FROM job_applications ja JOIN job_postings jp ON jp.id=ja.job_posting_id
              JOIN users u ON u.id=ja.candidate_id
              LEFT JOIN candidate_profiles cp ON cp.user_id=ja.candidate_id
             WHERE ja.id=? AND {owner}=?
        """, (app_id,uid)).fetchone()
        if not app or (role=="company" and app["status"]=="withdrawn"):
            return {}, "Không tìm thấy hồ sơ hoặc bạn không có quyền truy cập."
        if action == "MARKETPLACE_SHARE_DOCUMENTS":
            if role != "candidate":
                return {}, "Chỉ ứng viên được chia sẻ tài liệu của mình."
            if type(payload.get("share")) is not bool:
                return {}, "Cần xác nhận chia sẻ tài liệu."
            if payload["share"] and app["status"] not in ("submitted","reviewing","shortlisted","assessment","interview"):
                return {}, "Không thể cập nhật tài liệu cho đơn này."
            with conn:
                if payload["share"]:
                    share_documents(conn,app_id,uid)
                else:
                    conn.execute("DELETE FROM application_documents WHERE application_id=?", (app_id,))
                    conn.execute("DELETE FROM application_document_consent WHERE application_id=?", (app_id,))
            return {"message": "Đã cập nhật tài liệu đính kèm."}, None
        if action == "MARKETPLACE_SCREENING_NOTE":
            note = payload.get("note")
            if role != "company" or not isinstance(note,str) or len(note)>2000:
                return {}, "Ghi chú sơ tuyển không hợp lệ hoặc thiếu quyền."
            with conn:
                conn.execute("""
                    INSERT INTO application_screening_notes(application_id,note) VALUES(?,?)
                    ON CONFLICT(application_id) DO UPDATE SET note=excluded.note,updated_at=datetime('now','localtime')
                """, (app_id,note.strip()))
            return {"message": "Đã lưu ghi chú sơ tuyển."},None
        if action == "MARKETPLACE_APPLICATION_DOWNLOAD":
            if kind not in KINDS:
                return {}, "Loại tài liệu không hợp lệ."
            row = conn.execute("SELECT filename,content FROM application_documents WHERE application_id=? AND kind=?", (app_id,kind)).fetchone()
            return (_pdf_payload(row),None) if row else ({}, "Ứng viên chưa chia sẻ tài liệu này.")
        if action == "MARKETPLACE_APPLICATION_DETAIL":
            docs = conn.execute("""
                SELECT kind,filename,length(content) AS size,shared_at FROM application_documents
                WHERE application_id=? ORDER BY kind
            """, (app_id,)).fetchall()
            results = conn.execute("""
                SELECT es.id AS session_id,ep.title,es.total_score AS score,es.max_score,ep.pass_percentage,rs.released_at
                FROM recruitment_invitations ri JOIN recruitment_submissions rs ON rs.invitation_id=ri.id
                JOIN exam_sessions es ON es.id=rs.exam_session_id JOIN exam_papers ep ON ep.id=es.exam_paper_id
                WHERE ri.job_posting_id=? AND ri.company_id=? AND ri.candidate_id=? AND rs.status='released'
                ORDER BY rs.released_at DESC
            """, (app["job_id"],app["company_id"],app["candidate_id"])).fetchall()
            results = [dict(r) for r in results]
            for result in results:
                session_id = result.pop("session_id")
                result["breakdown"] = [dict(r) for r in conn.execute("""
                    SELECT qb.question_type AS kind,SUM(ea.score) AS score,SUM(ea.max_score) AS max_score
                    FROM exam_answers ea JOIN question_bank qb ON qb.id=ea.question_id
                    WHERE ea.exam_session_id=? GROUP BY qb.question_type
                """,(session_id,)).fetchall()]
                result["feedback"] = [r["feedback"] for r in conn.execute("""
                    SELECT feedback FROM exam_answers WHERE exam_session_id=? AND feedback IS NOT NULL AND trim(feedback)<>''
                """,(session_id,)).fetchall()]
            consent = conn.execute("SELECT 1 FROM application_document_consent WHERE application_id=?", (app_id,)).fetchone()
            certificates = conn.execute("""
                SELECT c.cert_code,s.name AS skill_name,c.score,c.issued_at
                FROM certificates c JOIN skills s ON s.id=c.skill_id
                WHERE c.user_id=? AND c.status='active'
                AND (c.expires_at IS NULL OR datetime(c.expires_at)>datetime('now','localtime'))
                ORDER BY c.issued_at DESC
            """, (app["candidate_id"],)).fetchall() if role=="candidate" or consent else []
            note = conn.execute("SELECT note FROM application_screening_notes WHERE application_id=?", (app_id,)).fetchone() if role=="company" else None
            interview = conn.execute("""
                SELECT i.id,i.title,i.scheduled_at,i.status,ai.decision,ai.decision_note,ai.offer_response
                FROM application_interviews ai JOIN interviews i ON i.id=ai.interview_id
                WHERE ai.application_id=? AND i.company_id=? AND i.candidate_id=?
            """,(app_id,app["company_id"],app["candidate_id"])).fetchone()
            evaluation = []
            if interview and role=="company":
                evaluation = [dict(r) for r in conn.execute("""
                    SELECT u.full_name AS expert_name,e.technical_score,e.communication_score,
                           e.problem_solving_score,e.overall_rating,e.feedback
                    FROM interview_evaluations e JOIN users u ON u.id=e.expert_id
                    WHERE e.interview_id=?
                """,(interview["id"],)).fetchall()]
            return {"application":dict(app), "documents":[dict(r) for r in docs],
                    "results":results, "certificates":[dict(r) for r in certificates],
                    "screening_note":note["note"] if note else "",
                    "interview":dict(interview) if interview else None, "interview_evaluations":evaluation},None
    except sqlite3.Error:
        return {}, "Không thể xử lý tài liệu trên máy chủ."
    return {}, "Action tài liệu không được hỗ trợ."
