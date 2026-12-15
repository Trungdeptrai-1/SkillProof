"""
server.network.handlers
=======================
Xử lý nghiệp vụ cho các action TCP — tách biệt hoàn toàn khỏi lớp giao thức.

Mỗi handler nhận ``payload: dict`` và trả ``(data: dict, error: str | None)``.
Handler KHÔNG biết gì về socket hay giao thức đóng khung.

Chỉ server mới truy vấn SQLite. Client không bao giờ mở CSDL trực tiếp.
Server không tin user_id hay role do Client tự khai báo — chỉ tin token.
Mật khẩu và token không bao giờ được ghi vào log.

Actions Phase 1:  PING, SERVER_INFO, LIST_JOBS
Actions Phase 2:  LOGIN, LOGOUT, JOB_DETAIL,
                  APPLY_JOB, MY_APPLICATIONS, COMPANY_APPLICATIONS
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from typing import Any

from server.network.session_manager import TCPSessionManager

logger = logging.getLogger(__name__)

# Phiên bản giao thức TCP — độc lập với APP_VERSION của ứng dụng
PROTOCOL_VERSION = "1.0"

# Singleton session store
_sessions = TCPSessionManager.instance()
_dispatch_lock = threading.RLock()


# ═══════════════════════════════════════════════════════════════════════════
# Helpers dùng chung
# ═══════════════════════════════════════════════════════════════════════════

def _rows_to_list(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    """Chuyển danh sách sqlite3.Row thành list[dict] serializable."""
    result = []
    for row in rows:
        if hasattr(row, "keys"):
            result.append({k: row[k] for k in row.keys()})
        else:
            result.append(dict(row))
    return result


def _safe_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    if hasattr(row, "keys"):
        return {k: row[k] for k in row.keys()}
    return dict(row)


# ═══════════════════════════════════════════════════════════════════════════
# Phase 1 — PING / SERVER_INFO / LIST_JOBS
# ═══════════════════════════════════════════════════════════════════════════

def handle_ping(_payload: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """Trả PONG ngay lập tức."""
    return {"message": "PONG"}, None


def handle_server_info(
    _payload: dict[str, Any],
    *,
    bind_host: str,
    bind_port: int,
) -> tuple[dict[str, Any], str | None]:
    """Trả thông tin cơ bản của server — không lộ thông tin nhạy cảm."""
    try:
        from app.utils.constants import APP_NAME, APP_VERSION
    except Exception:
        APP_NAME = "SkillProof"
        APP_VERSION = "unknown"

    return {
        "app_name": APP_NAME,
        "app_version": APP_VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "bind_host": bind_host,
        "bind_port": bind_port,
        "active_sessions": _sessions.active_count(),
    }, None


# Chỉ trả những cột công khai — không trả company_id dạng thô hay dữ liệu nội bộ.
_PUBLIC_JOB_COLUMNS = (
    "id", "title", "description", "requirements",
    "location", "status", "created_at",
)


def handle_list_jobs(
    _payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Trả danh sách tin tuyển dụng có status='published' từ SQLite thật."""
    try:
        rows = connection.execute(
            """
            SELECT jp.id, jp.title, jp.description, jp.requirements,
                   jp.location, jp.status, jp.created_at,
                   COALESCE(cp.company_name, u.full_name) AS company_name
            FROM   job_postings jp
            JOIN   users u ON u.id = jp.company_id
            LEFT   JOIN company_profiles cp ON cp.user_id = jp.company_id
            WHERE  jp.status = 'published'
              AND  u.role = 'company' AND u.is_active = 1
            ORDER  BY jp.created_at DESC, jp.id DESC
            """,
        ).fetchall()
    except sqlite3.OperationalError as exc:
        logger.warning("LIST_JOBS: bảng chưa sẵn sàng: %s", exc)
        return {}, f"Bảng job_postings chưa sẵn sàng: {exc}"
    except sqlite3.Error as exc:
        logger.error("LIST_JOBS: lỗi SQLite: %s", exc)
        return {}, f"Lỗi CSDL: {exc}"

    jobs = _rows_to_list(rows)
    logger.info("LIST_JOBS: trả %d tin tuyển dụng.", len(jobs))
    return {"jobs": jobs, "total": len(jobs)}, None


# ═══════════════════════════════════════════════════════════════════════════
# Phase 2 — LOGIN / LOGOUT
# ═══════════════════════════════════════════════════════════════════════════

