import sqlite3

from server.database.schema import create_all_tables
from server.network import handlers


def test_expert_bank_reused_by_company_and_mixed_exam_released():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    create_all_tables(conn)
    tokens, ids = {}, {}
    try:
        for name, role in (("company", "company"), ("expert", "expert"), ("candidate", "candidate"), ("other", "expert")):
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
            fn = handlers.handle_exam_action if action.startswith("EXAM_") else handlers.handle_manual_action
            data, error = fn(action, {"session_token": tokens[actor], **fields}, connection=conn)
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
        args = dict(skill_id=skill, expert_id=ids["expert"], duration_min=30, title="Exam from bank")
        call("company", "EXAM_BANK_CREATE_PAPER", True, **args, question_ids=question_ids[:1])
        assert conn.execute("SELECT COUNT(*) FROM exam_papers").fetchone()[0] == 0
        exam = call("company", "EXAM_BANK_CREATE_PAPER", **args, question_ids=question_ids)["exam_id"]
        call("company", "EXAM_BANK_CREATE_PAPER", **args, question_ids=question_ids)
        assert conn.execute("SELECT COUNT(*) FROM question_bank WHERE skill_id=?", (skill,)).fetchone()[0] == 3
        invitation = call("company", "EXAM_INVITE_CANDIDATE", job_posting_id=job, exam_id=exam, candidate_id=ids["candidate"])["invitation_id"]
        mcq, essay, coding = call("candidate", "EXAM_OPEN", invitation_id=invitation)["exam"]["questions"]
        call("candidate", "EXAM_SAVE_ANSWER", invitation_id=invitation, question_id=mcq["id"], selected_option_id=mcq["options"][2]["id"])
        call("candidate", "EXAM_SAVE_WRITTEN", invitation_id=invitation, question_id=essay["id"], answer="List is mutable.")
        call("candidate", "EXAM_SAVE_WRITTEN", invitation_id=invitation, question_id=coding["id"], answer="print(sum(map(int,input().split())))", programming_language="python")
        call("candidate", "EXAM_SUBMIT", invitation_id=invitation)
        rows = call("expert", "MANUAL_LIST_GRADING")["submissions"]
        assert len(rows) == 2
        call("expert", "MANUAL_SAVE_GRADE", submission_id=rows[0]["id"], score=3)
        assert call("candidate", "EXAM_RESULT", invitation_id=invitation)["result"]["released"] is False
        call("expert", "MANUAL_SAVE_GRADE", submission_id=rows[1]["id"], score=4)
        result = call("candidate", "EXAM_RESULT", invitation_id=invitation)["result"]
        assert result["score"] == result["max_score"] == 10
        assert result["released"] is True
    finally:
        for token in tokens.values():
            handlers._sessions.destroy_session(token)
        conn.close()
