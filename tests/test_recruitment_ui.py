import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

from client.views.candidate_assessment_screen import CandidateAssessmentScreen
from client.views.company_recruitment_screen import CompanyRecruitmentScreen
from client.views.recruitment_contracts import (
    ActionResult,
    Assessment,
    AssessmentResultRow,
    Candidate,
    CandidateInvitation,
    CandidateResult,
    CandidateResultResponse,
    ExamDetails,
    ExamLoadResult,
    ExamOption,
    ExamQuestion,
    ListResult,
    Position,
    QuestionDraft,
    QuestionAuthor,
    SubmitResult,
)


@pytest.fixture
def qt_app():
    return QApplication.instance() or QApplication([])


class CompanyRecruitmentMock:
    def __init__(self):
        self.positions = [
            Position(
                3,
                "Python Developer",
                "Hanoi",
                "published",
                "API role",
                "Python",
            )
        ]
        self.assessments = [Assessment(5, "Python Basics", 30, 2)]
        self.candidates = [Candidate(8, "Candidate QA", "candidate@example.test")]
        self.question_authors = [
            QuestionAuthor(77, "Expert QA", "expert@example.test")
        ]
        self.results = [
            AssessmentResultRow(
                "Candidate QA",
                "Python Developer",
                "Python Basics",
                8,
                10,
                "graded",
                "2026-11-23 10:00",
                exam_id=5,
                invitation_id=41,
            )
        ]
        self.created_positions = []
        self.updated_positions = []
        self.created_assessments = []
        self.invitations = []
        self.released_exams = []

    def list_positions(self):
        return ListResult(True, tuple(self.positions))

    def create_position(
        self, title, description, requirements, location, status
    ):
        self.created_positions.append(
            (title, description, requirements, location, status)
        )
        return ActionResult(True)

    def update_position(
        self, position_id, title, description, requirements, location, status
    ):
        self.updated_positions.append(
            (position_id, title, description, requirements, location, status)
        )
        return ActionResult(True)

    def list_assessments(self):
        return ListResult(True, tuple(self.assessments))

    def list_contracted_experts(self):
        return ListResult(True, tuple(self.question_authors))

    def create_assessment(
        self, title, description, duration_minutes, questions, *, expert_id
    ):
        self.created_assessments.append(
            (title, description, duration_minutes, questions, expert_id)
        )
        return ActionResult(True)

    def list_candidates(self, search=""):
        candidates = tuple(
            candidate
            for candidate in self.candidates
            if search.casefold() in candidate.full_name.casefold()
            or search.casefold() in candidate.email.casefold()
        )
        return ListResult(True, candidates)

    def send_invitation(self, position_id, assessment_id, candidate_id):
        self.invitations.append((position_id, assessment_id, candidate_id))
        return ActionResult(True)

    def list_results(self):
        return ListResult(True, tuple(self.results))

    def release_results(self, exam_id):
        self.released_exams.append(exam_id)
        return ActionResult(True)


class CandidateAssessmentMock:
    def __init__(self):
        self.invitations = [
            CandidateInvitation(
                41,
                "SkillProof Co.",
                "Python Developer",
                "Python Basics",
                30,
                "scheduled",
            )
        ]
        self.exam = ExamDetails(
            41,
            "Python Basics",
            30,
            (
                ExamQuestion(
                    11,
                    "Which type is immutable?",
                    (
                        ExamOption(101, "list"),
                        ExamOption(102, "tuple"),
                    ),
                ),
                ExamQuestion(
                    12,
                    "Which keyword defines a function?",
                    (
                        ExamOption(103, "func"),
                        ExamOption(104, "def"),
                    ),
                ),
            ),
        )
        self.saved_answers = []
        self.submit_calls = []
        self.fail_invitation_refresh = False
        self.exam_response = ExamLoadResult(True, self.exam)
        self.submit_response = SubmitResult(
            True,
            CandidateResult(41, 8, 10, "completed", "2026-11-23 10:00"),
        )

    def list_invitations(self):
        if self.fail_invitation_refresh:
            return ListResult(False, message="Invitation refresh failed")
        return ListResult(True, tuple(self.invitations))

    def get_exam(self, invitation_id):
        assert invitation_id == 41
        return self.exam_response

    def save_answer(self, invitation_id, question_id, option_id):
        self.saved_answers.append((invitation_id, question_id, option_id))
        return ActionResult(True)

    def submit_exam(self, invitation_id):
        self.submit_calls.append(invitation_id)
        return self.submit_response

    def get_result(self, invitation_id):
        return CandidateResultResponse(
            True,
            CandidateResult(invitation_id, 8, 10, "completed"),
        )


