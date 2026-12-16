"""Advanced memory management UI for LUNA Desktop."""
from __future__ import annotations

import json
import uuid

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QTabWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QLineEdit, QTextEdit, QComboBox, QCheckBox,
    QFileDialog, QMessageBox, QInputDialog,
)


class MemoryCenterWidget(QTabWidget):
    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        self._build_semantic()
        self._build_daily()
        self._build_corrections()
        self._build_data()

    @staticmethod
    def _pretty(value):
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)

    def _build_semantic(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        status = self.service.backend_status()
        self.backend_label = QLabel(
            "المحرك: {} — {}".format(status.get("backend"), status.get("reason") or "جاهز")
        )
        self.backend_label.setWordWrap(True)
        layout.addWidget(self.backend_label)
        row = QHBoxLayout()
        self.semantic_search = QLineEdit()
        self.semantic_search.setPlaceholderText("ابحث في الذكريات الدلالية")
        refresh = QPushButton("بحث / تحديث")
        refresh.clicked.connect(self.refresh_semantic)
        add = QPushButton("إضافة ذكرى")
        add.clicked.connect(self.add_semantic)
        delete = QPushButton("حذف المحدد")
        delete.clicked.connect(self.delete_semantic)
        export = QPushButton("تصدير")
        export.clicked.connect(self.export_memory)
        row.addWidget(self.semantic_search, 1)
        row.addWidget(refresh)
        row.addWidget(add)
        row.addWidget(delete)
        row.addWidget(export)
        layout.addLayout(row)
        self.semantic_items = QListWidget()
        layout.addWidget(self.semantic_items, 1)
        self.addTab(page, "الذاكرة الدلالية")
        self.refresh_semantic()

    def _build_daily(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.daily_enabled = QCheckBox("التكيّف اليومي مفعّل")
        self.daily_enabled.setChecked(self.service.daily.enabled())
        self.daily_enabled.toggled.connect(self.toggle_daily)
        layout.addWidget(self.daily_enabled)
        row = QHBoxLayout()
        add_pref = QPushButton("إضافة تفضيل ثابت")
        add_pref.clicked.connect(self.add_preference)
        add_goal = QPushButton("إضافة هدف اليوم")
        add_goal.clicked.connect(lambda: self.add_daily_item("goals", "هدف اليوم"))
        add_achievement = QPushButton("تسجيل إنجاز")
        add_achievement.clicked.connect(lambda: self.add_daily_item("achievements", "إنجاز اليوم"))
        clear = QPushButton("مسح بيانات اليوم")
        clear.clicked.connect(self.clear_today)
        row.addWidget(add_pref)
        row.addWidget(add_goal)
        row.addWidget(add_achievement)
        row.addWidget(clear)
        layout.addLayout(row)
        self.daily_report = QTextEdit()
        self.daily_report.setReadOnly(True)
        layout.addWidget(self.daily_report, 1)
        self.addTab(page, "التكيّف اليومي")
        self.refresh_daily()

    def _build_corrections(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.original = QLineEdit()
        self.original.setPlaceholderText("العبارة أو الفهم الخاطئ")
        self.corrected = QLineEdit()
        self.corrected.setPlaceholderText("التصحيح الذي تريده LUNA أن تتعلمه")
        save = QPushButton("حفظ التصحيح")
        save.clicked.connect(self.add_correction)
        layout.addWidget(self.original)
        layout.addWidget(self.corrected)
        layout.addWidget(save)
        self.correction_search = QLineEdit()
        self.correction_search.setPlaceholderText("ابحث عن تصحيح محفوظ")
        find = QPushButton("بحث")
        find.clicked.connect(self.find_correction)
        row = QHBoxLayout()
        row.addWidget(self.correction_search, 1)
        row.addWidget(find)
        layout.addLayout(row)
        self.correction_output = QTextEdit()
        self.correction_output.setReadOnly(True)
        layout.addWidget(self.correction_output, 1)
        self.addTab(page, "التصحيحات")

    def _build_data(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(QLabel(
            "التصدير ينشئ نسخة JSON محلية. الحذف لا يبدأ إلا بعد معاينة الخطة وكتابة رمز التأكيد كاملًا."
        ))
        export = QPushButton("تصدير بيانات الذاكرة")
        export.clicked.connect(self.export_memory)
        layout.addWidget(export)
        self.data_categories = QListWidget()
        for row in self.service.data_control.inventory():
            item = QListWidgetItem("{} — {}".format(row["name"], row["location"]))
            item.setData(Qt.ItemDataRole.UserRole, row["id"])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.data_categories.addItem(item)
        layout.addWidget(self.data_categories, 1)
        delete = QPushButton("إنشاء خطة حذف ومراجعتها")
        delete.clicked.connect(self.delete_categories)
        layout.addWidget(delete)
        self.addTab(page, "التحكم في البيانات")

    def refresh_semantic(self):
        self.semantic_items.clear()
        query = self.semantic_search.text().strip()
        rows = self.service.list_items(query=query, limit=300)
        if not rows:
            self.semantic_items.addItem("لا توجد ذكريات دلالية مطابقة أو المحرك الحالي لا يدعم عرض السجلات.")
            return
        for row in rows:
            confidence = row.get("confidence")
            label = "{} — {}{}".format(
                row.get("kind", "semantic"), row.get("text", ""),
                " | ثقة {}%".format(round(float(confidence) * 100)) if confidence is not None else "",
            )
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, row.get("id", ""))
            self.semantic_items.addItem(item)

    def add_semantic(self):
        text, ok = QInputDialog.getMultiLineText(
            self, "إضافة ذكرى", "اكتب معلومة تريد حفظها صراحةً:"
        )
        if not ok:
            return
        kind, ok = QInputDialog.getItem(
            self, "نوع الذكرى", "النوع:",
            ["semantic", "user", "project", "episodic", "procedural", "short"], 0, False
        )
        if not ok:
            return
        result = self.service.add_memory(text, kind=kind)
        QMessageBox.information(self, "حفظ الذاكرة", str(result))
        self.refresh_semantic()

    def delete_semantic(self):
        item = self.semantic_items.currentItem()
        if item is None:
            return
        memory_id = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not memory_id:
            return
        choice = QMessageBox.question(
            self, "حذف ذكرى", "حذف الذكرى المحددة نهائيًا؟",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if choice == QMessageBox.StandardButton.Yes:
            if not self.service.delete_item(memory_id):
                QMessageBox.warning(self, "الذاكرة", "تعذر حذف الذكرى أو أن وضع الخصوصية يمنع الكتابة.")
            self.refresh_semantic()

    def refresh_daily(self):
        try:
            self.daily_report.setPlainText(
                self.service.daily.report(14) + "\n\n" + self.service.daily.prompt_context()
            )
        except Exception as exc:
            self.daily_report.setPlainText("تعذر قراءة التكيّف اليومي: " + str(exc))

    def toggle_daily(self, enabled):
        self.service.daily.set_enabled(bool(enabled))
        self.refresh_daily()

    def add_preference(self):
        value, ok = QInputDialog.getMultiLineText(
            self, "تفضيل ثابت", "اكتب تفضيلًا صريحًا تريد الاحتفاظ به:"
        )
        if not ok:
            return
        try:
            self.service.add_preference(value)
            self.refresh_daily()
        except Exception as exc:
            QMessageBox.warning(self, "التكيّف اليومي", str(exc))

    def add_daily_item(self, kind, title):
        value, ok = QInputDialog.getMultiLineText(self, title, "النص:")
        if not ok:
            return
        try:
            self.service.daily.set_daily_item(kind, value)
            self.refresh_daily()
        except Exception as exc:
            QMessageBox.warning(self, "التكيّف اليومي", str(exc))

    def clear_today(self):
        choice = QMessageBox.question(
            self, "مسح بيانات اليوم", "مسح أهداف وملاحظات وإحصاءات اليوم فقط؟ التفضيلات الثابتة لن تُمس.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if choice == QMessageBox.StandardButton.Yes:
            self.service.daily.clear_day()
            self.refresh_daily()

    def add_correction(self):
        original = self.original.text().strip()
        corrected = self.corrected.text().strip()
        result = self.service.corrections.add_correction(original, corrected)
        self.service.corrections.save()
        self.correction_output.setPlainText(self._pretty(result))
        self.original.clear()
        self.corrected.clear()

    def find_correction(self):
        result = self.service.corrections.find_correction(self.correction_search.text())
        self.correction_output.setPlainText(self._pretty(result))

    def export_memory(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "تصدير بيانات الذاكرة", "luna-memory-export.json",
            "JSON (*.json)"
        )
        if not path:
            return
        try:
            result = self.service.export_to(path)
            QMessageBox.information(self, "تصدير الذاكرة", "تم إنشاء النسخة المحلية:\n" + str(result))
        except Exception as exc:
            QMessageBox.warning(self, "فشل التصدير", str(exc))

    def delete_categories(self):
        categories = []
        for index in range(self.data_categories.count()):
            item = self.data_categories.item(index)
            if item.checkState() == Qt.CheckState.Checked:
                categories.append(str(item.data(Qt.ItemDataRole.UserRole)))
        if not categories:
            QMessageBox.information(self, "التحكم في البيانات", "حدد فئة واحدة على الأقل.")
            return
        plan_id = "memory-" + uuid.uuid4().hex[:8]
        self.service.create_deletion_plan(plan_id, categories)
        preview = self.service.data_control.dry_run_deletion(plan_id)
        QMessageBox.information(self, "معاينة خطة الحذف", self._pretty(preview))
        token, ok = QInputDialog.getText(
            self, "تأكيد الحذف", "اكتب النص التالي حرفيًا: DELETE " + plan_id
        )
        if not ok:
            return
        try:
            self.service.confirm_deletion(plan_id, token)
            result = self.service.execute_deletion(plan_id, token)
            QMessageBox.information(self, "الحذف", result)
            self.refresh_semantic()
            self.refresh_daily()
        except Exception as exc:
            QMessageBox.warning(self, "لم يتم الحذف", str(exc))
