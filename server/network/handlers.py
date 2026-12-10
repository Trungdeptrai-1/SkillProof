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
from typing import Any

from server.network.session_manager import TCPSessionManager

logger = logging.getLogger(__name__)

# Phiên bản giao thức TCP — độc lập với APP_VERSION của ứng dụng
PROTOCOL_VERSION = "1.0"

# Singleton session store
_sessions = TCPSessionManager.instance()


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
            "email":     row["email"],
            "full_name": row["full_name"],
            "role":      row["role"],
        },
    }, None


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

def dispatch(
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