def _button(widget, label):
    return next(
        button
        for button in widget.findChildren(QPushButton)
        if button.text().strip().endswith(label)
    )


def test_company_recruitment_views_validate_and_call_controller(qt_app):
    controller = CompanyRecruitmentMock()
    screen = CompanyRecruitmentScreen(controller)

    assert screen._positions_table.rowCount() == 1
    assert screen._assessments_table.rowCount() == 1
    assert screen._results_table.rowCount() == 1

    screen._positions_table.selectRow(0)
    assert screen._position_edit.isEnabled()
    screen._position_edit.click()
    screen._position_title.setText("Senior Python Developer")
    screen._position_save.click()
    assert controller.updated_positions == [
        (3, "Senior Python Developer", "API role", "Python", "Hanoi", "published")
    ]

    screen._position_title.setText("")
    screen._position_save.click()
    assert "bắt buộc" in screen._status.text()
    assert len(controller.created_positions) == 0
    screen._position_title.setText("Data Analyst")
    screen._position_location.setText("Remote")
    screen._position_description.setPlainText("Analytics role")
    screen._position_requirements.setPlainText("SQL")
    screen._position_status.setCurrentIndex(
        screen._position_status.findData("published")
    )
    screen._position_save.click()
    assert controller.created_positions == [
        ("Data Analyst", "Analytics role", "SQL", "Remote", "published")
    ]

    screen._question_prompt.setText("Which type is immutable?")
    screen._question_options[0].setText("list")
    screen._question_options[1].setText("tuple")
    screen._correct_option.setCurrentIndex(1)
    screen._question_add.click()
    assert screen._questions_table.rowCount() == 1
    screen._assessment_title.setText("Python Fundamentals")
    screen._assessment_create.click()
    assert controller.created_assessments == [
        (
            "Python Fundamentals",
            "",
            60,
            (QuestionDraft("Which type is immutable?", ("list", "tuple"), 1),),
            77,
        )
    ]

    screen._invite_position.setCurrentIndex(0)
    screen._invite_assessment.setCurrentIndex(0)
    screen._invite_candidate.setCurrentIndex(0)
    screen._send_invitation.click()
    assert controller.invitations == [(3, 5, 8)]
    assert screen._candidates_status.text() == "Đã tìm thấy 1 ứng viên."
    screen._results_table.selectRow(0)
    assert screen._results_release.isEnabled()
    screen._results_release.click()
    assert controller.released_exams == [5]
    screen.deleteLater()


def test_company_controller_errors_empty_and_unavailable_states(qt_app):
    unavailable = CompanyRecruitmentScreen()
    assert not unavailable._position_save.isEnabled()
    assert "chưa được cung cấp" in unavailable._status.text()

    class EmptyController(CompanyRecruitmentMock):
        def list_positions(self):
            return ListResult(True)

        def list_assessments(self):
            return ListResult(False, message="Assessment API unavailable")

        def list_candidates(self, search=""):
            return ListResult(True)

        def list_results(self):
            return ListResult(True)

    screen = CompanyRecruitmentScreen(EmptyController())
    assert screen._positions_table.rowCount() == 0
    assert screen._positions_status.text() == "Chưa có vị trí tuyển dụng."
    assert screen._assessments_status.text() == "Assessment API unavailable"
    assert screen._candidates_status.text() == "Không tìm thấy ứng viên."
    assert "Assessment API unavailable" in screen._status.text()
    screen.deleteLater()
    unavailable.deleteLater()


