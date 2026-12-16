"""LUNA-native Study Center page backed by the ported StudySuite."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTabWidget,
    QListWidget, QListWidgetItem, QTextEdit, QLineEdit, QComboBox,
    QFileDialog, QMessageBox, QInputDialog, QFormLayout, QSpinBox,
    QDialog, QDialogButtonBox, QScrollArea,
)

from .loky_study_suite import StudySuite, StudySuiteError
from .study_center import StudyCenter
from .loky_study_ingest import read_study_document



class QuizDialog(QDialog):
    """Interactive quiz runner; grading remains in StudySuite."""
    def __init__(self, quiz: dict, parent=None):
        super().__init__(parent)
        self.quiz = quiz
        self.controls = []
        self.setWindowTitle("اختبار — " + str(quiz.get("source_name", "مادة")))
        self.resize(760, 650)
        root = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        form = QFormLayout(body)
        for number, question in enumerate(quiz.get("questions", []), 1):
            qtype = question.get("type", "short_answer")
            prompt_text = f"{number}. {question.get('question', '')}"
            if qtype == "multi_select":
                prompt_text += "\nالاختيارات: " + " | ".join(
                    str(x) for x in question.get("options", [])
                ) + "\nاكتب حروف الاختيارات الصحيحة."
            elif qtype == "ordering":
                prompt_text += "\nالعناصر: " + " | ".join(
                    str(x) for x in question.get("display_order", question.get("items", []))
                )
            elif qtype == "matching":
                prompt_text += "\nالعناصر: " + " | ".join(str(x) for x in question.get("lefts", []))
                prompt_text += "\nالمقابلات: " + " | ".join(str(x) for x in question.get("rights", []))
            prompt = QLabel(prompt_text)
            prompt.setWordWrap(True)
            if qtype == "mcq":
                control = QComboBox()
                control.addItems([str(x) for x in question.get("options", [])])
                if not control.count():
                    control.addItem("لا توجد اختيارات")
            elif qtype == "true_false":
                control = QComboBox()
                control.addItems(["اختر الإجابة", "صح", "خطأ"])
            else:
                control = QLineEdit()
                if qtype == "multi_select":
                    control.setPlaceholderText("حروف الاختيارات مفصولة بفواصل، مثال: أ،ج")
                elif qtype in {"ordering", "matching"}:
                    control.setPlaceholderText("أدخل ترتيب/توصيل الأرقام مفصولة بفواصل (ابدأ من 1)، مثال: 1,3,2")
                else:
                    control.setPlaceholderText("اكتب إجابتك")
            form.addRow(prompt, control)
            self.controls.append((qtype, control))
        scroll.setWidget(body)
        root.addWidget(scroll, 1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def answers(self):
        result = []
        for qtype, control in self.controls:
            if qtype == "mcq":
                result.append(control.currentIndex())
            elif qtype == "true_false":
                if control.currentIndex() == 0:
                    raise ValueError("اختر صح أو خطأ لكل سؤال قبل التصحيح.")
                result.append(control.currentText())
            else:
                result.append(control.text().strip())
        return result


class StudyCenterWidget(QWidget):
    def __init__(self, project_dir: str | Path, llm=None, parent=None):
        super().__init__(parent)
        self.project_dir = project_dir
        self.llm = llm
        self.suite = None
        self.center = None
        self._loaded = False
        self._active_tutor_session = None
        self._active_quiz = None
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        header = QHBoxLayout()
        title = QLabel("مركز الدراسة")
        title.setObjectName("pageTitle")
        self.status = QLabel("مذاكرتك وموادك وتقدمك في مكان واحد")
        self.refresh_button = QPushButton("تحديث")
        self.refresh_button.clicked.connect(self.refresh_all)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.status)
        header.addWidget(self.refresh_button)
        root.addLayout(header)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self._build_overview()
        self._build_sources()
        self._build_tools()
        self._build_tutor()
        self._build_cards_exams()
        self._build_progress()

    def ensure_loaded(self):
        if self._loaded:
            return
        self.suite = StudySuite(self.project_dir, llm=self.llm)
        self.center = StudyCenter(self.suite)
        self._loaded = True
        self.refresh_all()

    def _build_overview(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.overview = QTextEdit()
        self.overview.setReadOnly(True)
        self.overview.setPlaceholderText("ملخص يومك الدراسي هيظهر هنا.")
        layout.addWidget(self.overview)
        self.next_action = QLabel("الخطوة التالية: استورد أول مادة دراسية.")
        self.next_action.setWordWrap(True)
        layout.addWidget(self.next_action)
        self.tabs.addTab(page, "نظرة عامة")

    def _build_sources(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        row = QHBoxLayout()
        self.subject = QLineEdit()
        self.subject.setPlaceholderText("المادة — مثال: الفيزياء")
        self.add_source_button = QPushButton("استيراد ملف")
        self.add_source_button.clicked.connect(self.import_source)
        self.remove_source_button = QPushButton("إزالة المصدر")
        self.remove_source_button.clicked.connect(self.remove_source)
        row.addWidget(self.subject, 1)
        row.addWidget(self.add_source_button)
        row.addWidget(self.remove_source_button)
        layout.addLayout(row)
        self.sources = QListWidget()
        self.sources.currentItemChanged.connect(self._source_changed)
        layout.addWidget(self.sources, 1)
        self.tabs.addTab(page, "المصادر")

    def _build_tools(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        row = QHBoxLayout()
        self.tool_source = QComboBox()
        row.addWidget(QLabel("المصدر"))
        row.addWidget(self.tool_source, 1)
        layout.addLayout(row)
        buttons = QHBoxLayout()
        actions = [
            ("ملخص", "summary"), ("دليل مذاكرة", "guide"),
            ("مصطلحات", "glossary"), ("قوانين", "formula"),
            ("خريطة ذهنية", "mindmap"), ("إنشاء بطاقات", "flashcards"),
        ]
        for label, action in actions:
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, name=action: self.run_study_tool(name))
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.tool_output = QTextEdit()
        self.tool_output.setReadOnly(True)
        layout.addWidget(self.tool_output, 1)
        self.tabs.addTab(page, "أدوات المذاكرة")

    def _build_tutor(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.tutor_question = QLineEdit()
        self.tutor_question.setPlaceholderText("اكتب سؤالًا أو مسألة تريد فهمها...")
        row = QHBoxLayout()
        self.tutor_start = QPushButton("ابدأ شرح")
        self.tutor_start.clicked.connect(self.start_tutor)
        row.addWidget(self.tutor_question, 1)
        row.addWidget(self.tutor_start)
        layout.addLayout(row)
        self.tutor_output = QTextEdit()
        self.tutor_output.setReadOnly(True)
        layout.addWidget(self.tutor_output, 1)
        answer_row = QHBoxLayout()
        self.tutor_answer_input = QLineEdit()
        self.tutor_answer_input.setPlaceholderText("اكتب محاولتك...")
        submit = QPushButton("إرسال الإجابة")
        submit.clicked.connect(self.submit_tutor_answer)
        hint = QPushButton("تلميح")
        hint.clicked.connect(self.show_tutor_hint)
        reveal = QPushButton("اكشف الحل")
        reveal.clicked.connect(self.reveal_tutor_answer)
        answer_row.addWidget(self.tutor_answer_input, 1)
        answer_row.addWidget(submit)
        answer_row.addWidget(hint)
        answer_row.addWidget(reveal)
        layout.addLayout(answer_row)
        self.tabs.addTab(page, "المعلّم")

    def _build_cards_exams(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        row = QHBoxLayout()
        self.card_source = QComboBox()
        self.card_source.addItem("كل المصادر", "")
        self.due_only = QComboBox()
        self.due_only.addItem("كل البطاقات", False)
        self.due_only.addItem("المستحقة فقط", True)
        refresh = QPushButton("عرض البطاقات")
        refresh.clicked.connect(self.refresh_cards)
        generate_quiz = QPushButton("إنشاء اختبار")
        generate_quiz.clicked.connect(self.create_quiz)
        row.addWidget(self.card_source, 1)
        row.addWidget(self.due_only)
        row.addWidget(refresh)
        row.addWidget(generate_quiz)
        layout.addLayout(row)
        self.cards = QListWidget()
        layout.addWidget(self.cards, 1)
        review_row = QHBoxLayout()
        for quality, label in ((0, "لم أتذكر"), (3, "صعب"), (4, "جيد"), (5, "سهل")):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, q=quality: self.review_selected_card(q))
            review_row.addWidget(button)
        layout.addLayout(review_row)
        self.quiz_output = QTextEdit()
        self.quiz_output.setReadOnly(True)
        self.quiz_output.setMaximumHeight(180)
        layout.addWidget(self.quiz_output)
        self.tabs.addTab(page, "البطاقات والاختبارات")

    def _build_progress(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.progress_output = QTextEdit()
        self.progress_output.setReadOnly(True)
        layout.addWidget(self.progress_output)
        self.tabs.addTab(page, "التقدم والإتقان")

    @staticmethod
    def _pretty(value):
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)

    def _selected_source_id(self):
        return str(self.tool_source.currentData() or "")

    def refresh_all(self):
        try:
            snapshot = self.center.snapshot()
            today = snapshot.get("today", {})
            next_action = self.center.next_action(snapshot)
            self.overview.setPlainText(self._pretty({
                "اليوم": today,
                "المواد": snapshot.get("courses", []),
                "الامتحانات": snapshot.get("exams", []),
                "المهام": snapshot.get("plans", []),
            }))
            self.next_action.setText(
                "الخطوة التالية: {} — {}".format(
                    next_action.get("command", ""), next_action.get("reason", "")
                )
            )
            self.progress_output.setPlainText(self._pretty({
                "خريطة الإتقان": snapshot.get("mastery_map", {}),
                "دفتر الأخطاء": snapshot.get("error_notebook", {}),
                "ملف المتعلم": snapshot.get("learner_profile", {}),
                "التقارير": snapshot.get("reports", []),
            }))
            self.status.setText("تم تحديث بيانات الدراسة المحلية")
        except Exception as exc:
            self.status.setText("بعض مؤشرات التقدم غير متاحة")
            self.overview.setPlainText("تعذر بناء الملخص الكامل: " + str(exc))
        self.refresh_sources()
        self.refresh_cards()

    def refresh_sources(self):
        current = self._selected_source_id() if hasattr(self, "tool_source") else ""
        self.sources.clear()
        self.tool_source.clear()
        self.card_source.clear()
        self.card_source.addItem("كل المصادر", "")
        try:
            for source in self.suite.list_sources():
                label = "{} — {}".format(source.get("subject") or "عام", source.get("name", "مصدر"))
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, source.get("id", ""))
                self.sources.addItem(item)
                self.tool_source.addItem(label, source.get("id", ""))
                self.card_source.addItem(label, source.get("id", ""))
            index = self.tool_source.findData(current)
            if index >= 0:
                self.tool_source.setCurrentIndex(index)
        except Exception as exc:
            self.status.setText("تعذر تحميل المصادر: " + str(exc)[:120])

    def import_source(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "اختيار مادة دراسية", str(Path.home()),
            "مواد الدراسة (*.pdf *.docx *.pptx *.xlsx *.xlsm *.xls *.txt *.md *.csv *.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff)"
        )
        if not filename:
            return
        try:
            text = read_study_document(filename)
            path = Path(filename)
            result = self.suite.import_source(
                path.name, text, path=str(path),
                subject=self.subject.text().strip() or "عام",
                source_type=path.suffix.lower().lstrip("."),
            )
            QMessageBox.information(self, "تم استيراد المادة", "تمت إضافة المادة وفهرستها محليًا.")
            self.refresh_all()
            self.tool_source.setCurrentIndex(max(0, self.tool_source.findData(result.get("id", ""))))
        except Exception as exc:
            QMessageBox.warning(self, "تعذر استيراد المادة", str(exc))

    def remove_source(self):
        item = self.sources.currentItem()
        if item is None:
            return
        source_id = str(item.data(Qt.ItemDataRole.UserRole) or "")
        answer = QMessageBox.question(
            self, "إزالة المصدر", "هل تريد إزالة هذا المصدر من مساحة الدراسة؟",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.suite.remove_source(source_id)
            self.refresh_all()
        except Exception as exc:
            QMessageBox.warning(self, "تعذر إزالة المصدر", str(exc))

    def _source_changed(self, current, previous):
        if current is not None:
            source_id = str(current.data(Qt.ItemDataRole.UserRole) or "")
            index = self.tool_source.findData(source_id)
            if index >= 0:
                self.tool_source.setCurrentIndex(index)

    def run_study_tool(self, action):
        source_id = self._selected_source_id()
        if not source_id:
            QMessageBox.information(self, "أدوات المذاكرة", "استورد مادة واخترها أولًا.")
            return
        try:
            if action == "summary":
                result = self.suite.summarize(source_id)
            elif action == "guide":
                result = self.suite.generate_study_guide(source_id)
            elif action == "glossary":
                result = self.suite.generate_glossary(source_id)
            elif action == "formula":
                result = self.suite.generate_formula_sheet(source_id)
            elif action == "mindmap":
                result = self.suite.generate_mind_map(source_id)
            elif action == "flashcards":
                result = self.suite.generate_flashcards(source_id)
            else:
                return
            self.tool_output.setPlainText(result if isinstance(result, str) else self._pretty(result))
            self.refresh_cards()
        except Exception as exc:
            QMessageBox.warning(self, "تعذر تنفيذ أداة الدراسة", str(exc))

    def start_tutor(self):
        question = self.tutor_question.text().strip()
        if not question:
            return
        try:
            result = self.suite.start_tutor_session(question, source_id=self._selected_source_id())
            self._active_tutor_session = result.get("id") or result.get("session_id")
            self.tutor_output.setPlainText(self._pretty(result))
        except Exception as exc:
            QMessageBox.warning(self, "المعلّم", str(exc))

    def submit_tutor_answer(self):
        answer = self.tutor_answer_input.text().strip()
        if not answer:
            return
        try:
            result = self.suite.tutor_answer(answer, self._active_tutor_session)
            self.tutor_output.append("\n" + self._pretty(result))
            self.tutor_answer_input.clear()
            self.refresh_all()
        except Exception as exc:
            QMessageBox.warning(self, "إجابة المعلّم", str(exc))

    def show_tutor_hint(self):
        try:
            result = self.suite.tutor_hint(self._active_tutor_session)
            self.tutor_output.append("\nتلميح:\n" + self._pretty(result))
        except Exception as exc:
            QMessageBox.warning(self, "تلميح", str(exc))

    def reveal_tutor_answer(self):
        answer = QMessageBox.question(
            self, "كشف الحل", "هل تريد كشف الحل؟ لن يُحتسب ذلك إتقانًا مستقلًا.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = self.suite.tutor_reveal(self._active_tutor_session)
            self.tutor_output.append("\nالحل المكشوف:\n" + self._pretty(result))
        except Exception as exc:
            QMessageBox.warning(self, "كشف الحل", str(exc))

    def refresh_cards(self):
        if not hasattr(self, "cards"):
            return
        self.cards.clear()
        try:
            source_id = str(self.card_source.currentData() or "")
            due_only = bool(self.due_only.currentData())
            rows = self.suite.list_flashcards(due_only=due_only, source_id=source_id or None)
            for card in rows[:250]:
                item = QListWidgetItem(
                    "{} — {}".format(card.get("question", ""), card.get("answer", ""))
                )
                item.setData(Qt.ItemDataRole.UserRole, card.get("id", ""))
                self.cards.addItem(item)
        except Exception as exc:
            self.status.setText("تعذر تحميل البطاقات: " + str(exc)[:100])

    def review_selected_card(self, quality):
        item = self.cards.currentItem()
        if item is None:
            return
        card_id = str(item.data(Qt.ItemDataRole.UserRole) or "")
        try:
            result = self.suite.review_flashcard(card_id, quality)
            self.quiz_output.setPlainText(self._pretty(result))
            self.refresh_cards()
            self.refresh_all()
        except Exception as exc:
            QMessageBox.warning(self, "مراجعة البطاقة", str(exc))

    def create_quiz(self):
        source_id = str(self.card_source.currentData() or self._selected_source_id())
        if not source_id:
            QMessageBox.information(self, "اختبار", "اختر مصدرًا أولًا.")
            return
        try:
            quiz = self.suite.generate_quiz(source_id, count=10, difficulty="متوسط")
            self._active_quiz = quiz
            dialog = QuizDialog(quiz, self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                result = self.suite.grade_quiz(quiz["id"], dialog.answers())
                self.quiz_output.setPlainText(self._pretty(result))
                self.refresh_all()
            else:
                self.quiz_output.setPlainText(
                    "تم إنشاء الاختبار ولم يتم تصحيحه. يمكنك إنشاء اختبار جديد لاحقًا."
                )
        except Exception as exc:
            QMessageBox.warning(self, "إنشاء الاختبار", str(exc))
