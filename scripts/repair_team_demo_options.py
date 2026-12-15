"""Repair exact duplicate seeded MCQ options in the team demo DB only.

Run with all SkillProof processes stopped. Creates a SQLite backup first.
Never changes scores or the correct-answer flag. Completed answers are immutable.
"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import sqlite3

DEMO_QUESTIONS = ("Kế thừa lớp trong Java?", "List comprehension Python?")


def repair(conn: sqlite3.Connection) -> tuple[int, int]:
    """Keep one identical option per group, remap only active exam answers."""
    conn.row_factory = sqlite3.Row
    ids = [r["id"] for r in conn.execute(
        """SELECT qb.id FROM question_bank qb
           JOIN users u ON u.id=qb.expert_id
           WHERE u.email='java_expert@skillproof.test'
             AND qb.title IN (?,?) AND qb.question_type='multiple_choice'""",
        DEMO_QUESTIONS,
    )]
    if len(ids) != len(DEMO_QUESTIONS):
        raise RuntimeError("Không xác định được đúng hai câu hỏi demo; chưa sửa dữ liệu.")
    removed = remapped = 0
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        for qid in ids:
            groups = conn.execute(
                """SELECT content,is_correct,sort_order,COUNT(*) AS copies
                   FROM question_options WHERE question_id=?
                   GROUP BY content,is_correct,sort_order HAVING COUNT(*)>1""",
                (qid,),
            ).fetchall()
            for group in groups:
                options = [r["id"] for r in conn.execute(
                    """SELECT id FROM question_options WHERE question_id=?
                       AND content=? AND is_correct=? AND sort_order=? ORDER BY id""",
                    (qid, group["content"], group["is_correct"], group["sort_order"]),
                )]
                placeholders = ",".join("?" for _ in options)
                locked = [r[0] for r in conn.execute(
                    f"""SELECT DISTINCT ea.selected_option_id FROM exam_answers ea
                        JOIN exam_sessions es ON es.id=ea.exam_session_id
                        WHERE ea.question_id=? AND ea.selected_option_id IN ({placeholders})
                          AND es.status <> 'in_progress'""", (qid, *options)
                )]
                if len(locked) > 1:
                    raise RuntimeError("Có nhiều đáp án trùng đã được dùng trong bài khóa; dừng để bảo toàn lịch sử.")
                keep = locked[0] if locked else options[0]
                for duplicate in options:
                    if duplicate == keep:
                        continue
                    cursor = conn.execute(
                        """UPDATE exam_answers SET selected_option_id=?
                           WHERE question_id=? AND selected_option_id=?
                             AND exam_session_id IN (SELECT id FROM exam_sessions WHERE status='in_progress')""",
                        (keep, qid, duplicate),
                    )
                    remapped += cursor.rowcount
                    if conn.execute(
                        "SELECT 1 FROM exam_answers WHERE selected_option_id=? LIMIT 1", (duplicate,)
                    ).fetchone():
                        raise RuntimeError("Đáp án cũ còn được tham chiếu; dừng để bảo toàn dữ liệu.")
                    conn.execute("DELETE FROM question_options WHERE id=?", (duplicate,))
                    removed += 1
            count, correct = conn.execute(
                "SELECT COUNT(*), SUM(CASE WHEN is_correct=1 THEN 1 ELSE 0 END) FROM question_options WHERE question_id=?",
                (qid,),
            ).fetchone()
            if count != 3 or correct != 1:
                raise RuntimeError("Dữ liệu câu hỏi khác seed dự kiến; không tự sửa cấu hình.")
    return removed, remapped


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("demo/team/skillproof_team.db"))
    args = parser.parse_args()
    path = args.db.resolve()
    if not path.is_file():
        parser.error(f"Không tìm thấy database: {path}")
    if path.name != "skillproof_team.db":
        parser.error("Chỉ hỗ trợ file skillproof_team.db.")
    backup = path.with_name(f"{path.stem}.before-option-repair-{datetime.now():%Y%m%d-%H%M%S-%f}.db")
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        with sqlite3.connect(backup) as target:
            conn.backup(target)
        print(f"Backup: {backup}")
        removed, remapped = repair(conn)
        print(f"Đã loại {removed} đáp án trùng; giữ nguyên nội dung {remapped} đáp án đã chọn.")
        print("OK: Mỗi câu hỏi demo có 3 phương án và đúng 1 phương án đúng.")


if __name__ == "__main__":
    main()
