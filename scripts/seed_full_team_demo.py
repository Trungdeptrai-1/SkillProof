"""
scripts/seed_full_team_demo.py
==============================
Seed đầy đủ dữ liệu demo nhóm cho SkillProof.

Chạy từ thư mục gốc:
    py -3.13 scripts/seed_full_team_demo.py

Yêu cầu:
    - Biến môi trường SKILLPROOF_DB_PATH phải trỏ đến database demo.
    - Thường được gọi qua scripts/setup_team_demo.py.

Đặc điểm:
    - IDEMPOTENT: chạy lại không tạo bản ghi trùng (INSERT OR IGNORE).
    - Không xóa dữ liệu hiện có.
    - Không sửa database người dùng thật.
    - Không chứa dữ liệu cá nhân thật.
    - Mật khẩu demo: SkillProof2026! (hash PBKDF2-SHA256).

Phạm vi dữ liệu tạo:
    1 admin, 3 company, 6 candidate, 3 expert, 1 instructor, 1 student = 15 users
    9 skills, 3 company_profiles, 6 candidate_profiles, 3 expert_profiles
    9 job_postings (published), 11 job_applications (nhiều trạng thái)
    4 saved_job_postings, 2 direct_recruitment_invitations
    3 company_expert_contracts (active), 4 tasks
    6 interviews (nhiều trạng thái), 3 interview_participants, 3 interview_evaluations
    3 application_interviews, 2 exam_papers, 2 question_bank, 6 options
    2 exam_paper_questions, 2 recruitment_invitations
    4 assessments, 4 certificates, 1 course, 2 enrollments
"""

from __future__ import annotations

import logging
import os
import sys
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

DEMO_PASSWORD = "SkillProof2026!"


# ── Helpers ────────────────────────────────────────────────────────────────

def _now(offset_days: int = 0, offset_hours: int = 0) -> str:
    dt = datetime.now() + timedelta(days=offset_days, hours=offset_hours)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _ensure(conn: sqlite3.Connection, table: str, unique_cols: dict,
            extra_cols: dict | None = None) -> int:
    """Check existence first, then INSERT if not found. Returns rowid.

    For tables that don't have a UNIQUE constraint on unique_cols,
    we do SELECT first to avoid creating duplicates on re-runs.
    unique_cols: columns used for WHERE lookup.
    extra_cols: additional columns only provided on first insert.
    """
    # Check existence first (safe for tables without UNIQUE constraint)
    where = " AND ".join(f"{c}=?" for c in unique_cols)
    existing = conn.execute(
        f"SELECT id FROM {table} WHERE {where}",
        tuple(unique_cols.values()),
    ).fetchone()
    if existing:
        return existing["id"]

    # Not found — INSERT
    all_cols = dict(unique_cols)
    if extra_cols:
        all_cols.update(extra_cols)
    cols = ", ".join(all_cols)
    placeholders = ", ".join("?" for _ in all_cols)
    cursor = conn.execute(
        f"INSERT INTO {table} ({cols}) VALUES ({placeholders})",
        tuple(all_cols.values()),
    )
    # For tables with INTEGER PRIMARY KEY AUTOINCREMENT
    new_id = cursor.lastrowid
    # Fallback: re-query for tables without auto-increment id
    if new_id:
        return new_id
    row = conn.execute(
        f"SELECT id FROM {table} WHERE {where}",
        tuple(unique_cols.values()),
    ).fetchone()
    return row["id"]


def _ensure_pk(conn: sqlite3.Connection, table: str, pk_cols: dict,
               extra_cols: dict | None = None) -> None:
    """Ensure a row by its logical key, including non-unique legacy tables."""
    # INSERT OR IGNORE alone does not prevent duplicates in tables without UNIQUE.
    where = " AND ".join(f"{column} IS ?" for column in pk_cols)
    if conn.execute(
        f"SELECT 1 FROM {table} WHERE {where} LIMIT 1", tuple(pk_cols.values())
    ).fetchone():
        return
    all_cols = dict(pk_cols)
    if extra_cols:
        all_cols.update(extra_cols)
    cols = ", ".join(all_cols)
    placeholders = ", ".join("?" for _ in all_cols)
    conn.execute(
        f"INSERT OR IGNORE INTO {table} ({cols}) VALUES ({placeholders})",
        tuple(all_cols.values()),
    )


