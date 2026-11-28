import sys
import webbrowser
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QSettings
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QApplication, QWidget, QMainWindow, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QStackedWidget, QFrame, QTableWidget,
    QTableWidgetItem, QHeaderView, QDialog, QLineEdit, QTextEdit,
    QComboBox, QMessageBox, QCheckBox, QScrollArea, QInputDialog, QFileDialog,
)

from control_tower.database import Database
from control_tower.services import ControlTowerService, contains_secret
from control_tower.git_foundation import GitFoundation
from control_tower.backup_schedule import backup_reminder_due
from control_tower.dependency_audit import DependencyAuditor
from control_tower.release_manager import ReleaseManager
from control_tower.quality_reporting import build_quality_report


DEFAULT_DB = Path.home() / ".luna_labs" / "control_tower.db"


class TowerTable(QTableWidget):
    def __init__(self, columns):
        super().__init__()
        self.setColumnCount(len(columns))
        self.setHorizontalHeaderLabels(columns)
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.verticalHeader().setVisible(False)

    def fill(self, rows, keys):
        self.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            for column_index, key in enumerate(keys):
                value = "" if row.get(key) is None else str(row.get(key))
                self.setItem(row_index, column_index, QTableWidgetItem(value))


class MetricCard(QFrame):
    def __init__(self, title, value):
        super().__init__()
        self.setObjectName("metricCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        title_label = QLabel(title)
        title_label.setObjectName("metricTitle")
        value_label = QLabel(str(value))
        value_label.setObjectName("metricValue")
        layout.addWidget(title_label)
        layout.addWidget(value_label)

    def set_value(self, value):
        for label in self.findChildren(QLabel):
            if label.objectName() == "metricValue":
                label.setText(str(value))


class ProjectDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("مشروع جديد")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        self.name = QLineEdit()
        self.name.setPlaceholderText("اسم المشروع")
        self.description = QTextEdit()
        self.description.setPlaceholderText("الوصف والأهداف")
        self.description.setMaximumHeight(130)
        self.priority = QComboBox()
        self.priority.addItems(["LOW", "MEDIUM", "HIGH", "CRITICAL"])
        layout.addWidget(QLabel("الاسم"))
        layout.addWidget(self.name)
        layout.addWidget(QLabel("الوصف"))
        layout.addWidget(self.description)
        layout.addWidget(QLabel("الأولوية"))
        layout.addWidget(self.priority)
        buttons = QHBoxLayout()
        save = QPushButton("حفظ")
        cancel = QPushButton("إلغاء")
        save.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(save)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)


class TaskDialog(QDialog):
    def __init__(self, projects, members, parent=None):
        super().__init__(parent)
        self.setWindowTitle("مهمة جديدة")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        self.project = QComboBox()
        for project in projects:
            self.project.addItem(project["name"], project["id"])
        self.title = QLineEdit()
        self.description = QTextEdit()
        self.description.setMaximumHeight(110)
        self.assignee = QComboBox()
        self.assignee.addItem("غير مسند", None)
        for member in members:
            self.assignee.addItem(member["name"], member["id"])
        self.priority = QComboBox()
        self.priority.addItems(["LOW", "MEDIUM", "HIGH", "CRITICAL"])
        self.acceptance = QTextEdit()
        self.acceptance.setMaximumHeight(90)
        layout.addWidget(QLabel("المشروع"))
        layout.addWidget(self.project)
        layout.addWidget(QLabel("عنوان المهمة"))
        layout.addWidget(self.title)
        layout.addWidget(QLabel("الوصف"))
        layout.addWidget(self.description)
        layout.addWidget(QLabel("مسؤول التنفيذ"))
        layout.addWidget(self.assignee)
        layout.addWidget(QLabel("الأولوية"))
        layout.addWidget(self.priority)
        layout.addWidget(QLabel("معايير القبول"))
        layout.addWidget(self.acceptance)
        buttons = QHBoxLayout()
        save = QPushButton("حفظ")
        cancel = QPushButton("إلغاء")
        save.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(save)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)


class ProviderDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("تسجيل مزود")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        self.name = QLineEdit()
        self.service_type = QLineEdit()
        self.url = QLineEdit()
        self.role = QLineEdit()
        for label, widget in (
            ("الاسم", self.name),
            ("نوع الخدمة", self.service_type),
            ("الموقع الرسمي HTTPS", self.url),
            ("الدور", self.role),
        ):
            layout.addWidget(QLabel(label))
            layout.addWidget(widget)
        buttons = QHBoxLayout()
        save = QPushButton("تسجيل")
        cancel = QPushButton("إلغاء")
        save.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(save)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)


