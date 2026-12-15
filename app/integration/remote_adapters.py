"""Remote TCP-backed Controller adapters for production Desktop screens."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from client.network.desktop_tcp_session import DesktopTcpSession
from app.integration.recruitment_adapters import CompanyRecruitmentAdapter


@dataclass
class RemoteResult:
    success: bool
    message: str = ""
    data: dict[str, Any] | None = None


class RemoteSessionAdapter:
    def _send(self, action: str, payload: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str | None]:
        session = DesktopTcpSession.instance()
        if not session.is_connected:
            return None, "Không có phiên TCP. Hãy kết nối và đăng nhập lại."
        try:
            response = session.send(action, payload)
        except Exception as exc:
            return None, f"Mất kết nối máy chủ: {exc}"
        if not response.success:
            return None, response.error or "Máy chủ trả lỗi."
        return response.data or {}, None


@dataclass
class RemoteStatistics:
    total_users: int
    active_users: int
    inactive_users: int
    deleted_users: int
    candidate_profiles: int
    company_profiles: int
    expert_profiles: int
    total_skills: int
    active_skills: int
    inactive_skills: int


@dataclass
class RemoteStatisticsResult:
    success: bool
    message: str
    statistics: RemoteStatistics | None


@dataclass
class RemoteListResult:
    success: bool
    users: tuple[Any, ...] = ()
    skills: tuple[Any, ...] = ()
    message: str = ""


@dataclass
class RemoteActionResult:
    success: bool
    message: str = ""


class RemoteAdminAdapter(RemoteSessionAdapter):
    def get_statistics(self) -> RemoteStatisticsResult:
        data, error = self._send("ADMIN_STATISTICS")
        if error:
            return RemoteStatisticsResult(False, error, None)
        raw = (data or {}).get("statistics") or {}
        stats = RemoteStatistics(
            total_users=int(raw.get("total_users", 0)),
            active_users=int(raw.get("active_users", 0)),
            inactive_users=int(raw.get("inactive_users", 0)),
            deleted_users=int(raw.get("deleted_users", 0)),
            candidate_profiles=int(raw.get("candidate_profiles", 0)),
            company_profiles=int(raw.get("company_profiles", 0)),
            expert_profiles=int(raw.get("expert_profiles", 0)),
            total_skills=int(raw.get("total_skills", 0)),
            active_skills=int(raw.get("active_skills", 0)),
            inactive_skills=int(raw.get("inactive_skills", 0)),
        )
        return RemoteStatisticsResult(True, "", stats)

    def list_users(self, search: str = "", role: str | None = None, is_active: bool | None = None):
        data, error = self._send(
            "ADMIN_LIST_USERS",
            {"search": search, "role": role, "is_active": is_active},
        )
        if error:
            return RemoteListResult(False, message=error)
        rows = (data or {}).get("users") or []
        users = []
        for row in rows:
            users.append(
                type("RemoteUser", (), {
                    "id": int(row.get("id", 0)),
                    "display_name": str(row.get("full_name") or row.get("username") or ""),
                    "email": str(row.get("email") or ""),
                    "role": str(row.get("role") or ""),
                    "is_deleted": bool(row.get("is_deleted", False)),
                    "is_active": bool(row.get("is_active", False)),
                })()
            )
        return RemoteListResult(True, users=tuple(users), message="")

    def set_user_active(self, user_id: int, is_active: bool):
        data, error = self._send(
            "ADMIN_SET_USER_ACTIVE",
            {"user_id": user_id, "is_active": is_active},
        )
        return RemoteActionResult(False, error) if error else RemoteActionResult(True, (data or {}).get("message", ""))

    def list_skills(self, search: str = "", category: str | None = None, level: str | None = None, is_active: bool | None = None):
        data, error = self._send("ADMIN_LIST_SKILLS", {"search": search})
        if error:
            return RemoteListResult(False, message=error)
        rows = (data or {}).get("skills") or []
        skills = []
        for row in rows:
            skills.append(
                type("RemoteSkill", (), {
                    "id": int(row.get("id", 0)),
                    "name": str(row.get("name") or ""),
                    "description": row.get("description"),
                    "category": row.get("category"),
                    "level": str(row.get("level") or "beginner"),
                    "is_active": bool(row.get("is_active", False)),
                    "created_at": str(row.get("created_at") or ""),
                })()
            )
        return RemoteListResult(True, skills=tuple(skills), message="")

    def create_skill(self, name: str, description: str = "", category: str = "", level: str = "beginner"):
        data, error = self._send(
            "ADMIN_CREATE_SKILL",
            {"name": name, "description": description, "category": category, "level": level},
        )
        return RemoteActionResult(False, error) if error else RemoteActionResult(True, (data or {}).get("message", ""))

    def update_skill(self, skill_id: int, name: str, description: str = "", category: str = "", level: str = "beginner"):
        data, error = self._send(
            "ADMIN_UPDATE_SKILL",
            {"skill_id": skill_id, "name": name, "description": description, "category": category, "level": level},
        )
        return RemoteActionResult(False, error) if error else RemoteActionResult(True, (data or {}).get("message", ""))

    def set_skill_active(self, skill_id: int, is_active: bool):
        data, error = self._send(
            "ADMIN_SET_SKILL_ACTIVE",
            {"skill_id": skill_id, "is_active": is_active},
        )
        return RemoteActionResult(False, error) if error else RemoteActionResult(True, (data or {}).get("message", ""))


class RemoteProfileAdapter(RemoteSessionAdapter):
    def get_profile(self):
        data, error = self._send("PROFILE_GET")
        if error:
            return RemoteProfileResult(False, error, status="db_error")
        raw = (data or {}).get("profile")
        if raw is None:
            return RemoteProfileResult(False, "Chưa có hồ sơ.", None, "not_found")
        role = DesktopTcpSession.instance().get_user().get("role")
        try:
            if role == "candidate":
                from server.services.candidate_profile_service import CandidateProfileModel
                profile = CandidateProfileModel(
                    id=int(raw.get("id", 0)),
                    user_id=int(raw.get("user_id", 0)),
                    headline=raw.get("headline"),
                    bio=raw.get("bio"),
                    resume_path=raw.get("resume_path"),
                    portfolio_url=raw.get("portfolio_url"),
                    years_experience=raw.get("years_experience"),
                    created_at=str(raw.get("created_at") or ""),
                    updated_at=str(raw.get("updated_at") or ""),
                    full_name=str(DesktopTcpSession.instance().get_user().get("full_name") or ""),
                    email=str(DesktopTcpSession.instance().get_user().get("email") or ""),
                )
            elif role == "company":
                from app.services.company_profile_service import CompanyProfileModel
                profile = CompanyProfileModel(
                    id=int(raw.get("id", 0)),
                    user_id=int(raw.get("user_id", 0)),
                    company_name=str(raw.get("company_name") or ""),
                    industry=raw.get("industry"),
                    website=raw.get("website"),
                    description=raw.get("description"),
                    logo_path=raw.get("logo_path"),
                    tax_code=raw.get("tax_code"),
                    address=raw.get("address"),
                    is_verified=bool(raw.get("is_verified", False)),
                    created_at=str(raw.get("created_at") or ""),
                    updated_at=str(raw.get("updated_at") or ""),
                )
            else:
                from app.services.expert_profile_service import ExpertProfileModel
                profile = ExpertProfileModel(
                    id=int(raw.get("id", 0)),
                    user_id=int(raw.get("user_id", 0)),
                    title=str(raw.get("title") or ""),
                    bio=raw.get("bio"),
                    specialization=raw.get("specialization"),
                    hourly_rate=raw.get("hourly_rate"),
                    availability=str(raw.get("availability") or "available"),
                    is_verified=bool(raw.get("is_verified", False)),
                    created_at=str(raw.get("created_at") or ""),
                    updated_at=str(raw.get("updated_at") or ""),
                    full_name=str(DesktopTcpSession.instance().get_user().get("full_name") or ""),
                    email=str(DesktopTcpSession.instance().get_user().get("email") or ""),
                )
        except Exception as exc:
            return RemoteProfileResult(False, f"Không thể ánh xạ hồ sơ: {exc}", None, "db_error")
        return RemoteProfileResult(True, "Đã tải hồ sơ.", profile)

    def create_profile(self, *args, **kwargs):
        return self.update_profile(*args, **kwargs)

    def update_profile(self, *args, **kwargs):
        user = DesktopTcpSession.instance().get_user() or {}
        fields = {
            "candidate": ("headline", "bio", "portfolio_url", "years_experience"),
            "company": ("company_name", "industry", "website", "description", "tax_code", "address"),
            "expert": ("title", "bio", "specialization", "hourly_rate", "availability"),
        }.get(user.get("role"))
        if fields is None:
            return RemoteProfileResult(False, "Vai trò này không có hồ sơ.", status="wrong_role")
        if len(args) > len(fields) or any(key not in fields for key in kwargs):
            return RemoteProfileResult(False, "Dữ liệu hồ sơ không hợp lệ.", status="invalid_input")
        payload = dict(zip(fields, args))
        if payload.keys() & kwargs.keys():
            return RemoteProfileResult(False, "Dữ liệu hồ sơ bị trùng.", status="invalid_input")
        payload.update(kwargs)
        data, error = self._send("PROFILE_SAVE", payload)
        if error:
            return RemoteProfileResult(False, error, status="db_error")
        return self.get_profile()

    def list_documents(self):
        data, error = self._send("PROFILE_DOCUMENT_LIST")
        return RemoteResult(not error, error or "", data)

    def upload_document(self, kind, source_file_path):
        import base64
        from pathlib import Path
        try:
            path = Path(source_file_path)
            if path.suffix.lower() != ".pdf":
                return RemoteResult(False, "Chỉ chấp nhận PDF.")
            with path.open("rb") as file:
                content = file.read(2*1024*1024+1)
            if not content.startswith(b"%PDF-") or len(content)>2*1024*1024:
                return RemoteResult(False, "PDF không hợp lệ hoặc vượt quá 2 MB.")
        except OSError:
            return RemoteResult(False, "Không đọc được tài liệu.")
        data, error = self._send("PROFILE_DOCUMENT_UPLOAD", {
            "kind": kind, "filename": path.name, "content_b64": base64.b64encode(content).decode("ascii")
        })
        return RemoteResult(not error, error or (data or {}).get("message", ""), data)

    def download_document(self, kind):
        data, error = self._send("PROFILE_DOCUMENT_DOWNLOAD", {"kind": kind})
        return RemoteResult(not error, error or "", data)

    def delete_document(self, kind):
        data, error = self._send("PROFILE_DOCUMENT_DELETE", {"kind": kind})
        return RemoteResult(not error, error or (data or {}).get("message", ""), data)

    def save_cv(self, source_file_path: str):
        result = self.upload_document("cv", source_file_path)
        if not result.success:
            return RemoteProfileResult(False, result.message)
        return self.get_profile()

    def get_cv_path(self):
        # Remote PDF is not a local path; use download_document.
        return None


@dataclass
class RemoteProfileResult:
    success: bool
    message: str
    profile: dict[str, Any] | None = None
    status: str = "success"


class RemoteQuestionBankAdapter(RemoteSessionAdapter):
    def list_skills(self):
        return self._send("EXAM_BANK_SKILLS")

    def list_questions(self, skill_id, expert_id=None):
        return self._send("EXAM_BANK_LIST", {"skill_id": skill_id, "expert_id": expert_id})

    def add(self, payload):
        return self._send("EXAM_BANK_ADD", payload)

    def add_python_sample(self, skill_id):
        return self._send("EXAM_BANK_PYTHON_SAMPLE", {"skill_id": skill_id})


class RemoteCompanyRecruitmentAdapter(CompanyRecruitmentAdapter, RemoteSessionAdapter):
    bank_mode = True

    def list_monitor_events(self):
        return self._send("MONITOR_COMPANY_LIST")

    def list_bank_questions(self, skill_id, expert_id):
        return RemoteQuestionBankAdapter().list_questions(skill_id, expert_id)

    def create_bank_assessment(self, title, description, duration, skill_id, expert_id, question_ids, pass_percentage=70):
        from client.views.recruitment_contracts import ActionResult
        data, error = self._send("EXAM_BANK_CREATE_PAPER", {
            "title": title, "description": description, "duration_min": duration,
            "skill_id": skill_id, "expert_id": expert_id, "question_ids": question_ids, "pass_percentage": pass_percentage,
        })
        return ActionResult(False, error) if error else ActionResult(True, (data or {}).get("message", ""))

    def __init__(self) -> None:
        RemoteSessionAdapter.__init__(self)

    def list_positions(self):
        from client.views.recruitment_contracts import ListResult, Position
        data, error = self._send("POSITION_LIST")
        if error:
            return ListResult(False, message=error)
        positions = tuple(
            Position(
                id=int(row["id"]),
                title=str(row.get("title") or ""),
                location=str(row.get("location") or ""),
                status=str(row.get("status") or ""),
                description=str(row.get("description") or ""),
                requirements=str(row.get("requirements") or ""),
            )
            for row in (data or {}).get("positions", [])
        )
        return ListResult(True, positions)

    def create_position(self, title, description="", requirements="", location="", status="draft"):
        from client.views.recruitment_contracts import ActionResult
        data, error = self._send(
            "POSITION_CREATE",
            {
                "title": title,
                "description": description,
                "requirements": requirements,
                "location": location,
                "status": status,
            },
        )
        return ActionResult(False, error) if error else ActionResult(True, (data or {}).get("message", ""))

    def update_position(self, position_id, title, description="", requirements="", location="", status=None):
        from client.views.recruitment_contracts import ActionResult
        data, error = self._send(
            "POSITION_UPDATE",
            {
                "position_id": position_id,
                "title": title,
                "description": description,
                "requirements": requirements,
                "location": location,
                "status": status or "draft",
            },
        )
        return ActionResult(False, error) if error else ActionResult(True, (data or {}).get("message", ""))

    def list_assessments(self):
        from client.views.recruitment_contracts import Assessment, ListResult
        data, error = self._send("EXAM_LIST_COMPANY")
        if error:
            return ListResult(False, message=error)
        assessments = tuple(
            Assessment(
                id=int(row["id"]),
                title=str(row.get("title") or ""),
                duration_minutes=int(row.get("duration_min") or 60),
                question_count=int(row.get("question_count") or 0),
                skill_id=row.get("skill_id"),
            )
            for row in (data or {}).get("exams", [])
        )
        return ListResult(True, assessments)

    def list_skills(self):
        from client.views.recruitment_contracts import ListResult, SkillChoice
        data, error = self._send("SKILL_LIST")
        if error:
            return ListResult(False, message=error)
        return ListResult(
            True,
            tuple(
                SkillChoice(int(row["id"]), str(row.get("name") or ""))
                for row in (data or {}).get("skills", [])
            ),
        )

    def list_contracted_experts(self):
        from client.views.recruitment_contracts import ListResult, QuestionAuthor
        data, error = self._send("EXAM_LIST_EXPERTS")
        if error:
            return ListResult(False, message=error)
        return ListResult(True, tuple(
            QuestionAuthor(int(row["id"]), str(row["full_name"]), str(row["email"]))
            for row in (data or {}).get("experts", [])
        ))

    def create_assessment(
        self,
        title,
        description,
        duration_minutes,
        questions,
        *,
        expert_id,
        skill_id=None,
    ):
        from client.views.recruitment_contracts import ActionResult
        data, error = self._send(
            "EXAM_CREATE",
            {
                "title": title,
                "description": description,
                "duration_min": duration_minutes,
                "total_points": sum(q.points for q in questions),
                "skill_id": skill_id,
            },
        )
        if error:
            return ActionResult(False, error)
        exam_id = int((data or {}).get("exam_id", 0))
        for index, question in enumerate(sorted(questions, key=lambda q: {"multiple_choice": 0, "essay": 1, "coding": 2}[q.kind])):
            _, add_error = self._send(
                "EXAM_ADD_QUESTION",
                {
                    "exam_id": exam_id,
                    "expert_id": expert_id,
                    "prompt": question.prompt,
                    "options": list(question.options),
                    "correct_option_index": question.correct_option_index,
                    "question_type": question.kind,
                    "points": question.points,
                    "test_cases": [{"input": question.sample_input, "expected_output": question.sample_output, "is_hidden": False}] if question.kind == "coding" else [],
                    "supported_languages": [question.language] if question.kind == "coding" else None,
                    "order_index": index,
                    "skill_id": skill_id,
                },
            )
            if add_error:
                return ActionResult(False, add_error)
        _, publish_error = self._send("EXAM_PUBLISH", {"exam_id": exam_id})
        if publish_error:
            return ActionResult(False, publish_error)
        return ActionResult(True, "Đã tạo và công bố bài thi.")


    def list_candidates(self, search=""):
        from client.views.recruitment_contracts import Candidate, ListResult
        data, error = self._send("EXAM_LIST_CANDIDATES", {"search": search})
        if error:
            return ListResult(False, message=error)
        return ListResult(True, tuple(
            Candidate(int(row["id"]), str(row["full_name"]), str(row.get("email") or ""))
            for row in (data or {}).get("candidates", [])
        ))

    def send_invitation(self, position_id, assessment_id, candidate_id):
        from client.views.recruitment_contracts import ActionResult
        data, error = self._send("EXAM_INVITE_CANDIDATE", {
            "job_posting_id": position_id, "exam_id": assessment_id, "candidate_id": candidate_id,
        })
        return ActionResult(False, error) if error else ActionResult(True, (data or {}).get("message", ""))

    def list_results(self):
        from client.views.recruitment_contracts import AssessmentResultRow, ListResult
        exams = self.list_assessments()
        if not exams.success:
            return ListResult(False, message=exams.message)
        results = []
        for exam in exams.items:
            data, error = self._send("EXAM_LIST_SUBMISSIONS", {"exam_id": exam.id})
            if error:
                return ListResult(False, message=error)
            results.extend(
                AssessmentResultRow(
                    candidate_name=str(row["candidate_name"]), position_title=str(row["job_title"]),
                    assessment_title=str(row["exam_title"]), score=row.get("score"),
                    max_score=row.get("max_score"), status=str(row["status"]),
                    submitted_at=str(row.get("submitted_at") or ""),
                    exam_id=exam.id, invitation_id=int(row["invitation_id"]), pass_percentage=int(row.get("pass_percentage", 70)),
                ) for row in (data or {}).get("submissions", [])
            )
        return ListResult(True, tuple(results))

    def release_results(self, exam_id):
        from client.views.recruitment_contracts import ActionResult
        data, error = self._send("EXAM_RELEASE_RESULTS", {"exam_id": exam_id})
        return ActionResult(False, error) if error else ActionResult(True, (data or {}).get("message", ""))


class RemoteCandidateAssessmentAdapter(RemoteSessionAdapter):
    def list_invitations(self):
        from client.views.recruitment_contracts import (
            CandidateInvitation,
            ListResult,
        )
        data, error = self._send("EXAM_LIST_INVITATIONS")
        if error:
            return ListResult(False, message=error)
        invitations = tuple(
            CandidateInvitation(
                id=int(row["id"]),
                company_name=str(row.get("company_name") or ""),
                position_title=str(row.get("position_title") or ""),
                assessment_title=str(row.get("exam_title") or row.get("assessment_title") or ""),
                duration_minutes=int(row.get("duration_min") or 60),
                status=("scheduled" if row.get("status") == "pending" else str(row.get("session_status") or "accepted") if row.get("status") == "accepted" else str(row.get("status") or "")),
                scheduled_at=str(row.get("scheduled_at") or ""),
            )
            for row in (data or {}).get("invitations", [])
        )
        return ListResult(True, invitations)

    def get_exam(self, invitation_id):
        from client.views.recruitment_contracts import (
            ExamDetails,
            ExamLoadResult,
            ExamOption,
            ExamQuestion,
        )
        data, error = self._send("EXAM_OPEN", {"invitation_id": invitation_id})
        if error:
            return ExamLoadResult(False, message=error)
        raw = (data or {}).get("exam")
        if not raw:
            return ExamLoadResult(False, message="Máy chủ không trả nội dung bài thi.")
        questions = tuple(
            ExamQuestion(
                id=int(question["id"]),
                prompt=str(question.get("prompt") or ""),
                options=tuple(
                    ExamOption(id=int(option["id"]), text=str(option.get("text") or ""))
                    for option in question.get("options", [])
                ),
                selected_option_id=question.get("selected_option_id"),
                kind=question.get("question_type", "multiple_choice"),
                points=float(question.get("points", 10)),
                saved_answer=question.get("answer_code") if question.get("question_type") == "coding" else question.get("answer_text"),
                saved_language=question.get("programming_language"),
                supported_languages=tuple(question.get("supported_languages") or ()),
                public_cases=tuple((str(c["input"]), str(c["expected_output"])) for c in question.get("public_cases", [])),
            )
            for question in raw.get("questions", [])
        )
        exam = ExamDetails(
            invitation_id=int(raw["invitation_id"]),
            title=str(raw.get("title") or ""),
            duration_minutes=int(raw.get("duration_minutes") or 60),
            questions=questions,
            session_id=raw.get("session_id"),
            remaining_seconds=raw.get("remaining_seconds"),
        )
        return ExamLoadResult(True, exam)

    def save_answer(self, session_id, question_id, selected_option_id):
        from client.views.recruitment_contracts import ActionResult
        data, error = self._send(
            "EXAM_SAVE_ANSWER",
            {
                "invitation_id": session_id,
                "question_id": question_id,
                "selected_option_id": selected_option_id,
            },
        )
        return ActionResult(False, error) if error else ActionResult(True, (data or {}).get("message", ""))

    def save_written_answer(self, invitation_id, question_id, answer, language=None):
        from client.views.recruitment_contracts import ActionResult
        data, error = self._send("EXAM_SAVE_WRITTEN", {"invitation_id": invitation_id, "question_id": question_id, "answer": answer, "programming_language": language})
        return ActionResult(False, error) if error else ActionResult(True, (data or {}).get("message", ""))

    def submit_exam(self, session_id):
        from client.views.recruitment_contracts import SubmitResult
        data, error = self._send("EXAM_SUBMIT", {"invitation_id": session_id})
        return SubmitResult(False, message=error) if error else SubmitResult(True, message=(data or {}).get("message", ""))

    def get_result(self, session_id):
        from client.views.recruitment_contracts import CandidateResult, CandidateResultResponse
        data, error = self._send("EXAM_RESULT", {"invitation_id": session_id})
        if error:
            return CandidateResultResponse(False, message=error)
        raw = (data or {}).get("result") or {}
        result = CandidateResult(
            invitation_id=int(session_id),
            score=raw.get("score"),
            max_score=raw.get("max_score"),
            status=str(raw.get("status") or ""),
            submitted_at=str(raw.get("submitted_at") or ""),
            message="" if raw.get("released") else "Kết quả chưa được công bố.",
            pass_percentage=int(raw.get("pass_percentage", 70)),
            breakdown=tuple((row["kind"], float(row["score"]), float(row["max_score"]))
                            for row in raw.get("breakdown", []) if row.get("score") is not None),
        )
        return CandidateResultResponse(True, result=result)


class RemoteDirectInvitationAdapter(RemoteSessionAdapter):
    def send(self, job_id, candidate_id, message=""):
        return self._direct_result(
            "DIRECT_INVITE_SEND",
            {"job_id": job_id, "candidate_id": candidate_id, "message": message},
        )

    def sent(self):
        return self._direct_result("DIRECT_INVITE_SENT")

    def received(self):
        return self._direct_result("DIRECT_INVITE_RECEIVED")

    def respond(self, invitation_id, accepted):
        return self._direct_result(
            "DIRECT_INVITE_RESPOND",
            {"invitation_id": invitation_id, "accepted": accepted},
        )

    def cancel(self, invitation_id):
        return self._direct_result(
            "DIRECT_INVITE_CANCEL",
            {"invitation_id": invitation_id},
        )

    def _direct_result(self, action, payload=None):
        data, error = self._send(action, payload)
        from server.services.marketplace_service import MarketplaceResult
        if error:
            result = MarketplaceResult("not_found", {"error": error})
            result.message = error
            return result
        if action in ("DIRECT_INVITE_SENT", "DIRECT_INVITE_RECEIVED"):
            rows = (data or {}).get("invitations")
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                result = MarketplaceResult("db_error")
                result.message = "Máy chủ trả danh sách lời mời không hợp lệ."
                return result
            return MarketplaceResult("success", rows)
        return MarketplaceResult("success", data)


class RemoteMarketplaceAdapter(RemoteSessionAdapter):
    def _result(self, action: str, payload: dict[str, Any] | None = None):
        from server.services.marketplace_service import MarketplaceResult
        data, error = self._send(action, payload)
        if error:
            result = MarketplaceResult("not_found", {"error": error})
            result.message = error
            return result
        return MarketplaceResult("success", data)

    def list_positions(self):
        result = self._result("POSITION_LIST")
        if result.success:
            result.data = (result.data or {}).get("positions", [])
        return result

    def list_assessment_exams(self):
        result = self._result("EXAM_LIST_COMPANY")
        if result.success:
            result.data = [
                exam for exam in (result.data or {}).get("exams", [])
                if exam.get("is_published") in (True, 1)
            ]
        return result

    def invite_applicant_to_exam(self, application_id, exam_id):
        return self._result(
            "MARKETPLACE_INVITE_APPLICANT_TO_EXAM",
            {"application_id": application_id, "exam_id": exam_id},
        )

    def browse_jobs(self, search="", location=""):
        result = self._result("MARKETPLACE_BROWSE_JOBS", {"search": search, "location": location})
        if result.success:
            result.data = (result.data or {}).get("jobs", [])
        return result

    def apply(self, job_id, cover_letter="", *, share_documents=False):
        return self._result("MARKETPLACE_APPLY", {"job_id": job_id, "cover_letter": cover_letter, "share_documents": share_documents})

    def list_profile_documents(self):
        return self._result("PROFILE_DOCUMENT_LIST")

    def application_detail(self, application_id):
        return self._result("MARKETPLACE_APPLICATION_DETAIL", {"application_id": application_id})

    def save_screening_note(self, application_id, note):
        return self._result("MARKETPLACE_SCREENING_NOTE", {"application_id": application_id, "note": note})

    def application_document(self, application_id, kind):
        return self._result("MARKETPLACE_APPLICATION_DOWNLOAD", {"application_id": application_id, "kind": kind})

    def share_application_documents(self, application_id, share):
        return self._result("MARKETPLACE_SHARE_DOCUMENTS", {"application_id": application_id, "share": share})

    def my_applications(self):
        result = self._result("MARKETPLACE_MY_APPLICATIONS")
        if result.success:
            result.data = (result.data or {}).get("applications", [])
        return result

    def saved_jobs(self):
        result = self._result("MARKETPLACE_SAVED_JOBS")
        if result.success:
            result.data = (result.data or {}).get("jobs", [])
        return result

    def save_job(self, job_id):
        return self._result("MARKETPLACE_SAVE_JOB", {"job_id": job_id})

    def unsave_job(self, job_id):
        return self._result("MARKETPLACE_UNSAVE_JOB", {"job_id": job_id})

    def withdraw(self, application_id):
        return self._result("MARKETPLACE_WITHDRAW", {"application_id": application_id})

    def applicants(self, job_id):
        result = self._result("MARKETPLACE_APPLICANTS", {"job_id": job_id})
        if result.success:
            result.data = (result.data or {}).get("applications", [])
        return result

    def update_application_status(self, application_id, status):
        return self._result(
            "MARKETPLACE_UPDATE_APPLICATION_STATUS",
            {"application_id": application_id, "status": status},
        )

    def get_discoverable(self):
        result = self._result("MARKETPLACE_GET_DISCOVERABLE")
        if result.success:
            result.data = bool((result.data or {}).get("discoverable", False))
        return result

    def set_discoverable(self, visible):
        return self._result("MARKETPLACE_SET_DISCOVERABLE", {"visible": visible})

    def discover_candidates(self, search=""):
        result = self._result("MARKETPLACE_DISCOVER_CANDIDATES", {"search": search})
        if result.success:
            result.data = (result.data or {}).get("candidates", [])
        return result

    def respond_to_offer(self, application_id, accepted):
        return self._result(
            "MARKETPLACE_RESPOND_OFFER",
            {"application_id": application_id, "accepted": accepted},
        )

    def list_interview_experts(self):
        result = self._result("MARKETPLACE_INTERVIEW_EXPERTS")
        if result.success:
            result.data = (result.data or {}).get("experts", [])
        return result

    def schedule_application_interview(
        self,
        application_id,
        title,
        scheduled_at,
        description="",
        duration_min=60,
        meeting_url=None,
        expert_ids=(),
    ):
        return self._result(
            "MARKETPLACE_SCHEDULE_APPLICATION_INTERVIEW",
            {
                "application_id": application_id,
                "title": title,
                "scheduled_at": scheduled_at,
                "description": description,
                "duration_min": duration_min,
                "meeting_url": meeting_url,
                "expert_ids": list(expert_ids),
            },
        )

    def decide_after_interview(self, application_id, decision, note=""):
        return self._result(
            "MARKETPLACE_DECIDE_AFTER_INTERVIEW",
            {"application_id": application_id, "decision": decision, "note": note},
        )


class RemoteExpertSearchAdapter(RemoteSessionAdapter):
    def search(self, specialization="", availability=None, min_rate=None, max_rate=None, verified_only=False):
        from app.services.expert_search_service import SearchResult, ExpertSearchResult
        data, error = self._send(
            "EXPERT_SEARCH",
            {
                "specialization": specialization,
                "availability": availability,
                "min_rate": min_rate,
                "max_rate": max_rate,
                "verified_only": verified_only,
            },
        )
        if error:
            return SearchResult("db_error")
        experts = tuple(
            ExpertSearchResult(
                profile_id=int(row["id"]),
                title=str(row.get("title") or ""),
                specialization=str(row.get("specialization") or ""),
                availability=str(row.get("availability") or ""),
                hourly_rate=row.get("hourly_rate"),
                is_verified=bool(row.get("is_verified", False)),
            )
            for row in (data or {}).get("experts", [])
        )
        return SearchResult("success", list(experts))


class RemoteContractAdapter(RemoteSessionAdapter):
    def list_my_contracts(self, status_filter=None):
        from app.services.contract_service import ContractResult
        from types import SimpleNamespace
        data, error = self._send("CONTRACT_LIST", {"status": status_filter})
        if error:
            return ContractResult("db_error")
        contracts = [
            SimpleNamespace(
                id=int(row["id"]),
                company_id=int(row["company_id"]),
                expert_id=int(row["expert_id"]),
                contract_code=str(row.get("contract_code") or ""),
                status=str(row.get("status") or ""),
                start_date=str(row.get("start_date") or ""),
                end_date=row.get("end_date"),
                notes=row.get("notes"),
                rejection_reason=row.get("rejection_reason"),
                terminated_reason=row.get("terminated_reason"),
                created_at=str(row.get("created_at") or ""),
                company_name=row.get("company_name"),
                expert_title=row.get("expert_title"),
                is_active=str(row.get("status") or "") == "active",
                is_terminal=str(row.get("status") or "") in ("rejected","completed","terminated","cancelled"),
            )
            for row in (data or {}).get("contracts", [])
        ]
        return ContractResult("success", contracts=contracts)

    def invite_expert(self, expert_profile_id, notes="", end_date=""):
        from app.services.contract_service import ContractResult
        data, error = self._send(
            "CONTRACT_INVITE",
            {"expert_profile_id": expert_profile_id, "notes": notes, "end_date": end_date},
        )
        return ContractResult("db_error") if error else ContractResult("success")

    def accept_contract(self, contract_id):
        from app.services.contract_service import ContractResult
        data, error = self._send("CONTRACT_ACCEPT", {"contract_id": contract_id})
        return ContractResult("db_error") if error else ContractResult("success")

    def reject_contract(self, contract_id, reason=""):
        from app.services.contract_service import ContractResult
        data, error = self._send("CONTRACT_REJECT", {"contract_id": contract_id, "reason": reason})
        return ContractResult("db_error") if error else ContractResult("success")

    def cancel_pending_contract(self, contract_id):
        from app.services.contract_service import ContractResult
        data, error = self._send("CONTRACT_CANCEL", {"contract_id": contract_id})
        return ContractResult("db_error") if error else ContractResult("success")

    def complete_contract(self, contract_id):
        from app.services.contract_service import ContractResult
        data, error = self._send("CONTRACT_COMPLETE", {"contract_id": contract_id})
        return ContractResult("db_error") if error else ContractResult("success")

    def terminate_contract(self, contract_id, reason=""):
        from app.services.contract_service import ContractResult
        data, error = self._send(
            "CONTRACT_TERMINATE",
            {"contract_id": contract_id, "reason": reason},
        )
        return ContractResult("db_error") if error else ContractResult("success")


class RemoteTaskAdapter(RemoteSessionAdapter):
    def list_my_tasks(self, status_filter=None, contract_id=None):
        from app.services.task_service import TaskResult
        from types import SimpleNamespace
        data, error = self._send(
            "TASK_LIST",
            {"status": status_filter, "contract_id": contract_id},
        )
        if error:
            return TaskResult("db_error")
        tasks = [
            SimpleNamespace(
                id=int(row["id"]),
                company_id=int(row["company_id"]),
                expert_id=int(row["expert_id"]),
                contract_id=row.get("contract_id"),
                title=str(row.get("title") or ""),
                description=row.get("description"),
                task_type=str(row.get("task_type") or ""),
                status=str(row.get("status") or ""),
                priority=str(row.get("priority") or ""),
                assigned_at=str(row.get("assigned_at") or row.get("created_at") or ""),
                due_at=row.get("due_at"),
                completed_at=row.get("completed_at"),
                exam_session_id=row.get("exam_session_id"),
                interview_id=row.get("interview_id"),
                company_name=row.get("company_name"),
                expert_title=row.get("expert_title"),
            )
            for row in (data or {}).get("tasks", [])
        ]
        return TaskResult("success", tasks=tasks)

    def create_task(self, contract_id, title, task_type, description="", priority="normal", due_at="", exam_session_id=None, interview_id=None):
        from app.services.task_service import TaskResult
        data, error = self._send(
            "TASK_CREATE",
            {
                "contract_id": contract_id,
                "title": title,
                "task_type": task_type,
                "description": description,
                "priority": priority,
                "due_at": due_at,
                "exam_session_id": exam_session_id,
                "interview_id": interview_id,
            },
        )
        return TaskResult("db_error") if error else TaskResult("success")

    def start_task(self, task_id):
        from app.services.task_service import TaskResult
        data, error = self._send("TASK_START", {"task_id": task_id})
        return TaskResult("db_error") if error else TaskResult("success")

    def complete_task(self, task_id):
        from app.services.task_service import TaskResult
        data, error = self._send("TASK_COMPLETE", {"task_id": task_id})
        return TaskResult("db_error") if error else TaskResult("success")

    def cancel_task(self, task_id):
        from app.services.task_service import TaskResult
        data, error = self._send("TASK_CANCEL", {"task_id": task_id})
        return TaskResult("db_error") if error else TaskResult("success")


class RemoteCandidateSpecializedAdapter(RemoteSessionAdapter):
    def list_assignments(self):
        from client.views.extended_workflow_contracts import (
            CandidateSpecializedAssessment,
            WorkflowListResult,
        )
        data, error = self._send("MANUAL_LIST_ASSIGNMENTS")
        if error:
            return WorkflowListResult(False, message=error)
        items = tuple(
            CandidateSpecializedAssessment(
                id=int(row["id"]),
                title=str(row.get("title") or ""),
                kind=str(row.get("kind") or "essay"),
                prompt=str(row.get("prompt") or ""),
                status=str(row.get("status") or ""),
                duration_minutes=int(row.get("duration_minutes") or 0),
                supported_languages=tuple(row.get("supported_languages") or ()),
            )
            for row in (data or {}).get("assignments", [])
        )
        return WorkflowListResult(True, items)

    def save_answer(self, assignment_id, answer, language):
        from client.views.extended_workflow_contracts import WorkflowActionResult
        data, error = self._send(
            "MANUAL_SAVE_RESPONSE",
            {
                "session_id": assignment_id,
                "question_id": assignment_id,
                "answer_text": answer if language == "" else None,
                "answer_code": answer if language else None,
                "programming_language": language or None,
            },
        )
        return WorkflowActionResult(False, error) if error else WorkflowActionResult(True, (data or {}).get("message", ""))

    def submit_answer(self, assignment_id, answer, language):
        from client.views.extended_workflow_contracts import WorkflowActionResult
        saved_error = self.save_answer(assignment_id, answer, language)
        if not saved_error.success:
            return saved_error
        data, error = self._send("MANUAL_SUBMIT", {"session_id": assignment_id})
        return WorkflowActionResult(False, error) if error else WorkflowActionResult(True, (data or {}).get("message", ""))

    def get_result(self, assignment_id):
        from client.views.extended_workflow_contracts import CandidatePublishedResult
        data, error = self._send("MANUAL_RESULT", {"session_id": assignment_id})
        if error:
            return CandidatePublishedResult(False, message=error)
        raw = (data or {}).get("result") or {}
        return CandidatePublishedResult(
            True,
            released=bool(raw.get("released")),
            score=raw.get("score"),
            max_score=raw.get("max_score"),
            feedback=str(raw.get("feedback") or ""),
        )


class RemoteManualGradingAdapter(RemoteSessionAdapter):
    # Mixed exams publish automatically after the final manual grade.
    can_release = False

    def list_submissions_for_grading(self):
        from client.views.extended_workflow_contracts import (
            PendingGradingSubmission,
            WorkflowListResult,
        )
        data, error = self._send("MANUAL_LIST_GRADING")
        if error:
            return WorkflowListResult(False, message=error)
        items = tuple(
            PendingGradingSubmission(
                id=int(row["id"]),
                candidate_name=str(row.get("candidate_name") or ""),
                assessment_title=str(row.get("assessment_title") or ""),
                kind=str(row.get("kind") or "essay"),
                prompt=str(row.get("prompt") or ""),
                submitted_answer=str(row.get("submitted_answer") or ""),
                status=str(row.get("status") or ""),
                max_score=float(row.get("max_score") or 0),
                language=str(row.get("language") or ""),
                feedback=str(row.get("feedback") or ""),
                score=row.get("score"),
            )
            for row in (data or {}).get("submissions", [])
        )
        return WorkflowListResult(True, items)

    def save_grade(self, submission_id, score, feedback):
        from client.views.extended_workflow_contracts import WorkflowActionResult
        data, error = self._send(
            "MANUAL_SAVE_GRADE",
            {"submission_id": submission_id, "score": score, "feedback": feedback},
        )
        return WorkflowActionResult(False, error) if error else WorkflowActionResult(True, (data or {}).get("message", ""))

    def release_result(self, submission_id):
        from client.views.extended_workflow_contracts import WorkflowActionResult
        data, error = self._send("MANUAL_RELEASE", {"submission_id": submission_id})
        return WorkflowActionResult(False, error) if error else WorkflowActionResult(True, (data or {}).get("message", ""))


class RemoteExamMonitorAdapter(RemoteSessionAdapter):
    def get_active_session(self, session_id=None):
        from client.views.extended_workflow_contracts import ActiveExamSession
        data, error = self._send("MONITOR_GET_ACTIVE", {"session_id": session_id})
        if error:
            return None
        raw = (data or {}).get("session")
        if not raw:
            return None
        return ActiveExamSession(
            id=int(raw["id"]),
            title=str(raw.get("title") or ""),
            status=str(raw.get("status") or ""),
            remaining_seconds=int(raw.get("remaining_seconds") or 0),
        )

    def start_monitoring(self, session_id):
        from client.views.extended_workflow_contracts import WorkflowActionResult
        data, error = self._send(
            "MONITOR_START",
            {"session_id": session_id, "consent_for_evidence": True},
        )
        return WorkflowActionResult(False, error) if error else WorkflowActionResult(True, (data or {}).get("message", ""))

    def record_focus_lost(self, session_id):
        return self._record_event(session_id, "focus_lost")

    def record_camera_unavailable(self, session_id):
        return self._record_event(session_id, "camera_disconnected")

    def record_timeout(self, session_id):
        return self._record_event(session_id, "timeout")

    def _record_event(self, session_id, event_type):
        from client.views.extended_workflow_contracts import WorkflowActionResult
        data, error = self._send(
            "MONITOR_RECORD_EVENT",
            {"session_id": session_id, "event_type": event_type, "details": {}},
        )
        return WorkflowActionResult(False, error) if error else WorkflowActionResult(True, (data or {}).get("message", ""))

    def stop_monitoring(self, session_id):
        from client.views.extended_workflow_contracts import WorkflowActionResult
        data, error = self._send("MONITOR_STOP", {"session_id": session_id})
        return WorkflowActionResult(False, error) if error else WorkflowActionResult(True, (data or {}).get("message", ""))


class RemoteInterviewAdapter(RemoteSessionAdapter):
    def list_scheduling_options(self):
        from types import SimpleNamespace
        candidates, _ = self._send("EXAM_LIST_CANDIDATES", {"search": ""})
        experts, _ = self._send("MARKETPLACE_INTERVIEW_EXPERTS")
        return SimpleNamespace(
            candidates=tuple({**row, "label": row["full_name"]} for row in (candidates or {}).get("candidates", [])),
            experts=tuple({**row, "label": row["full_name"]} for row in (experts or {}).get("experts", [])),
        )

    def list_interviews(self):
        from client.views.extended_workflow_contracts import InterviewEntry, WorkflowListResult
        data, error = self._send("LIST_MY_INTERVIEWS")
        if error:
            return WorkflowListResult(False, message=error)
        entries = tuple(
            InterviewEntry(
                id=int(row["id"]),
                title=str(row.get("title") or ""),
                candidate_name=str(row.get("candidate_name") or ""),
                scheduled_at=str(row.get("scheduled_at") or ""),
                status=str(row.get("status") or ""),
                meeting_url=str(row.get("meeting_url") or ""),
                evaluation_notes="",
            )
            for row in (data or {}).get("interviews", [])
        )
        return WorkflowListResult(True, entries)

    def schedule_interview(self, candidate_id, title, scheduled_at, expert_ids=()):
        from client.views.extended_workflow_contracts import WorkflowActionResult
        data, error = self._send(
            "SCHEDULE_INTERVIEW",
            {
                "candidate_id": candidate_id,
                "title": title,
                "scheduled_at": scheduled_at,
                "expert_ids": list(expert_ids),
            },
        )
        return (
            WorkflowActionResult(False, error)
            if error
            else WorkflowActionResult(True, (data or {}).get("message", ""))
        )

    def list_interview_evaluations(self, interview_id):
        data, error = self._send("INTERVIEW_DETAIL", {"interview_id": interview_id})
        if error:
            return RemoteResult(False, message=error)
        return RemoteResult(True, data=(data or {}).get("evaluations", []))

    def save_evaluation(self, interview_id, notes, technical_score=3, communication_score=3, problem_solving_score=3, overall_rating=3):
        from client.views.extended_workflow_contracts import WorkflowActionResult
        data, error = self._send(
            "SUBMIT_INTERVIEW_EVALUATION",
            {
                "interview_id": interview_id,
                "feedback": notes,
                "technical_score": technical_score,
                "communication_score": communication_score,
                "problem_solving_score": problem_solving_score,
                "overall_rating": overall_rating,
            },
        )
        return (
            WorkflowActionResult(False, error)
            if error
            else WorkflowActionResult(True, (data or {}).get("message", ""))
        )

    def update_status(self, interview_id, status):
        from client.views.extended_workflow_contracts import WorkflowActionResult
        data, error = self._send(
            "UPDATE_INTERVIEW_STATUS",
            {"interview_id": interview_id, "status": status},
        )
        return (
            WorkflowActionResult(False, error)
            if error
            else WorkflowActionResult(True, (data or {}).get("message", ""))
        )


class RemoteCertificateAdapter(RemoteSessionAdapter):
    def list_eligible(self):
        return self._send("CERTIFICATE_ELIGIBLE")


    def get_permissions(self):
        from client.views.extended_workflow_contracts import CertificatePermissions
        role = DesktopTcpSession.instance().get_user().get("role")
        return CertificatePermissions(
            can_issue=role == "admin",
            can_verify=True,
        )

    def list_certificates(self):
        from client.views.extended_workflow_contracts import CertificateEntry, WorkflowListResult
        data, error = self._send("CERTIFICATE_LIST")
        if error:
            return WorkflowListResult(False, message=error)
        entries = tuple(
            CertificateEntry(
                id=int(row["id"]),
                cert_code=str(row.get("cert_code") or ""),
                subject_name=str(row.get("subject_name") or ""),
                skill_name=str(row.get("skill_name") or ""),
                status=str(row.get("status") or ""),
                issued_at=str(row.get("issued_at") or ""),
                expires_at=str(row.get("expires_at") or ""),
                score=row.get("score"),
            )
            for row in (data or {}).get("certificates", [])
        )
        return WorkflowListResult(True, entries)

    def issue_certificate(self, user_id, skill_id, score=None):
        from client.views.extended_workflow_contracts import WorkflowActionResult
        data, error = self._send(
            "CERTIFICATE_ISSUE",
            {"user_id": user_id, "skill_id": skill_id, "score": score},
        )
        return WorkflowActionResult(False, error) if error else WorkflowActionResult(True, (data or {}).get("message", ""))

    def verify_certificate(self, cert_code):
        from client.views.extended_workflow_contracts import (
            CertificateEntry,
            CertificateVerification,
        )
        data, error = self._send("CERTIFICATE_VERIFY", {"cert_code": cert_code})
        if error:
            return CertificateVerification(False)
        row = (data or {}).get("certificate") or {}
        entry = CertificateEntry(
            id=int(row.get("id", 0)),
            cert_code=str(row.get("cert_code") or cert_code),
            subject_name=str(row.get("subject_name") or ""),
            skill_name=str(row.get("skill_name") or ""),
            status=str(row.get("status") or ""),
            issued_at=str(row.get("issued_at") or ""),
            expires_at=str(row.get("expires_at") or ""),
            score=row.get("score"),
        )
        return CertificateVerification(True, entry)

    def revoke_certificate(self, certificate_id, reason=""):
        from client.views.extended_workflow_contracts import WorkflowActionResult
        data, error = self._send(
            "CERTIFICATE_REVOKE_BY_ID",
            {"certificate_id": certificate_id, "reason": reason},
        )
        return WorkflowActionResult(False, error) if error else WorkflowActionResult(True, (data or {}).get("message", ""))


def create_remote_supplementary_controllers():
    from client.views.extended_workflow_contracts import (
        CertificateController,
        ExamMonitorController,
        InterviewController,
        ManualGradingController,
        CandidateSpecializedAssessmentController,
    )
    return (
        RemoteCandidateSpecializedAdapter(),
        RemoteManualGradingAdapter(),
        RemoteExamMonitorAdapter(),
        RemoteInterviewAdapter(),
        RemoteCertificateAdapter(),
    )


