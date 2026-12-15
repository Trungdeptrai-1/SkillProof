import sqlite3

from server.database.schema import create_all_tables
from server.network import handlers


def _workflow(low_score=False, expired=False):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    create_all_tables(conn)
    tokens, ids = {}, {}
    try:
        for name, role in (("company", "company"), ("expert", "expert"), ("candidate", "candidate"), ("other", "expert"), ("other_company", "company"), ("other_candidate", "candidate"), ("admin", "admin")):
            uid = conn.execute(
                "INSERT INTO users(username,email,password,full_name,role,is_active) VALUES(?,?,?,?,?,1)",
                (name, name + "@bank.test", "unused", name, role),
            ).lastrowid
            ids[name] = uid
            tokens[name] = handlers._sessions.create_session(uid, name + "@bank.test", name, role)
        conn.execute("INSERT INTO company_expert_contracts(company_id,expert_id,contract_code,status) VALUES(?,?,?,'active')",
                     (ids["company"], ids["expert"], "BANK-TEST"))
        skill = conn.execute("INSERT INTO skills(name) VALUES('Python Bank Test')").lastrowid
        job = conn.execute("INSERT INTO job_postings(company_id,title,status) VALUES(?,'Job','published')", (ids["company"],)).lastrowid
        conn.commit()

        def call(actor, action, reject=False, **fields):
            payload = {"session_token": tokens[actor], **fields}
            if action.startswith("EXAM_"):
                data, error = handlers.handle_exam_action(action, payload, connection=conn)
            elif action.startswith("MONITOR_"):
                data, error = handlers.handle_monitor_action(action, payload, connection=conn)
            elif action.startswith("CERTIFICATE_"):
                data, error = handlers.handle_certificate_action(action, payload, connection=conn)
            elif action.startswith("MARKETPLACE_"):
                data, error = handlers.handle_marketplace_action(action, payload, connection=conn)
            elif action == "UPDATE_INTERVIEW_STATUS":
                data, error = handlers.handle_update_interview_status(payload, connection=conn)
            elif action == "LIST_MY_INTERVIEWS":
                data, error = handlers.handle_list_my_interviews(payload, connection=conn)
            elif action == "INTERVIEW_DETAIL":
                data, error = handlers.handle_interview_detail(payload, connection=conn)
            elif action == "SUBMIT_INTERVIEW_EVALUATION":
                data, error = handlers.handle_submit_interview_evaluation(payload, connection=conn)
            elif action == "JOIN_CALL":
                data, error = handlers.handle_join_call(payload, connection=conn)
            elif action == "LEAVE_CALL":
                data, error = handlers.handle_leave_call(payload, connection=conn)
            else:
                data, error = handlers.handle_manual_action(action, payload, connection=conn)
            assert bool(error) == reject, (action, error, data)
            return data

        call("company", "EXAM_BANK_PYTHON_SAMPLE", True, skill_id=skill)
        call("expert", "EXAM_BANK_PYTHON_SAMPLE", skill_id=skill)
        call("expert", "EXAM_BANK_PYTHON_SAMPLE", skill_id=skill)
        bank = call("company", "EXAM_BANK_LIST", skill_id=skill, expert_id=ids["expert"])["questions"]
        assert len(bank) == 3
        assert all("options" not in q and "reference_answer" not in q for q in bank)
        call("company", "EXAM_BANK_LIST", True, skill_id=skill, expert_id=ids["other"])
        question_ids = [q["id"] for q in bank]
        args = dict(skill_id=skill, expert_id=ids["expert"], duration_min=30, title="Exam from bank", pass_percentage=80)
        call("company", "EXAM_BANK_CREATE_PAPER", True, **args, question_ids=question_ids[:1])
        assert conn.execute("SELECT COUNT(*) FROM exam_papers").fetchone()[0] == 0
        exam = call("company", "EXAM_BANK_CREATE_PAPER", **args, question_ids=question_ids)["exam_id"]
        call("company", "EXAM_BANK_CREATE_PAPER", **args, question_ids=question_ids)
        assert conn.execute("SELECT COUNT(*) FROM question_bank WHERE skill_id=?", (skill,)).fetchone()[0] == 3
        app_id = call("candidate", "MARKETPLACE_APPLY", job_id=job)["application_id"]
        call("company", "MARKETPLACE_UPDATE_APPLICATION_STATUS", application_id=app_id, status="shortlisted")
        schedule = dict(application_id=app_id, title="Group interview", scheduled_at="2027-01-03T10:00:00", duration_min=30, expert_ids=[ids["expert"]])
        call("company", "MARKETPLACE_SCHEDULE_APPLICATION_INTERVIEW", True, **schedule)
        invitation = call("company", "EXAM_INVITE_CANDIDATE", job_posting_id=job, exam_id=exam, candidate_id=ids["candidate"])["invitation_id"]
        assert conn.execute("SELECT status FROM job_applications WHERE id=?", (app_id,)).fetchone()[0] == "assessment"
        call("company", "MARKETPLACE_SCHEDULE_APPLICATION_INTERVIEW", True, **schedule)
        opened = call("candidate", "EXAM_OPEN", invitation_id=invitation)["exam"]
        mcq, essay, coding = opened["questions"]
        sid = opened["session_id"]
        assert 0 < opened["remaining_seconds"] <= 1800
        if expired:
            call("candidate", "EXAM_SAVE_ANSWER", invitation_id=invitation, question_id=mcq["id"], selected_option_id=mcq["options"][2]["id"])
            conn.execute("UPDATE exam_sessions SET started_at=datetime('now','localtime','-31 minutes') WHERE id=?", (sid,))
            conn.commit()
            call("candidate", "EXAM_SAVE_WRITTEN", True, invitation_id=invitation, question_id=essay["id"], answer="Too late")
            call("candidate", "EXAM_OPEN", True, invitation_id=invitation)
            assert conn.execute("SELECT status FROM exam_sessions WHERE id=?", (sid,)).fetchone()[0] == "completed"
            assert not call("candidate", "EXAM_RESULT", invitation_id=invitation)["result"]["released"]
            return
        active = call("candidate", "MONITOR_GET_ACTIVE", session_id=sid)["session"]
        assert active["id"] == sid and 0 < active["remaining_seconds"] <= 1800
        assert call("other_candidate", "MONITOR_GET_ACTIVE", session_id=sid)["session"] is None
        call("candidate", "MONITOR_RECORD_EVENT", True, session_id=sid, event_type="focus_lost")
        call("candidate", "MONITOR_START", True, session_id=sid, consent_for_evidence=False)
        call("other_candidate", "MONITOR_START", True, session_id=sid, consent_for_evidence=True)
        call("candidate", "MONITOR_START", session_id=sid, consent_for_evidence=True)
        call("candidate", "MONITOR_RECORD_EVENT", session_id=sid, event_type="focus_lost")
        live = call("company", "MONITOR_COMPANY_LIST")["rows"]
        assert len(live) == 1 and live[0]["event_type"] == "focus_lost" and live[0]["monitor_status"] == "active"
        assert call("other_company", "MONITOR_COMPANY_LIST")["rows"] == []
        call("candidate", "MONITOR_COMPANY_LIST", True)
        call("candidate", "MONITOR_STOP", session_id=sid)
        assert conn.execute("SELECT status FROM exam_sessions WHERE id=?", (sid,)).fetchone()[0] == "in_progress"
        call("candidate", "MONITOR_RECORD_EVENT", True, session_id=sid, event_type="focus_lost")
        call("candidate", "MONITOR_START", session_id=sid, consent_for_evidence=True)
        call("candidate", "MONITOR_RECORD_EVENT", session_id=sid, event_type="focus_lost")
        call("candidate", "EXAM_SAVE_ANSWER", invitation_id=invitation, question_id=mcq["id"], selected_option_id=mcq["options"][2]["id"])
        call("candidate", "EXAM_SAVE_WRITTEN", invitation_id=invitation, question_id=essay["id"], answer="List is mutable.")
        call("candidate", "EXAM_SAVE_WRITTEN", invitation_id=invitation, question_id=coding["id"], answer="print(sum(map(int,input().split())))", programming_language="python")
        call("candidate", "EXAM_SUBMIT", invitation_id=invitation)
        logs = call("company", "MONITOR_COMPANY_LIST")["rows"]
        assert len(logs) == 3 and all(r["monitor_status"] == "flagged" for r in logs)
        assert sum(r["event_type"] == "monitor_interrupted" for r in logs) == 1
        call("candidate", "MONITOR_RECORD_EVENT", True, session_id=sid, event_type="focus_lost")
        call("candidate", "MONITOR_STOP", session_id=sid)
        rows = call("expert", "MANUAL_LIST_GRADING")["submissions"]
        assert len(rows) == 2
        call("admin", "CERTIFICATE_ISSUE", True, user_id=ids["candidate"], skill_id=skill)
        call("company", "MANUAL_SAVE_GRADE", True, submission_id=rows[0]["id"], score=3)
        call("expert", "MANUAL_SAVE_GRADE", submission_id=rows[0]["id"], score=0 if low_score else 3)
        assert call("candidate", "EXAM_RESULT", invitation_id=invitation)["result"]["released"] is False
        call("expert", "MANUAL_SAVE_GRADE", submission_id=rows[1]["id"], score=0 if low_score else 4)
        result = call("candidate", "EXAM_RESULT", invitation_id=invitation)["result"]
        assert result["pass_percentage"] == 80
        if low_score:
            assert result["score"] == 3 and result["released"] is True
            assert call("admin", "CERTIFICATE_ELIGIBLE")["eligible"] == []
            call("admin", "CERTIFICATE_ISSUE", True, user_id=ids["candidate"], skill_id=skill)
            call("company", "MARKETPLACE_SCHEDULE_APPLICATION_INTERVIEW", True, **schedule)
            return
        assert result["score"] == result["max_score"] == 10
        eligible = call("admin", "CERTIFICATE_ELIGIBLE")["eligible"]
        assert len(eligible) == 1 and eligible[0]["user_id"] == ids["candidate"]
        call("expert", "CERTIFICATE_ISSUE", True, user_id=ids["candidate"], skill_id=skill)
        code = call("admin", "CERTIFICATE_ISSUE", user_id=ids["candidate"], skill_id=skill, score=1)["cert_code"]
        cert = call("candidate", "CERTIFICATE_VERIFY", cert_code=code)["certificate"]
        assert cert["score"] == 100
        assert len(call("candidate", "CERTIFICATE_LIST")["certificates"]) == 1
        call("expert", "CERTIFICATE_REVOKE_BY_ID", True, certificate_id=cert["id"], reason="test")
        call("admin", "CERTIFICATE_REVOKE_BY_ID", True, certificate_id=cert["id"])
        call("admin", "CERTIFICATE_REVOKE_BY_ID", certificate_id=cert["id"], reason="test")
        assert call("company", "CERTIFICATE_VERIFY", cert_code=code)["certificate"]["status"] == "revoked"
        call("admin", "CERTIFICATE_ISSUE", True, user_id=ids["candidate"], skill_id=skill)
        assert result["released"] is True
        dossier = call("company","MARKETPLACE_APPLICATION_DETAIL",application_id=app_id)
        assert dossier["results"][0]["score"] == 10
        assert len(dossier["results"][0]["breakdown"]) == 3
        assert {r["kind"]: r["score"] for r in result["breakdown"]} == {"multiple_choice": 3, "essay": 3, "coding": 4}
        # Historic clients left completed assessments in shortlisted. Reuse the exact result.
        conn.execute("UPDATE job_applications SET status='shortlisted' WHERE id=?", (app_id,))
        conn.commit()
        call("company", "MARKETPLACE_SCHEDULE_APPLICATION_INTERVIEW", True, **{**schedule, "expert_ids": [ids["other"]]})
        interview = call("company", "MARKETPLACE_SCHEDULE_APPLICATION_INTERVIEW", **schedule)["interview_id"]
        assert [i["id"] for i in call("expert", "LIST_MY_INTERVIEWS")["interviews"]] == [interview]
        assert not call("other", "LIST_MY_INTERVIEWS")["interviews"]
        call("company", "MARKETPLACE_SCHEDULE_APPLICATION_INTERVIEW", True, **schedule)
        call("company", "MARKETPLACE_DECIDE_AFTER_INTERVIEW", True, application_id=app_id, decision="offered")
        for actor, port in (("company", 7001), ("candidate", 7003), ("expert", 7005)):
            joined = call(actor, "JOIN_CALL", interview_id=interview, host="127.0.0.1", video_port=port, audio_port=port+1)
        assert len(joined["peers"]) == 2
        call("other", "JOIN_CALL", True, interview_id=interview, host="127.0.0.1", video_port=7007, audio_port=7008)
        for actor in ("company", "candidate", "expert"):
            call(actor, "LEAVE_CALL", interview_id=interview)
        call("company", "UPDATE_INTERVIEW_STATUS", interview_id=interview, status="in_progress")
        call("company", "UPDATE_INTERVIEW_STATUS", interview_id=interview, status="completed")
        evaluation = dict(interview_id=interview, technical_score=5, communication_score=4,
                          problem_solving_score=5, overall_rating=5, feedback="Good")
        call("other", "SUBMIT_INTERVIEW_EVALUATION", True, **evaluation)
        call("expert", "SUBMIT_INTERVIEW_EVALUATION", **evaluation)
        assert call("company", "INTERVIEW_DETAIL", interview_id=interview)["evaluations"][0]["feedback"] == "Good"
        assert not call("candidate", "INTERVIEW_DETAIL", interview_id=interview)["evaluations"]
        dossier = call("company","MARKETPLACE_APPLICATION_DETAIL",application_id=app_id)
        assert dossier["interview"]["id"] == interview
        assert dossier["interview_evaluations"][0]["feedback"] == "Good"
        assert not call("candidate","MARKETPLACE_APPLICATION_DETAIL",application_id=app_id)["interview_evaluations"]
        call("company", "MARKETPLACE_DECIDE_AFTER_INTERVIEW", application_id=app_id, decision="offered", note="Pass")
        call("candidate", "MARKETPLACE_RESPOND_OFFER", application_id=app_id, accepted=True)
        call("candidate", "MARKETPLACE_RESPOND_OFFER", True, application_id=app_id, accepted=False)
        apps = call("candidate", "MARKETPLACE_MY_APPLICATIONS")["applications"]
        assert apps[0]["offer_response"] == "accepted"
        assert call("company", "MARKETPLACE_APPLICANTS", job_id=job)["applications"][0]["offer_response"] == "accepted"
    finally:
        for token in tokens.values():
            handlers._sessions.destroy_session(token)
        conn.close()



def test_expert_bank_reused_by_company_and_mixed_exam_released():
    _workflow()


def test_failed_exam_cannot_schedule_interview_or_earn_certificate():
    _workflow(low_score=True)


def test_expired_exam_finalizes_saved_answers_on_reopen():
    _workflow(expired=True)