def test_company_cannot_create_exam_without_contracted_question_author(qt_app):
    class NoContractedExperts(CompanyRecruitmentMock):
        def list_contracted_experts(self):
            return ListResult(True)

    screen = CompanyRecruitmentScreen(NoContractedExperts())

    assert not screen._assessment_create.isEnabled()
    assert "Chưa có Expert" in screen._question_author_status.text()
    screen.deleteLater()


def test_candidate_saves_answers_confirms_and_prevents_duplicate_submission(
    qt_app, monkeypatch
):
    controller = CandidateAssessmentMock()
    screen = CandidateAssessmentScreen(controller)
    assert screen._invitations_table.rowCount() == 1
    screen._invitations_table.selectRow(0)
    screen._start_exam_button.click()
    assert screen._tabs.currentWidget() is screen._exam_tab
    assert screen._question_counter.text() == "Câu 1 / 2"

    screen._save_answer_button.click()
    assert "Chọn một đáp án" in screen._status.text()
    assert controller.saved_answers == []
    screen._option_buttons[102].click()
    screen._save_answer_button.click()
    assert controller.saved_answers == [(41, 11, 102)]
    assert screen._progress_label.text() == "Đã lưu 1 / 2 đáp án"

    screen._next_question.click()
    assert screen._question_counter.text() == "Câu 2 / 2"
    screen._previous_question.click()
    assert screen._question_counter.text() == "Câu 1 / 2"

    screen._option_buttons[101].click()
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    screen._submit_exam_button.click()
    assert controller.submit_calls == []
    assert "Lưu các đáp án" in screen._status.text()
    screen._option_buttons[102].click()

    controller.fail_invitation_refresh = True
    answers = iter(
        (
            QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
    )
    monkeypatch.setattr(
        QMessageBox, "question", lambda *args, **kwargs: next(answers)
    )
    screen._submit_exam_button.click()
    assert controller.submit_calls == []
    assert not screen._submitted

    screen._submit_exam_button.click()
    assert controller.submit_calls == [41]
    assert screen._submitted
    assert not screen._submit_exam_button.isEnabled()
    assert screen._result_score.text() == "Điểm: 8 / 10"
    assert "Invitation refresh failed" in screen._status.text()
    screen._submit_exam()
    assert controller.submit_calls == [41]
    screen.deleteLater()


def test_candidate_submission_failure_can_retry_and_empty_inbox_is_visible(
    qt_app, monkeypatch
):
    controller = CandidateAssessmentMock()
    controller.submit_response = SubmitResult(False, message="Temporary failure")
    screen = CandidateAssessmentScreen(controller)
    screen._invitations_table.selectRow(0)
    screen._open_selected_exam()
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    screen._submit_exam()
    assert controller.submit_calls == [41]
    assert not screen._submitted
    assert screen._submit_exam_button.isEnabled()
    assert screen._status.text() == "Temporary failure"

    class EmptyController(CandidateAssessmentMock):
        def list_invitations(self):
            return ListResult(True)

    empty = CandidateAssessmentScreen(EmptyController())
    assert empty._invitations_table.rowCount() == 0
    assert empty._status.text() == "Bạn chưa có lời mời làm bài."
    screen.deleteLater()
    empty.deleteLater()


def test_candidate_exam_load_failure_clears_previous_exam_and_controls(qt_app):
    controller = CandidateAssessmentMock()
    screen = CandidateAssessmentScreen(controller)
    screen._invitations_table.selectRow(0)
    screen._open_selected_exam()
    assert screen._exam is not None

    controller.exam_response = ExamLoadResult(False, message="Exam unavailable")
    screen._open_selected_exam()
    assert screen._exam is None
    assert screen._active_invitation is None
    assert not screen._submit_exam_button.isEnabled()
    assert screen._status.text() == "Exam unavailable"
    screen.deleteLater()


def test_candidate_screen_without_controller_disables_exam_actions(qt_app):
    screen = CandidateAssessmentScreen()
    assert not screen._invitations_refresh.isEnabled()
    assert not screen._save_answer_button.isEnabled()
    assert not screen._submit_exam_button.isEnabled()
    assert "chưa được cung cấp" in screen._status.text()
    screen.deleteLater()


@pytest.mark.parametrize(
    ("role", "menu_label", "screen_attribute"),
    [
        ("company", "Tuyển dụng & đánh giá", "_company_recruitment"),
        ("candidate", "Lời mời làm bài", "_candidate_assessments"),
    ],
)
def test_main_window_routes_recruitment_views_by_role(
    fresh_db,
    tcp_login,
    qt_app,
    monkeypatch,
    role,
    menu_label,
    screen_attribute,
):
    import app.database.schema as schema
    from app.ui.main_window import MainWindow
    from app.utils.helpers import hash_password

    monkeypatch.setattr(schema, "is_first_run", lambda: False)
    email = f"{role}@recruitment.example.test"
    fresh_db.execute(
        "INSERT INTO users(username,email,password,full_name,role,is_active) "
        "VALUES(?,?,?,?,?,1)",
        (role, email, hash_password("RecruitmentPass1"), role.title(), role),
    )
    user = tcp_login(email, "RecruitmentPass1")

    company_controller = CompanyRecruitmentMock()
    candidate_controller = CandidateAssessmentMock()
    window = MainWindow(
        company_recruitment_controller=company_controller,
        candidate_assessment_controller=candidate_controller,
    )
    window._show_dashboard(user)
    _button(window._dashboard, menu_label).click()

    screen = getattr(window, screen_attribute)
    assert screen is not None
    assert window._stack.currentWidget() is screen
    assert screen._controller is (
        company_controller if role == "company" else candidate_controller
    )
    if role == "candidate":
        screen._submitted_invitation_ids.add(41)
        screen.on_back()
        _button(window._dashboard, menu_label).click()
        assert window._candidate_assessments is screen
        screen._invitations_table.selectRow(0)
        assert not screen._start_exam_button.isEnabled()
    window.close()


def test_main_window_uses_real_recruitment_adapters_by_default(
    fresh_db, tcp_login, qt_app, monkeypatch
):
    import app.database.schema as schema
    from app.integration.remote_adapters import (
        RemoteCandidateAssessmentAdapter,
        RemoteCompanyRecruitmentAdapter,
    )
    from app.ui.main_window import MainWindow
    from app.utils.helpers import hash_password

    monkeypatch.setattr(schema, "is_first_run", lambda: False)
    email = "default-company@recruitment.example.test"
    password = "RecruitmentPass1"
    fresh_db.execute(
        """
        INSERT INTO users(username,email,password,full_name,role,is_active)
        VALUES(?,?,?,?,?,1)
        """,
        ("default-company", email, hash_password(password), "Default Company", "company"),
    )
    user = tcp_login(email, password)

    window = MainWindow()
    assert isinstance(
        window._company_recruitment_controller, RemoteCompanyRecruitmentAdapter
    )
    assert isinstance(
        window._candidate_assessment_controller, RemoteCandidateAssessmentAdapter
    )
    window._show_dashboard(user)
    _button(window._dashboard, "Tuyển dụng & đánh giá").click()
    assert window._company_recruitment is not None
    assert window._company_recruitment._position_save.isEnabled()
    assert window._company_recruitment._positions_table.rowCount() == 0
    window.close()


def test_remote_recruitment_exam_flow(fresh_db, tcp_login):
    from app.integration.remote_adapters import (
        RemoteCandidateAssessmentAdapter, RemoteCompanyRecruitmentAdapter,
    )
    from app.utils.helpers import hash_password

    password = "RecruitmentPass1"
    ids = {}
    for role in ("company", "candidate", "expert"):
        email = f"{role}-exam-tcp@example.test"
        fresh_db.execute(
            "INSERT INTO users(username,email,password,full_name,role,is_active) VALUES(?,?,?,?,?,1)",
            (role + "-exam-tcp", email, hash_password(password), role.title(), role),
        )
        ids[role] = fresh_db.fetchone("SELECT id FROM users WHERE email=?", (email,))["id"]
    fresh_db.execute(
        "INSERT INTO candidate_profiles(user_id,is_discoverable) VALUES(?,1)", (ids["candidate"],)
    )
    fresh_db.execute(
        """INSERT INTO company_expert_contracts(company_id,expert_id,contract_code,status)
           VALUES(?,?,'CTR-EXAM-TCP','active')""", (ids["company"], ids["expert"])
    )
    tcp_login("company-exam-tcp@example.test", password)
    company = RemoteCompanyRecruitmentAdapter()
    candidates = company.list_candidates()
    assert candidates.success, candidates.message
    assert ids["candidate"] in [row.id for row in candidates.items]

    position = company.create_position("TCP job", "Demo", "Python", "Da Nang", "published")
    assert position.success, position.message
    position_id = company.list_positions().items[0].id
    question = QuestionDraft("2 + 2?", ("4", "5", "6", "7"), 0)
    assessment = company.create_assessment("TCP exam", "Demo", 30, (question,), expert_id=ids["expert"])
    assert assessment.success, assessment.message
    exam_id = company.list_assessments().items[0].id
    invited = company.send_invitation(position_id, exam_id, ids["candidate"])
    assert invited.success, invited.message

    tcp_login("candidate-exam-tcp@example.test", password)
    candidate = RemoteCandidateAssessmentAdapter()
    invitations = candidate.list_invitations()
    assert invitations.success, invitations.message
    invitation_id = invitations.items[0].id
    opened = candidate.get_exam(invitation_id)
    assert opened.success, opened.message
    q = opened.exam.questions[0]
    saved = candidate.save_answer(invitation_id, q.id, q.options[0].id)
    assert saved.success, saved.message
    submitted = candidate.submit_exam(invitation_id)
    assert submitted.success, submitted.message
    before = candidate.get_result(invitation_id)
    assert before.success and before.result.score is None

    tcp_login("company-exam-tcp@example.test", password)
    results = company.list_results()
    assert results.success, results.message
    assert len(results.items) == 1
    assert results.items[0].score == 10
    released = company.release_results(exam_id)
    assert released.success, released.message

    tcp_login("candidate-exam-tcp@example.test", password)
    after = candidate.get_result(invitation_id)
    assert after.success, after.message
    assert after.result.score == 10
    assert after.result.max_score == 10


def test_candidate_refresh_result_after_company_release(qt_app):
    controller = CandidateAssessmentMock()
    controller.invitations = [
        CandidateInvitation(41, "Company", "Python Developer", "Python Basics", 30, "completed")
    ]
    state = {"released": False}
    def get_result(invitation_id):
        return CandidateResultResponse(
            True, CandidateResult(
                invitation_id, 0 if state["released"] else None,
                10 if state["released"] else None,
                "released" if state["released"] else "completed"
            ),
        )
    controller.get_result = get_result
    screen = CandidateAssessmentScreen(controller)
    try:
        screen._invitations_table.selectRow(0)
        screen._view_result_button.click()
        assert screen._result_score.text() == "Chưa công bố điểm"
        state["released"] = True
        screen._result_refresh.click()
        assert screen._result_score.text() == "Điểm: 0 / 10"
        assert "Đã công bố" in screen._result_status.text()
    finally:
        screen.close()
        screen.deleteLater()



def test_remote_mixed_exam_expert_grading_and_auto_release(fresh_db, tcp_login):
    from app.integration.remote_adapters import (
        RemoteCandidateAssessmentAdapter, RemoteCompanyRecruitmentAdapter,
        RemoteManualGradingAdapter,
    )
    from app.utils.helpers import hash_password

    password = "MixedExamPass1"
    ids = {}
    roles = {"company": "company", "candidate": "candidate", "expert": "expert", "other": "expert"}
    for name, role in roles.items():
        email = f"{name}-mixed@example.test"
        fresh_db.execute(
            "INSERT INTO users(username,email,password,full_name,role,is_active) VALUES(?,?,?,?,?,1)",
            (name + "-mixed", email, hash_password(password), name.title(), role),
        )
        ids[name] = fresh_db.fetchone("SELECT id FROM users WHERE email=?", (email,))["id"]
    fresh_db.execute("INSERT INTO candidate_profiles(user_id,is_discoverable) VALUES(?,1)", (ids["candidate"],))
    for name in ("expert", "other"):
        fresh_db.execute(
            "INSERT INTO company_expert_contracts(company_id,expert_id,contract_code,status) VALUES(?,?,?,'active')",
            (ids["company"], ids[name], "MIXED-" + name),
        )
    tcp_login("company-mixed@example.test", password)
    company = RemoteCompanyRecruitmentAdapter()
    assert company.create_position("Mixed job", "Demo", "Python", "Da Nang", "published").success
    job_id = company.list_positions().items[0].id
    questions = (
        QuestionDraft("2+2?", ("4", "5"), 0, points=2),
        QuestionDraft("Explain a loop.", (), -1, "essay", 3),
        QuestionDraft("Print the input.", (), -1, "coding", 5, "5", "5"),
    )
    created = company.create_assessment("Mixed exam", "Three sections", 30, questions, expert_id=ids["expert"])
    assert created.success, created.message
    exam_id = company.list_assessments().items[0].id
    assert company.send_invitation(job_id, exam_id, ids["candidate"]).success

    tcp_login("candidate-mixed@example.test", password)
    candidate = RemoteCandidateAssessmentAdapter()
    invitation_id = candidate.list_invitations().items[0].id
    opened = candidate.get_exam(invitation_id)
    assert opened.success, opened.message
    mcq, essay, coding = opened.exam.questions
    assert [q.kind for q in opened.exam.questions] == ["multiple_choice", "essay", "coding"]
    assert coding.public_cases == (("5", "5"),)
    assert candidate.save_answer(invitation_id, mcq.id, mcq.options[0].id).success
    assert not candidate.submit_exam(invitation_id).success
    assert candidate.save_written_answer(invitation_id, essay.id, "Repeat an operation.").success
    assert not candidate.save_written_answer(invitation_id, coding.id, "print(input())", "invalid").success
    assert candidate.save_written_answer(invitation_id, coding.id, "print(input())", "python").success
    reopened = candidate.get_exam(invitation_id)
    assert reopened.success, reopened.message
    assert reopened.exam.questions[1].saved_answer == "Repeat an operation."
    assert reopened.exam.questions[2].saved_answer == "print(input())"
    assert candidate.submit_exam(invitation_id).success
    before = candidate.get_result(invitation_id)
    assert before.success and before.result.score is None and before.result.status == "grading"

    tcp_login("expert-mixed@example.test", password)
    grading = RemoteManualGradingAdapter()
    pending = grading.list_submissions_for_grading()
    assert pending.success, pending.message
    assert {item.kind for item in pending.items} == {"essay", "coding"}
    essay_row = next(row for row in pending.items if row.kind == "essay")
    coding_row = next(row for row in pending.items if row.kind == "coding")
    tcp_login("other-mixed@example.test", password)
    assert not grading.list_submissions_for_grading().items
    assert not grading.save_grade(essay_row.id, 3, "Not assigned").success
    tcp_login("expert-mixed@example.test", password)
    assert not grading.save_grade(essay_row.id, 4, "Invalid score").success
    assert grading.save_grade(essay_row.id, 0, "Needs detail").success
    tcp_login("candidate-mixed@example.test", password)
    assert candidate.get_result(invitation_id).result.score is None
    tcp_login("expert-mixed@example.test", password)
    assert grading.save_grade(coding_row.id, 5, "Correct").success
    tcp_login("candidate-mixed@example.test", password)
    after = candidate.get_result(invitation_id)
    assert after.success and after.result.status == "released"
    assert (after.result.score, after.result.max_score) == (7, 10)
    tcp_login("company-mixed@example.test", password)
    rows = company.list_results()
    assert rows.success and rows.items[0].status == "released"
    assert rows.items[0].score == 7