def handle_login(
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Xác thực email/password, tạo server-side session token.

    Payload: {"email": "...", "password": "..."}
    Response data: {"session_token": "...", "user": {...}}

    Mật khẩu không bao giờ được ghi vào log.
    Token do server tạo — client không được tự cấp.
    """
    email    = payload.get("email", "")
    password = payload.get("password", "")

    # --- Validate đầu vào ---
    if not isinstance(email, str) or not email.strip():
        return {}, "Email không được để trống."
    if not isinstance(password, str) or not password:
        return {}, "Mật khẩu không được để trống."

    email = email.strip()

    # --- Truy vấn DB ---
    try:
        row = connection.execute(
            """
            SELECT id, email, password, full_name, role, is_active,
                   COALESCE(is_deleted, 0) AS is_deleted
            FROM   users
            WHERE  email = ?
            """,
            (email,),
        ).fetchone()
    except sqlite3.Error as exc:
        logger.error("LOGIN: lỗi DB khi tìm user: %s", exc)
        return {}, "Lỗi CSDL khi đăng nhập."

    # --- Luôn chạy verify dù user không tồn tại (tránh timing attack) ---
    from app.utils.helpers import verify_password, needs_rehash, hash_password

    _DUMMY = (
        "pbkdf2:sha256:600000:"
        "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=:"
        "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
    )
    stored = row["password"] if row is not None else _DUMMY
    pw_ok  = verify_password(password, stored)

    if row is None:
        logger.warning("LOGIN: email không tìm thấy (ẩn)")
        return {}, "Email hoặc mật khẩu không chính xác."

    if not pw_ok:
        logger.warning("LOGIN: sai mật khẩu user_id=%d", row["id"])
        return {}, "Email hoặc mật khẩu không chính xác."

    if not bool(row["is_active"]) or bool(row["is_deleted"]):
        logger.warning("LOGIN: tài khoản bị khoá user_id=%d", row["id"])
        return {}, "Tài khoản đã bị vô hiệu hoá."

    # --- Lazy rehash: nâng hash cũ lên PBKDF2 ---
    if needs_rehash(stored):
        try:
            new_hash = hash_password(password)
            connection.execute(
                "UPDATE users SET password=? WHERE id=?",
                (new_hash, row["id"]),
            )
            connection.commit()
            logger.info("LOGIN: rehash legacy→PBKDF2 cho user_id=%d", row["id"])
        except Exception as exc:
            logger.warning("LOGIN: rehash thất bại user_id=%d: %s", row["id"], exc)

    # --- Tạo session token ---
    token = _sessions.create_session(
        user_id=row["id"],
        email=row["email"],
        full_name=row["full_name"],
        role=row["role"],
    )
    # KHÔNG log token
    logger.info(
        "LOGIN: thành công user_id=%d role=%s", row["id"], row["role"]
    )

    return {
        "session_token": token,
        "user": {
            "user_id":   row["id"],
            "id":        row["id"],
            "username":  email.split("@", 1)[0],
            "email":     row["email"],
            "full_name": row["full_name"],
            "role":      row["role"],
        },
    }, None


def handle_setup_action(
    action: str,
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    if action == "SETUP_STATUS":
        row = connection.execute(
            "SELECT value FROM app_settings WHERE key='setup_done'"
        ).fetchone()
        setup_done = bool(row and str(row["value"]) == "1")
        return {"setup_done": setup_done}, None
    if action == "SETUP_CREATE_ADMIN":
        row = connection.execute(
            "SELECT value FROM app_settings WHERE key='setup_done'"
        ).fetchone()
        if row and str(row["value"]) == "1":
            return {}, "Máy chủ đã hoàn tất thiết lập."
        full_name = str(payload.get("full_name") or "").strip()
        email = str(payload.get("email") or "").strip()
        password = payload.get("password")
        confirm_password = payload.get("confirm_password")
        if not full_name or not email or not isinstance(password, str) or password != confirm_password:
            return {}, "Thông tin thiết lập quản trị không hợp lệ."
        from app.utils.helpers import hash_password, is_strong_password, is_valid_email
        if not is_valid_email(email):
            return {}, "Email quản trị không hợp lệ."
        strong, _ = is_strong_password(password)
        if not strong:
            return {}, "Mật khẩu quản trị không đủ mạnh."
        try:
            cursor = connection.execute(
                """
                INSERT INTO users(username,email,password,full_name,role,is_active,is_deleted)
                VALUES(?,?,?,?,'admin',1,0)
                """,
                (email.split("@", 1)[0], email, hash_password(password), full_name),
            )
            connection.execute(
                "INSERT OR REPLACE INTO app_settings(key,value) VALUES('setup_done','1')"
            )
            connection.commit()
        except sqlite3.Error as exc:
            logger.error("SETUP_CREATE_ADMIN: %s", exc)
            return {}, "Không thể thiết lập quản trị trên máy chủ."
        return {"message": "Đã thiết lập quản trị.", "admin_id": int(cursor.lastrowid)}, None
    return {}, "Action thiết lập không được hỗ trợ."


def handle_register(
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    from app.utils.helpers import hash_password, is_strong_password, is_valid_email

    full_name = str(payload.get("full_name") or "").strip()
    email = str(payload.get("email") or "").strip()
    password = payload.get("password")
    confirm_password = payload.get("confirm_password")
    if not full_name:
        return {}, "Vui lòng nhập họ và tên."
    if not email or not is_valid_email(email):
        return {}, "Địa chỉ email không hợp lệ."
    if not isinstance(password, str) or not isinstance(confirm_password, str):
        return {}, "Mật khẩu đăng ký không hợp lệ."
    if password != confirm_password:
        return {}, "Mật khẩu xác nhận không khớp."
    strong, _ = is_strong_password(password)
    if not strong:
        return {}, "Mật khẩu không đủ mạnh."
    try:
        existing = connection.execute(
            "SELECT id FROM users WHERE email=?",
            (email,),
        ).fetchone()
        if existing is not None:
            return {}, "Email này đã được sử dụng."
        username = email.split("@", 1)[0]
        base_username = username
        suffix = 1
        while connection.execute(
            "SELECT id FROM users WHERE username=?",
            (username,),
        ).fetchone() is not None:
            suffix += 1
            username = f"{base_username}{suffix}"
        cursor = connection.execute(
            """
            INSERT INTO users(
                username,email,password,full_name,role,is_active,is_deleted
            ) VALUES(?,?,?,?,'candidate',1,0)
            """,
            (username, email, hash_password(password), full_name),
        )
        connection.commit()
        user_id = int(cursor.lastrowid)
    except sqlite3.Error as exc:
        logger.error("REGISTER: lỗi SQLite: %s", exc)
        return {}, "Không thể tạo tài khoản trên máy chủ."
    return {
        "message": "Đăng ký thành công. Vui lòng đăng nhập.",
        "user": {
            "id": user_id,
            "username": username,
            "email": email,
            "full_name": full_name,
            "role": "candidate",
        },
    }, None


def _require_session(payload: dict[str, Any]) -> Any | None:
    token = payload.get("session_token")
    return _sessions.get_session(token) if isinstance(token, str) else None


def handle_profile_get(
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    session = _require_session(payload)
    if session is None:
        return {}, "Phiên TCP không hợp lệ hoặc đã hết hạn."
    table_by_role = {
        "candidate": "candidate_profiles",
        "company": "company_profiles",
        "expert": "expert_profiles",
    }
    table = table_by_role.get(session.role)
    if table is None:
        return {}, "Vai trò này không có hồ sơ."
    try:
        row = connection.execute(
            f"SELECT * FROM {table} WHERE user_id=?",
            (session.user_id,),
        ).fetchone()
    except sqlite3.Error as exc:
        logger.error("PROFILE_GET: lỗi SQLite: %s", exc)
        return {}, "Không thể tải hồ sơ."
    return {"profile": _safe_dict(row) if row is not None else None}, None


def handle_profile_save(
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    session = _require_session(payload)
    if session is None:
        return {}, "Phiên TCP không hợp lệ hoặc đã hết hạn."
    try:
        if session.role == "candidate":
            portfolio = str(payload.get("portfolio_url") or "").strip()
            years = payload.get("years_experience")
            if portfolio and not (portfolio.lower().startswith(("http://", "https://", "www.")) or "." in portfolio):
                return {}, "Địa chỉ portfolio không hợp lệ."
            if years is not None and (not isinstance(years, int) or isinstance(years, bool) or years < 0):
                return {}, "Số năm kinh nghiệm phải là số không âm."
            values = (
                session.user_id,
                str(payload.get("headline") or "").strip(),
                str(payload.get("bio") or "").strip(),
                str(payload.get("portfolio_url") or "").strip(),
                payload.get("years_experience"),
            )
            connection.execute(
                """
                INSERT INTO candidate_profiles(user_id,headline,bio,portfolio_url,years_experience)
                VALUES(?,?,?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET
                    headline=excluded.headline,bio=excluded.bio,
                    portfolio_url=excluded.portfolio_url,
                    years_experience=excluded.years_experience,
                    updated_at=datetime('now','localtime')
                """,
                values,
            )
        elif session.role == "company":
            values = (
                session.user_id,
                str(payload.get("company_name") or "").strip(),
                str(payload.get("industry") or "").strip(),
                str(payload.get("website") or "").strip(),
                str(payload.get("description") or "").strip(),
                str(payload.get("tax_code") or "").strip(),
                str(payload.get("address") or "").strip(),
            )
            if not values[1]:
                return {}, "Tên doanh nghiệp không được để trống."
            connection.execute(
                """
                INSERT INTO company_profiles(user_id,company_name,industry,website,description,tax_code,address)
                VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET
                    company_name=excluded.company_name,industry=excluded.industry,
                    website=excluded.website,description=excluded.description,
                    tax_code=excluded.tax_code,address=excluded.address,
                    updated_at=datetime('now','localtime')
                """,
                values,
            )
        elif session.role == "expert":
            values = (
                session.user_id,
                str(payload.get("title") or "").strip(),
                str(payload.get("bio") or "").strip(),
                str(payload.get("specialization") or "").strip(),
                payload.get("hourly_rate"),
                str(payload.get("availability") or "available"),
            )
            if not values[1]:
                return {}, "Chức danh chuyên gia không được để trống."
            connection.execute(
                """
                INSERT INTO expert_profiles(user_id,title,bio,specialization,hourly_rate,availability)
                VALUES(?,?,?,?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET
                    title=excluded.title,bio=excluded.bio,
                    specialization=excluded.specialization,hourly_rate=excluded.hourly_rate,
                    availability=excluded.availability,updated_at=datetime('now','localtime')
                """,
                values,
            )
        else:
            return {}, "Vai trò này không có hồ sơ."
        connection.commit()
    except sqlite3.Error as exc:
        logger.error("PROFILE_SAVE: lỗi SQLite: %s", exc)
        return {}, "Không thể lưu hồ sơ."
    return {"message": "Đã lưu hồ sơ.", "profile": {"user_id": session.user_id}}, None


def handle_admin_action(
    action: str,
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    session = _require_session(payload)
    if session is None:
        return {}, "Phiên TCP không hợp lệ hoặc đã hết hạn."
    if session.role != "admin":
        return {}, "Chỉ quản trị viên mới được phép thao tác."
    try:
        if action == "ADMIN_STATISTICS":
            stats = {
                "total_users": connection.execute("SELECT COUNT(*) FROM users WHERE is_deleted=0").fetchone()[0],
                "active_users": connection.execute("SELECT COUNT(*) FROM users WHERE is_active=1 AND is_deleted=0").fetchone()[0],
                "inactive_users": connection.execute("SELECT COUNT(*) FROM users WHERE is_active=0 AND is_deleted=0").fetchone()[0],
                "deleted_users": connection.execute("SELECT COUNT(*) FROM users WHERE is_deleted=1").fetchone()[0],
                "candidate_profiles": connection.execute("SELECT COUNT(*) FROM candidate_profiles").fetchone()[0],
                "company_profiles": connection.execute("SELECT COUNT(*) FROM company_profiles").fetchone()[0],
                "expert_profiles": connection.execute("SELECT COUNT(*) FROM expert_profiles").fetchone()[0],
                "total_skills": connection.execute("SELECT COUNT(*) FROM skills").fetchone()[0],
                "active_skills": connection.execute("SELECT COUNT(*) FROM skills WHERE is_active=1").fetchone()[0],
                "inactive_skills": connection.execute("SELECT COUNT(*) FROM skills WHERE is_active=0").fetchone()[0],
            }
            stats["users_by_role"] = {}
            for row in connection.execute(
                "SELECT role, COUNT(*) AS count FROM users WHERE is_deleted=0 GROUP BY role"
            ).fetchall():
                stats["users_by_role"][row["role"]] = row["count"]
            return {"statistics": stats}, None
        if action == "ADMIN_LIST_USERS":
            search = str(payload.get("search") or "").strip()
            role = payload.get("role")
            active = payload.get("is_active")
            clauses: list[str] = []
            params: list[Any] = []
            if search:
                clauses.append("(full_name LIKE ? OR email LIKE ? OR username LIKE ?)")
                pattern = f"%{search}%"
                params.extend((pattern, pattern, pattern))
            if isinstance(role, str):
                clauses.append("role=?")
                params.append(role)
            if isinstance(active, bool):
                clauses.append("is_active=?")
                params.append(1 if active else 0)
            sql = "SELECT id,username,email,full_name,role,is_active,created_at,updated_at,is_deleted FROM users"
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY id DESC"
            rows = connection.execute(sql, tuple(params)).fetchall()
            return {"users": _rows_to_list(rows)}, None
        if action == "ADMIN_SET_USER_ACTIVE":
            user_id = payload.get("user_id")
            active = payload.get("is_active")
            if not isinstance(user_id, int) or isinstance(user_id, bool):
                return {}, "user_id không hợp lệ."
            if not isinstance(active, bool):
                return {}, "is_active phải là boolean."
            row = connection.execute(
                "SELECT role,is_active FROM users WHERE id=?",
                (user_id,),
            ).fetchone()
            if row is None:
                return {}, "Không tìm thấy người dùng."
            if row["role"] == "admin" and not active:
                active_admins = connection.execute(
                    "SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1"
                ).fetchone()[0]
                if active_admins <= 1:
                    return {}, "Không thể khóa quản trị viên hoạt động cuối cùng."
            connection.execute(
                "UPDATE users SET is_active=?,updated_at=datetime('now','localtime') WHERE id=?",
                (1 if active else 0, user_id),
            )
            connection.commit()
            return {"message": "Đã cập nhật trạng thái người dùng.", "user_id": user_id}, None
        if action == "ADMIN_LIST_SKILLS":
            search = str(payload.get("search") or "").strip()
            sql = "SELECT * FROM skills"
            params: tuple[Any, ...] = ()
            if search:
                sql += " WHERE name LIKE ? OR category LIKE ?"
                pattern = f"%{search}%"
                params = (pattern, pattern)
            sql += " ORDER BY id DESC"
            rows = connection.execute(sql, params).fetchall()
            return {"skills": _rows_to_list(rows)}, None
        if action in ("ADMIN_CREATE_SKILL", "ADMIN_UPDATE_SKILL", "ADMIN_SET_SKILL_ACTIVE"):
            name = str(payload.get("name") or "").strip()
            if action == "ADMIN_CREATE_SKILL":
                if not name:
                    return {}, "Tên kỹ năng không được để trống."
                cursor = connection.execute(
                    """
                    INSERT INTO skills(name,description,category,level,is_active)
                    VALUES(?,?,?,?,1)
                    """,
                    (
                        name,
                        str(payload.get("description") or "").strip(),
                        str(payload.get("category") or "").strip(),
                        str(payload.get("level") or "beginner"),
                    ),
                )
                connection.commit()
                return {"skill_id": int(cursor.lastrowid), "message": "Đã tạo kỹ năng."}, None
            skill_id = payload.get("skill_id")
            if not isinstance(skill_id, int) or isinstance(skill_id, bool):
                return {}, "skill_id không hợp lệ."
            if action == "ADMIN_SET_SKILL_ACTIVE":
                active = payload.get("is_active")
                if not isinstance(active, bool):
                    return {}, "is_active phải là boolean."
                connection.execute(
                    "UPDATE skills SET is_active=? WHERE id=?",
                    (1 if active else 0, skill_id),
                )
                connection.commit()
                return {"message": "Đã cập nhật kỹ năng.", "skill_id": skill_id}, None
            if not name:
                return {}, "Tên kỹ năng không được để trống."
            connection.execute(
                """
                UPDATE skills SET name=?,description=?,category=?,level=? WHERE id=?
                """,
                (
                    name,
                    str(payload.get("description") or "").strip(),
                    str(payload.get("category") or "").strip(),
                    str(payload.get("level") or "beginner"),
                    skill_id,
                ),
            )
            connection.commit()
            return {"message": "Đã cập nhật kỹ năng.", "skill_id": skill_id}, None
    except sqlite3.Error as exc:
        logger.error("%s: lỗi SQLite: %s", action, exc)
        return {}, "Lỗi cơ sở dữ liệu trên máy chủ."
    return {}, "Action quản trị không được hỗ trợ."


def handle_manual_action(
    action: str,
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    session = _require_session(payload)
    if session is None:
        return {}, "Phiên TCP không hợp lệ hoặc đã hết hạn."
    try:
        from server.models.recruitment_repository import RecruitmentRepository
        repo = RecruitmentRepository(connection)
        if action == "MANUAL_LIST_ASSIGNMENTS":
            if session.role != "candidate":
                return {}, "Chỉ ứng viên mới xem bài tự luận/Coding."
            # Mixed exams use the single invitation and editor in CandidateAssessmentScreen.
            return {}, "Mở Lời mời và bài thi để làm đủ các phần."
        if action in ("MANUAL_SAVE_RESPONSE", "MANUAL_SUBMIT", "MANUAL_RESULT"):
            return {}, "Vui lòng mở Lời mời và bài thi để làm bài hoặc xem kết quả chung."
        if action in ("MANUAL_LIST_GRADING", "MANUAL_SAVE_GRADE", "MANUAL_RELEASE"):
            if session.role not in ("company", "expert"):
                return {}, "Chỉ doanh nghiệp/chuyên gia mới được chấm bài."
            sql = """
                SELECT ea.id,ea.exam_session_id,ea.question_id,ea.answer_text,ea.answer_code,
                       ea.score,ea.feedback,ea.programming_language,ea.max_score,ea.is_graded,
                       rs.status,rs.company_id,u.full_name,ep.title AS exam_title,
                       qb.question_type,qb.content
                FROM exam_answers ea
                JOIN exam_sessions es ON es.id=ea.exam_session_id
                JOIN recruitment_submissions rs ON rs.exam_session_id=es.id
                JOIN users u ON u.id=es.candidate_id
                JOIN exam_papers ep ON ep.id=es.exam_paper_id
                JOIN question_bank qb ON qb.id=ea.question_id
                JOIN exam_paper_questions epq ON epq.exam_paper_id=ep.id AND epq.question_id=qb.id
                WHERE es.status='completed' AND rs.status IN ('grading','graded')
                  AND qb.question_type IN ('essay','coding')
            """
            if session.role == "company":
                sql += " AND rs.company_id=? AND ep.created_by=rs.company_id"
                params = [session.user_id]
            else:
                sql += """ AND qb.expert_id=? AND EXISTS (
                    SELECT 1 FROM company_expert_contracts c
                    WHERE c.company_id=rs.company_id AND c.expert_id=qb.expert_id AND c.status='active')"""
                params = [session.user_id]
            if action == "MANUAL_LIST_GRADING":
                rows = connection.execute(sql + " ORDER BY ea.id", params).fetchall()
                return {"submissions": [{
                    "id": row["id"], "candidate_name": row["full_name"],
                    "assessment_title": row["exam_title"], "kind": row["question_type"],
                    "prompt": row["content"], "submitted_answer": (row["answer_code"] if row["question_type"] == "coding" else row["answer_text"]) or "",
                    "status": "graded" if row["is_graded"] else "grading",
                    "max_score": row["max_score"], "language": row["programming_language"] or "",
                    "feedback": row["feedback"] or "", "score": row["score"],
                } for row in rows]}, None
            answer_id = payload.get("submission_id")
            if not isinstance(answer_id, int) or isinstance(answer_id, bool):
                return {}, "Mã bài nộp không hợp lệ."
            row = connection.execute(sql + " AND ea.id=?", (*params, answer_id)).fetchone()
            if row is None:
                return {}, "Bài không thuộc quyền chấm hoặc đã công bố."
            if action == "MANUAL_SAVE_GRADE":
                if session.role != "expert":
                    return {}, "Chỉ chuyên gia được phân công mới chấm tự luận/Coding."
                try:
                    graded = repo.grade_exam_answer(row["company_id"], session.user_id,
                        row["exam_session_id"], row["question_id"], score=payload.get("score"),
                        feedback=payload.get("feedback") or "")
                except sqlite3.IntegrityError:
                    return {}, "Điểm hoặc nhận xét không hợp lệ."
                if not graded:
                    return {}, "Không thể lưu điểm."
                released = repo.release_submission_once(row["company_id"], row["exam_session_id"])
                return {"message": "Đã tổng hợp và công bố kết quả." if released else "Đã lưu điểm. Chờ chấm các câu còn lại."}, None
            if session.role != "company":
                return {}, "Doanh nghiệp công bố kết quả sau khi chuyên gia chấm xong."
            released = repo.release_submission_once(row["company_id"], row["exam_session_id"])
            return ({"message": "Đã công bố kết quả."}, None) if released else ({}, "Chưa chấm xong toàn bộ bài thi.")
    except sqlite3.Error as exc:
        logger.error("%s: lỗi SQLite: %s", action, exc)
        return {}, "Lỗi cơ sở dữ liệu giám sát/bài làm."
    return {}, "Action bài tự luận/Coding không được hỗ trợ."


def handle_monitor_action(
    action: str,
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    session = _require_session(payload)
    if session is None:
        return {}, "Phiên TCP không hợp lệ hoặc đã hết hạn."
    from datetime import datetime
    from server.models.recruitment_repository import RecruitmentRepository
    from server.services.exam_service import ExamService
    repo = RecruitmentRepository(connection)
    try:
        if action == "MONITOR_COMPANY_LIST":
            if session.role != "company":
                return {}, "Chỉ doanh nghiệp mới xem nhật ký giám sát của mình."
            rows = connection.execute(
                """SELECT es.id AS session_id, ep.title, u.full_name AS candidate_name,
                          es.status AS exam_status, ps.status AS monitor_status,
                          e.event_type, e.occurred_at, e.is_violation
                   FROM exam_sessions es
                   JOIN exam_papers ep ON ep.id=es.exam_paper_id
                   JOIN users u ON u.id=es.candidate_id
                   JOIN exam_proctoring_sessions ps ON ps.exam_session_id=es.id
                   LEFT JOIN exam_session_events e ON e.proctoring_session_id=ps.id
                   WHERE es.company_id=? AND ep.created_by=?
                   ORDER BY es.id DESC, e.id DESC LIMIT 200""",
                (session.user_id, session.user_id),
            ).fetchall()
            return {"rows": _rows_to_list(rows)}, None
        if session.role != "candidate":
            return {}, "Chỉ ứng viên mới sử dụng giám sát phiên thi."
        if action == "MONITOR_GET_ACTIVE":
            session_id = payload.get("session_id")
            if session_id is not None and (type(session_id) is not int or session_id <= 0):
                return {}, "session_id không hợp lệ."
            row = connection.execute(
                """SELECT es.id, ep.title, es.status, ep.duration_min, es.started_at
                   FROM exam_sessions es JOIN exam_papers ep ON ep.id=es.exam_paper_id
                   WHERE es.candidate_id=? AND es.status='in_progress'
                     AND (? IS NULL OR es.id=?)
                   ORDER BY es.id DESC LIMIT 1""",
                (session.user_id, session_id, session_id),
            ).fetchone()
            if row is None:
                return {"session": None}, None
            try:
                start = datetime.fromisoformat(row["started_at"])
                elapsed = (datetime.now(start.tzinfo) - start).total_seconds()
                remaining = max(0, int(row["duration_min"] * 60 - max(0, elapsed)))
            except (TypeError, ValueError):
                return {}, "Thời gian phiên thi không hợp lệ."
            return {"session": {"id": row["id"], "title": row["title"],
                                "status": row["status"], "remaining_seconds": remaining}}, None
        if action in ("MONITOR_START", "MONITOR_STOP", "MONITOR_RECORD_EVENT"):
            session_id = payload.get("session_id")
            if type(session_id) is not int or session_id <= 0:
                return {}, "session_id không hợp lệ."
            owned = repo.get_candidate_session(session_id, session.user_id)
            if owned is None:
                return {}, "Phiên thi không thuộc ứng viên."
            if action == "MONITOR_STOP":
                proctor = repo.get_exam_proctoring_session(session_id, session.user_id)
                if owned["status"] == "in_progress" and proctor is not None and proctor.status == "active":
                    repo.record_exam_session_event(
                        session_id, session.user_id, "monitor_interrupted",
                        is_violation=True, details={},
                    )
                repo.finish_exam_proctoring_session(session_id, session.user_id)
                return {"message": "Đã ghi nhận kết thúc hoặc gián đoạn giám sát; bài thi không bị nộp."}, None
            if owned["status"] != "in_progress":
                return {}, "Phiên thi không còn hoạt động."
            if action == "MONITOR_START":
                if payload.get("consent_for_evidence") is not True:
                    return {}, "Cần đồng ý trước khi ghi nhận sự kiện."
                if ExamService._time_limit_error(owned):
                    return {}, "Phiên thi đã hết giờ hoặc thời lượng không hợp lệ."
                proctor = repo.start_exam_proctoring_session(
                    session_id, session.user_id, consent_for_evidence=True
                )
                if proctor is None:
                    return {}, "Không thể bắt đầu giám sát."
                if proctor.status in ("completed", "flagged"):
                    connection.execute(
                        """UPDATE exam_proctoring_sessions
                           SET status='active', ended_at=NULL, consent_for_evidence=1
                           WHERE id=?""", (proctor.id,),
                    )
                    connection.commit()
                elif proctor.status != "active":
                    return {}, "Phiên giám sát đã được xét duyệt."
                elif not proctor.consent_for_evidence:
                    connection.execute(
                        "UPDATE exam_proctoring_sessions SET consent_for_evidence=1 WHERE id=?",
                        (proctor.id,),
                    )
                    connection.commit()
                return {"message": "Đã bật giám sát phiên thi."}, None
            event_type = payload.get("event_type")
            if event_type not in ("focus_lost", "timeout", "camera_active", "camera_disconnected", "camera_ended"):
                return {}, "Loại sự kiện giám sát không hợp lệ."
            proctor = repo.get_exam_proctoring_session(session_id, session.user_id)
            if proctor is None or proctor.status != "active" or not proctor.consent_for_evidence:
                return {}, "Cần bật giám sát trước khi ghi sự kiện."
            repo.record_exam_session_event(
                session_id, session.user_id, event_type,
                is_violation=event_type in ("focus_lost", "timeout"),
                details={},
            )
            return {"message": "Đã ghi nhận sự kiện."}, None
    except sqlite3.Error as exc:
        logger.error("%s: lỗi SQLite: %s", action, exc)
        return {}, "Lỗi cơ sở dữ liệu giám sát."
    return {}, "Action giám sát không được hỗ trợ."


def handle_certificate_action(
    action: str,
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    session = _require_session(payload)
    if session is None:
        return {}, "Phiên TCP không hợp lệ hoặc đã hết hạn."
    try:
        from server.models.recruitment_repository import RecruitmentRepository
        repo = RecruitmentRepository(connection)
        # Only released exam results that meet the paper threshold qualify.
        eligible_sql = """SELECT a.user_id, a.skill_id, a.score, a.id,
                    u.full_name AS subject_name, sk.name AS skill_name
              FROM assessments a JOIN users u ON u.id=a.user_id
              JOIN skills sk ON sk.id=a.skill_id
              JOIN exam_sessions es ON es.id=a.source_exam_session_id AND es.candidate_id=a.user_id
              JOIN exam_papers ep ON ep.id=es.exam_paper_id AND ep.skill_id=a.skill_id
              JOIN recruitment_submissions rs ON rs.exam_session_id=es.id
              WHERE a.status='approved' AND rs.status='released'
                AND u.role='candidate' AND u.is_active=1 AND COALESCE(u.is_deleted,0)=0
                AND sk.is_active=1 AND es.max_score>0
                AND es.total_score*100 >= ep.pass_percentage*es.max_score
                AND NOT EXISTS (SELECT 1 FROM certificates c WHERE c.user_id=a.user_id AND c.skill_id=a.skill_id)"""
        if action == "CERTIFICATE_ELIGIBLE":
            if session.role != "admin":
                return {}, "Chỉ quản trị viên được cấp chứng chỉ."
            rows = connection.execute(eligible_sql + " ORDER BY a.id DESC").fetchall()
            unique = {}
            for row in rows:
                unique.setdefault((row["user_id"], row["skill_id"]), dict(row))
            return {"eligible": list(unique.values())}, None
        if action == "CERTIFICATE_VERIFY":
            code = str(payload.get("cert_code") or "").strip()
            row = connection.execute(
                """SELECT c.*,u.full_name AS subject_name,s.name AS skill_name
                   FROM certificates c JOIN users u ON u.id=c.user_id
                   JOIN skills s ON s.id=c.skill_id WHERE c.cert_code=?""", (code,)
            ).fetchone()
            if row is None:
                return {}, "Không tìm thấy chứng chỉ."
            entry = dict(row)
            if entry["status"] == "active" and entry["expires_at"]:
                from datetime import datetime
                expiration = datetime.fromisoformat(entry["expires_at"])
                if datetime.now(expiration.tzinfo) >= expiration:
                    entry["status"] = "expired"
            return {"certificate": entry}, None
        if action == "CERTIFICATE_LIST":
            if session.role not in ("candidate", "admin", "company", "expert"):
                return {}, "Vai trò này không được xem chứng chỉ."
            return {"certificates": repo.list_certificates_for_viewer(session.user_id, session.role)}, None
        if action == "CERTIFICATE_ISSUE":
            if session.role != "admin":
                return {}, "Chỉ quản trị viên được cấp chứng chỉ."
            user_id, skill_id = payload.get("user_id"), payload.get("skill_id")
            if type(user_id) is not int or type(skill_id) is not int:
                return {}, "Ứng viên hoặc kỹ năng không hợp lệ."
            eligible = connection.execute(eligible_sql + " AND a.user_id=? AND a.skill_id=? ORDER BY a.id DESC LIMIT 1", (user_id, skill_id)).fetchone()
            if eligible is None:
                return {}, "Ứng viên chưa đạt đánh giá đã công bố hoặc đã có chứng chỉ."
            cert = repo.issue_certificate(user_id, skill_id, score=eligible["score"])
            return ({"cert_code": cert.cert_code, "message": "Đã cấp chứng chỉ từ kết quả đánh giá."}, None) if cert else ({}, "Không thể cấp chứng chỉ.")
        if action in ("CERTIFICATE_REVOKE_BY_ID", "CERTIFICATE_REVOKE"):
            if session.role != "admin":
                return {}, "Chỉ quản trị viên được thu hồi chứng chỉ."
            reason = payload.get("reason")
            if not isinstance(reason, str) or not reason.strip() or len(reason)>500:
                return {}, "Nhập lý do thu hồi chứng chỉ (tối đa 500 ký tự)."
            cert_id = payload.get("certificate_id")
            if action == "CERTIFICATE_REVOKE":
                row = connection.execute("SELECT id FROM certificates WHERE user_id=? AND skill_id=?", (payload.get("user_id"), payload.get("skill_id"))).fetchone()
                cert_id = row["id"] if row else None
            if type(cert_id) is not int:
                return {}, "Mã chứng chỉ không hợp lệ."
            cert = repo.revoke_certificate(cert_id, session.user_id, reason)
            return ({"message":"Đã thu hồi chứng chỉ."}, None) if cert else ({}, "Chứng chỉ không tồn tại hoặc không còn hiệu lực.")
    except sqlite3.Error as exc:
        logger.error("%s: lỗi SQLite: %s", action, exc)
        return {}, "Lỗi cơ sở dữ liệu trên máy chủ."
    return {}, "Action chứng chỉ không được hỗ trợ."


def handle_exam_action(
    action: str,
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Use the existing exam business rules with the authenticated TCP actor."""
    from server.models.recruitment_repository import RecruitmentRepository
    from server.services.exam_service import ExamOption, ExamResult, ExamService

    session = _require_session(payload)
    if session is None:
        return {}, "Phiên TCP không hợp lệ hoặc đã hết hạn."

    class TcpExamService(ExamService):
        def _user_id_for_role(self, role):
            if session.role != role:
                return ExamResult(ExamResult.WRONG_ROLE)
            return session.user_id

    if action.startswith("EXAM_BANK_"):
        from server.network.question_bank import handle_question_bank
        return handle_question_bank(action, payload, session, connection)
    repo = RecruitmentRepository(connection)
    service = TcpExamService(repo, repo)
    try:
        if action == "EXAM_LIST_CANDIDATES":
            if session.role != "company":
                return {}, "Chỉ doanh nghiệp mới tìm ứng viên."
            return {"candidates": repo.list_candidates(session.user_id, str(payload.get("search") or ""))}, None
        if action == "EXAM_LIST_INVITATIONS":
            result = service.list_invitations()
            return ({"invitations": result.invitations}, None) if result.success else ({}, result.message)
        if action == "EXAM_LIST_COMPANY":
            result = service.list_exams()
            return ({"exams": result.exams}, None) if result.success else ({}, result.message)
        if action == "EXAM_LIST_EXPERTS":
            result = service.list_contracted_experts()
            return ({"experts": result.experts}, None) if result.success else ({}, result.message)
        if action == "EXAM_CREATE":
            result = service.create_exam(
                payload.get("title"), payload.get("description", ""),
                payload.get("duration_min"), payload.get("total_points", 100),
                skill_id=payload.get("skill_id"),
            )
            return ({"exam_id": result.exam["id"], "message": result.message}, None) if result.success else ({}, result.message)
        if action == "EXAM_ADD_QUESTION":
            kind = payload.get("question_type", "multiple_choice")
            points = payload.get("points", 10)
            if kind not in ("multiple_choice", "essay", "coding") or not service._valid_points(points):
                return {}, "Dạng câu hỏi hoặc điểm không hợp lệ."
            if kind != "multiple_choice":
                if session.role != "company":
                    return {}, "Chỉ doanh nghiệp mới tạo bài thi."
                exam_id, expert_id, prompt = (payload.get(k) for k in ("exam_id", "expert_id", "prompt"))
                if not service._valid_id(exam_id) or not service._valid_id(expert_id) or not isinstance(prompt, str) or not prompt.strip():
                    return {}, "Câu hỏi hoặc chuyên gia không hợp lệ."
                try:
                    question = repo.add_question(session.user_id, exam_id, title=prompt.strip(),
                        content=prompt.strip(), difficulty="medium", points=float(points),
                        expert_id=expert_id, question_type=kind,
                        test_cases=payload.get("test_cases") or (),
                        supported_languages=payload.get("supported_languages"))
                except (sqlite3.IntegrityError, TypeError, ValueError):
                    return {}, "Câu hỏi, dữ liệu Coding hoặc hợp đồng chuyên gia không hợp lệ."
                return ({"question": question, "message": "Đã thêm câu hỏi."}, None) if question else ({}, "Không thể thêm câu hỏi vào đề đã công bố hoặc không thuộc doanh nghiệp.")
            options = payload.get("options")
            correct = payload.get("correct_option_index")
            if not isinstance(options, list) or not isinstance(correct, int) or isinstance(correct, bool) or not 0 <= correct < len(options):
                return {}, "Đáp án đúng không hợp lệ."
            if any(not isinstance(option, str) for option in options):
                return {}, "Nội dung đáp án không hợp lệ."
            prompt = payload.get("prompt")
            result = service.add_question(
                payload.get("exam_id"), prompt, prompt,
                tuple(ExamOption(option, index == correct) for index, option in enumerate(options)),
                expert_id=payload.get("expert_id"), points=points,
            )
            return ({"question": result.question, "message": result.message}, None) if result.success else ({}, result.message)
        if action == "EXAM_PUBLISH":
            result = service.publish_exam(payload.get("exam_id"))
            return ({"message": result.message}, None) if result.success else ({}, result.message)
        if action == "EXAM_INVITE_CANDIDATE":
            result = service.invite_candidate(
                payload.get("job_posting_id"), payload.get("exam_id"), payload.get("candidate_id"),
            )
            if not result.success:
                return {}, result.message
            # Both invitation entry points share the same application transition.
            connection.execute(
                """UPDATE job_applications SET status='assessment', updated_at=datetime('now','localtime')
                   WHERE job_posting_id=? AND candidate_id=? AND status='shortlisted'
                     AND EXISTS (SELECT 1 FROM job_postings jp WHERE jp.id=job_posting_id AND jp.company_id=?)""",
                (payload.get("job_posting_id"), payload.get("candidate_id"), session.user_id),
            )
            connection.commit()
            return {"invitation_id": result.invitation["id"], "message": result.message}, None
        if action == "EXAM_LIST_SUBMISSIONS":
            result = service.list_submissions(payload.get("exam_id"))
            return ({"submissions": result.submissions}, None) if result.success else ({}, result.message)
        if action == "EXAM_RELEASE_RESULTS":
            result = service.release_results(payload.get("exam_id"))
            return ({"message": result.message}, None) if result.success else ({}, result.message)
        if action == "EXAM_OPEN":
            invitation_id = payload.get("invitation_id")
            accepted = service.accept_invitation(invitation_id)
            if not accepted.success:
                return {}, accepted.message
            session_id = accepted.invitation.get("exam_session_id")
            started = service.start_exam(session_id)
            if not started.success:
                return {}, started.message
            result = service.list_questions(session_id)
            if result.status == ExamResult.EXAM_EXPIRED:
                data, error = handle_exam_action("EXAM_SUBMIT", {**payload, "session_id": session_id}, connection=connection)
                return {}, error or "Đã hết giờ; hệ thống đã nộp các đáp án đã lưu. Xem lại kết quả."
            if not result.success:
                return {}, result.message
            exam = repo.get_candidate_invitation(invitation_id, session.user_id)
            # Only project explicitly allowed fields, including the candidate’s own saved work.
            saved_by_id = {q["id"]: q for q in repo.list_candidate_questions(session_id, session.user_id)}
            questions = [
                {"id": q["id"], "prompt": q["content"], "selected_option_id": q.get("selected_option_id"),
                 "options": [{"id": opt["id"], "text": opt["content"]} for opt in q["options"]],
                 "question_type": q.get("question_type", "multiple_choice"), "points": q.get("points", 10),
                 "answer_text": saved_by_id[q["id"]].get("answer_text"), "answer_code": saved_by_id[q["id"]].get("answer_code"),
                 "programming_language": q.get("programming_language"),
                 "supported_languages": q.get("supported_languages", []),
                 "public_cases": repo.list_public_coding_test_cases(session_id, session.user_id, q["id"]) or [] if q.get("question_type") == "coding" else []}
                for q in result.questions
            ]
            from datetime import datetime
            current = repo.get_candidate_session(session_id, session.user_id)
            start = datetime.fromisoformat(current["started_at"])
            import math
            remaining = max(0, math.ceil(current["duration_min"]*60 - (datetime.now(start.tzinfo)-start).total_seconds()))
            return {"exam": {"remaining_seconds": remaining, "invitation_id": invitation_id, "session_id": session_id,
                             "title": exam.get("exam_title") or exam.get("title") or "",
                             "duration_minutes": exam["duration_min"], "questions": questions}}, None
        if action in ("EXAM_SAVE_ANSWER", "EXAM_SAVE_WRITTEN", "EXAM_SUBMIT", "EXAM_RESULT"):
            if session.role != "candidate":
                return {}, "Chỉ ứng viên mới làm bài và xem kết quả."
            session_id = payload.get("session_id")
            if "invitation_id" in payload:
                invitation_id = payload["invitation_id"]
                if not isinstance(invitation_id, int) or isinstance(invitation_id, bool):
                    return {}, "Mã lời mời không hợp lệ."
                invitation = repo.get_candidate_invitation(invitation_id, session.user_id)
                if invitation is None:
                    return {}, "Không tìm thấy lời mời thuộc ứng viên."
                session_id = invitation.get("exam_session_id")
            if action in ("EXAM_SAVE_ANSWER", "EXAM_SAVE_WRITTEN") and service._valid_id(session_id):
                proctor = repo.get_exam_proctoring_session(session_id, session.user_id)
                if proctor is not None and proctor.status != "active":
                    return {}, "Mở lại bài thi để tiếp tục giám sát trước khi lưu."
            if action == "EXAM_SAVE_ANSWER":
                result = service.save_answer(session_id, payload.get("question_id"), payload.get("selected_option_id"))
                return ({"message": result.message}, None) if result.success else ({}, result.message)
            if action == "EXAM_SAVE_WRITTEN":
                question_id = payload.get("question_id")
                answer = payload.get("answer")
                if not service._valid_id(session_id) or not service._valid_id(question_id) or not isinstance(answer, str) or not answer.strip():
                    return {}, "Câu trả lời không hợp lệ."
                current = repo.get_candidate_session(session_id, session.user_id)
                if not current or current["status"] != "in_progress" or service._time_limit_error(current):
                    return {}, "Phiên thi đã kết thúc hoặc hết thời gian."
                try:
                    saved = repo.save_candidate_written_answer(session_id, session.user_id, question_id, answer,
                        programming_language=payload.get("programming_language"))
                except sqlite3.IntegrityError:
                    return {}, "Dữ liệu câu trả lời không hợp lệ."
                return ({"message": "Đã lưu bài làm."}, None) if saved else ({}, "Câu hỏi hoặc ngôn ngữ không hợp lệ.")
            if action == "EXAM_SUBMIT":
                current = repo.get_candidate_session(session_id, session.user_id) if service._valid_id(session_id) else None
                if current and current["status"] == "in_progress":
                    questions = repo.list_candidate_questions(session_id, session.user_id)
                    if any(q["question_type"] != "multiple_choice" for q in questions):
                        if service._time_limit_error(current) == ExamResult.INVALID_EXAM_CONFIGURATION:
                            return {}, "Cấu hình bài thi không hợp lệ."
                        if not service._time_limit_error(current) and any(
                            not (q.get("selected_option_id") if q["question_type"] == "multiple_choice" else (q.get("answer_code") or "").strip() if q["question_type"] == "coding" else (q.get("answer_text") or "").strip())
                            for q in questions
                        ):
                            return {}, "Hãy lưu tất cả câu trả lời trước khi nộp bài."
                        submission = repo.submit_exam_for_grading(session_id, session.user_id)
                        if submission:
                            repo.finish_exam_proctoring_session(session_id, session.user_id)
                        return ({"message": "Đã nộp bài. Chờ chuyên gia chấm tự luận và Coding.", "session_id": session_id}, None) if submission else ({}, "Không thể nộp bài.")
                result = service.submit_exam(session_id)
                if result.success:
                    repo.finish_exam_proctoring_session(session_id, session.user_id)
                return ({"message": result.message, "session_id": session_id}, None) if result.success else ({}, result.message)
            result = service.get_result(session_id)
            if result.status == ExamResult.RESULT_NOT_RELEASED:
                submission = repo.get_candidate_submission(session_id, session.user_id)
                status = submission["status"] if submission else "completed"
                return {"result": {"session_id": session_id, "status": status, "released": False}}, None
            if not result.success:
                return {}, result.message
            breakdown = connection.execute(
                """SELECT qb.question_type AS kind, SUM(ea.score) AS score, SUM(ea.max_score) AS max_score
                   FROM exam_answers ea JOIN question_bank qb ON qb.id=ea.question_id
                   WHERE ea.exam_session_id=? GROUP BY qb.question_type""", (session_id,),
            ).fetchall()
            threshold = connection.execute("SELECT ep.pass_percentage FROM exam_sessions es JOIN exam_papers ep ON ep.id=es.exam_paper_id WHERE es.id=?", (session_id,)).fetchone()["pass_percentage"]
            return {"result": {**result.result, "pass_percentage": threshold, "session_id": session_id, "status": "released",
                               "released": True, "breakdown": _rows_to_list(breakdown)}}, None
    except sqlite3.Error as exc:
        logger.error("%s: lỗi SQLite: %s", action, exc)
        return {}, "Lỗi cơ sở dữ liệu trên máy chủ."
    return {}, "Action bài thi không được hỗ trợ."


def handle_collaboration_action(
    action: str,
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    session = _require_session(payload)
    if session is None:
        return {}, "Phiên TCP không hợp lệ hoặc đã hết hạn."
    try:
        if action == "EXPERT_SEARCH":
            if session.role != "company":
                return {}, "Chỉ doanh nghiệp mới được tìm chuyên gia."
            specialization = str(payload.get("specialization") or "").strip()
            availability = payload.get("availability")
            sql = """
                SELECT ep.id,ep.title,ep.specialization,ep.availability,ep.hourly_rate,ep.is_verified
                FROM expert_profiles ep
                JOIN users u ON u.id=ep.user_id
                WHERE COALESCE(u.is_deleted,0)=0 AND u.is_active=1
                  AND NOT EXISTS (SELECT 1 FROM company_expert_contracts c
                    WHERE c.company_id=? AND c.expert_id=ep.user_id
                    AND c.status IN ('pending_expert','active'))
            """
            params: list[Any] = [session.user_id]
            if specialization:
                sql += " AND (ep.specialization LIKE ? OR ep.title LIKE ?)"
                pattern = f"%{specialization}%"
                params.extend((pattern, pattern))
            if isinstance(availability, str) and availability:
                sql += " AND ep.availability=?"
                params.append(availability)
            sql += " ORDER BY ep.is_verified DESC, ep.updated_at DESC"
            rows = connection.execute(sql, tuple(params)).fetchall()
            return {"experts": _rows_to_list(rows)}, None
        if action in ("CONTRACT_LIST", "CONTRACT_INVITE", "CONTRACT_ACCEPT", "CONTRACT_REJECT",
                      "CONTRACT_CANCEL", "CONTRACT_COMPLETE", "CONTRACT_TERMINATE"):
            if action == "CONTRACT_LIST":
                if session.role not in ("company", "expert"):
                    return {}, "Vai trò này không có hợp đồng."
                owner = "c.company_id" if session.role == "company" else "c.expert_id"
                sql = f"""SELECT c.*, cp.company_name, ep.title AS expert_title
                    FROM company_expert_contracts c
                    LEFT JOIN company_profiles cp ON cp.user_id=c.company_id
                    LEFT JOIN expert_profiles ep ON ep.user_id=c.expert_id
                    WHERE {owner}=?"""
                params = [session.user_id]
                if payload.get("status"):
                    sql += " AND c.status=?"
                    params.append(payload["status"])
                rows = connection.execute(sql + " ORDER BY c.id DESC", params).fetchall()
                return {"contracts": _rows_to_list(rows)}, None
            if action == "CONTRACT_INVITE" and session.role == "company":
                expert_id = payload.get("expert_profile_id")
                if not isinstance(expert_id, int) or isinstance(expert_id, bool):
                    return {}, "expert_profile_id không hợp lệ."
                profile = connection.execute(
                    """SELECT ep.user_id FROM expert_profiles ep JOIN users u ON u.id=ep.user_id
                       WHERE ep.id=? AND u.is_active=1 AND u.is_deleted=0
                       AND ep.availability != 'unavailable'""",
                    (expert_id,),
                ).fetchone()
                if profile is None:
                    return {}, "Không tìm thấy chuyên gia."
                expert_user_id = int(profile["user_id"])
                if connection.execute("SELECT 1 FROM company_expert_contracts WHERE company_id=? AND expert_id=? AND status IN ('pending_expert','active')", (session.user_id, expert_user_id)).fetchone():
                    return {}, "Đã có hợp đồng với chuyên gia này."
                import uuid
                code = f"CTR-{uuid.uuid4().hex[:8].upper()}"
                cursor = connection.execute(
                    """
                    INSERT INTO company_expert_contracts(company_id,expert_id,contract_code,status,notes,end_date)
                    VALUES(?,?,?, 'pending_expert',?,?)
                    """,
                    (session.user_id, expert_user_id, code, str(payload.get("notes") or "").strip(), str(payload.get("end_date") or "").strip() or None),
                )
                connection.commit()
                return {"contract_id": int(cursor.lastrowid), "message": "Đã gửi lời mời hợp tác."}, None
            if action in ("CONTRACT_ACCEPT", "CONTRACT_REJECT") and session.role == "expert":
                contract_id = payload.get("contract_id")
                status = "active" if action == "CONTRACT_ACCEPT" else "rejected"
                if not isinstance(contract_id, int) or isinstance(contract_id, bool):
                    return {}, "contract_id không hợp lệ."
                cursor = connection.execute(
                    "UPDATE company_expert_contracts SET status=? WHERE id=? AND expert_id=? AND status='pending_expert'",
                    (status, contract_id, session.user_id),
                )
                if cursor.rowcount == 0:
                    return {}, "Không tìm thấy hợp đồng thuộc chuyên gia."
                connection.commit()
                return {"message": "Đã cập nhật hợp đồng."}, None
            if action in ("CONTRACT_CANCEL","CONTRACT_COMPLETE","CONTRACT_TERMINATE") and session.role == "company":
                contract_id = payload.get("contract_id")
                if not isinstance(contract_id,int) or isinstance(contract_id,bool):
                    return {}, "contract_id không hợp lệ."
                status = {
                    "CONTRACT_CANCEL":"cancelled",
                    "CONTRACT_COMPLETE":"completed",
                    "CONTRACT_TERMINATE":"terminated",
                }[action]
                previous = "pending_expert" if action == "CONTRACT_CANCEL" else "active"
                if action == "CONTRACT_COMPLETE" and connection.execute(
                    "SELECT 1 FROM tasks WHERE contract_id=? AND company_id=? AND status IN ('pending','in_progress')",
                    (contract_id, session.user_id),
                ).fetchone():
                    return {}, "Còn nhiệm vụ chưa hoàn thành."
                with connection:
                    cursor = connection.execute(
                        "UPDATE company_expert_contracts SET status=? WHERE id=? AND company_id=? AND status=?",
                        (status,contract_id,session.user_id,previous),
                    )
                    if cursor.rowcount == 0:
                        return {}, "Không thể chuyển trạng thái hợp đồng này."
                    if action == "CONTRACT_TERMINATE":
                        connection.execute("UPDATE tasks SET status='cancelled' WHERE contract_id=? AND status IN ('pending','in_progress')", (contract_id,))
                return {"message":"Đã cập nhật hợp đồng."},None
        if action.startswith("TASK_"):
            if session.role not in ("company", "expert"):
                return {}, "Vai trò này không được phép quản lý nhiệm vụ."
            if action == "TASK_LIST":
                owner = "company_id" if session.role == "company" else "expert_id"
                sql = f"""SELECT t.*, c.full_name AS company_name, e.full_name AS expert_title
                          FROM tasks t JOIN users c ON c.id=t.company_id
                          JOIN users e ON e.id=t.expert_id WHERE t.{owner}=?"""
                params = [session.user_id]
                if payload.get("status"):
                    sql += " AND t.status=?"
                    params.append(payload["status"])
                if payload.get("contract_id") is not None:
                    sql += " AND t.contract_id=?"
                    params.append(payload["contract_id"])
                return {"tasks": _rows_to_list(connection.execute(sql+" ORDER BY t.id DESC", params).fetchall())}, None
            if action == "TASK_CREATE" and session.role == "company":
                contract_id = payload.get("contract_id")
                title = str(payload.get("title") or "").strip()
                if not isinstance(contract_id, int) or isinstance(contract_id, bool) or not title:
                    return {}, "contract_id hoặc tiêu đề nhiệm vụ không hợp lệ."
                contract = connection.execute(
                    "SELECT expert_id FROM company_expert_contracts WHERE id=? AND company_id=? AND status='active'",
                    (contract_id, session.user_id),
                ).fetchone()
                if contract is None:
                    return {}, "Không tìm thấy hợp đồng thuộc doanh nghiệp."
                exam_id, interview_id = payload.get("exam_session_id"), payload.get("interview_id")
                if exam_id is not None and (type(exam_id) is not int or not connection.execute(
                    "SELECT 1 FROM exam_sessions WHERE id=? AND company_id=?", (exam_id, session.user_id)
                ).fetchone()):
                    return {}, "Phiên thi không thuộc doanh nghiệp."
                if interview_id is not None and (type(interview_id) is not int or not connection.execute(
                    """SELECT 1 FROM interviews i JOIN interview_participants ip ON ip.interview_id=i.id
                       WHERE i.id=? AND i.company_id=? AND ip.expert_id=?""",
                    (interview_id, session.user_id, contract["expert_id"])
                ).fetchone()):
                    return {}, "Lịch phỏng vấn không thuộc doanh nghiệp hoặc chuyên gia chưa được phân công."
                cursor = connection.execute(
                    """
                    INSERT INTO tasks(company_id,expert_id,contract_id,title,task_type,description,priority,due_at,exam_session_id,interview_id,status)
                    VALUES(?,?,?,?,?,?,?,?,?,?, 'pending')
                    """,
                    (
                        session.user_id,
                        contract["expert_id"],
                        contract_id,
                        title,
                        str(payload.get("task_type") or "review"),
                        str(payload.get("description") or "").strip(),
                        str(payload.get("priority") or "normal"),
                        str(payload.get("due_at") or "").strip() or None,
                        exam_id, interview_id,
                    ),
                )
                connection.commit()
                return {"task_id": int(cursor.lastrowid), "message": "Đã tạo nhiệm vụ."}, None
            if action in ("TASK_START", "TASK_COMPLETE", "TASK_CANCEL"):
                task_id = payload.get("task_id")
                if not isinstance(task_id, int) or isinstance(task_id, bool):
                    return {}, "task_id không hợp lệ."
                status = {
                    "TASK_START": "in_progress",
                    "TASK_COMPLETE": "completed",
                    "TASK_CANCEL": "cancelled",
                }[action]
                if action != "TASK_CANCEL" and session.role != "expert":
                    return {}, "Chỉ chuyên gia được nhận và hoàn thành nhiệm vụ."
                owner = "company_id" if session.role == "company" else "expert_id"
                allowed = {"TASK_START": ("pending",), "TASK_COMPLETE": ("in_progress",),
                           "TASK_CANCEL": ("pending", "in_progress")}[action]
                placeholders = ",".join("?" for _ in allowed)
                cursor = connection.execute(
                    f"""UPDATE tasks SET status=?, completed_at=CASE WHEN ?='completed'
                         THEN datetime('now','localtime') ELSE completed_at END
                         WHERE id=? AND {owner}=? AND status IN ({placeholders})""",
                    (status,status,task_id,session.user_id,*allowed),
                )
                if cursor.rowcount == 0:
                    return {}, "Nhiệm vụ không thuộc phiên hoặc không thể chuyển trạng thái."
                connection.commit()
                return {"message": "Đã cập nhật nhiệm vụ."}, None
    except sqlite3.Error as exc:
        logger.error("%s: lỗi SQLite: %s", action, exc)
        return {}, "Lỗi cơ sở dữ liệu trên máy chủ."
    return {}, "Action hợp tác/nhiệm vụ không được hỗ trợ."


def handle_marketplace_action(
    action: str,
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    session = _require_session(payload)
    if session is None:
        return {}, "Phiên TCP không hợp lệ hoặc đã hết hạn."
    if action in ("MARKETPLACE_APPLICATION_DETAIL", "MARKETPLACE_APPLICATION_DOWNLOAD", "MARKETPLACE_SHARE_DOCUMENTS", "MARKETPLACE_SCREENING_NOTE"):
        from server.network.application_documents import handle
        return handle(action, payload, connection, session)
    try:
        if action == "MARKETPLACE_GET_DISCOVERABLE":
            if session.role != "candidate":
                return {}, "Chỉ ứng viên mới có trạng thái quyền riêng tư."
            row = connection.execute(
                "SELECT is_discoverable FROM candidate_profiles WHERE user_id=?",
                (session.user_id,),
            ).fetchone()
            return {"discoverable": bool(row["is_discoverable"]) if row is not None else False}, None
        if action == "MARKETPLACE_SET_DISCOVERABLE":
            if session.role != "candidate":
                return {}, "Chỉ ứng viên mới thay đổi quyền riêng tư."
            visible = payload.get("visible")
            if not isinstance(visible, bool):
                return {}, "visible phải là boolean."
            connection.execute(
                """
                INSERT INTO candidate_profiles(user_id,headline,is_discoverable)
                VALUES(?, '', ?)
                ON CONFLICT(user_id) DO UPDATE SET is_discoverable=excluded.is_discoverable
                """,
                (session.user_id, 1 if visible else 0),
            )
            connection.commit()
            return {"discoverable": visible, "message": "Đã cập nhật quyền riêng tư."}, None
        if action == "MARKETPLACE_DISCOVER_CANDIDATES":
            if session.role != "company":
                return {}, "Chỉ doanh nghiệp mới tìm ứng viên."
            search = str(payload.get("search") or "").strip()
            sql = """
                SELECT u.id,u.full_name,u.email,cp.headline,cp.bio,cp.portfolio_url,
                       cp.years_experience,cp.is_discoverable
                FROM users u
                JOIN candidate_profiles cp ON cp.user_id=u.id
                WHERE u.role='candidate' AND u.is_active=1 AND COALESCE(u.is_deleted,0)=0
            """
            params: list[Any] = []
            if search:
                sql += " AND (u.full_name LIKE ? OR u.email LIKE ? OR cp.headline LIKE ?)"
                pattern = f"%{search}%"
                params.extend((pattern, pattern, pattern))
            sql += " AND cp.is_discoverable=1 ORDER BY u.full_name"
            rows = connection.execute(sql, tuple(params)).fetchall()
            return {"candidates": _rows_to_list(rows)}, None
        if action == "MARKETPLACE_BROWSE_JOBS":
            if session.role != "candidate":
                return {}, "Chức năng này chỉ dành cho ứng viên."
            search = str(payload.get("search") or "").strip()
            location = str(payload.get("location") or "").strip()
            clauses = ["jp.status='published'", "u.role='company'", "u.is_active=1", "COALESCE(u.is_deleted,0)=0"]
            params: list[Any] = []
            if search:
                clauses.append("(jp.title LIKE ? OR jp.description LIKE ? OR jp.requirements LIKE ? OR COALESCE(cp.company_name,u.full_name) LIKE ?)")
                pattern = f"%{search}%"
                params.extend((pattern, pattern, pattern, pattern))
            if location:
                clauses.append("jp.location LIKE ?")
                params.append(f"%{location}%")
            rows = connection.execute(
                """
                SELECT jp.id,jp.title,jp.location,jp.description,jp.requirements,jp.status,
                       jp.created_at,jp.company_id,
                       COALESCE(cp.company_name,u.full_name) AS company_name,
                       EXISTS(SELECT 1 FROM saved_job_postings sj
                              WHERE sj.candidate_id=? AND sj.job_posting_id=jp.id) AS saved,
                       EXISTS(SELECT 1 FROM job_applications ja
                              WHERE ja.candidate_id=? AND ja.job_posting_id=jp.id) AS applied
                FROM job_postings jp
                JOIN users u ON u.id=jp.company_id
                LEFT JOIN company_profiles cp ON cp.user_id=jp.company_id
                WHERE """ + " AND ".join(clauses) + " ORDER BY jp.id DESC",
                (session.user_id, session.user_id, *params),
            ).fetchall()
            return {"jobs": _rows_to_list(rows)}, None
        if action == "MARKETPLACE_SAVE_JOB":
            if session.role != "candidate":
                return {}, "Chỉ ứng viên mới được lưu việc làm."
            job_id = payload.get("job_id")
            if not isinstance(job_id, int) or isinstance(job_id, bool) or job_id <= 0:
                return {}, "job_id không hợp lệ."
            connection.execute(
                "INSERT OR IGNORE INTO saved_job_postings(candidate_id,job_posting_id) VALUES(?,?)",
                (session.user_id, job_id),
            )
            connection.commit()
            return {"message": "Đã lưu việc làm."}, None
        if action == "MARKETPLACE_UNSAVE_JOB":
            if session.role != "candidate":
                return {}, "Chỉ ứng viên mới được bỏ lưu việc làm."
            job_id = payload.get("job_id")
            if not isinstance(job_id, int) or isinstance(job_id, bool) or job_id <= 0:
                return {}, "job_id không hợp lệ."
            connection.execute(
                "DELETE FROM saved_job_postings WHERE candidate_id=? AND job_posting_id=?",
                (session.user_id, job_id),
            )
            connection.commit()
            return {"message": "Đã bỏ lưu việc làm."}, None
        if action == "MARKETPLACE_SAVED_JOBS":
            if session.role != "candidate":
                return {}, "Chỉ ứng viên mới được xem việc làm đã lưu."
            rows = connection.execute(
                """
                SELECT jp.*,COALESCE(cp.company_name,u.full_name) AS company_name
                FROM saved_job_postings sj
                JOIN job_postings jp ON jp.id=sj.job_posting_id
                JOIN users u ON u.id=jp.company_id
                LEFT JOIN company_profiles cp ON cp.user_id=jp.company_id
                WHERE sj.candidate_id=? ORDER BY sj.saved_at DESC
                """,
                (session.user_id,),
            ).fetchall()
            return {"jobs": _rows_to_list(rows)}, None
        if action == "MARKETPLACE_MY_APPLICATIONS":
            if session.role != "candidate":
                return {}, "Chỉ ứng viên mới được xem đơn của mình."
            rows = connection.execute(
                """
                SELECT ja.*,jp.title AS job_title,jp.title AS title,jp.location, ai.offer_response, ai.decision_note,
                       COALESCE(cp.company_name,u.full_name) AS company_name
                FROM job_applications ja
                JOIN job_postings jp ON jp.id=ja.job_posting_id
                JOIN users u ON u.id=jp.company_id
                LEFT JOIN company_profiles cp ON cp.user_id=jp.company_id
                LEFT JOIN application_interviews ai ON ai.application_id=ja.id
                WHERE ja.candidate_id=? ORDER BY ja.applied_at DESC
                """,
                (session.user_id,),
            ).fetchall()
            return {"applications": _rows_to_list(rows)}, None
        if action == "MARKETPLACE_APPLY":
            if session.role != "candidate":
                return {}, "Chỉ ứng viên mới được ứng tuyển."
            job_id = payload.get("job_id")
            cover_letter = str(payload.get("cover_letter") or "").strip()
            if not isinstance(job_id, int) or isinstance(job_id, bool) or job_id <= 0:
                return {}, "job_id không hợp lệ."
            if len(cover_letter) > 4000:
                return {}, "Cover letter không được vượt quá 4000 ký tự."
            share = payload.get("share_documents", False)
            if type(share) is not bool:
                return {}, "Xác nhận chia sẻ không hợp lệ."
            existing = connection.execute(
                "SELECT id FROM job_applications WHERE job_posting_id=? AND candidate_id=?",
                (job_id, session.user_id),
            ).fetchone()
            if existing is not None:
                return {}, "Bạn đã nộp đơn vào vị trí tuyển dụng này rồi."
            try:
                cursor = connection.execute(
                    """INSERT INTO job_applications(job_posting_id,candidate_id,cover_letter)
                       VALUES(?,?,?) ON CONFLICT(job_posting_id,candidate_id) DO NOTHING""",
                    (job_id, session.user_id, cover_letter),
                )
                if cursor.rowcount and share:
                    from server.network.application_documents import share_documents
                    share_documents(connection, int(cursor.lastrowid), session.user_id)
                connection.commit()
            except sqlite3.IntegrityError:
                connection.rollback()
                return {}, "Không thể ứng tuyển: vị trí không còn mở hoặc tài khoản không hợp lệ."
            if cursor.rowcount == 0:
                return {}, "Bạn đã nộp đơn vào vị trí tuyển dụng này rồi."
            return {"message": "Đã nộp đơn ứng tuyển.", "application_id": int(cursor.lastrowid)}, None
        if action == "MARKETPLACE_WITHDRAW":
            if session.role != "candidate":
                return {}, "Chỉ ứng viên mới được rút đơn."
            application_id = payload.get("application_id")
            if not isinstance(application_id, int) or isinstance(application_id, bool):
                return {}, "application_id không hợp lệ."
            cursor = connection.execute(
                """
                UPDATE job_applications SET status='withdrawn',updated_at=datetime('now','localtime')
                WHERE id=? AND candidate_id=? AND status NOT IN ('withdrawn','rejected','offered')
                """,
                (application_id, session.user_id),
            )
            if cursor.rowcount == 0:
                return {}, "Không thể rút đơn này."
            connection.commit()
            return {"message": "Đã rút đơn ứng tuyển."}, None
        if action == "MARKETPLACE_APPLICANTS":
            if session.role != "company":
                return {}, "Chỉ doanh nghiệp mới xem được hồ sơ ứng tuyển."
            job_id = payload.get("job_id")
            sql = """
                SELECT ja.*,jp.title AS job_title,u.full_name AS candidate_name,
                       u.full_name AS full_name,cp.headline,u.email AS candidate_email, ai.offer_response, ai.decision_note
                FROM job_applications ja
                JOIN job_postings jp ON jp.id=ja.job_posting_id
                JOIN users u ON u.id=ja.candidate_id
                LEFT JOIN candidate_profiles cp ON cp.user_id=u.id
                LEFT JOIN application_interviews ai ON ai.application_id=ja.id
                WHERE jp.company_id=?
            """
            params: list[Any] = [session.user_id]
            if isinstance(job_id, int) and not isinstance(job_id, bool):
                sql += " AND jp.id=?"
                params.append(job_id)
            sql += " ORDER BY ja.applied_at DESC"
            rows = connection.execute(sql, tuple(params)).fetchall()
            return {"applications": _rows_to_list(rows)}, None
        if action == "MARKETPLACE_UPDATE_APPLICATION_STATUS":
            if session.role != "company":
                return {}, "Chỉ doanh nghiệp mới cập nhật trạng thái đơn."
            application_id = payload.get("application_id")
            status = payload.get("status")
            valid = {"reviewing","shortlisted","rejected"}
            if not isinstance(application_id, int) or isinstance(application_id, bool):
                return {}, "application_id không hợp lệ."
            if status not in valid:
                return {}, "Trạng thái đơn không hợp lệ."
            cursor = connection.execute(
                """
                UPDATE job_applications SET status=?,updated_at=datetime('now','localtime')
                WHERE id=? AND status IN ('submitted','reviewing','shortlisted','assessment')
                  AND (status!='assessment' OR ?='rejected')
                  AND EXISTS (
                    SELECT 1 FROM job_postings jp
                    WHERE jp.id=job_applications.job_posting_id AND jp.company_id=?
                )
                """,
                (status, application_id, status, session.user_id),
            )
            if cursor.rowcount == 0:
                return {}, "Không tìm thấy đơn thuộc doanh nghiệp."
            connection.commit()
            return {"message": "Đã cập nhật trạng thái đơn."}, None
        if action == "MARKETPLACE_RESPOND_OFFER":
            if session.role != "candidate":
                return {}, "Chỉ ứng viên mới phản hồi đề nghị."
            application_id = payload.get("application_id")
            accepted = payload.get("accepted")
            if not isinstance(application_id, int) or isinstance(application_id, bool):
                return {}, "application_id không hợp lệ."
            if not isinstance(accepted, bool):
                return {}, "accepted phải là boolean."
            from server.models.marketplace_repository import MarketplaceRepository
            result = MarketplaceRepository(connection).respond_to_offer(session.user_id, application_id, accepted)
            if result is None:
                return {}, "Không tìm thấy đề nghị đang chờ phản hồi hoặc bạn đã phản hồi."
            return {"message": "Đã phản hồi đề nghị.", **result}, None
        if action == "MARKETPLACE_INVITE_APPLICANT_TO_EXAM":
            if session.role != "company":
                return {}, "Chỉ doanh nghiệp mới gửi lời mời làm bài."
            application_id, exam_id = payload.get("application_id"), payload.get("exam_id")
            if not all(type(value) is int and value > 0 for value in (application_id, exam_id)):
                return {}, "Mã hồ sơ hoặc bài thi không hợp lệ."
            from server.models.marketplace_repository import MarketplaceRepository
            repo = MarketplaceRepository(connection)
            application = repo.application_for_company(session.user_id, application_id)
            if not application or application["status"] != "shortlisted" or application["job_status"] != "published":
                return {}, "Chỉ gửi bài thi cho hồ sơ đã vào danh sách chọn của doanh nghiệp."
            data, error = handle_exam_action(
                "EXAM_INVITE_CANDIDATE",
                {
                    "session_token": payload["session_token"],
                    "job_posting_id": application["job_posting_id"],
                    "candidate_id": application["candidate_id"],
                    "exam_id": exam_id,
                },
                connection=connection,
            )
            if error:
                return {}, error
            return data, None
        if action == "MARKETPLACE_INTERVIEW_EXPERTS":
            if session.role != "company":
                return {}, "Chỉ doanh nghiệp mới được xem chuyên gia hợp tác."
            rows = connection.execute(
                """SELECT DISTINCT u.id,u.full_name,u.email FROM users u
                   JOIN company_expert_contracts c ON c.expert_id=u.id
                   WHERE c.company_id=? AND c.status='active' AND u.role='expert'
                     AND u.is_active=1 AND COALESCE(u.is_deleted,0)=0 ORDER BY u.full_name""",
                (session.user_id,),
            ).fetchall()
            return {"experts": _rows_to_list(rows)}, None
        if action == "MARKETPLACE_SCHEDULE_APPLICATION_INTERVIEW":
            if session.role != "company":
                return {}, "Chỉ doanh nghiệp mới đặt lịch phỏng vấn."
            from datetime import datetime
            from server.models.marketplace_repository import MarketplaceRepository
            repo = MarketplaceRepository(connection)
            application_id = payload.get("application_id")
            title = str(payload.get("title") or "").strip()
            scheduled_at = str(payload.get("scheduled_at") or "").strip()
            duration = payload.get("duration_min", 60)
            experts = payload.get("expert_ids", [])
            if (type(application_id) is not int or not title or len(title)>200
                    or type(duration) is not int or not 1 <= duration <= 480
                    or not isinstance(experts, list) or len(experts)>1
                    or any(type(e) is not int or e <= 0 for e in experts)):
                return {}, "Thông tin lịch phỏng vấn không hợp lệ."
            try:
                when = datetime.fromisoformat(scheduled_at)
                scheduled_at = when.isoformat(timespec="seconds")
            except ValueError:
                return {}, "Thời gian phỏng vấn không hợp lệ."
            application = repo.application_for_company(session.user_id, application_id)
            if not application or application["status"] not in ("assessment", "shortlisted"):
                return {}, "Chỉ lên lịch cho hồ sơ đang đánh giá."
            candidate_id = application["candidate_id"]
            if not repo.has_released_assessment(session.user_id, application["job_posting_id"], candidate_id):
                return {}, "Hồ sơ chưa có kết quả thi đạt yêu cầu và đã công bố."
            for eid in experts:
                if not connection.execute(
                    """SELECT 1 FROM company_expert_contracts c JOIN users u ON u.id=c.expert_id
                       WHERE c.company_id=? AND c.expert_id=? AND c.status='active'
                         AND u.role='expert' AND u.is_active=1 AND COALESCE(u.is_deleted,0)=0""",
                    (session.user_id, eid),
                ).fetchone():
                    return {}, "Chuyên gia chưa có hợp đồng hợp tác đang hiệu lực."
            overlap = connection.execute(
                """SELECT 1 FROM interviews i WHERE i.status IN ('scheduled','in_progress')
                   AND (i.candidate_id=? OR i.company_id=? OR EXISTS (
                       SELECT 1 FROM interview_participants ip WHERE ip.interview_id=i.id AND ip.expert_id=?))
                   AND datetime(i.scheduled_at, '+' || i.duration_min || ' minutes') > datetime(?)
                   AND datetime(i.scheduled_at) < datetime(?, '+' || ? || ' minutes')""",
                (candidate_id, session.user_id, experts[0] if experts else 0, scheduled_at, scheduled_at, duration),
            ).fetchone()
            if overlap:
                return {}, "Lịch trùng với ứng viên, doanh nghiệp hoặc chuyên gia."
            with connection:
                cursor = connection.execute(
                    """INSERT INTO interviews(candidate_id,company_id,title,description,status,scheduled_at,duration_min,meeting_url)
                       VALUES(?,?,?,?,'scheduled',?,?,?)""",
                    (candidate_id, session.user_id, title, str(payload.get("description") or "").strip(),
                     scheduled_at, duration, str(payload.get("meeting_url") or "").strip()),
                )
                interview_id = int(cursor.lastrowid)
                for eid in experts:
                    connection.execute(
                        "INSERT INTO interview_participants(interview_id,expert_id,role) VALUES(?,?,'interviewer')",
                        (interview_id, eid),
                    )
                connection.execute("INSERT INTO application_interviews(application_id,interview_id) VALUES(?,?)",
                                   (application_id, interview_id))
                connection.execute("UPDATE job_applications SET status='interview',updated_at=datetime('now','localtime') WHERE id=?",
                                   (application_id,))
            return {"interview_id": interview_id, "message": "Đã đặt lịch phỏng vấn."}, None
        if action == "MARKETPLACE_DECIDE_AFTER_INTERVIEW":
            if session.role != "company":
                return {}, "Chỉ doanh nghiệp mới quyết định tuyển dụng."
            from server.models.marketplace_repository import MarketplaceRepository
            decision = payload.get("decision")
            if not isinstance(decision, str):
                return {}, "Quyết định không hợp lệ."
            decision = {"offer": "offered", "reject": "rejected"}.get(decision, decision)
            result = MarketplaceRepository(connection).decide_after_interview(
                session.user_id, payload.get("application_id"), decision, payload.get("note", ""))
            if result is None:
                return {}, "Chỉ quyết định sau khi buổi phỏng vấn của hồ sơ đã hoàn thành."
            return {"message": "Đã ghi nhận quyết định tuyển dụng.", **result}, None
        if action in ("DIRECT_INVITE_SEND","DIRECT_INVITE_SENT","DIRECT_INVITE_RECEIVED","DIRECT_INVITE_RESPOND","DIRECT_INVITE_CANCEL"):
            if action in ("DIRECT_INVITE_SEND","DIRECT_INVITE_SENT","DIRECT_INVITE_CANCEL") and session.role != "company":
                return {}, "Chỉ doanh nghiệp mới gửi hoặc hủy lời mời trực tiếp."
            if action in ("DIRECT_INVITE_RECEIVED","DIRECT_INVITE_RESPOND") and session.role != "candidate":
                return {}, "Chỉ ứng viên mới nhận hoặc phản hồi lời mời trực tiếp."
            if action == "DIRECT_INVITE_SEND":
                job_id = payload.get("job_id")
                candidate_id = payload.get("candidate_id")
                if not isinstance(job_id,int) or not isinstance(candidate_id,int):
                    return {}, "job_id hoặc candidate_id không hợp lệ."
                owned = connection.execute(
                    "SELECT id FROM job_postings WHERE id=? AND company_id=?",
                    (job_id,session.user_id),
                ).fetchone()
                if owned is None:
                    return {}, "Không tìm thấy tin thuộc doanh nghiệp."
                cursor = connection.execute(
                    "INSERT INTO direct_recruitment_invitations(company_id,job_posting_id,candidate_id,message,status) VALUES(?,?,?,?, 'pending')",
                    (session.user_id,job_id,candidate_id,str(payload.get("message") or "").strip()),
                )
                connection.commit()
                return {"invitation_id":int(cursor.lastrowid),"message":"Đã gửi lời mời tuyển dụng."},None
            if action == "DIRECT_INVITE_SENT":
                rows = connection.execute(
                    """SELECT di.*,jp.title AS job_title,u.full_name AS candidate_name
                       FROM direct_recruitment_invitations di
                       JOIN job_postings jp ON jp.id=di.job_posting_id
                       JOIN users u ON u.id=di.candidate_id
                       WHERE di.company_id=? ORDER BY di.sent_at DESC""",
                    (session.user_id,),
                ).fetchall()
                return {"invitations":_rows_to_list(rows)},None
            if action == "DIRECT_INVITE_RECEIVED":
                rows = connection.execute(
                    """SELECT di.*,jp.title AS job_title,u.full_name AS company_name
                       FROM direct_recruitment_invitations di
                       JOIN job_postings jp ON jp.id=di.job_posting_id
                       JOIN users u ON u.id=di.company_id
                       WHERE di.candidate_id=? ORDER BY di.sent_at DESC""",
                    (session.user_id,),
                ).fetchall()
                return {"invitations":_rows_to_list(rows)},None
            invitation_id = payload.get("invitation_id")
            accepted = payload.get("accepted")
            if not isinstance(invitation_id,int) or isinstance(invitation_id,bool):
                return {}, "invitation_id không hợp lệ."
            if action == "DIRECT_INVITE_CANCEL":
                cursor = connection.execute(
                    "UPDATE direct_recruitment_invitations SET status='cancelled',responded_at=datetime('now','localtime') WHERE id=? AND company_id=? AND status='pending'",
                    (invitation_id,session.user_id),
                )
            else:
                if not isinstance(accepted,bool):
                    return {}, "accepted phải là boolean."
                status = "accepted" if accepted else "declined"
                cursor = connection.execute(
                    "UPDATE direct_recruitment_invitations SET status=?,responded_at=datetime('now','localtime') WHERE id=? AND candidate_id=? AND status='pending'",
                    (status,invitation_id,session.user_id),
                )
            if cursor.rowcount == 0:
                return {}, "Không tìm thấy lời mời hợp lệ."
            connection.commit()
            return {"message":"Đã cập nhật lời mời."},None
    except sqlite3.Error as exc:
        logger.error("%s: lỗi SQLite: %s", action, exc)
        return {}, "Lỗi cơ sở dữ liệu trên máy chủ."
    return {}, "Action marketplace không được hỗ trợ."


def handle_recruitment_action(
    action: str,
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    session = _require_session(payload)
    if session is None:
        return {}, "Phiên TCP không hợp lệ hoặc đã hết hạn."
    if session.role != "company":
        return {}, "Bạn không có quyền thực hiện thao tác này."
    try:
        if action == "SKILL_LIST":
            if session.role not in ("company", "expert", "candidate", "admin"):
                return {}, "Vai trò này không được xem danh mục kỹ năng."
            rows = connection.execute(
                "SELECT id,name FROM skills WHERE is_active=1 ORDER BY name"
            ).fetchall()
            return {"skills": _rows_to_list(rows)}, None
        if action == "POSITION_LIST":
            rows = connection.execute(
                "SELECT * FROM job_postings WHERE company_id=? ORDER BY id DESC",
                (session.user_id,),
            ).fetchall()
            return {"positions": _rows_to_list(rows)}, None
        if action in ("POSITION_CREATE", "POSITION_UPDATE"):
            title = str(payload.get("title") or "").strip()
            if not title:
                return {}, "Tiêu đề vị trí không được để trống."
            status = str(payload.get("status") or "draft")
            if status not in ("draft", "published", "closed"):
                return {}, "Trạng thái vị trí không hợp lệ."
            values = (
                title,
                str(payload.get("description") or "").strip(),
                str(payload.get("requirements") or "").strip(),
                str(payload.get("location") or "").strip(),
                status,
            )
            if action == "POSITION_CREATE":
                cursor = connection.execute(
                    """
                    INSERT INTO job_postings(company_id,title,description,requirements,location,status)
                    VALUES(?,?,?,?,?,?)
                    """,
                    (session.user_id, *values),
                )
                position_id = int(cursor.lastrowid)
            else:
                position_id = payload.get("position_id")
                if not isinstance(position_id, int) or isinstance(position_id, bool):
                    return {}, "position_id không hợp lệ."
                cursor = connection.execute(
                    """
                    UPDATE job_postings SET title=?,description=?,requirements=?,location=?,status=?,
                        updated_at=datetime('now','localtime')
                    WHERE id=? AND company_id=?
                    """,
                    (*values, position_id, session.user_id),
                )
                if cursor.rowcount == 0:
                    return {}, "Không tìm thấy vị trí thuộc doanh nghiệp này."
            connection.commit()
            return {"position_id": position_id, "message": "Đã lưu vị trí tuyển dụng."}, None
    except sqlite3.Error as exc:
        logger.error("%s: lỗi SQLite: %s", action, exc)
        return {}, "Lỗi cơ sở dữ liệu trên máy chủ."
    return {}, "Action tuyển dụng không được hỗ trợ."


def handle_logout(
    payload: dict[str, Any],
) -> tuple[dict[str, Any], str | None]:
    """Hủy session token.

    Payload: {"session_token": "..."}
    """
    token = payload.get("session_token", "")
    if not isinstance(token, str) or not token:
        return {}, "session_token không hợp lệ."

    destroyed = _sessions.destroy_session(token)
    if destroyed:
        logger.info("LOGOUT: phiên đã hủy")
        return {"message": "Đăng xuất thành công."}, None
    else:
        # Token đã hết hạn hoặc không tồn tại — coi là thành công
        return {"message": "Đăng xuất thành công."}, None


# ═══════════════════════════════════════════════════════════════════════════
# Phase 2 — JOB_DETAIL
# ═══════════════════════════════════════════════════════════════════════════

def handle_job_detail(
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Trả chi tiết một tin tuyển dụng công khai.

    Payload: {"job_id": <int>}
    Không yêu cầu đăng nhập — chỉ trả tin có status='published'.
    """
    job_id = payload.get("job_id")
    if not isinstance(job_id, int) or isinstance(job_id, bool) or job_id <= 0:
        return {}, "job_id phải là số nguyên dương."

    try:
        row = connection.execute(
            """
            SELECT jp.id, jp.title, jp.description, jp.requirements,
                   jp.location, jp.status, jp.created_at,
                   COALESCE(cp.company_name, u.full_name) AS company_name,
                   cp.industry, cp.address
            FROM   job_postings jp
            JOIN   users u ON u.id = jp.company_id
            LEFT   JOIN company_profiles cp ON cp.user_id = jp.company_id
            WHERE  jp.id = ? AND jp.status = 'published'
              AND  u.role = 'company' AND u.is_active = 1
            """,
            (job_id,),
        ).fetchone()
    except sqlite3.Error as exc:
        logger.error("JOB_DETAIL: lỗi SQLite: %s", exc)
        return {}, f"Lỗi CSDL: {exc}"

    if row is None:
        return {}, f"Không tìm thấy tin tuyển dụng id={job_id}."

    return {"job": _safe_dict(row)}, None


# ═══════════════════════════════════════════════════════════════════════════
# Phase 2 — APPLY_JOB
# ═══════════════════════════════════════════════════════════════════════════

def handle_apply_job(
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Ứng viên nộp đơn ứng tuyển.

    Payload: {"session_token": "...", "job_id": <int>, "cover_letter": "..."}
    Yêu cầu: đăng nhập với role='candidate'.
    Server tự lấy candidate_id từ token — không tin client tự khai.
    """
    token = payload.get("session_token", "")
    session = _sessions.require_role(token, "candidate")
    if session is None:
        return {}, "Vui lòng đăng nhập bằng tài khoản ứng viên."

    job_id = payload.get("job_id")
    if not isinstance(job_id, int) or isinstance(job_id, bool) or job_id <= 0:
        return {}, "job_id phải là số nguyên dương."

    cover_letter = payload.get("cover_letter", "")
    if not isinstance(cover_letter, str):
        cover_letter = ""
    if len(cover_letter) > 4000:
        return {}, "Cover letter không được vượt quá 4000 ký tự."

    candidate_id = session.user_id  # LẤY TỪ SERVER TOKEN — không tin client

    # Kiểm tra tin tuyển dụng tồn tại và đang published
    try:
        job_row = connection.execute(
            """
            SELECT id, title, status FROM job_postings
            WHERE id = ? AND status = 'published'
            """,
            (job_id,),
        ).fetchone()
    except sqlite3.Error as exc:
        logger.error("APPLY_JOB: lỗi kiểm tra job: %s", exc)
        return {}, f"Lỗi CSDL: {exc}"

    if job_row is None:
        return {}, f"Tin tuyển dụng id={job_id} không tồn tại hoặc đã đóng."

    # Nộp đơn — trigger DB sẽ kiểm tra thêm (candidate active, job published)
    try:
        connection.execute(
            """
            INSERT INTO job_applications
                (job_posting_id, candidate_id, cover_letter)
            VALUES (?, ?, ?)
            """,
            (job_id, candidate_id, cover_letter.strip()),
        )
        connection.commit()
    except sqlite3.IntegrityError as exc:
        err_msg = str(exc).lower()
        if "unique" in err_msg or "unique constraint" in err_msg:
            return {}, "Bạn đã nộp đơn vào tin tuyển dụng này rồi."
        logger.warning("APPLY_JOB: IntegrityError: %s", exc)
        return {}, f"Không thể nộp đơn: {exc}"
    except sqlite3.Error as exc:
        logger.error("APPLY_JOB: lỗi SQLite: %s", exc)
        return {}, f"Lỗi CSDL khi nộp đơn: {exc}"

    # Lấy bản ghi vừa tạo
    try:
        app_row = connection.execute(
            """
            SELECT ja.id, ja.job_posting_id, ja.status, ja.applied_at,
                   jp.title AS job_title, jp.location
            FROM   job_applications ja
            JOIN   job_postings jp ON jp.id = ja.job_posting_id
            WHERE  ja.job_posting_id = ? AND ja.candidate_id = ?
            """,
            (job_id, candidate_id),
        ).fetchone()
    except sqlite3.Error:
        app_row = None

    logger.info(
        "APPLY_JOB: candidate_id=%d → job_id=%d", candidate_id, job_id
    )
    return {
        "message": f"Nộp đơn thành công vào \"{job_row['title']}\".",
        "application": _safe_dict(app_row) if app_row else {"job_posting_id": job_id},
    }, None


# ═══════════════════════════════════════════════════════════════════════════
# Phase 2 — MY_APPLICATIONS
# ═══════════════════════════════════════════════════════════════════════════

def handle_my_applications(
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Ứng viên xem danh sách đơn đã nộp.

    Payload: {"session_token": "..."}
    candidate_id lấy từ server token — không tin client.
    """
    token = payload.get("session_token", "")
    session = _sessions.require_role(token, "candidate")
    if session is None:
        return {}, "Vui lòng đăng nhập bằng tài khoản ứng viên."

    candidate_id = session.user_id

    try:
        rows = connection.execute(
            """
            SELECT ja.id, ja.job_posting_id, ja.candidate_id,
                   ja.status, ja.applied_at, ja.updated_at,
                   ja.cover_letter,
                   jp.title AS job_title, jp.location,
                   COALESCE(cp.company_name, u.full_name) AS company_name
            FROM   job_applications ja
            JOIN   job_postings jp ON jp.id = ja.job_posting_id
            JOIN   users u ON u.id = jp.company_id
            LEFT   JOIN company_profiles cp ON cp.user_id = jp.company_id
            WHERE  ja.candidate_id = ?
            ORDER  BY ja.applied_at DESC, ja.id DESC
            """,
            (candidate_id,),
        ).fetchall()
    except sqlite3.Error as exc:
        logger.error("MY_APPLICATIONS: lỗi SQLite: %s", exc)
        return {}, f"Lỗi CSDL: {exc}"

    apps = _rows_to_list(rows)
    logger.info(
        "MY_APPLICATIONS: candidate_id=%d trả %d đơn.", candidate_id, len(apps)
    )
    return {"applications": apps, "total": len(apps)}, None


# ═══════════════════════════════════════════════════════════════════════════
# Phase 2 — COMPANY_APPLICATIONS
# ═══════════════════════════════════════════════════════════════════════════

def handle_company_applications(
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Doanh nghiệp xem tất cả đơn ứng tuyển thuộc công ty mình.

    Payload: {"session_token": "...", "job_id": <int|null>}
    Nếu job_id được cung cấp, chỉ trả đơn của tin đó.
    Nếu không, trả toàn bộ đơn thuộc tất cả tin của doanh nghiệp.
    company_id lấy từ server token — client không được khai báo.
    """
    token = payload.get("session_token", "")
    session = _sessions.require_role(token, "company")
    if session is None:
        return {}, "Vui lòng đăng nhập bằng tài khoản doanh nghiệp."

    company_id = session.user_id  # LẤY TỪ SERVER TOKEN

    # job_id là tùy chọn
    job_id = payload.get("job_id")
    filter_job = (
        isinstance(job_id, int) and not isinstance(job_id, bool) and job_id > 0
    )

    try:
        if filter_job:
            # Kiểm tra tin có thuộc công ty này không
            owner = connection.execute(
                "SELECT id FROM job_postings WHERE id=? AND company_id=?",
                (job_id, company_id),
            ).fetchone()
            if owner is None:
                return {}, f"Tin tuyển dụng id={job_id} không thuộc doanh nghiệp của bạn."

            rows = connection.execute(
                """
                SELECT ja.id, ja.candidate_id, ja.status,
                       ja.applied_at, ja.updated_at,
                       ja.cover_letter,
                       jp.id AS job_posting_id, jp.title AS job_title,
                       u.full_name AS candidate_name,
                       u.email AS candidate_email
                FROM   job_applications ja
                JOIN   job_postings jp ON jp.id = ja.job_posting_id
                JOIN   users u ON u.id = ja.candidate_id
                WHERE  jp.company_id = ? AND jp.id = ?
                ORDER  BY ja.applied_at DESC, ja.id DESC
                """,
                (company_id, job_id),
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT ja.id, ja.candidate_id, ja.status,
                       ja.applied_at, ja.updated_at,
                       ja.cover_letter,
                       jp.id AS job_posting_id, jp.title AS job_title,
                       u.full_name AS candidate_name,
                       u.email AS candidate_email
                FROM   job_applications ja
                JOIN   job_postings jp ON jp.id = ja.job_posting_id
                JOIN   users u ON u.id = ja.candidate_id
                WHERE  jp.company_id = ?
                ORDER  BY ja.applied_at DESC, ja.id DESC
                """,
                (company_id,),
            ).fetchall()

    except sqlite3.Error as exc:
        logger.error("COMPANY_APPLICATIONS: lỗi SQLite: %s", exc)
        return {}, f"Lỗi CSDL: {exc}"

    apps = _rows_to_list(rows)
    logger.info(
        "COMPANY_APPLICATIONS: company_id=%d trả %d đơn (job_id=%s).",
        company_id, len(apps), job_id,
    )
    return {"applications": apps, "total": len(apps)}, None


# ═══════════════════════════════════════════════════════════════════════════
# Phase 3 — INTERVIEW ACTIONS
# ═══════════════════════════════════════════════════════════════════════════
# Tất cả interview actions:
#   - Chỉ đọc/ghi qua Server (SQLite phía Server).
#   - Actor (user_id, role) lấy từ server-side session token, không tin Client.
#   - Candidate chỉ thấy lịch của mình.
#   - Company chỉ thấy lịch do mình tạo.
#   - Expert chỉ thấy lịch được phân công.
# ─────────────────────────────────────────────────────────────────────────


def _iv_public_columns() -> str:
    """Cột an toàn trả về client — không lộ meeting_url trừ người liên quan."""
    return """
        iv.id, iv.candidate_id, iv.company_id, iv.title, iv.description,
        iv.status, iv.scheduled_at, iv.duration_min,
        cu.full_name AS candidate_name, co.full_name AS company_name
    """


def handle_list_my_interviews(
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Liệt kê lịch phỏng vấn theo role của người dùng hiện tại.

    Payload: {"session_token": "..."}
    - candidate: thấy lịch của mình (candidate_id = user_id)
    - company:   thấy lịch do mình tạo (company_id = user_id)
    - expert:    thấy lịch được phân công qua interview_participants
    """
    token = payload.get("session_token", "")
    session = _sessions.get_session(token)
    if session is None:
        return {}, "Vui lòng đăng nhập để xem lịch phỏng vấn."

    actor_id = session.user_id
    role     = session.role

    try:
        if role == "candidate":
            rows = connection.execute(
                f"""
                SELECT {_iv_public_columns()},
                       iv.meeting_url
                FROM   interviews iv
                JOIN   users cu ON cu.id = iv.candidate_id
                LEFT   JOIN users co ON co.id = iv.company_id
                WHERE  iv.candidate_id = ?
                ORDER  BY iv.scheduled_at DESC, iv.id DESC
                """,
                (actor_id,),
            ).fetchall()

        elif role == "company":
            rows = connection.execute(
                f"""
                SELECT {_iv_public_columns()},
                       iv.meeting_url
                FROM   interviews iv
                JOIN   users cu ON cu.id = iv.candidate_id
                LEFT   JOIN users co ON co.id = iv.company_id
                WHERE  iv.company_id = ?
                ORDER  BY iv.scheduled_at DESC, iv.id DESC
                """,
                (actor_id,),
            ).fetchall()

        elif role == "expert":
            rows = connection.execute(
                f"""
                SELECT {_iv_public_columns()},
                       iv.meeting_url,
                       ip.role AS participant_role
                FROM   interviews iv
                JOIN   interview_participants ip ON ip.interview_id = iv.id
                JOIN   users cu ON cu.id = iv.candidate_id
                LEFT   JOIN users co ON co.id = iv.company_id
                WHERE  ip.expert_id = ?
                ORDER  BY iv.scheduled_at DESC, iv.id DESC
                """,
                (actor_id,),
            ).fetchall()

        else:
            return {}, f"Role '{role}' không được phép xem lịch phỏng vấn qua TCP."

    except sqlite3.Error as exc:
        logger.error("LIST_MY_INTERVIEWS: lỗi SQLite: %s", exc)
        return {}, f"Lỗi CSDL: {exc}"

    interviews = _rows_to_list(rows)
    logger.info(
        "LIST_MY_INTERVIEWS: user_id=%d role=%s trả %d lịch.",
        actor_id, role, len(interviews),
    )
    return {"interviews": interviews, "total": len(interviews)}, None


def handle_schedule_interview(
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Company tạo lịch phỏng vấn mới.

    Payload:
      session_token, candidate_id, title, scheduled_at,
      duration_min (opt, default 60),
      description (opt), meeting_url (opt),
      expert_ids (opt, list[int])

    Chỉ company được tạo. candidate_id phải là user thật có role='candidate'.
    expert_ids: danh sách expert được phân công tham gia (phải có hợp đồng active).
    """
    token = payload.get("session_token", "")
    session = _sessions.require_role(token, "company")
    if session is None:
        return {}, "Vui lòng đăng nhập bằng tài khoản doanh nghiệp."

    company_id  = session.user_id
    candidate_id = payload.get("candidate_id")
    title        = payload.get("title", "").strip()
    scheduled_at = payload.get("scheduled_at", "").strip()
    duration_min = int(payload.get("duration_min", 60))
    description  = payload.get("description", "")
    meeting_url  = payload.get("meeting_url", "")
    expert_ids   = payload.get("expert_ids", [])

    if not isinstance(candidate_id, int) or isinstance(candidate_id, bool) or candidate_id <= 0:
        return {}, "candidate_id phải là số nguyên dương."
    if not title:
        return {}, "Tiêu đề phỏng vấn không được để trống."
    if not scheduled_at:
        return {}, "Thời gian phỏng vấn không được để trống."
    if not isinstance(expert_ids, list):
        expert_ids = []

    # Kiểm tra candidate tồn tại và có role đúng
    try:
        cand = connection.execute(
            "SELECT id FROM users WHERE id=? AND role='candidate' "
            "AND is_active=1 AND COALESCE(is_deleted,0)=0",
            (candidate_id,),
        ).fetchone()
        if cand is None:
            return {}, f"Không tìm thấy ứng viên hợp lệ với id={candidate_id}."

        # Kiểm tra trùng lịch: candidate đã có phỏng vấn trùng khoảng thời gian
        overlap = connection.execute(
            """
            SELECT id, title, scheduled_at, duration_min
            FROM   interviews
            WHERE  candidate_id = ?
              AND  status NOT IN ('cancelled', 'no_show')
              AND  scheduled_at IS NOT NULL
              AND  datetime(scheduled_at, '+' || duration_min || ' minutes') > ?
              AND  datetime(scheduled_at) < datetime(?, '+' || ? || ' minutes')
            """,
            (candidate_id, scheduled_at, scheduled_at, duration_min),
        ).fetchone()
        if overlap:
            return {}, (
                f"Ứng viên đã có lịch phỏng vấn trùng: "
                f"\"{overlap['title']}\" lúc {overlap['scheduled_at']} "
                f"({overlap['duration_min']} phút). Vui lòng chọn thời gian khác."
            )

        cursor = connection.execute(
            """
            INSERT INTO interviews
                (candidate_id, company_id, title, description,
                 status, scheduled_at, duration_min, meeting_url)
            VALUES (?,?,?,?,?,?,?,?)
            """,
            (candidate_id, company_id, title, description,
             "scheduled", scheduled_at, duration_min, meeting_url),
        )
        interview_id = cursor.lastrowid
        connection.commit()

        # Thêm experts vào interview_participants
        added_experts: list[int] = []
        for eid in expert_ids:
            if not isinstance(eid, int) or eid <= 0:
                continue
            # Chỉ thêm expert có hợp đồng active với company
            contract = connection.execute(
                """
                SELECT 1 FROM company_expert_contracts
                WHERE company_id=? AND expert_id=? AND status='active'
                """,
                (company_id, eid),
            ).fetchone()
            if contract:
                try:
                    connection.execute(
                        "INSERT OR IGNORE INTO interview_participants "
                        "(interview_id, expert_id, role) VALUES (?,?,?)",
                        (interview_id, eid, "interviewer"),
                    )
                    added_experts.append(eid)
                except sqlite3.Error:
                    pass
        connection.commit()

        iv_row = connection.execute(
            """
            SELECT iv.id, iv.candidate_id, iv.company_id, iv.title,
                   iv.status, iv.scheduled_at, iv.duration_min,
                   iv.description, iv.meeting_url,
                   cu.full_name AS candidate_name
            FROM   interviews iv
            JOIN   users cu ON cu.id = iv.candidate_id
            WHERE  iv.id = ?
            """,
            (interview_id,),
        ).fetchone()

    except sqlite3.Error as exc:
        logger.error("SCHEDULE_INTERVIEW: lỗi SQLite: %s", exc)
        return {}, f"Lỗi CSDL: {exc}"

    logger.info(
        "SCHEDULE_INTERVIEW: company_id=%d tạo interview_id=%d candidate_id=%d experts=%s",
        company_id, interview_id, candidate_id, added_experts,
    )
    return {
        "message": f"Đã tạo lịch phỏng vấn \"{title}\".",
        "interview": _safe_dict(iv_row) if iv_row else {"id": interview_id},
        "experts_added": added_experts,
    }, None


def handle_interview_detail(
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Xem chi tiết một lịch phỏng vấn.

    Payload: {"session_token": "...", "interview_id": <int>}
    - Candidate: chỉ xem lịch của mình.
    - Company: chỉ xem lịch do mình tạo.
    - Expert: chỉ xem lịch được phân công.
    """
    token = payload.get("session_token", "")
    session = _sessions.get_session(token)
    if session is None:
        return {}, "Vui lòng đăng nhập để xem chi tiết phỏng vấn."

    actor_id = session.user_id
    role     = session.role
    interview_id = payload.get("interview_id")

    if not isinstance(interview_id, int) or isinstance(interview_id, bool) or interview_id <= 0:
        return {}, "interview_id phải là số nguyên dương."

    try:
        # Quyền truy cập theo role
        if role == "candidate":
            access = connection.execute(
                "SELECT 1 FROM interviews WHERE id=? AND candidate_id=?",
                (interview_id, actor_id),
            ).fetchone()
        elif role == "company":
            access = connection.execute(
                "SELECT 1 FROM interviews WHERE id=? AND company_id=?",
                (interview_id, actor_id),
            ).fetchone()
        elif role == "expert":
            access = connection.execute(
                "SELECT 1 FROM interview_participants WHERE interview_id=? AND expert_id=?",
                (interview_id, actor_id),
            ).fetchone()
        else:
            return {}, "Role này không được xem chi tiết phỏng vấn."

        if access is None:
            return {}, f"Không tìm thấy hoặc bạn không có quyền truy cập interview_id={interview_id}."

        iv = connection.execute(
            """
            SELECT iv.id, iv.candidate_id, iv.company_id, iv.title,
                   iv.description, iv.status, iv.scheduled_at,
                   iv.duration_min, iv.meeting_url, iv.created_at,
                   cu.full_name AS candidate_name,
                   co.full_name AS company_name
            FROM   interviews iv
            JOIN   users cu ON cu.id = iv.candidate_id
            LEFT   JOIN users co ON co.id = iv.company_id
            WHERE  iv.id = ?
            """,
            (interview_id,),
        ).fetchone()

        # Danh sách expert tham gia
        participants = connection.execute(
            """
            SELECT ip.expert_id, ip.role, ip.joined_at,
                   u.full_name AS expert_name
            FROM   interview_participants ip
            JOIN   users u ON u.id = ip.expert_id
            WHERE  ip.interview_id = ?
            """,
            (interview_id,),
        ).fetchall()

        # Đánh giá (nếu completed) — chỉ company/expert thấy
        evaluations = []
        if role in ("company", "expert"):
            eval_rows = connection.execute(
                """
                SELECT ie.expert_id, ie.technical_score, ie.communication_score,
                       ie.problem_solving_score, ie.overall_rating,
                       ie.recommendation, ie.feedback, ie.created_at,
                       u.full_name AS expert_name
                FROM   interview_evaluations ie
                JOIN   users u ON u.id = ie.expert_id
                WHERE  ie.interview_id = ?
                """,
                (interview_id,),
            ).fetchall()
            evaluations = _rows_to_list(eval_rows)

    except sqlite3.Error as exc:
        logger.error("INTERVIEW_DETAIL: lỗi SQLite: %s", exc)
        return {}, f"Lỗi CSDL: {exc}"

    return {
        "interview":    _safe_dict(iv) if iv else {},
        "participants": _rows_to_list(participants),
        "evaluations":  evaluations,
    }, None


def handle_update_interview_status(
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Cập nhật trạng thái phỏng vấn.

    Payload: {"session_token":"...", "interview_id":<int>, "status":"<new>"}
    - Company: có thể chuyển tất cả trạng thái hợp lệ cho lịch của mình.
    - Expert: chỉ chuyển scheduled→in_progress→completed/no_show.
    """
    token = payload.get("session_token", "")
    session = _sessions.get_session(token)
    if session is None:
        return {}, "Vui lòng đăng nhập."

    actor_id     = session.user_id
    role         = session.role
    interview_id = payload.get("interview_id")
    new_status   = payload.get("status", "").strip()

    if not isinstance(interview_id, int) or isinstance(interview_id, bool) or interview_id <= 0:
        return {}, "interview_id phải là số nguyên dương."

    VALID_STATUSES = {"scheduled", "in_progress", "completed", "cancelled", "no_show"}
    if new_status not in VALID_STATUSES:
        return {}, f"Trạng thái không hợp lệ: {new_status!r}. Hợp lệ: {sorted(VALID_STATUSES)}"

    # Chuyển trạng thái hợp lệ
    TRANSITIONS: dict[str, set[str]] = {
        "scheduled":   {"in_progress", "cancelled"},
        "in_progress": {"completed",   "cancelled",  "no_show"},
        "completed":   set(),
        "cancelled":   set(),
        "no_show":     set(),
    }

    try:
        # Kiểm tra quyền và trạng thái hiện tại
        if role == "company":
            iv_row = connection.execute(
                "SELECT status FROM interviews WHERE id=? AND company_id=?",
                (interview_id, actor_id),
            ).fetchone()
        elif role == "expert":
            iv_row_check = connection.execute(
                "SELECT 1 FROM interview_participants WHERE interview_id=? AND expert_id=?",
                (interview_id, actor_id),
            ).fetchone()
            if iv_row_check is None:
                return {}, "Expert không được phân công vào phỏng vấn này."
            iv_row = connection.execute(
                "SELECT status FROM interviews WHERE id=?",
                (interview_id,),
            ).fetchone()
        else:
            return {}, "Chỉ company và expert mới được cập nhật trạng thái phỏng vấn."

        if iv_row is None:
            return {}, f"Không tìm thấy hoặc không có quyền với interview_id={interview_id}."

        current = iv_row["status"]
        if new_status not in TRANSITIONS.get(current, set()):
            return {}, (
                f"Không thể chuyển từ '{current}' sang '{new_status}'. "
                f"Cho phép: {sorted(TRANSITIONS.get(current, set())) or 'không có'}"
            )

        connection.execute(
            "UPDATE interviews SET status=? WHERE id=?",
            (new_status, interview_id),
        )
        connection.commit()

    except sqlite3.Error as exc:
        logger.error("UPDATE_INTERVIEW_STATUS: lỗi SQLite: %s", exc)
        return {}, f"Lỗi CSDL: {exc}"

    logger.info(
        "UPDATE_INTERVIEW_STATUS: interview_id=%d %s→%s by user_id=%d",
        interview_id, current, new_status, actor_id,
    )
    return {
        "message": f"Đã cập nhật trạng thái phỏng vấn thành '{new_status}'.",
        "interview_id": interview_id,
        "old_status": current,
        "new_status": new_status,
    }, None


def handle_submit_interview_evaluation(
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Expert nộp đánh giá phỏng vấn.

    Payload:
      session_token, interview_id, technical_score (1-5),
      communication_score (1-5), problem_solving_score (1-5),
      overall_rating (1-5), recommendation, feedback (opt)

    Chỉ expert được phân công qua interview_participants mới được nộp.
    Phỏng vấn phải ở trạng thái in_progress hoặc completed.
    """
    token = payload.get("session_token", "")
    session = _sessions.require_role(token, "expert")
    if session is None:
        return {}, "Vui lòng đăng nhập bằng tài khoản chuyên gia."

    expert_id    = session.user_id
    interview_id = payload.get("interview_id")
    tech         = payload.get("technical_score")
    comm         = payload.get("communication_score")
    prob         = payload.get("problem_solving_score")
    overall      = payload.get("overall_rating")
    recommendation = payload.get("recommendation", "hire")
    feedback     = payload.get("feedback", "")

    if not isinstance(interview_id, int) or isinstance(interview_id, bool) or interview_id <= 0:
        return {}, "interview_id phải là số nguyên dương."

    VALID_REC = {"strong_hire", "hire", "no_hire", "strong_no_hire"}
    if recommendation not in VALID_REC:
        return {}, f"Khuyến nghị không hợp lệ: {recommendation!r}."

    for name, val in [("technical_score", tech), ("communication_score", comm),
                      ("problem_solving_score", prob), ("overall_rating", overall)]:
        if not isinstance(val, int) or not (1 <= val <= 5):
            return {}, f"{name} phải là số nguyên từ 1 đến 5."

    try:
        # Kiểm tra expert được phân công
        part = connection.execute(
            "SELECT 1 FROM interview_participants WHERE interview_id=? AND expert_id=?",
            (interview_id, expert_id),
        ).fetchone()
        if part is None:
            return {}, "Expert không được phân công vào phỏng vấn này."

        # Kiểm tra trạng thái phỏng vấn
        iv_row = connection.execute(
            "SELECT status FROM interviews WHERE id=?", (interview_id,)
        ).fetchone()
        if iv_row is None:
            return {}, f"Không tìm thấy interview_id={interview_id}."
        if iv_row["status"] not in ("in_progress", "completed"):
            return {}, (
                f"Phỏng vấn đang ở trạng thái '{iv_row['status']}' — "
                "chỉ được nộp đánh giá khi in_progress hoặc completed."
            )

        # INSERT OR REPLACE (expert chỉ nộp một lần per interview)
        connection.execute(
            """
            INSERT INTO interview_evaluations
                (interview_id, expert_id, technical_score, communication_score,
                 problem_solving_score, overall_rating, recommendation, feedback)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(interview_id, expert_id) DO UPDATE SET
                technical_score       = excluded.technical_score,
                communication_score   = excluded.communication_score,
                problem_solving_score = excluded.problem_solving_score,
                overall_rating        = excluded.overall_rating,
                recommendation        = excluded.recommendation,
                feedback              = excluded.feedback
            """,
            (interview_id, expert_id, tech, comm, prob, overall,
             recommendation, feedback),
        )
        connection.commit()

    except sqlite3.Error as exc:
        logger.error("SUBMIT_INTERVIEW_EVALUATION: lỗi SQLite: %s", exc)
        return {}, f"Lỗi CSDL: {exc}"

    logger.info(
        "SUBMIT_INTERVIEW_EVALUATION: expert_id=%d interview_id=%d rating=%d rec=%s",
        expert_id, interview_id, overall, recommendation,
    )
    return {
        "message": "Đã ghi nhận đánh giá phỏng vấn.",
        "interview_id": interview_id,
        "recommendation": recommendation,
    }, None


def handle_company_interview_results(
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Company xem tổng hợp kết quả phỏng vấn của mình.

    Payload: {"session_token": "...", "interview_id": <int|null>}
    - Nếu có interview_id: trả chi tiết 1 lịch + tất cả đánh giá.
    - Nếu không: trả danh sách tất cả lịch của company + điểm trung bình.
    """
    token = payload.get("session_token", "")
    session = _sessions.require_role(token, "company")
    if session is None:
        return {}, "Vui lòng đăng nhập bằng tài khoản doanh nghiệp."

    company_id   = session.user_id
    interview_id = payload.get("interview_id")
    filter_one   = isinstance(interview_id, int) and not isinstance(interview_id, bool) and interview_id > 0

    try:
        if filter_one:
            # Kiểm tra ownership
            iv_row = connection.execute(
                "SELECT id FROM interviews WHERE id=? AND company_id=?",
                (interview_id, company_id),
            ).fetchone()
            if iv_row is None:
                return {}, f"interview_id={interview_id} không thuộc doanh nghiệp của bạn."

            interviews_rows = connection.execute(
                """
                SELECT iv.id, iv.candidate_id, iv.title, iv.status,
                       iv.scheduled_at, iv.duration_min,
                       cu.full_name AS candidate_name,
                       COUNT(ie.id)       AS eval_count,
                       AVG(ie.overall_rating) AS avg_rating
                FROM   interviews iv
                JOIN   users cu ON cu.id = iv.candidate_id
                LEFT   JOIN interview_evaluations ie ON ie.interview_id = iv.id
                WHERE  iv.id = ?
                GROUP  BY iv.id
                """,
                (interview_id,),
            ).fetchall()
            evaluations = connection.execute(
                """
                SELECT ie.expert_id, ie.technical_score, ie.communication_score,
                       ie.problem_solving_score, ie.overall_rating,
                       ie.recommendation, ie.feedback, ie.created_at,
                       u.full_name AS expert_name
                FROM   interview_evaluations ie
                JOIN   users u ON u.id = ie.expert_id
                WHERE  ie.interview_id = ?
                ORDER  BY ie.created_at
                """,
                (interview_id,),
            ).fetchall()
        else:
            interviews_rows = connection.execute(
                """
                SELECT iv.id, iv.candidate_id, iv.title, iv.status,
                       iv.scheduled_at, iv.duration_min,
                       cu.full_name AS candidate_name,
                       COUNT(ie.id)           AS eval_count,
                       AVG(ie.overall_rating) AS avg_rating
                FROM   interviews iv
                JOIN   users cu ON cu.id = iv.candidate_id
                LEFT   JOIN interview_evaluations ie ON ie.interview_id = iv.id
                WHERE  iv.company_id = ?
                GROUP  BY iv.id
                ORDER  BY iv.scheduled_at DESC, iv.id DESC
                """,
                (company_id,),
            ).fetchall()
            evaluations = []

    except sqlite3.Error as exc:
        logger.error("COMPANY_INTERVIEW_RESULTS: lỗi SQLite: %s", exc)
        return {}, f"Lỗi CSDL: {exc}"

    result = _rows_to_list(interviews_rows)
    logger.info(
        "COMPANY_INTERVIEW_RESULTS: company_id=%d trả %d lịch.",
        company_id, len(result),
    )
    return {
        "interviews":  result,
        "total":       len(result),
        "evaluations": _rows_to_list(evaluations),
    }, None


# ═══════════════════════════════════════════════════════════════════════════
# Dispatch
# ═══════════════════════════════════════════════════════════════════════════
# Phase 4 — VIDEO CALL SIGNALING (JOIN_CALL / LEAVE_CALL)
# ═══════════════════════════════════════════════════════════════════════════
# Luồng:
#   1. Client gọi JOIN_CALL với session_token + interview_id + video_port + audio_port
#   2. Server kiểm tra quyền (phải là participant của interview)
#   3. Server đăng ký participant vào CallRoom (call_manager)
#   4. Server trả danh sách peers đã có mặt → client biết địa chỉ UDP để gửi media
#   5. Khi client rời đi, gọi LEAVE_CALL → server xóa khỏi phòng
#
# Media (video JPEG + audio PCM) truyền trực tiếp P2P qua UDP — không qua server.
# Server chỉ làm signaling (trao đổi địa chỉ).
# ─────────────────────────────────────────────────────────────────────────


def handle_join_call(
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Client tham gia phòng gọi video.

    Payload:
      session_token, interview_id, video_port (UDP), audio_port (UDP),
      host (opt — IP client tự báo nếu biết; không bắt buộc vì server có thể
            lấy từ TCP connection; nhưng để demo LAN client tự cung cấp)

    Response:
      room_status, participants (list), peers (list — người đã có mặt trước)

    Quyền: candidate/company/expert phải có liên quan đến interview này.
    Server không tin role/user_id từ payload — chỉ tin session token.
    """
    token = payload.get("session_token", "")
    session = _sessions.get_session(token)
    if session is None:
        return {}, "Vui lòng đăng nhập trước khi tham gia cuộc gọi."

    actor_id    = session.user_id
    role        = session.role
    full_name   = session.full_name
    interview_id = payload.get("interview_id")
    video_port  = payload.get("video_port", 0)
    audio_port  = payload.get("audio_port", 0)
    host        = payload.get("host", "")

    if not isinstance(interview_id, int) or isinstance(interview_id, bool) or interview_id <= 0:
        return {}, "interview_id phải là số nguyên dương."
    if not isinstance(video_port, int) or not (1024 <= video_port <= 65535):
        return {}, "video_port phải là số nguyên từ 1024 đến 65535."
    if not isinstance(audio_port, int) or not (1024 <= audio_port <= 65535):
        return {}, "audio_port phải là số nguyên từ 1024 đến 65535."
    if video_port == audio_port:
        return {}, "video_port và audio_port phải khác nhau."

    # Xác minh quyền: người dùng phải có liên quan đến interview này
    try:
        if role == "candidate":
            access = connection.execute(
                "SELECT id FROM interviews WHERE id=? AND candidate_id=? "
                "AND status IN ('scheduled','in_progress')",
                (interview_id, actor_id),
            ).fetchone()
        elif role == "company":
            access = connection.execute(
                "SELECT id FROM interviews WHERE id=? AND company_id=? "
                "AND status IN ('scheduled','in_progress')",
                (interview_id, actor_id),
            ).fetchone()
        elif role == "expert":
            access = connection.execute(
                "SELECT 1 FROM interview_participants ip "
                "JOIN interviews iv ON iv.id=ip.interview_id "
                "WHERE ip.interview_id=? AND ip.expert_id=? "
                "AND iv.status IN ('scheduled','in_progress')",
                (interview_id, actor_id),
            ).fetchone()
        else:
            return {}, f"Role '{role}' không được phép tham gia cuộc gọi video."

        if access is None:
            return {}, (
                f"Bạn không có quyền tham gia interview_id={interview_id}, "
                "hoặc cuộc phỏng vấn chưa ở trạng thái phù hợp "
                "(scheduled/in_progress)."
            )
    except sqlite3.Error as exc:
        logger.error("JOIN_CALL: lỗi SQLite: %s", exc)
        return {}, f"Lỗi CSDL: {exc}"

    # Đăng ký vào phòng gọi
    from server.network.call_manager import call_manager
    room = call_manager.join(
        interview_id=interview_id,
        user_id=actor_id,
        role=role,
        full_name=full_name,
        host=host,
        video_port=video_port,
        audio_port=audio_port,
    )
    if room is None:
        return {}, "Phòng gọi đã đầy (giới hạn số người tham gia)."

    peers = room.peers_of(actor_id)
    logger.info(
        "JOIN_CALL: user_id=%d role=%s interview_id=%d "
        "video_port=%d audio_port=%d peers=%d",
        actor_id, role, interview_id, video_port, audio_port, len(peers),
    )
    return {
        "room_status":    room.status,
        "interview_id":   interview_id,
        "participants":   room.participant_list(),
        "peers":          peers,
        "message": (
            "Đang chờ người còn lại tham gia..." if room.status == "waiting"
            else "Đã kết nối đủ người. Bắt đầu cuộc gọi!"
        ),
    }, None


def handle_leave_call(
    payload: dict[str, Any],
    *,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Client rời phòng gọi video.

    Payload: session_token, interview_id
    """
    token = payload.get("session_token", "")
    session = _sessions.get_session(token)
    if session is None:
        return {}, "Vui lòng đăng nhập."

    actor_id     = session.user_id
    interview_id = payload.get("interview_id")

    if not isinstance(interview_id, int) or isinstance(interview_id, bool) or interview_id <= 0:
        return {}, "interview_id phải là số nguyên dương."

    from server.network.call_manager import call_manager
    room = call_manager.leave(interview_id=interview_id, user_id=actor_id)

    logger.info(
        "LEAVE_CALL: user_id=%d left interview_id=%d room_status=%s",
        actor_id, interview_id,
        room.status if room else "ended",
    )
    return {
        "message":      "Đã rời cuộc gọi.",
        "interview_id": interview_id,
        "room_status":  room.status if room else "ended",
        "remaining":    len(room.participants) if room else 0,
    }, None


# ═══════════════════════════════════════════════════════════════════════════

def _dispatch_unlocked(
    action: str,
    payload: dict[str, Any],
    *,
    bind_host: str,
    bind_port: int,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Điều phối action tới handler tương ứng.

    Trả ``(data, error)``. Nếu action không tồn tại, error != None.
    Mật khẩu và token không được log ở đây.
    """
    action_upper = action.upper() if isinstance(action, str) else ""

    # Phase 1
    if action_upper == "PING":
        return handle_ping(payload)
    if action_upper == "REGISTER":
        return handle_register(payload, connection=connection)
    if action_upper.startswith("SETUP_"):
        return handle_setup_action(action_upper, payload, connection=connection)
    if action_upper.startswith("PROFILE_DOCUMENT_"):
        actor = _require_session(payload)
        if actor is None:
            return {}, "Phiên TCP không hợp lệ hoặc đã hết hạn."
        from server.network.application_documents import handle
        return handle(action_upper, payload, connection, actor)
    if action_upper in ("PROFILE_GET", "PROFILE_SAVE"):
        return (
            handle_profile_get(payload, connection=connection)
            if action_upper == "PROFILE_GET"
            else handle_profile_save(payload, connection=connection)
        )
    if action_upper.startswith("ADMIN_"):
        return handle_admin_action(action_upper, payload, connection=connection)
    if action_upper in ("SKILL_LIST",) or action_upper.startswith("POSITION_"):
        return handle_recruitment_action(action_upper, payload, connection=connection)
    if action_upper.startswith(("MARKETPLACE_", "DIRECT_INVITE_")):
        return handle_marketplace_action(action_upper, payload, connection=connection)
    if action_upper.startswith("EXAM_"):
        return handle_exam_action(action_upper, payload, connection=connection)
    if (
        action_upper.startswith("EXPERT_")
        or action_upper.startswith("CONTRACT_")
        or action_upper.startswith("TASK_")
    ):
        return handle_collaboration_action(action_upper, payload, connection=connection)
    if action_upper.startswith("CERTIFICATE_"):
        return handle_certificate_action(action_upper, payload, connection=connection)
    if action_upper.startswith("MANUAL_"):
        return handle_manual_action(action_upper, payload, connection=connection)
    if action_upper.startswith("MONITOR_"):
        return handle_monitor_action(action_upper, payload, connection=connection)

    if action_upper == "SERVER_INFO":
        return handle_server_info(payload, bind_host=bind_host, bind_port=bind_port)

    if action_upper == "LIST_JOBS":
        return handle_list_jobs(payload, connection=connection)

    # Phase 2
    if action_upper == "LOGIN":
        return handle_login(payload, connection=connection)

    if action_upper == "LOGOUT":
        return handle_logout(payload)

    if action_upper == "JOB_DETAIL":
        return handle_job_detail(payload, connection=connection)

    if action_upper == "APPLY_JOB":
        return handle_apply_job(payload, connection=connection)

    if action_upper == "MY_APPLICATIONS":
        return handle_my_applications(payload, connection=connection)

    if action_upper == "COMPANY_APPLICATIONS":
        return handle_company_applications(payload, connection=connection)

    # Phase 3 — Interviews
    if action_upper == "LIST_MY_INTERVIEWS":
        return handle_list_my_interviews(payload, connection=connection)

    if action_upper == "SCHEDULE_INTERVIEW":
        return handle_schedule_interview(payload, connection=connection)

    if action_upper == "INTERVIEW_DETAIL":
        return handle_interview_detail(payload, connection=connection)

    if action_upper == "UPDATE_INTERVIEW_STATUS":
        return handle_update_interview_status(payload, connection=connection)

    if action_upper == "SUBMIT_INTERVIEW_EVALUATION":
        return handle_submit_interview_evaluation(payload, connection=connection)

    if action_upper == "COMPANY_INTERVIEW_RESULTS":
        return handle_company_interview_results(payload, connection=connection)

    # Phase 4 — Video Call Signaling
    if action_upper == "JOIN_CALL":
        return handle_join_call(payload, connection=connection)

    if action_upper == "LEAVE_CALL":
        return handle_leave_call(payload, connection=connection)

    logger.warning("Action không xác định: %r", action)
    return {}, f"Action không xác định: {action!r}"


def dispatch(
    action: str,
    payload: dict[str, Any],
    *,
    bind_host: str,
    bind_port: int,
    connection: sqlite3.Connection,
) -> tuple[dict[str, Any], str | None]:
    """Serialize server-side dispatch/SQLite operations for one shared connection."""
    with _dispatch_lock:
        return _dispatch_unlocked(
            action,
            payload,
            bind_host=bind_host,
            bind_port=bind_port,
            connection=connection,
        )


