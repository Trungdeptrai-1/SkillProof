"""Expert workspace for publishing reusable assessment questions."""
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QComboBox,
    QLabel, QPushButton, QPlainTextEdit, QLineEdit, QSpinBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QScrollArea)
from app.integration.remote_adapters import RemoteQuestionBankAdapter
from app.utils.styles import primary_button_style, secondary_button_style
from client.components.status_banner import StatusBanner

class QuestionBankScreen(QWidget):
    def __init__(self, on_back, parent=None):
        super().__init__(parent)
        self._controller = RemoteQuestionBankAdapter()
        outer = QVBoxLayout(self)
        bar = QHBoxLayout()
        title = QLabel("Ngân hàng câu hỏi")
        title.setStyleSheet("font-size:25px;font-weight:700;color:#123252")
        bar.addWidget(title)
        bar.addStretch()
        back = QPushButton("← Quay lại Dashboard")
        back.setStyleSheet(secondary_button_style())
        back.clicked.connect(on_back)
        bar.addWidget(back)
        outer.addLayout(bar)
        self.status = StatusBanner(self)
        outer.addWidget(self.status)
        toolbar = QHBoxLayout()
        self.skill = QComboBox()
        toolbar.addWidget(QLabel("Kỹ năng"))
        toolbar.addWidget(self.skill, 1)
        refresh = QPushButton("Tải lại")
        refresh.clicked.connect(self.refresh)
        toolbar.addWidget(refresh)
        self.sample = QPushButton("Thêm bộ mẫu Python (3 câu)")
        self.sample.setStyleSheet(primary_button_style())
        self.sample.clicked.connect(self.add_sample)
        toolbar.addWidget(self.sample)
        outer.addLayout(toolbar)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Câu hỏi", "Dạng câu hỏi", "Điểm"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        outer.addWidget(self.table, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        form = QFormLayout(body)
        self.prompt = QPlainTextEdit()
        self.prompt.setMaximumHeight(100)
        self.kind = QComboBox()
        for name, kind in (("Trắc nghiệm","multiple_choice"),("Tự luận","essay"),("Coding","coding")):
            self.kind.addItem(name,kind)
        self.points = QSpinBox()
        self.points.setRange(1,100)
        self.points.setValue(3)
        form.addRow("Nội dung câu hỏi",self.prompt)
        form.addRow("Dạng câu hỏi",self.kind)
        form.addRow("Điểm",self.points)
        self.options = [QLineEdit() for _ in range(4)]
        self.correct = QComboBox()
        for i, option in enumerate(self.options):
            form.addRow("Đáp án " + chr(65+i),option)
            self.correct.addItem(chr(65+i),i)
        form.addRow("Đáp án đúng",self.correct)
        self.sample_input = QLineEdit()
        self.sample_output = QLineEdit()
        form.addRow("Input mẫu (Python)",self.sample_input)
        form.addRow("Output mẫu",self.sample_output)
        self.add = QPushButton("Lưu câu hỏi vào ngân hàng")
        self.add.setStyleSheet(primary_button_style())
        self.add.clicked.connect(self.add_question)
        form.addRow(self.add)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        self.kind.currentIndexChanged.connect(self.change_kind)
        self.skill.currentIndexChanged.connect(self.refresh)
        self._form = form
        self.change_kind()
        data, error = self._controller.list_skills()
        if error:
            self.status.set_status(error, "error")
        else:
            self.skill.blockSignals(True)
            for item in (data or {}).get("skills",[]):
                self.skill.addItem(item["name"],item["id"])
            self.skill.blockSignals(False)
            python_index=next((i for i in range(self.skill.count()) if "python" in self.skill.itemText(i).casefold()),-1)
            if python_index >= 0:
                self.skill.setCurrentIndex(python_index)
            self.refresh()

    def change_kind(self, *_args):
        mcq=self.kind.currentData()=="multiple_choice"
        coding=self.kind.currentData()=="coding"
        for widget in [*self.options,self.correct]:
            widget.setVisible(mcq)
            label=self._form.labelForField(widget)
            if label: label.setVisible(mcq)
        for widget in [self.sample_input,self.sample_output]:
            widget.setVisible(coding)
            label=self._form.labelForField(widget)
            if label: label.setVisible(coding)

    def refresh(self, *_args):
        skill=self.skill.currentData()
        self.sample.setEnabled(skill is not None and "python" in self.skill.currentText().casefold())
        self.add.setEnabled(skill is not None)
        self.table.setRowCount(0)
        if skill is None: return
        data,error=self._controller.list_questions(skill)
        if error:
            self.status.set_status(error,"error")
            return
        rows=(data or {}).get("questions",[])
        self.table.setRowCount(len(rows))
        for i,row in enumerate(rows):
            for j,value in enumerate([row["title"],{"multiple_choice":"Trắc nghiệm","essay":"Tự luận","coding":"Coding"}[row["question_type"]],str(row["points"])]):
                item=QTableWidgetItem(value)
                item.setToolTip(value)
                self.table.setItem(i,j,item)
        self.status.set_status(f"Đã tải {len(rows)} câu hỏi.","success")

    def add_sample(self):
        data,error=self._controller.add_python_sample(self.skill.currentData())
        if not error: self.refresh()
        self.status.set_status(error or data["message"],"error" if error else "success")

    def add_question(self):
        kind=self.kind.currentData()
        payload={"skill_id":self.skill.currentData(),"prompt":self.prompt.toPlainText().strip(),"question_type":kind,"points":self.points.value()}
        if kind=="multiple_choice":
            options=[x.text().strip() for x in self.options]
            while options and not options[-1]: options.pop()
            payload.update(options=options,correct_option_index=self.correct.currentData())
        elif kind=="coding":
            payload.update(test_cases=[{"input":self.sample_input.text(),"expected_output":self.sample_output.text(),"is_hidden":False}],supported_languages=["python"])
        data,error=self._controller.add(payload)
        if not error:
            self.prompt.clear()
            for option in self.options: option.clear()
            self.sample_input.clear()
            self.sample_output.clear()
            self.refresh()
        self.status.set_status(error or data["message"],"error" if error else "success")
