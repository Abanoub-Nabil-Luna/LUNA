"""Small Qt manager for explicitly configured MCP server definitions."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QListWidget, QPushButton, QLabel,
    QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QTextEdit, QMessageBox,
)

from .mcp_manager import MCPServerRegistry


class MCPServerEditor(QDialog):
    def __init__(self, item=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("إعداد خادم MCP")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit((item or {}).get("name", ""))
        self.command = QLineEdit((item or {}).get("command", ""))
        self.args = QLineEdit(" ".join((item or {}).get("args", [])))
        self.env = QTextEdit()
        self.env.setPlaceholderText("كل سطر: اسم متغير الخادم=اسم متغير Windows\nمثال: API_KEY=LUNA_MCP_API_KEY")
        self.env.setMaximumHeight(110)
        env_from = (item or {}).get("env_from", {})
        self.env.setPlainText("\n".join(f"{key}={value}" for key, value in env_from.items()))
        form.addRow("اسم الخادم", self.name)
        form.addRow("الأمر التنفيذي", self.command)
        form.addRow("الوسائط (مفصولة بمسافات)", self.args)
        form.addRow("متغيرات البيئة", self.env)
        layout.addLayout(form)
        layout.addWidget(QLabel("لا تكتب قيم المفاتيح هنا؛ اكتب اسم متغير Windows الذي يحتوي عليها."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        mapping = {}
        for line in self.env.toPlainText().splitlines():
            line = line.strip()
            if not line:
                continue
            if "=" not in line:
                raise ValueError("صيغة متغير البيئة يجب أن تكون NAME=WINDOWS_ENV_NAME.")
            key, value = (part.strip() for part in line.split("=", 1))
            if not key or not value:
                raise ValueError("اسم متغير البيئة وقيمته المرجعية مطلوبان.")
            mapping[key] = value
        return self.name.text().strip(), self.command.text().strip(), self.args.text().split(), mapping


class MCPSettingsWidget(QWidget):
    """Registry editor only; it never launches a server or invokes its tools."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.registry = MCPServerRegistry()
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("تعريف الخوادم محلي فقط. لن يبدأ أي خادم من هذه الشاشة."))
        self.items = QListWidget()
        layout.addWidget(self.items)
        actions = QHBoxLayout()
        self.add_button = QPushButton("إضافة")
        self.edit_button = QPushButton("تعديل")
        self.toggle_button = QPushButton("تفعيل / تعطيل")
        self.remove_button = QPushButton("حذف")
        for button in (self.add_button, self.edit_button, self.toggle_button, self.remove_button):
            actions.addWidget(button)
        layout.addLayout(actions)
        self.add_button.clicked.connect(self.add_server)
        self.edit_button.clicked.connect(self.edit_server)
        self.toggle_button.clicked.connect(self.toggle_server)
        self.remove_button.clicked.connect(self.remove_server)
        self.refresh()

    def refresh(self):
        self.items.clear()
        for item in self.registry.list_servers():
            state = "مفعّل" if item["enabled"] else "معطّل"
            self.items.addItem(f'{item["name"]} — {state}')

    def _selected_name(self):
        row = self.items.currentRow()
        servers = self.registry.list_servers()
        return servers[row]["name"] if 0 <= row < len(servers) else None

    def add_server(self):
        editor = MCPServerEditor(parent=self)
        if editor.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            name, command, args, env_from = editor.values()
            self.registry.add_or_update(name, command, args, env_from)
            self.refresh()
        except Exception as exc:
            QMessageBox.warning(self, "إعداد MCP غير صالح", str(exc))

    def edit_server(self):
        name = self._selected_name()
        if not name:
            return
        item = next(value for value in self.registry.list_servers() if value["name"] == name)
        editor = MCPServerEditor(item, self)
        if editor.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            new_name, command, args, env_from = editor.values()
            self.registry.add_or_update(new_name, command, args, env_from, item["enabled"])
            if new_name != name:
                self.registry.remove(name)
            self.refresh()
        except Exception as exc:
            QMessageBox.warning(self, "تعذر تعديل الخادم", str(exc))

    def toggle_server(self):
        name = self._selected_name()
        if not name:
            return
        item = next(value for value in self.registry.list_servers() if value["name"] == name)
        self.registry.set_enabled(name, not item["enabled"])
        self.refresh()

    def remove_server(self):
        name = self._selected_name()
        if not name:
            return
        answer = QMessageBox.question(self, "حذف خادم MCP", f"هل تريد حذف تعريف {name}؟")
        if answer == QMessageBox.StandardButton.Yes:
            self.registry.remove(name)
            self.refresh()
