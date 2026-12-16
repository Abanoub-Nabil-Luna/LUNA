"""Explicit specialist/subagent workspace for LUNA Desktop."""
from __future__ import annotations

import threading

from PySide6.QtCore import Qt, QObject, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QTextEdit,
    QPushButton, QListWidget, QListWidgetItem, QMessageBox, QSplitter,
)

from .orchestrator import AGENTS


class _RunSignals(QObject):
    completed = Signal(object)
    failed = Signal(str)


class _SubagentRunThread(threading.Thread):
    def __init__(self, manager, task_id):
        super().__init__(daemon=True)
        self.manager = manager
        self.task_id = task_id
        self.signals = _RunSignals()

    def run(self):
        try:
            self.signals.completed.emit(self.manager.run(self.task_id))
        except Exception as exc:
            self.signals.failed.emit(type(exc).__name__ + ": " + str(exc)[:300])


class AgentsCenterWidget(QWidget):
    def __init__(self, runtime_factory, *, allow_persist, parent=None):
        super().__init__(parent)
        self.runtime_factory = runtime_factory
        self.allow_persist = allow_persist
        self.runtime = None
        self.runner = None
        self._loaded = False
        self._selected_id = ""
        self._build_ui()
        self._set_persist_controls(False)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)
        title = QLabel("فريق الوكلاء والمهام الفرعية")
        title.setStyleSheet("font-size:18px;font-weight:700;")
        root.addWidget(title)
        self.status = QLabel(
            "اختار وكيل متخصص، اكتب المهمة، ثم أنشئها. تشغيل المهمة يحتاج ضغط زر التشغيل صراحةً."
        )
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.role_box = QComboBox()
        for key, spec in AGENTS.items():
            if key != "verifier":
                self.role_box.addItem(spec.label, key)
        left_layout.addWidget(QLabel("تخصص الوكيل"))
        left_layout.addWidget(self.role_box)
        self.task_input = QTextEdit()
        self.task_input.setPlaceholderText("اكتب المهمة بوضوح (حد أقصى 8000 حرف)...")
        self.task_input.setMinimumHeight(130)
        left_layout.addWidget(QLabel("المهمة"))
        left_layout.addWidget(self.task_input, 2)
        self.context_input = QTextEdit()
        self.context_input.setPlaceholderText("سياق اختياري (حد أقصى 5000 حرف)...")
        self.context_input.setMaximumHeight(110)
        left_layout.addWidget(QLabel("السياق"))
        left_layout.addWidget(self.context_input, 1)
        self.create_button = QPushButton("إنشاء مهمة")
        self.create_button.clicked.connect(self.create_task)
        left_layout.addWidget(self.create_button)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(QLabel("قائمة المهام"))
        self.task_list = QListWidget()
        self.task_list.currentItemChanged.connect(self.select_task)
        right_layout.addWidget(self.task_list, 1)
        actions = QHBoxLayout()
        self.refresh_button = QPushButton("تحديث")
        self.refresh_button.clicked.connect(self.refresh)
        self.run_button = QPushButton("تشغيل المحددة")
        self.run_button.clicked.connect(self.run_selected)
        self.cancel_button = QPushButton("إلغاء قبل التشغيل")
        self.cancel_button.clicked.connect(self.cancel_selected)
        actions.addWidget(self.refresh_button)
        actions.addWidget(self.run_button)
        actions.addWidget(self.cancel_button)
        right_layout.addLayout(actions)
        self.result_view = QTextEdit()
        self.result_view.setReadOnly(True)
        self.result_view.setPlaceholderText("نتيجة الوكيل ستظهر هنا.")
        self.result_view.setMaximumHeight(190)
        right_layout.addWidget(self.result_view)

        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([420, 520])
        root.addWidget(split, 1)

    def _persistence_allowed(self):
        try:
            return bool(self.allow_persist())
        except Exception:
            return False

    def _set_persist_controls(self, enabled):
        for control in (
            self.role_box, self.task_input, self.context_input,
            self.create_button, self.refresh_button, self.run_button, self.cancel_button,
        ):
            control.setEnabled(bool(enabled))

    def ensure_loaded(self):
        allowed = self._persistence_allowed()
        if not allowed:
            self._set_persist_controls(False)
            self.task_list.clear()
            self.result_view.clear()
            self.status.setText(
                "وضع الخصوصية/Incognito يمنع قراءة أو حفظ سجل المهام. أوقفه أولًا لاستخدام مركز الوكلاء."
            )
            return
        self._set_persist_controls(True)
        if not self._loaded:
            try:
                self.runtime = self.runtime_factory()
                self._loaded = True
            except Exception as exc:
                self.status.setText("تعذر تهيئة الوكلاء: " + type(exc).__name__)
                self._set_persist_controls(False)
                return
        self.refresh()

    def refresh(self):
        if not self._persistence_allowed():
            self.ensure_loaded()
            return
        if not self._loaded or self.runtime is None:
            return
        self.task_list.clear()
        for row in self.runtime.subagents.list(limit=60):
            spec = AGENTS.get(row["role"])
            label = spec.label if spec else row["role"]
            item = QListWidgetItem(
                "{} | {} | محاولات {}".format(label, row["status"], row["attempts"])
            )
            item.setData(Qt.ItemDataRole.UserRole, row["id"])
            self.task_list.addItem(item)
        self.status.setText("المهام محفوظة محليًا. لا توجد مهام تعمل في الخلفية.")
        self._selected_id = ""

    def select_task(self, current, _previous=None):
        self._selected_id = str(current.data(Qt.ItemDataRole.UserRole)) if current else ""
        if not self._selected_id or self.runtime is None:
            return
        try:
            row = self.runtime.subagents.get(self._selected_id)
            self.result_view.setPlainText(
                "المهمة:\n" + row.get("task", "") +
                "\n\nالحالة: " + row.get("status", "") +
                "\n\nالنتيجة:\n" + row.get("result", "") +
                ("\n\nخطأ: " + row.get("error", "") if row.get("error") else "")
            )
        except Exception as exc:
            self.result_view.setPlainText("تعذر قراءة المهمة: " + type(exc).__name__)

    def create_task(self):
        if not self._persistence_allowed():
            self.ensure_loaded()
            return
        if not self._loaded or self.runtime is None:
            self.ensure_loaded()
            if not self._loaded:
                return
        try:
            row = self.runtime.subagents.create(
                str(self.role_box.currentData() or ""),
                self.task_input.toPlainText(),
                self.context_input.toPlainText(),
            )
            self.task_input.clear()
            self.refresh()
            self.status.setText("تم إنشاء المهمة {} — اضغط تشغيل المحددة لبدئها.".format(row["id"]))
        except Exception as exc:
            QMessageBox.warning(self, "تعذر إنشاء المهمة", str(exc))

    def run_selected(self):
        if not self._selected_id or self.runtime is None:
            QMessageBox.information(self, "الوكلاء", "حدد مهمة من القائمة أولًا.")
            return
        if self.runner is not None and self.runner.is_alive():
            return
        try:
            if not self.allow_persist():
                self.ensure_loaded()
                return
        except Exception:
            self.ensure_loaded()
            return
        self.run_button.setEnabled(False)
        self.status.setText("الوكيل يعمل الآن في الواجهة الأمامية...")
        self.runner = _SubagentRunThread(self.runtime.subagents, self._selected_id)
        self.runner.signals.completed.connect(self._on_run_completed)
        self.runner.signals.failed.connect(self._on_run_failed)
        self.runner.start()

    def _on_run_completed(self, row):
        task_id = self._selected_id
        self.run_button.setEnabled(True)
        self.result_view.setPlainText(
            "المهمة: " + row.get("task", "") +
            "\n\nالنتيجة:\n" + row.get("result", "") +
            ("\n\nخطأ: " + row.get("error", "") if row.get("error") else "")
        )
        self.status.setText("انتهى تشغيل المهمة: " + row.get("status", "unknown"))
        self.refresh()
        for index in range(self.task_list.count()):
            item = self.task_list.item(index)
            if item.data(Qt.ItemDataRole.UserRole) == task_id:
                self.task_list.setCurrentItem(item)
                break

    def _on_run_failed(self, message):
        self.run_button.setEnabled(True)
        self.status.setText("تعذر تشغيل المهمة.")
        QMessageBox.warning(self, "خطأ الوكيل", message)
        self.refresh()

    def cancel_selected(self):
        if not self._persistence_allowed():
            self.ensure_loaded()
            return
        if not self._selected_id or self.runtime is None:
            return
        try:
            result = self.runtime.subagents.cancel(self._selected_id)
            if result.get("cancelled"):
                self.status.setText("تم إلغاء المهمة قبل التشغيل.")
            else:
                self.status.setText(result.get("reason", "لم يتم الإلغاء."))
            self.refresh()
        except Exception as exc:
            QMessageBox.warning(self, "تعذر الإلغاء", str(exc))