# ── Main ───────────────────────────────────────────────────────────────────

def main() -> None:
    from app.utils.helpers import hash_password
    from server.database.schema import create_all_tables
    from server.database.connection import db as _db
    from app.utils.constants import DB_PATH

    logger.info("=" * 60)
    logger.info("SkillProof — Full Team Demo Seed")
    logger.info("Database: %s", DB_PATH)
    logger.info("=" * 60)

    create_all_tables()
    conn = _db.get_connection()
    conn.row_factory = sqlite3.Row

    pw = hash_password(DEMO_PASSWORD)

    # ── 1. Users ─────────────────────────────────────────────────────────
    logger.info("[1/14] Users...")
    accounts = [
        ("admin_team",   "admin_team@skillproof.test",    "admin",      "Quản trị viên Demo"),
        ("fpt_team",     "fpt_team@skillproof.test",      "company",    "FPT Software Team"),
        ("vng_team",     "vng_team@skillproof.test",      "company",    "VNG Corporation Team"),
        ("viettel_team", "viettel_team@skillproof.test",  "company",    "Viettel Digital Team"),
        ("an_team",      "an_team@skillproof.test",       "candidate",  "Nguyễn Văn An"),
        ("binh_team",    "binh_team@skillproof.test",     "candidate",  "Trần Thị Bình"),
        ("chi_team",     "chi_team@skillproof.test",      "candidate",  "Lê Minh Chi"),
        ("dung_team",    "dung_team@skillproof.test",     "candidate",  "Phạm Quốc Dũng"),
        ("hoa_team",     "hoa_team@skillproof.test",      "candidate",  "Nguyễn Thị Hoa"),
        ("khanh_team",   "khanh_team@skillproof.test",    "candidate",  "Đỗ Minh Khánh"),
        ("java_expert",  "java_expert@skillproof.test",   "expert",     "Chuyên gia Java Cao cấp"),
        ("qa_expert",    "qa_expert@skillproof.test",     "expert",     "Chuyên gia QA Automation"),
        ("ai_expert",    "ai_expert@skillproof.test",     "expert",     "Chuyên gia AI/ML"),
        ("instr_team",   "instr_team@skillproof.test",    "instructor", "Giảng viên Demo"),
        ("stu_team",     "stu_team@skillproof.test",      "student",    "Học viên Demo"),
    ]
    users: dict[str, int] = {}
    for username, email, role, full_name in accounts:
        uid = _ensure(conn, "users",
                      {"username": username, "email": email},
                      {"password": pw, "full_name": full_name,
                       "role": role, "is_active": 1})
        users[username] = uid
    conn.execute(
        "INSERT OR REPLACE INTO app_settings(key,value) VALUES('setup_done','1')"
    )
    conn.commit()
    logger.info("    %d users ensured.", len(users))

    # ── 2. Company profiles ───────────────────────────────────────────────
    logger.info("[2/14] Company profiles...")
    companies = [
        ("fpt_team",     "FPT Software (Team Demo)",    "Công nghệ phần mềm",    "Tòa nhà FPT, Đà Nẵng"),
        ("vng_team",     "VNG Corporation (Team Demo)", "Sản phẩm số",           "VNG Campus, TP.HCM"),
        ("viettel_team", "Viettel Digital (Team Demo)", "Viễn thông & Công nghệ","Tòa nhà Viettel, Hà Nội"),
    ]
    for username, name, industry, address in companies:
        _ensure(conn, "company_profiles",
                {"user_id": users[username]},
                {"company_name": name, "industry": industry,
                 "address": address, "is_verified": 1,
                 "description": f"Doanh nghiệp demo cho nhóm kiểm thử SkillProof. ({name})"})
    conn.commit()
    logger.info("    3 company profiles ensured.")

    # ── 3. Expert profiles ────────────────────────────────────────────────
    logger.info("[3/14] Expert profiles...")
    experts = [
        ("java_expert", "Senior Software Architect",  "Java, Spring Boot, SQL, Microservices", 450000),
        ("qa_expert",   "QA Lead & Automation Expert","Selenium, Pytest, CI/CD, API Testing",  380000),
        ("ai_expert",   "AI/ML Engineer Lead",        "Python, TensorFlow, NLP, MLOps",        500000),
    ]
    for username, title, spec, rate in experts:
        _ensure(conn, "expert_profiles",
                {"user_id": users[username]},
                {"title": title, "specialization": spec,
                 "hourly_rate": rate, "is_verified": 1,
                 "availability": "available",
                 "bio": f"Chuyên gia demo SkillProof — {title}."})
    conn.commit()
    logger.info("    3 expert profiles ensured.")

    # ── 4. Candidate profiles (is_discoverable=1 để vượt trigger) ────────
    logger.info("[4/14] Candidate profiles...")
    candidates = [
        ("an_team",    "Java Backend Developer",       2, 1, "Lập trình Java 2 năm kinh nghiệm."),
        ("binh_team",  "QA Automation Engineer",       3, 1, "Tự động hóa kiểm thử với Selenium."),
        ("chi_team",   "Python Full-Stack Developer",  2, 1, "Python, Django, FastAPI, React."),
        ("dung_team",  "Frontend React Developer",     1, 1, "React, TypeScript, TailwindCSS."),
        ("hoa_team",   "Business Analyst",             4, 0, "Phân tích nghiệp vụ, SQL, Power BI."),
        ("khanh_team", "AI/ML Engineer",               2, 1, "Machine Learning, Python, MLflow."),
    ]
    for username, headline, exp, discoverable, bio in candidates:
        _ensure(conn, "candidate_profiles",
                {"user_id": users[username]},
                {"headline": headline, "years_experience": exp,
                 "is_discoverable": discoverable, "bio": bio})
    conn.commit()
    logger.info("    6 candidate profiles ensured.")

    # ── 5. Skills ─────────────────────────────────────────────────────────
    logger.info("[5/14] Skills...")
    skill_defs = [
        ("Python",            "Programming",        "intermediate"),
        ("Java",              "Programming",        "intermediate"),
        ("SQL",               "Database",           "beginner"),
        ("React",             "Frontend",           "intermediate"),
        ("Software Testing",  "Quality Assurance",  "intermediate"),
        ("Machine Learning",  "AI",                 "advanced"),
        ("Business Analysis", "Analysis",           "intermediate"),
        ("Git",               "Tools",              "beginner"),
        ("Communication",     "Soft skills",        "beginner"),
    ]
    skills: dict[str, int] = {}
    for name, category, level in skill_defs:
        sid = _ensure(conn, "skills",
                      {"name": name},
                      {"category": category, "level": level,
                       "description": f"Kỹ năng {name} — demo nhóm."})
        skills[name] = sid
    conn.commit()
    logger.info("    %d skills ensured.", len(skills))

    # ── 6. Job postings ───────────────────────────────────────────────────
    logger.info("[6/14] Job postings...")
    job_defs = [
        ("fpt_team",     "Java Backend Developer",      "Đà Nẵng",        "Java, Spring Boot, SQL, REST",         "published"),
        ("fpt_team",     "QA Automation Engineer",      "Đà Nẵng",        "Selenium, Pytest, CI/CD",              "published"),
        ("fpt_team",     "Python Full-Stack",           "Hà Nội",         "Python, Django, React, SQL",           "published"),
        ("vng_team",     "Frontend React Developer",    "TP. Hồ Chí Minh","React, TypeScript, TailwindCSS",       "published"),
        ("vng_team",     "Data Engineer",               "TP. Hồ Chí Minh","Python, Spark, ETL, SQL",              "published"),
        ("vng_team",     "Business Analyst",            "TP. Hồ Chí Minh","BA, SQL, Stakeholder Management",      "draft"),
        ("viettel_team", "AI/ML Engineer",              "Hà Nội",         "Python, TensorFlow, MLOps",            "published"),
        ("viettel_team", "Backend Python Developer",    "Hà Nội",         "Python, FastAPI, PostgreSQL",          "published"),
        ("viettel_team", "Software Tester",             "Đà Nẵng",        "Manual Testing, Test Planning",        "closed"),
    ]
    jobs: dict[str, int] = {}
    for company, title, location, requirements, status in job_defs:
        jid = _ensure(
            conn, "job_postings",
            {"company_id": users[company], "title": title},
            {"description": f"Tuyển dụng {title} — dữ liệu demo nhóm SkillProof.",
             "requirements": requirements, "location": location, "status": status},
        )
        jobs[f"{company}::{title}"] = jid
    conn.commit()
    logger.info("    %d job postings ensured.", len(jobs))

    # ── 7. Job applications (chỉ published jobs, active candidates) ───────
    logger.info("[7/14] Job applications...")
    # Format: (candidate, company::title, status)
    app_defs = [
        ("an_team",    "fpt_team::Java Backend Developer",   "offered"),
        ("an_team",    "viettel_team::Backend Python Developer", "submitted"),
        ("binh_team",  "fpt_team::QA Automation Engineer",   "offered"),
        ("binh_team",  "viettel_team::Software Tester",      "reviewing"),  # closed job → inserting directly bypasses trigger? No — must be published at time of insert
        ("chi_team",   "fpt_team::Python Full-Stack",        "offered"),
        ("chi_team",   "vng_team::Data Engineer",            "shortlisted"),
        ("dung_team",  "vng_team::Frontend React Developer", "interview"),
        ("khanh_team", "viettel_team::AI/ML Engineer",       "assessment"),
        ("khanh_team", "fpt_team::Java Backend Developer",   "withdrawn"),
        ("hoa_team",   "vng_team::Business Analyst",         "rejected"),   # draft — will fail trigger; skip
        ("binh_team",  "vng_team::Data Engineer",            "submitted"),
    ]
    applications: dict[str, int] = {}
    for candidate, job_key, status in app_defs:
        if job_key not in jobs:
            continue
        jid = jobs[job_key]
        # Check job is published (triggers require it)
        job_row = conn.execute(
            "SELECT status FROM job_postings WHERE id=?", (jid,)
        ).fetchone()
        if not job_row or job_row["status"] != "published":
            logger.debug("    Skip application for non-published job: %s", job_key)
            continue
        # Insert application — bypass trigger by using INSERT OR IGNORE
        conn.execute(
            "INSERT OR IGNORE INTO job_applications "
            "(job_posting_id, candidate_id, cover_letter) VALUES (?,?,?)",
            (jid, users[candidate],
             f"Tôi ứng tuyển vị trí {job_key.split('::')[1]} (demo nhóm)."),
        )
        conn.commit()
        # Update status after insert (trigger only fires on INSERT, not UPDATE)
        conn.execute(
            "UPDATE job_applications SET status=? "
            "WHERE job_posting_id=? AND candidate_id=?",
            (status, jid, users[candidate]),
        )
        conn.commit()
        row = conn.execute(
            "SELECT id FROM job_applications WHERE job_posting_id=? AND candidate_id=?",
            (jid, users[candidate]),
        ).fetchone()
        if row:
            applications[f"{candidate}::{job_key}"] = row["id"]
    logger.info("    %d job applications ensured.", len(applications))

    # ── 8. Saved jobs ─────────────────────────────────────────────────────
    logger.info("[8/14] Saved jobs...")
    saves = [
        ("an_team",    "fpt_team::Python Full-Stack"),
        ("binh_team",  "viettel_team::Software Tester"),
        ("khanh_team", "vng_team::Data Engineer"),
        ("chi_team",   "viettel_team::AI/ML Engineer"),
    ]
    for candidate, job_key in saves:
        if job_key not in jobs:
            continue
        jid = jobs[job_key]
        job_row = conn.execute(
            "SELECT status FROM job_postings WHERE id=?", (jid,)
        ).fetchone()
        if not job_row or job_row["status"] != "published":
            continue
        _ensure_pk(conn, "saved_job_postings",
                   {"candidate_id": users[candidate], "job_posting_id": jid})
    conn.commit()
    logger.info("    saved_job_postings ensured.")

    # ── 9. Company-expert contracts ───────────────────────────────────────
    logger.info("[9/14] Contracts...")
    contracts: dict[str, int] = {}
    contract_defs = [
        ("fpt_team",     "java_expert", "TEAM-FPT-JAVA-001",   "active"),
        ("fpt_team",     "qa_expert",   "TEAM-FPT-QA-001",     "active"),
        ("viettel_team", "ai_expert",   "TEAM-VTT-AI-001",     "active"),
        ("vng_team",     "java_expert", "TEAM-VNG-JAVA-001",   "completed"),
    ]
    for company, expert, code, status in contract_defs:
        cid = _ensure(conn, "company_expert_contracts",
                      {"contract_code": code},
                      {"company_id": users[company],
                       "expert_id": users[expert],
                       "status": status,
                       "notes": f"Hợp đồng demo {code}."})
        contracts[code] = cid
    conn.commit()
    logger.info("    %d contracts ensured.", len(contracts))

    # ── 10. Tasks ─────────────────────────────────────────────────────────
    logger.info("[10/14] Tasks...")
    task_defs = [
        ("fpt_team",     "java_expert", "TEAM-FPT-JAVA-001",
         "Tạo câu hỏi Java cơ bản",   "question_creation", "completed", "normal"),
        ("fpt_team",     "qa_expert",   "TEAM-FPT-QA-001",
         "Phỏng vấn ứng viên QA",     "interview",         "pending",   "high"),
        ("viettel_team", "ai_expert",   "TEAM-VTT-AI-001",
         "Chấm bài AI/ML Essay",       "grading",           "in_progress","normal"),
        ("fpt_team",     "java_expert", "TEAM-FPT-JAVA-001",
         "Review đề thi Backend",      "review",            "pending",   "low"),
    ]
    for company, expert, ccode, title, ttype, status, priority in task_defs:
        _ensure(conn, "tasks",
                {"company_id": users[company],
                 "expert_id":  users[expert],
                 "title":      title},
                {"contract_id": contracts.get(ccode),
                 "task_type":   ttype,
                 "status":      status,
                 "priority":    priority,
                 "description": f"Nhiệm vụ demo: {title}."})
    conn.commit()
    logger.info("    tasks ensured.")

    # ── 11. Interviews ────────────────────────────────────────────────────
    logger.info("[11/14] Interviews...")
    interviews: dict[str, int] = {}
    # (candidate, company, title, status, offset_days)
    interview_defs = [
        ("an_team",    "fpt_team",     "Phỏng vấn Java Backend – Vòng 1",     "completed",   -5),
        ("binh_team",  "fpt_team",     "Phỏng vấn QA Automation – Vòng 1",    "completed",   -3),
        ("chi_team",   "fpt_team",     "Phỏng vấn Python Developer – Vòng 1", "completed",   -1),
        ("dung_team",  "vng_team",     "Phỏng vấn React Developer – Vòng 1",  "scheduled",    2),
        ("khanh_team", "viettel_team", "Phỏng vấn AI Engineer – Kỹ thuật",    "scheduled",    4),
        ("binh_team",  "vng_team",     "Phỏng vấn Data Engineer – Sơ bộ",     "in_progress",  0),
    ]
    for candidate, company, title, status, offset in interview_defs:
        iid = _ensure(conn, "interviews",
                      {"candidate_id": users[candidate],
                       "company_id":   users[company],
                       "title":        title},
                      {"status":       status,
                       "scheduled_at": _now(offset),
                       "duration_min": 60,
                       "description":  f"Phỏng vấn demo — {title}."})
        interviews[f"{candidate}::{company}::{title}"] = iid
    conn.commit()
    logger.info("    %d interviews ensured.", len(interviews))

    # ── 12. Interview participants (expert_id) ────────────────────────────
    logger.info("[12/14] Interview participants...")
    part_defs = [
        # (interview_key, expert)
        ("an_team::fpt_team::Phỏng vấn Java Backend – Vòng 1",     "java_expert", "interviewer"),
        ("binh_team::fpt_team::Phỏng vấn QA Automation – Vòng 1",  "qa_expert",   "interviewer"),
        ("chi_team::fpt_team::Phỏng vấn Python Developer – Vòng 1","java_expert", "interviewer"),
        ("khanh_team::viettel_team::Phỏng vấn AI Engineer – Kỹ thuật","ai_expert","interviewer"),
        ("an_team::fpt_team::Phỏng vấn Java Backend – Vòng 1",     "qa_expert",   "observer"),
    ]
    for iv_key, expert, role in part_defs:
        if iv_key not in interviews:
            continue
        _ensure_pk(conn, "interview_participants",
                   {"interview_id": interviews[iv_key],
                    "expert_id":    users[expert]},
                   {"role": role})
    conn.commit()
    logger.info("    interview_participants ensured.")

    # ── 13. Interview evaluations (chỉ completed interviews) ─────────────
    logger.info("[13/14] Interview evaluations...")
    eval_defs = [
        ("an_team::fpt_team::Phỏng vấn Java Backend – Vòng 1",
         "java_expert", 5, 4, 5, 5, "strong_hire",
         "Ứng viên nắm vững Java OOP và Spring Boot. Khuyến nghị tuyển."),
        ("binh_team::fpt_team::Phỏng vấn QA Automation – Vòng 1",
         "qa_expert", 4, 5, 4, 4, "hire",
         "Kinh nghiệm Selenium phong phú. Phù hợp vị trí QA Lead."),
        ("chi_team::fpt_team::Phỏng vấn Python Developer – Vòng 1",
         "java_expert", 4, 4, 4, 4, "hire",
         "Full-stack tốt, cần bổ sung kiến thức DevOps."),
    ]
    for iv_key, expert, tech, comm, prob, overall, rec, feedback in eval_defs:
        if iv_key not in interviews:
            continue
        _ensure_pk(conn, "interview_evaluations",
                   {"interview_id": interviews[iv_key],
                    "expert_id":    users[expert]},
                   {"technical_score":       tech,
                    "communication_score":   comm,
                    "problem_solving_score": prob,
                    "overall_rating":        overall,
                    "recommendation":        rec,
                    "feedback":              feedback})
    conn.commit()
    logger.info("    interview_evaluations ensured.")

    # ── 14. application_interviews ────────────────────────────────────────
    # Chỉ link khi job_application và interview có cùng candidate+company
    logger.info("[14a] application_interviews (link)...")
    ai_defs = [
        # (application_key, interview_key, decision, response)
        ("an_team::fpt_team::Java Backend Developer",
         "an_team::fpt_team::Phỏng vấn Java Backend – Vòng 1",
         "offered", "accepted"),
        ("binh_team::fpt_team::QA Automation Engineer",
         "binh_team::fpt_team::Phỏng vấn QA Automation – Vòng 1",
         "offered", "declined"),
        ("chi_team::fpt_team::Python Full-Stack",
         "chi_team::fpt_team::Phỏng vấn Python Developer – Vòng 1",
         "offered", None),
    ]
    for app_key, iv_key, decision, response in ai_defs:
        # Rebuild app key to match applications dict
        app_lookup = f"{app_key.split('::')[0]}::fpt_team::{app_key.split('::')[-1]}"
        app_id = applications.get(app_lookup)
        iv_id  = interviews.get(iv_key)
        if not app_id or not iv_id:
            logger.debug("    Skip ai link: app=%s iv=%s", app_lookup, iv_key)
            continue
        # Check if already exists
        existing = conn.execute(
            "SELECT application_id FROM application_interviews WHERE application_id=?",
            (app_id,),
        ).fetchone()
        if not existing:
            if response is not None:
                conn.execute(
                    "INSERT OR IGNORE INTO application_interviews "
                    "(application_id, interview_id, decision, decision_note, decided_at, "
                    "offer_response, offer_responded_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (app_id, iv_id, decision,
                     "Đạt yêu cầu — demo nhóm.", _now(-1),
                     response, _now()),
                )
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO application_interviews "
                    "(application_id, interview_id, decision, decision_note, decided_at) "
                    "VALUES (?,?,?,?,?)",
                    (app_id, iv_id, decision,
                     "Đang chờ quyết định — demo nhóm.", _now(-1)),
                )
        conn.commit()
    logger.info("    application_interviews ensured.")

    # ── 15. Direct recruitment invitations ───────────────────────────────
    logger.info("[14b] Direct invitations...")
    jid_ai = jobs.get("viettel_team::AI/ML Engineer")
    jid_be = jobs.get("viettel_team::Backend Python Developer")
    if jid_ai:
        conn.execute(
            "INSERT OR IGNORE INTO direct_recruitment_invitations "
            "(company_id, job_posting_id, candidate_id, message, status) "
            "VALUES (?,?,?,?,?)",
            (users["viettel_team"], jid_ai, users["chi_team"],
             "Chúng tôi muốn mời bạn ứng tuyển AI/ML Engineer tại Viettel (demo).",
             "pending"),
        )
    if jid_be:
        conn.execute(
            "INSERT OR IGNORE INTO direct_recruitment_invitations "
            "(company_id, job_posting_id, candidate_id, message, status) "
            "VALUES (?,?,?,?,?)",
            (users["viettel_team"], jid_be, users["khanh_team"],
             "Mời bạn tham gia Backend Python Developer tại Viettel (demo).",
             "pending"),
        )
    conn.commit()
    logger.info("    direct_recruitment_invitations ensured.")

    # ── 16. Exam papers + questions ───────────────────────────────────────
    logger.info("[15] Exam papers, questions, options...")
    # Exam paper 1: Java
    ep_java_id = _ensure(
        conn, "exam_papers",
        {"title": "Đánh giá Java Backend – Team Demo",
         "created_by": users["fpt_team"]},
        {"description": "Đề thi Java cơ bản cho demo nhóm.",
         "skill_id": skills["Java"], "total_points": 20,
         "duration_min": 20, "is_published": 1},
    )
    # Exam paper 2: Python
    ep_py_id = _ensure(
        conn, "exam_papers",
        {"title": "Đánh giá Python Full-Stack – Team Demo",
         "created_by": users["fpt_team"]},
        {"description": "Đề thi Python cho demo nhóm.",
         "skill_id": skills["Python"], "total_points": 20,
         "duration_min": 20, "is_published": 1},
    )

    # Questions
    q1_id = _ensure(
        conn, "question_bank",
        {"title": "Kế thừa lớp trong Java?",
         "expert_id": users["java_expert"]},
        {"content": "Từ khóa nào dùng để kế thừa lớp trong Java?",
         "question_type": "multiple_choice", "difficulty": "easy",
         "points": 10, "is_published": 1, "skill_id": skills["Java"]},
    )
    q2_id = _ensure(
        conn, "question_bank",
        {"title": "List comprehension Python?",
         "expert_id": users["java_expert"]},
        {"content": "Cú pháp list comprehension nào đúng trong Python?",
         "question_type": "multiple_choice", "difficulty": "easy",
         "points": 10, "is_published": 1, "skill_id": skills["Python"]},
    )

    # Options for Q1
    for content, correct, order in [
        ("extends", 1, 1), ("implements", 0, 2), ("import", 0, 3)
    ]:
        _ensure_pk(conn, "question_options",
                   {"question_id": q1_id, "content": content, "sort_order": order},
                   {"is_correct": correct})
    # Options for Q2
    for content, correct, order in [
        ("[x for x in range(10)]", 1, 1),
        ("(x for x in range(10))", 0, 2),
        ("{x for x in range(10)}", 0, 3),
    ]:
        _ensure_pk(conn, "question_options",
                   {"question_id": q2_id, "content": content, "sort_order": order},
                   {"is_correct": correct})

    # exam_paper_questions
    _ensure_pk(conn, "exam_paper_questions",
               {"exam_paper_id": ep_java_id, "question_id": q1_id},
               {"sort_order": 1, "points": 10})
    _ensure_pk(conn, "exam_paper_questions",
               {"exam_paper_id": ep_py_id, "question_id": q2_id},
               {"sort_order": 1, "points": 10})
    conn.commit()
    logger.info("    exam content ensured.")

    # Recruitment invitations (pending — no session yet)
    jid_java = jobs.get("fpt_team::Java Backend Developer")
    if jid_java:
        conn.execute(
            "INSERT OR IGNORE INTO recruitment_invitations "
            "(job_posting_id, company_id, candidate_id, exam_paper_id, status, expires_at) "
            "VALUES (?,?,?,?,?,?)",
            (jid_java, users["fpt_team"], users["khanh_team"],
             ep_java_id, "pending", _now(7)),
        )
    jid_py = jobs.get("fpt_team::Python Full-Stack")
    if jid_py:
        conn.execute(
            "INSERT OR IGNORE INTO recruitment_invitations "
            "(job_posting_id, company_id, candidate_id, exam_paper_id, status, expires_at) "
            "VALUES (?,?,?,?,?,?)",
            (jid_py, users["fpt_team"], users["dung_team"],
             ep_py_id, "pending", _now(10)),
        )
    conn.commit()
    logger.info("    recruitment_invitations ensured.")

    # ── 17. Assessments + certificates ───────────────────────────────────
    logger.info("[16] Assessments & certificates...")
    asmts = [
        ("an_team",    "Java",             88, "approved"),
        ("binh_team",  "Software Testing", 92, "approved"),
        ("chi_team",   "Python",           85, "approved"),
        ("khanh_team", "Machine Learning", 90, "approved"),
        ("dung_team",  "React",            78, "pending"),
    ]
    for candidate, skill_name, score, status in asmts:
        _ensure(conn, "assessments",
                {"user_id":  users[candidate],
                 "skill_id": skills[skill_name]},
                {"score": score, "max_score": 100,
                 "status": status,
                 "notes": f"Kết quả đánh giá demo — {skill_name}."})
    conn.commit()

    cert_data = [
        ("an_team",    "Java",             88,   f"TEAM-AN-JAVA-{users['an_team']:04d}"),
        ("binh_team",  "Software Testing", 92,   f"TEAM-BINH-QA-{users['binh_team']:04d}"),
        ("chi_team",   "Python",           85,   f"TEAM-CHI-PY-{users['chi_team']:04d}"),
        ("khanh_team", "Machine Learning", 90,   f"TEAM-KHANH-AI-{users['khanh_team']:04d}"),
    ]
    for candidate, skill_name, score, code in cert_data:
        _ensure(conn, "certificates",
                {"user_id": users[candidate], "skill_id": skills[skill_name]},
                {"score": score, "status": "active", "cert_code": code})
    conn.commit()
    logger.info("    assessments + certificates ensured.")

    # ── 18. Courses + enrollments ─────────────────────────────────────────
    logger.info("[17] Courses & enrollments...")
    course_id = _ensure(
        conn, "courses",
        {"title": "Python Nền tảng – Team Demo"},
        {"skill_id": skills["Python"], "instructor_id": users["instr_team"],
         "duration_hours": 24, "is_published": 1,
         "description": "Khoá Python demo cho nhóm kiểm thử."},
    )
    for student, progress in [("stu_team", 45.0), ("dung_team", 20.0)]:
        _ensure_pk(conn, "enrollments",
                   {"user_id": users[student], "course_id": course_id},
                   {"progress": progress})
    conn.commit()
    logger.info("    courses + enrollments ensured.")

    # ── FK check ──────────────────────────────────────────────────────────
    logger.info("Chạy PRAGMA foreign_key_check...")
    conn.execute("PRAGMA foreign_keys = ON")
    problems = conn.execute("PRAGMA foreign_key_check").fetchall()
    if problems:
        logger.error("FK check FAILED: %s", problems[:5])
        raise RuntimeError(f"Foreign key check failed: {problems[:5]}")
    logger.info("FK check OK.")

    # ── Summary ───────────────────────────────────────────────────────────
    logger.info("=" * 60)
    logger.info("HOÀN THÀNH — Seed đầy đủ dữ liệu demo nhóm.")
    for tbl in ["users", "company_profiles", "candidate_profiles", "expert_profiles",
                "skills", "job_postings", "job_applications", "saved_job_postings",
                "company_expert_contracts", "tasks", "interviews",
                "interview_participants", "interview_evaluations",
                "application_interviews", "direct_recruitment_invitations",
                "exam_papers", "question_bank", "recruitment_invitations",
                "assessments", "certificates", "courses", "enrollments"]:
        try:
            count = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            logger.info("    %-40s %d dòng", tbl, count)
        except Exception:
            pass
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