class HandoffDialog(QDialog):
    def __init__(self, providers, tasks, parent=None):
        super().__init__(parent)
        self.setWindowTitle("تجهيز تسليم خارجي")
        self.setMinimumWidth(620)
        layout = QVBoxLayout(self)
        self.provider = QComboBox()
        for provider in providers:
            if provider["enabled"]:
                self.provider.addItem(provider["name"], provider["id"])
        self.task = QComboBox()
        self.task.addItem("غير مرتبط بمهمة", None)
        for task in tasks:
            self.task.addItem(task["title"], task["id"])
        self.objective = QLineEdit()
        self.request_type = QComboBox()
        self.request_type.addItems(["ANALYSIS", "CODE_REVIEW", "ARCHITECTURE", "DOCUMENT_REVIEW"])
        self.data_class = QComboBox()
        self.data_class.addItems(["PUBLIC", "INTERNAL", "CONFIDENTIAL", "SECRET"])
        self.prompt = QTextEdit()
        self.prompt.setMinimumHeight(180)
        layout.addWidget(QLabel("المزود"))
        layout.addWidget(self.provider)
        layout.addWidget(QLabel("المهمة"))
        layout.addWidget(self.task)
        layout.addWidget(QLabel("الهدف"))
        layout.addWidget(self.objective)
        layout.addWidget(QLabel("نوع الطلب"))
        layout.addWidget(self.request_type)
        layout.addWidget(QLabel("تصنيف البيانات"))
        layout.addWidget(self.data_class)
        layout.addWidget(QLabel("النص"))
        layout.addWidget(self.prompt)
        buttons = QHBoxLayout()
        save = QPushButton("تجهيز التسليم")
        cancel = QPushButton("إلغاء")
        save.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(save)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)


