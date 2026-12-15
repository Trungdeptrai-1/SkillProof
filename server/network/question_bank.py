"""Expert-owned reusable question bank and atomic company exam creation."""
from __future__ import annotations

import sqlite3
from server.models.recruitment_repository import RecruitmentRepository
from server.services.exam_service import ExamOption, ExamService

PYTHON_SAMPLE = (
    {"prompt": "Kiểu dữ liệu nào của Python không thể thay đổi?", "question_type": "multiple_choice", "points": 3, "options": ["list", "dict", "tuple", "set"], "correct_option_index": 2},
    {"prompt": "Giải thích sự khác biệt giữa list và tuple trong Python, kèm ví dụ.", "question_type": "essay", "points": 3},
    {"prompt": "Đọc hai số nguyên trên cùng một dòng và in tổng của chúng.", "question_type": "coding", "points": 4, "test_cases": [{"input": "3 5", "expected_output": "8", "is_hidden": False}], "supported_languages": ["python"]},
)

def handle_question_bank(action, payload, session, connection):
    repo = RecruitmentRepository(connection)
    valid_id = ExamService._valid_id
    try:
        if action == "EXAM_BANK_SKILLS":
            if session.role not in ("expert", "company"):
                return {}, "Không có quyền xem kỹ năng."
            return {"skills": repo.list_active_skills()}, None
        if action == "EXAM_BANK_LIST":
            if session.role not in ("expert", "company"):
                return {}, "Không có quyền truy cập ngân hàng câu hỏi."
            expert_id = session.user_id if session.role == "expert" else payload.get("expert_id")
            skill_id = payload.get("skill_id")
            if not valid_id(expert_id) or skill_id is not None and not valid_id(skill_id):
                return {}, "Chọn chuyên gia và kỹ năng hợp lệ."
            if session.role == "company" and (repo.get_user_role(expert_id) != "expert" or not repo._reviewer_has_company_access(connection, session.user_id, expert_id)):
                return {}, "Chuyên gia chưa có hợp đồng hoạt động."
            sql = """SELECT qb.id,qb.title,qb.question_type,qb.points,qb.skill_id,s.name AS skill_name
                FROM question_bank qb LEFT JOIN skills s ON s.id=qb.skill_id
                WHERE qb.expert_id=? AND qb.is_published=1"""
            params = [expert_id]
            if skill_id is not None:
                sql += " AND qb.skill_id=?"
                params.append(skill_id)
            sql += " ORDER BY CASE qb.question_type WHEN 'multiple_choice' THEN 0 WHEN 'essay' THEN 1 ELSE 2 END, qb.id"
            return {"questions": [dict(row) for row in connection.execute(sql, params)]}, None

        if action in ("EXAM_BANK_ADD", "EXAM_BANK_PYTHON_SAMPLE"):
            if session.role != "expert":
                return {}, "Chỉ chuyên gia mới được soạn câu hỏi."
            skill_id = payload.get("skill_id")
            if not valid_id(skill_id):
                return {}, "Chọn kỹ năng trước khi tạo câu hỏi."
            skill = connection.execute("SELECT name FROM skills WHERE id=? AND is_active=1", (skill_id,)).fetchone()
            if skill is None:
                return {}, "Kỹ năng không tồn tại."
            if action == "EXAM_BANK_PYTHON_SAMPLE" and "python" not in skill["name"].casefold():
                return {}, "Bộ mẫu chỉ dành cho kỹ năng Python."
            drafts = PYTHON_SAMPLE if action == "EXAM_BANK_PYTHON_SAMPLE" else (payload,)
            added = 0
            with repo._transaction():
                for draft in drafts:
                    prompt = draft.get("prompt")
                    kind = draft.get("question_type", "multiple_choice")
                    points = draft.get("points", 10)
                    if not isinstance(prompt, str) or not prompt.strip() or not ExamService._valid_points(points) or points > 100 or kind not in ("multiple_choice", "essay", "coding"):
                        raise ValueError("Nội dung, dạng câu hỏi hoặc điểm không hợp lệ.")
                    prompt = prompt.strip()
                    if action == "EXAM_BANK_PYTHON_SAMPLE" and connection.execute(
                        "SELECT 1 FROM question_bank WHERE expert_id=? AND skill_id=? AND title=? AND question_type=? AND is_published=1",
                        (session.user_id, skill_id, prompt, kind),
                    ).fetchone():
                        continue
                    options = ()
                    if kind == "multiple_choice":
                        raw = draft.get("options")
                        correct = draft.get("correct_option_index")
                        if not isinstance(raw, list) or not isinstance(correct, int) or isinstance(correct, bool) or not 0 <= correct < len(raw) or any(not isinstance(x,str) for x in raw):
                            raise ValueError("Chọn đáp án đúng và nhập ít nhất hai phương án.")
                        options = tuple(ExamOption(x, i == correct) for i, x in enumerate(raw))
                    repo.add_question(None, None, title=prompt, content=prompt, difficulty="medium", points=points,
                                      options=options, expert_id=session.user_id, question_type=kind,
                                      test_cases=draft.get("test_cases") or (), supported_languages=draft.get("supported_languages"),
                                      bank_skill_id=skill_id)
                    added += 1
            return {"message": f"Đã thêm {added} câu vào ngân hàng."}, None

        if action == "EXAM_BANK_CREATE_PAPER":
            if session.role != "company":
                return {}, "Chỉ doanh nghiệp mới được tạo đề thi."
            skill_id, expert_id = payload.get("skill_id"), payload.get("expert_id")
            ids = payload.get("question_ids")
            title, description, duration = payload.get("title"), payload.get("description", ""), payload.get("duration_min")
            if not valid_id(skill_id) or not valid_id(expert_id) or not isinstance(ids, list) or not ids or len(ids)>100 or not all(valid_id(i) for i in ids) or len(set(ids)) != len(ids):
                return {}, "Chọn kỹ năng, chuyên gia và câu hỏi hợp lệ."
            if not isinstance(title, str) or not title.strip() or not isinstance(description,str) or not isinstance(duration,int) or isinstance(duration,bool) or not 1 <= duration <= 600:
                return {}, "Tên hoặc thời lượng đề thi không hợp lệ."
            threshold = payload.get("pass_percentage", 70)
            if type(threshold) is not int or not 1 <= threshold <= 100:
                return {}, "Ngưỡng đạt phải từ 1 đến 100%."
            with repo._transaction():
                if repo.get_user_role(expert_id) != "expert" or not repo._reviewer_has_company_access(connection, session.user_id, expert_id):
                    raise ValueError("Chuyên gia chưa có hợp đồng hoạt động.")
                placeholders = ",".join("?" for _ in ids)
                rows = connection.execute(f"""SELECT id,points,question_type FROM question_bank
                    WHERE expert_id=? AND skill_id=? AND is_published=1 AND id IN ({placeholders})
                    ORDER BY CASE question_type WHEN 'multiple_choice' THEN 0 WHEN 'essay' THEN 1 ELSE 2 END,id""",
                    (expert_id,skill_id,*ids)).fetchall()
                if len(rows) != len(ids) or not all(ExamService._valid_points(r["points"]) for r in rows):
                    raise ValueError("Có câu hỏi không thuộc ngân hàng đã chọn.")
                if {r["question_type"] for r in rows} != {"multiple_choice","essay","coding"}:
                    raise ValueError("Chọn ít nhất một câu trắc nghiệm, tự luận và Coding.")
                paper = repo.create_exam(session.user_id,title=title.strip(),description=description.strip(),duration_min=duration,total_points=sum(r["points"] for r in rows),skill_id=skill_id)
                if not paper:
                    raise ValueError("Không thể tạo đề thi.")
                exam_id = paper["id"]
                connection.execute("UPDATE exam_papers SET pass_percentage=? WHERE id=?", (threshold, exam_id))
                connection.executemany("INSERT INTO exam_paper_questions(exam_paper_id,question_id,sort_order,points) VALUES(?,?,?,?)", [(exam_id,row["id"],i,row["points"]) for i,row in enumerate(rows,1)])
                if not repo.publish_exam(session.user_id,exam_id):
                    raise ValueError("Không thể công bố đề thi.")
            return {"exam_id": exam_id, "message": "Đã tạo đề thi từ ngân hàng câu hỏi."}, None
    except (ValueError, TypeError, sqlite3.IntegrityError) as exc:
        return {}, "Dữ liệu ngân hàng câu hỏi không hợp lệ: " + str(exc)
    except sqlite3.Error:
        return {}, "Không thể xử lý ngân hàng câu hỏi."
    return {}, "Action ngân hàng câu hỏi không được hỗ trợ."