class TowerWindow(QMainWindow):
    def __init__(self, db_path=DEFAULT_DB):
        super().__init__()
        self.setWindowTitle("LUNA Control Tower")
        self.resize(1280, 760)
        font_path = Path(__file__).resolve().parent / "assets" / "fonts" / "IBMPlexSansArabic-Regular.ttf"
        if font_path.exists():
            font_id = QFontDatabase.addApplicationFont(str(font_path))
            if font_id >= 0:
                families = QFontDatabase.applicationFontFamilies(font_id)
                if families:
                    font = self.font()
                    font.setFamily(families[0])
                    self.setFont(font)
        self.database = Database(db_path)
        self.database.initialize()
        self.service = ControlTowerService(self.database)
        self.git = GitFoundation(Path(__file__).resolve().parent)
        self.backup_settings = QSettings("LUNA-LABS", "ControlTower")
        self._build_ui()
        self.apply_theme()
        self.refresh_all()
        self.backup_reminder_timer = QTimer(self)
        self.backup_reminder_timer.setInterval(6 * 60 * 60 * 1000)
        self.backup_reminder_timer.timeout.connect(self.check_backup_reminder)
        self.backup_reminder_timer.start()
        QTimer.singleShot(2000, self.check_backup_reminder)

    def _build_ui(self):
        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(230)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(12, 16, 12, 12)
        title = QLabel("LUNA LABS")
        title.setObjectName("brand")
        subtitle = QLabel("Control Tower")
        subtitle.setObjectName("brandSubtitle")
        side_layout.addWidget(title)
        side_layout.addWidget(subtitle)
        side_layout.addSpacing(12)

        self.nav_buttons = []
        for name, index in (
            ("Overview", 0), ("Projects", 1), ("Tasks", 2), ("Team", 3),
            ("AI Providers", 4), ("Handoffs", 5), ("Reviews", 6),
            ("Approvals", 7), ("Usage", 8), ("Git", 9), ("Audit", 10), ("Settings", 11),
        ):
            button = QPushButton(name)
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, i=index: self.stack.setCurrentIndex(i))
            side_layout.addWidget(button)
            self.nav_buttons.append(button)
        side_layout.addStretch(1)

        self.stack = QStackedWidget()
        self.page_title = QLabel("Overview")
        self.page_title.setObjectName("pageTitle")
        self.metric_cards = {}
        overview = QWidget()
        overview_layout = QVBoxLayout(overview)
        overview_layout.setContentsMargins(8, 8, 8, 8)
        overview_layout.addWidget(self.page_title)
        cards_layout = QHBoxLayout()
        for key, title in (
            ("projects", "Projects"), ("active_tasks", "Active Tasks"),
            ("in_review", "In Review"), ("blocked_tasks", "Blocked"),
            ("completed_tasks", "Completed"), ("members", "Team"),
        ):
            card = MetricCard(title, 0)
            self.metric_cards[key] = card
            cards_layout.addWidget(card)
        overview_layout.addLayout(cards_layout)
        activity = QFrame()
        activity.setObjectName("panel")
        activity_layout = QVBoxLayout(activity)
        activity_layout.addWidget(QLabel("آخر الأنشطة"))
        self.activity_table = TowerTable(["الوقت", "العملية", "الكيان", "النتيجة"])
        activity_layout.addWidget(self.activity_table)
        overview_layout.addWidget(activity, 1)
        self.stack.addWidget(overview)

        self.projects_table = TowerTable(["المشروع", "الأولوية", "الحالة", "المهام", "المكتمل"])
        self.projects_page = self._crud_page(
            "Projects",
            self.projects_table,
            [("مشروع جديد", self.create_project)],
        )
        self.stack.addWidget(self.projects_page)

        self.tasks_table = TowerTable(["المهمة", "المشروع", "المسؤول", "الأولوية", "الحالة"])
        self.tasks_page = self._crud_page(
            "Tasks",
            self.tasks_table,
            [("مهمة جديدة", self.create_task), ("متابعة للمراجعة", self.move_task_to_review)],
        )
        self.stack.addWidget(self.tasks_page)

        self.team_table = TowerTable(["العضو", "الدور", "التخصص", "الحالة", "المهام النشطة"])
        self.stack.addWidget(self._simple_page("Team", self.team_table))

        self.providers_table = TowerTable(["المزود", "الخدمة", "الحالة", "الأهلية", "مفعّل"])
        self.providers_page = self._crud_page(
            "AI Providers",
            self.providers_table,
            [("تسجيل مزود", self.create_provider), ("فتح الموقع الرسمي", self.open_provider)],
        )
        self.stack.addWidget(self.providers_page)

        self.handoffs_table = TowerTable(["المهمة", "المزود", "تصنيف البيانات", "الحالة", "SHA-256"])
        self.handoffs_page = self._crud_page(
            "Handoff Center",
            self.handoffs_table,
            [("تجهيز تسليم", self.create_handoff)],
        )
        self.stack.addWidget(self.handoffs_page)

        self.reviews_table = TowerTable(["المراجعة", "المهمة", "المراجع", "الحالة", "الملخص"])
        self.reviews_page = self._crud_page(
            "Review Center",
            self.reviews_table,
            [("اعتماد المحدد", lambda: self.resolve_review("APPROVED")),
             ("طلب تعديلات", lambda: self.resolve_review("CHANGES_REQUESTED")),
             ("رفض المحدد", lambda: self.resolve_review("REJECTED"))],
        )
        self.stack.addWidget(self.reviews_page)

        self.approvals_table = TowerTable(["النطاق", "الإجراء", "الموافق", "السبب", "الحالة"])
        self.approvals_page = self._crud_page(
            "Approval Center",
            self.approvals_table,
            [("موافقة/رفض يدوي", self.record_approval)],
        )
        self.stack.addWidget(self.approvals_page)

        self.usage_table = TowerTable(["المزود", "النوع", "الكمية", "الوحدة", "الفترة"])
        self.usage_page = self._crud_page(
            "Usage & Quotas",
            self.usage_table,
            [("تسجيل استخدام يدوي", self.record_usage)],
        )
        self.stack.addWidget(self.usage_page)

        self.audit_table = TowerTable(["الوقت", "المنفذ", "العملية", "الكيان", "النتيجة"])
        self.stack.addWidget(self._simple_page("Audit Log", self.audit_table))

        git_page = QWidget()
        git_layout = QVBoxLayout(git_page)
        git_layout.setContentsMargins(8, 8, 8, 8)
        git_heading = QLabel("Git — قراءة آمنة")
        git_heading.setObjectName("pageTitle")
        git_layout.addWidget(git_heading)
        git_output = QTextEdit()
        git_output.setReadOnly(True)
        git_layout.addWidget(git_output, 1)
        git_buttons = QHBoxLayout()
        for label, callback in (
            ("Status", lambda: git_output.setPlainText(self.read_git_status())),
            ("Branches", lambda: git_output.setPlainText(self.read_git_branches())),
            ("History", lambda: git_output.setPlainText(self.read_git_history())),
            ("Diff", lambda: git_output.setPlainText(self.read_git_diff(False))),
            ("Staged Diff", lambda: git_output.setPlainText(self.read_git_diff(True))),
            ("Quality Scan", lambda: git_output.setPlainText(self.read_git_quality_report())),
            ("Dependency Audit", lambda: git_output.setPlainText(self.read_dependency_audit())),
            ("Full Quality Report", lambda: git_output.setPlainText(self.read_full_quality_report())),
        ):
            button = QPushButton(label)
            button.clicked.connect(callback)
            git_buttons.addWidget(button)
        git_layout.addLayout(git_buttons)
        self.stack.addWidget(git_page)

        settings = QWidget()
        settings_layout = QVBoxLayout(settings)
        settings_layout.addWidget(QLabel("Settings"))
        settings_layout.addWidget(QLabel("قاعدة البيانات: {}".format(self.database.path)))
        backup_button = QPushButton("نسخ احتياطي الآن")
        backup_button.clicked.connect(self.backup_database)
        integrity_button = QPushButton("فحص سلامة SQLite")
        integrity_button.clicked.connect(self.check_integrity)
        self.backup_reminder_enabled = QCheckBox("تفعيل التذكير الدوري بالنسخ الاحتياطي")
        self.backup_reminder_enabled.setChecked(
            self.backup_settings.value("backup_reminder_enabled", True, type=bool)
        )
        self.backup_reminder_interval = QComboBox()
        self.backup_reminder_interval.addItems(["7", "14", "30"])
        saved_interval = str(self.backup_settings.value("backup_reminder_interval_days", 7))
        self.backup_reminder_interval.setCurrentText(
            saved_interval if saved_interval in {"7", "14", "30"} else "7"
        )
        self.backup_reminder_enabled.toggled.connect(self.save_backup_reminder_settings)
        self.backup_reminder_interval.currentTextChanged.connect(
            self.save_backup_reminder_settings
        )
        reminder_row = QHBoxLayout()
        reminder_row.addWidget(QLabel("التذكير كل"))
        reminder_row.addWidget(self.backup_reminder_interval)
        reminder_row.addWidget(QLabel("يوم"))
        reminder_row.addStretch(1)
        restore_button = QPushButton("استعادة نسخة احتياطية")
        restore_button.clicked.connect(self.restore_database_backup)
        update_button = QPushButton("فحص تحديثات LUNA")
        update_button.clicked.connect(self.check_for_luna_updates)
        settings_layout.addWidget(backup_button)
        settings_layout.addWidget(self.backup_reminder_enabled)
        settings_layout.addLayout(reminder_row)
        settings_layout.addWidget(QLabel(
            "التذكير فقط؛ لن تُنشأ نسخ تلقائيًا. اضغط «نسخ احتياطي الآن» لإنشاء نسخة محلية."
        ))
        settings_layout.addWidget(integrity_button)
        settings_layout.addWidget(restore_button)
        settings_layout.addWidget(update_button)
        settings_layout.addStretch(1)
        self.stack.addWidget(settings)

        root.addWidget(sidebar)
        root.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self.nav_buttons[0].setChecked(True)

    def _simple_page(self, title, table):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        heading = QLabel(title)
        heading.setObjectName("pageTitle")
        layout.addWidget(heading)
        panel = QFrame()
        panel.setObjectName("panel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.addWidget(table)
        layout.addWidget(panel, 1)
        return page

    def _crud_page(self, title, table, actions):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        heading_row = QHBoxLayout()
        heading = QLabel(title)
        heading.setObjectName("pageTitle")
        heading_row.addWidget(heading)
        heading_row.addStretch(1)
        for label, callback in actions:
            button = QPushButton(label)
            button.clicked.connect(callback)
            heading_row.addWidget(button)
        layout.addLayout(heading_row)
        panel = QFrame()
        panel.setObjectName("panel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.addWidget(table)
        layout.addWidget(panel, 1)
        return page

    def apply_theme(self):
        self.setStyleSheet("""
            QMainWindow, QWidget { background: #0B1220; color: #DCEBFF; font-family: "Segoe UI"; font-size: 13px; }
            QFrame#sidebar { background: #111C2E; border: 1px solid #22365A; border-radius: 18px; }
            QLabel#brand { color: #69B7FF; font-size: 20px; font-weight: 800; }
            QLabel#brandSubtitle { color: #8DA8C8; font-size: 13px; }
            QLabel#pageTitle { color: #F2F7FF; font-size: 28px; font-weight: 750; }
            QPushButton#navButton { text-align: left; background: transparent; border: 0; border-radius: 10px; padding: 10px 12px; }
            QPushButton#navButton:hover { background: #172744; }
            QPushButton#navButton:checked { background: #1B72BE; color: white; }
            QPushButton { background: #132238; border: 1px solid #29466D; border-radius: 9px; padding: 8px 12px; }
            QPushButton:hover { border-color: #69B7FF; }
            QFrame#metricCard, QFrame#panel { background: #111C2E; border: 1px solid #22365A; border-radius: 14px; }
            QLabel#metricTitle { color: #91A8C5; }
            QLabel#metricValue { color: #69B7FF; font-size: 26px; font-weight: 800; }
            QTableWidget { background: #0E1828; alternate-background-color: #101E32; gridline-color: #1B2E49; border: 0; }
            QHeaderView::section { background: #132238; color: #AFC7E5; border: 0; padding: 8px; }
            QLineEdit, QTextEdit, QComboBox { background: #101C2E; border: 1px solid #29466D; border-radius: 8px; padding: 7px; }
        """)

    def refresh_all(self):
        dashboard = self.service.dashboard()
        for key, card in self.metric_cards.items():
            card.set_value(dashboard.get(key, 0))
        audit_rows = self.service.audit_rows(20)
        self.activity_table.fill(audit_rows, ["created_at", "operation", "entity", "result"])
        projects = self.service.list_projects()
        self.projects_table.setRowCount(len(projects))
        for index, row in enumerate(projects):
            values = [row["name"], row["priority"], row["status"],
                      row["task_count"], row["done_count"]]
            for column, value in enumerate(values):
                self.projects_table.setItem(index, column, QTableWidgetItem(str(value)))
        tasks = self.service.list_tasks()
        self.tasks_table.setRowCount(len(tasks))
        for index, row in enumerate(tasks):
            values = [row["title"], row["project_name"], row["assignee_name"] or "غير مسند",
                      row["priority"], row["state"]]
            for column, value in enumerate(values):
                self.tasks_table.setItem(index, column, QTableWidgetItem(str(value)))
        members = self.service.list_members()
        self.team_table.setRowCount(len(members))
        for index, row in enumerate(members):
            values = [row["name"], row["role"], row["specialties"],
                      "نشط" if row["active"] else "متوقف", row["active_tasks"]]
            for column, value in enumerate(values):
                self.team_table.setItem(index, column, QTableWidgetItem(str(value)))
        providers = self.service.list_providers()
        self.providers_table.setRowCount(len(providers))
        for index, row in enumerate(providers):
            values = [row["name"], row["service_type"], row["state"],
                      "نعم" if row["eligible"] else "لا", "نعم" if row["enabled"] else "لا"]
            for column, value in enumerate(values):
                self.providers_table.setItem(index, column, QTableWidgetItem(str(value)))
        conn = self.database.connect()
        try:
            handoffs = conn.execute(
                "SELECT h.objective,p.name provider_name,h.data_class,h.status,h.prompt_sha256 "
                "FROM handoffs h JOIN providers p ON p.id=h.provider_id ORDER BY h.created_at DESC"
            ).fetchall()
        finally:
            conn.close()
        self.handoffs_table.setRowCount(len(handoffs))
        for index, row in enumerate(handoffs):
            values = [row["objective"], row["provider_name"], row["data_class"],
                      row["status"], row["prompt_sha256"]]
            for column, value in enumerate(values):
                self.handoffs_table.setItem(index, column, QTableWidgetItem(str(value)))
        conn = self.database.connect()
        try:
            reviews = conn.execute(
                "SELECT r.id,r.task_id,m.name reviewer_name,r.status,r.summary "
                "FROM reviews r LEFT JOIN members m ON m.id=r.reviewer_id ORDER BY r.created_at DESC"
            ).fetchall()
        finally:
            conn.close()
        self.reviews_table.setRowCount(len(reviews))
        for index, row in enumerate(reviews):
            values = [row["id"], row["task_id"] or "", row["reviewer_name"] or "",
                      row["status"], row["summary"]]
            for column, value in enumerate(values):
                self.reviews_table.setItem(index, column, QTableWidgetItem(str(value)))
        conn = self.database.connect()
        try:
            approvals = conn.execute(
                "SELECT scope,action,actor,reason,approved FROM approvals ORDER BY created_at DESC"
            ).fetchall()
        finally:
            conn.close()
        self.approvals_table.setRowCount(len(approvals))
        for index, row in enumerate(approvals):
            values = [row["scope"], row["action"], row["actor"], row["reason"],
                      "موافق" if row["approved"] else "مرفوض"]
            for column, value in enumerate(values):
                self.approvals_table.setItem(index, column, QTableWidgetItem(str(value)))
        conn = self.database.connect()
        try:
            usage = conn.execute(
                "SELECT p.name,u.usage_type,u.amount,u.unit,u.period "
                "FROM usage u JOIN providers p ON p.id=u.provider_id ORDER BY u.recorded_at DESC"
            ).fetchall()
        finally:
            conn.close()
        self.usage_table.setRowCount(len(usage))
        for index, row in enumerate(usage):
            values = [row["name"], row["usage_type"], row["amount"], row["unit"], row["period"]]
            for column, value in enumerate(values):
                self.usage_table.setItem(index, column, QTableWidgetItem(str(value)))
        rows = self.service.audit_rows(200)
        self.audit_table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            values = [row["created_at"], row["actor"], row["operation"], row["entity"], row["result"]]
            for column, value in enumerate(values):
                self.audit_table.setItem(index, column, QTableWidgetItem(str(value)))

    def read_git_status(self):
        try:
            return self.git.status()
        except Exception as exc:
            return "Git غير متاح: " + str(exc)

    def read_git_branches(self):
        try:
            return self.git.branches()
        except Exception as exc:
            return "Git غير متاح: " + str(exc)

    def read_git_history(self):
        try:
            return self.git.history()
        except Exception as exc:
            return "Git غير متاح: " + str(exc)

    def read_git_diff(self, staged):
        try:
            return self.git.diff_detail(staged)
        except Exception as exc:
            return "Git غير متاح: " + str(exc)

    def read_git_quality_report(self):
        try:
            report = self.git.quality_report()
            lines = [
                "فحص جودة Git — قراءة فقط",
                "المستودع: " + report["repository"],
                "الفرع: " + report["branch"],
                "آخر Commit: " + report["head"],
                "التغييرات المضافة: {}".format(report["staged_changes"]),
                "التغييرات غير المضافة: {}".format(report["unstaged_changes"]),
                "الملفات غير المتتبعة: {}".format(report["untracked_files"]),
                "",
            ]
            for check in report["checks"]:
                lines.append("[{}] {} — {}".format(check["status"], check["name"], check["detail"]))
            lines.append("")
            lines.append("لم يتم تعديل الملفات أو تنفيذ stage/commit/push/reset.")
            return "\n".join(lines)
        except Exception as exc:
            return "تعذر فحص جودة Git: " + str(exc)

    def read_full_quality_report(self):
        try:
            root = Path(__file__).resolve().parent
            git_report = self.git.quality_report()
            dependency_report = DependencyAuditor(root).scan()
            version = ReleaseManager(root, "abanoubnabil0789-hue/LUNA-LABS").local_version()
            report = build_quality_report(git_report, dependency_report, version)
            git_counts = report["git_counts"]
            dep_counts = report["dependency_counts"]
            tree = report["working_tree"]
            lines = [
                "LUNA — التقرير الشامل للجودة",
                "الحالة العامة: " + report["overall"],
                "الإصدار: " + report["version"],
                "الفرع: " + report["branch"],
                "آخر Commit: " + report["head"],
                "التغييرات: staged={staged}, unstaged={unstaged}, untracked={untracked}".format(**tree),
                "",
                "فحوص Git: PASS={PASS}, WARN={WARN}, FAIL={FAIL}".format(**git_counts),
                "ملفات الاعتماديات: {}".format(report["dependency_manifest_count"]),
                "نتائج الاعتماديات: PASS={PASS}, WARN={WARN}, FAIL={FAIL}".format(**dep_counts),
                "",
                "ملاحظات Git:",
            ]
            for item in report["git_checks"]:
                lines.append("[{status}] {name}: {detail}".format(**item))
            lines.append("")
            lines.append("ملاحظات الاعتماديات:")
            for item in report["dependency_findings"]:
                lines.append("[{status}] {file}:{line} — {code}: {detail}".format(**item))
            lines.extend(["", report["scope"]])
            return "\n".join(lines)
        except Exception as exc:
            return "تعذر إنشاء تقرير الجودة: " + str(exc)

    def read_dependency_audit(self):
        try:
            report = DependencyAuditor(Path(__file__).resolve().parent).scan()
            counts = report["counts"]
            lines = [
                "Dependency Audit — فحص محلي للقراءة فقط",
                "المستودع: " + report["repository"],
                "ملفات المتطلبات: {}".format(report["manifest_count"]),
                "PASS: {PASS} | WARN: {WARN} | FAIL: {FAIL}".format(**counts),
                "",
            ]
            for item in report["findings"]:
                lines.append("[{status}] {file}:{line} — {code}: {detail}".format(**item))
            lines.extend([
                "",
                report["scope"],
                "لم يتم تنزيل أو تثبيت أي حزمة، ولم يتم الاتصال بالإنترنت أو تعديل الملفات.",
            ])
            return "\n".join(lines)
        except Exception as exc:
            return "تعذر فحص الاعتماديات: " + str(exc)

    def check_for_luna_updates(self):
        try:
            manager = ReleaseManager(
                Path(__file__).resolve().parent,
                "abanoubnabil0789-hue/LUNA-LABS",
            )
            result = manager.check_for_update(timeout=5.0)
            if result["status"] == "update_available":
                message = (
                    "إصدارك الحالي: {current}\nالإصدار المتاح: {latest}\n\n"
                    "ده فحص فقط؛ لم يتم تنزيل أو تثبيت أي ملف.\n"
                    "راجع صفحة الإصدار يدويًا: {url}"
                ).format(
                    current=result["current_version"],
                    latest=result["latest_version"],
                    url=result["release_url"] or "رابط الإصدار غير موثوق أو غير متاح",
                )
            elif result["status"] == "up_to_date":
                message = "LUNA محدثة بالفعل. الإصدار الحالي: " + result["current_version"]
            else:
                message = result["detail"] + "\nلم يتم إجراء أي تغيير على البرنامج."
            QMessageBox.information(self, "LUNA Update Check", message)
        except Exception as exc:
            QMessageBox.warning(self, "LUNA Update Check", "تعذر فحص التحديثات: " + str(exc))

    def create_project(self):
        dialog = ProjectDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.service.create_project(
                    dialog.name.text(),
                    dialog.description.toPlainText(),
                    dialog.priority.currentText(),
                )
                self.refresh_all()
            except ValueError as exc:
                QMessageBox.warning(self, "تعذر إنشاء المشروع", str(exc))

    def create_task(self):
        dialog = TaskDialog(self.service.list_projects(), self.service.list_members(), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if dialog.project.count() == 0:
                QMessageBox.warning(self, "تعذر إنشاء المهمة", "أنشئ مشروعًا أولًا.")
                return
            try:
                self.service.create_task(
                    dialog.project.currentData(),
                    dialog.title.text(),
                    dialog.description.toPlainText(),
                    dialog.assignee.currentData(),
                    dialog.priority.currentText(),
                    dialog.acceptance.toPlainText(),
                )
                self.refresh_all()
            except ValueError as exc:
                QMessageBox.warning(self, "تعذر إنشاء المهمة", str(exc))

    def move_task_to_review(self):
        row = self.tasks_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "متابعة للمراجعة", "اختر مهمة أولًا.")
            return
        task_id = self.service.list_tasks()[row]["id"]
        try:
            self.service.transition_task(task_id, "IN_REVIEW", "Submitted from Control Tower.")
            self.refresh_all()
        except ValueError as exc:
            QMessageBox.warning(self, "تعذر الانتقال", str(exc))

    def create_provider(self):
        dialog = ProviderDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.service.register_provider(
                    dialog.name.text(),
                    dialog.service_type.text(),
                    dialog.url.text(),
                    dialog.role.text(),
                )
                self.refresh_all()
            except ValueError as exc:
                QMessageBox.warning(self, "تعذر تسجيل المزود", str(exc))

    def open_provider(self):
        row = self.providers_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "الموقع الرسمي", "اختر مزودًا أولًا.")
            return
        provider = self.service.list_providers()[row]
        url = provider["official_url"]
        if not url:
            QMessageBox.information(self, "الموقع الرسمي", "لا يوجد رابط رسمي مسجل لهذا المزود.")
            return
        webbrowser.open(url)

    def resolve_review(self, status):
        row = self.reviews_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "المراجعة", "اختر مراجعة أولًا.")
            return
        review_id = int(self.reviews_table.item(row, 0).text())
        reason, accepted = QInputDialog.getText(
            self, "سبب القرار", "سبب القرار:"
        )
        if not accepted:
            return
        try:
            self.service.resolve_review(review_id, status, reason)
            self.refresh_all()
        except ValueError as exc:
            QMessageBox.warning(self, "تعذر المراجعة", str(exc))

    def create_handoff(self):
        providers = self.service.list_providers()
        enabled = [provider for provider in providers if provider["enabled"]]
        if not enabled:
            QMessageBox.information(
                self, "تجهيز التسليم",
                "لا يوجد مزود مفعّل وحصة مؤهلة. التسجيل وحده لا يفعل مزودًا.",
            )
            return
        dialog = HandoffDialog(enabled, self.service.list_tasks(), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if dialog.provider.count() == 0:
                QMessageBox.warning(self, "تعذر التسليم", "اختر مزودًا مفعّلًا.")
                return
            try:
                handoff_id = self.service.create_handoff(
                    dialog.task.currentData(),
                    dialog.provider.currentData(),
                    dialog.objective.text(),
                    dialog.request_type.currentText(),
                    dialog.data_class.currentText(),
                    dialog.prompt.toPlainText(),
                )
                self.refresh_all()
                QMessageBox.information(
                    self, "تم التجهيز",
                    "تم تجهيز التسليم رقم {}، ولم يُرسل تلقائيًا. افتح الموقع الرسمي وأرسل النص بنفسك.".format(handoff_id),
                )
            except ValueError as exc:
                QMessageBox.warning(self, "تعذر التسليم", str(exc))

    def record_approval(self):
        scope, accepted = QInputDialog.getItem(
            self, "موافقة مركزية", "النطاق:",
            ["MERGE", "DELETE", "PERMISSIONS", "SECURITY", "EXTERNAL_SERVICE", "EXPENSES"],
            0, False,
        )
        if not accepted:
            return
        action, accepted = QInputDialog.getText(self, "موافقة مركزية", "الإجراء:")
        if not accepted or not action.strip():
            return
        approved, accepted = QInputDialog.getItem(
            self, "موافقة مركزية", "القرار:",
            ["موافق", "مرفوض"], 0, False,
        )
        if not accepted:
            return
        reason, accepted = QInputDialog.getText(self, "موافقة مركزية", "سبب القرار:")
        if not accepted or not reason.strip():
            return
        if contains_secret(reason):
            QMessageBox.warning(self, "تعذر التسجيل", "لا يجوز تضمين أسرار في سجل الموافقات.")
            return
        self.service.record_approval(
            scope,
            action.strip(),
            reason.strip(),
            approved == "موافق",
        )
        self.refresh_all()

    def record_usage(self):
        providers = self.service.list_providers()
        if not providers:
            QMessageBox.information(self, "تسجيل الاستخدام", "لا يوجد مزود مسجل.")
            return
        names = [provider["name"] for provider in providers]
        name, accepted = QInputDialog.getItem(self, "تسجيل الاستخدام", "المزود:", names, 0, False)
        if not accepted:
            return
        provider = next(provider for provider in providers if provider["name"] == name)
        usage_type, accepted = QInputDialog.getItem(
            self, "تسجيل الاستخدام", "النوع:",
            ["TEXT", "VOICE", "IMAGE", "REQUEST"], 0, False,
        )
        if not accepted:
            return
        amount, accepted = QInputDialog.getDouble(
            self, "تسجيل الاستخدام", "الكمية:", 0.0, 0.0, 1000000.0, 3,
        )
        if not accepted:
            return
        unit, accepted = QInputDialog.getText(
            self, "تسجيل الاستخدام", "الوحدة (مثل tokens أو requests):",
        )
        if not accepted:
            return
        period, accepted = QInputDialog.getText(
            self, "تسجيل الاستخدام", "الفترة (YYYY أو YYYY-MM أو YYYY-Qn):",
        )
        if not accepted:
            return
        try:
            self.service.record_usage(
                provider["id"], usage_type, amount, unit.strip(), period.strip(),
            )
            self.refresh_all()
        except ValueError as exc:
            QMessageBox.warning(self, "تعذر التسجيل", str(exc))

    def save_backup_reminder_settings(self, *_args):
        self.backup_settings.setValue(
            "backup_reminder_enabled", self.backup_reminder_enabled.isChecked()
        )
        self.backup_settings.setValue(
            "backup_reminder_interval_days", int(self.backup_reminder_interval.currentText())
        )
        self.backup_settings.sync()

    def _latest_backup_at(self):
        backup_dir = Path.home() / ".luna_labs" / "backups"
        try:
            candidates = list(backup_dir.glob("control-tower-*.db"))
        except OSError:
            return None
        timestamps = []
        for candidate in candidates:
            try:
                timestamps.append(candidate.stat().st_mtime)
            except OSError:
                continue
        return datetime.fromtimestamp(max(timestamps)) if timestamps else None

    def check_backup_reminder(self):
        if not getattr(self, "backup_settings", None):
            return
        if not self.backup_settings.value("backup_reminder_enabled", True, type=bool):
            return
        now = datetime.now()
        last_reminded = None
        raw_last_reminded = str(self.backup_settings.value("backup_reminder_last_shown", ""))
        if raw_last_reminded:
            try:
                last_reminded = datetime.fromisoformat(raw_last_reminded)
            except ValueError:
                last_reminded = None
        try:
            interval_days = int(self.backup_settings.value("backup_reminder_interval_days", 7))
        except (TypeError, ValueError):
            interval_days = 7
        if interval_days not in {7, 14, 30}:
            interval_days = 7
        latest_backup = self._latest_backup_at()
        if not backup_reminder_due(latest_backup, last_reminded, now, interval_days):
            return
        self.backup_settings.setValue("backup_reminder_last_shown", now.isoformat(timespec="seconds"))
        self.backup_settings.sync()
        if latest_backup is None:
            detail = "لم يتم العثور على نسخة احتياطية سابقة."
        else:
            detail = "آخر نسخة احتياطية: " + latest_backup.strftime("%Y-%m-%d %H:%M")
        answer = QMessageBox.question(
            self,
            "تذكير النسخ الاحتياطي",
            detail + "\nمرّ موعد النسخ الاحتياطي. هل تريد إنشاء نسخة الآن؟ "
                    "اختيار «لا» يؤجل التذكير لليوم التالي.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.backup_database()

    def backup_database(self):
        destination = Path.home() / ".luna_labs" / "backups"
        try:
            destination.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            backup = destination / ("control-tower-" + stamp + ".db")
            self.database.backup(backup)
            QMessageBox.information(self, "النسخ الاحتياطي", "تم إنشاء النسخة: {}".format(backup))
        except Exception as exc:
            QMessageBox.warning(self, "تعذر إنشاء النسخة الاحتياطية", str(exc))

    def restore_database_backup(self):
        initial_dir = str(Path.home() / ".luna_labs" / "backups")
        backup_path, _ = QFileDialog.getOpenFileName(
            self,
            "اختيار نسخة Control Tower الاحتياطية",
            initial_dir,
            "SQLite database (*.db);;All files (*.*)",
        )
        if not backup_path:
            return

        answer = QMessageBox.question(
            self,
            "تأكيد استعادة النسخة",
            "سيتم استبدال قاعدة البيانات الحالية بمحتوى النسخة المختارة.\n"
            "سيتم أولًا إنشاء نسخة أمان تلقائية من قاعدة البيانات الحالية.\n"
            "تأكد أن لديك نسخة احتياطية صحيحة قبل المتابعة.\n\n"
            "هل تريد الاستمرار؟",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        safety_dir = Path.home() / ".luna_labs" / "backups"
        safety_path = safety_dir / (
            "pre-restore-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".db"
        )
        try:
            result = self.database.restore_from(Path(backup_path), safety_path)
            QMessageBox.information(
                self,
                "تمت الاستعادة",
                "تم التحقق من قاعدة البيانات واستعادتها بنجاح.\n"
                "نسخة الأمان السابقة محفوظة هنا:\n{}".format(result["safety_backup"]),
            )
            self.refresh_all()
        except Exception as exc:
            QMessageBox.warning(self, "فشل الاستعادة", str(exc))

    def check_integrity(self):
        QMessageBox.information(self, "سلامة قاعدة البيانات", "Integrity Check: " + self.database.integrity_check())


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("LUNA Control Tower")
    font_path = Path(__file__).resolve().parent / "assets" / "fonts" / "IBMPlexSansArabic-Regular.ttf"
    if font_path.exists():
        font_id = QFontDatabase.addApplicationFont(str(font_path))
        if font_id >= 0:
            families = QFontDatabase.applicationFontFamilies(font_id)
            if families:
                font = app.font()
                font.setFamily(families[0])
                app.setFont(font)
    window = TowerWindow()
    window.show()
    if "--test" in sys.argv:
        QTimer.singleShot(3000, app.quit)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
