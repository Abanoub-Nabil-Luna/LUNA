"""User-facing extension center for LUNA Desktop.

Third-party skill instructions are treated as untrusted data. Python plugins are
never imported into the LUNA host process; optional WASM execution is separate.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QListWidget, QListWidgetItem, QMessageBox, QTabWidget, QWidget,
    QTextBrowser, QInputDialog,
)

from .skills import SkillRegistry
from .extensions import ExtensionManager, ExtensionError

APP_ROOT = Path(__file__).resolve().parents[1]
BUILTIN_SKILLS = APP_ROOT / "skills"
USER_ROOT = Path.home() / ".luna_ai"
SKILLS_ROOT = USER_ROOT / "skills"


class ExtensionsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("مركز الإضافات والمهارات — LUNA")
        self.resize(820, 620)
        self.registry = SkillRegistry(
            builtin_roots=[BUILTIN_SKILLS], user_roots=[SKILLS_ROOT]
        )
        self.manager = ExtensionManager(
            skills_root=SKILLS_ROOT,
            skill_registry=self.registry,
            integrations_path=USER_ROOT / "integrations.json",
            state_path=USER_ROOT / "extensions_state.json",
        )
        self.preview = None
        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs)
        self._build_skills_tab()
        self._build_catalog_tab()
        self._build_plugins_tab()

    def _build_skills_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.addWidget(QLabel("المهارات المثبتة — المهارات إرشادات غير موثوقة ولا تمنح صلاحيات."))
        self.skills = QListWidget()
        layout.addWidget(self.skills)
        controls = QHBoxLayout()
        self.refresh_button = QPushButton("تحديث القائمة")
        self.remove_button = QPushButton("إزالة مهارة مستخدم")
        self.refresh_button.clicked.connect(self.refresh_skills)
        self.remove_button.clicked.connect(self.remove_selected_skill)
        controls.addWidget(self.refresh_button)
        controls.addWidget(self.remove_button)
        layout.addLayout(controls)
        layout.addWidget(QLabel("تثبيت مهارة من GitHub بعد المعاينة والفحص:"))
        self.skill_url = QLineEdit()
        self.skill_url.setPlaceholderText("https://github.com/owner/repository/tree/branch/path")
        layout.addWidget(self.skill_url)
        actions = QHBoxLayout()
        self.preview_button = QPushButton("معاينة وفحص")
        self.install_button = QPushButton("تثبيت المهارة")
        self.install_button.setEnabled(False)
        self.preview_button.clicked.connect(self.preview_skill)
        self.install_button.clicked.connect(self.install_preview)
        actions.addWidget(self.preview_button)
        actions.addWidget(self.install_button)
        layout.addLayout(actions)
        self.preview_text = QTextBrowser()
        self.preview_text.setMaximumHeight(150)
        layout.addWidget(self.preview_text)
        self.tabs.addTab(tab, "المهارات")
        self.refresh_skills()

    def _build_catalog_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.addWidget(QLabel("مصادر اكتشاف موثقة. وجود المصدر في القائمة لا يعني اعتماده أو أمان كل حزمة فيه."))
        self.catalog = QListWidget()
        for source in self.manager.catalog_sources():
            item = QListWidgetItem(
                "{} — {}\n{}\nالترخيص: {}".format(
                    source.get("name", ""), source.get("description", ""),
                    source.get("url", ""), source.get("license", "غير محدد"),
                )
            )
            item.setData(256, source.get("url", ""))
            self.catalog.addItem(item)
        layout.addWidget(self.catalog)
        open_button = QPushButton("فتح المصدر المحدد في المتصفح")
        open_button.clicked.connect(self.open_catalog_source)
        layout.addWidget(open_button)
        self.tabs.addTab(tab, "كتالوج المصادر")

    def _build_plugins_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.addWidget(QLabel(
            "تشغيل إضافات Python داخل عملية LUNA غير مسموح. "
            "أساس WASM المنقول اختياري ويفشل مغلقًا إذا لم يتوفر Eryx؛ "
            "والتحقق بالتوقيع يحتاج Sigstore. لا يتم تنزيل أو تشغيل أي Plugin تلقائيًا."
        ))
        layout.addWidget(QLabel(
            "خوادم MCP الحالية في LUNA تظل عبر إعدادات التكاملات وموافقة منفصلة لكل اتصال/أداة. "
            "إدارة OAuth وStreamable HTTP تحتاج ربطًا مستقلًا قبل تفعيلها هنا."
        ))
        layout.addStretch(1)
        self.tabs.addTab(tab, "الإضافات والتطبيقات")

    def refresh_skills(self):
        self.skills.clear()
        try:
            for row in self.manager.list_installed_skills():
                scope = "مدمجة" if row.get("scope") == "builtin" else "من المستخدم"
                favorite = " ★" if row.get("favorite") else ""
                self.skills.addItem(QListWidgetItem(
                    "{}{} — {} ({})".format(row.get("name", ""), favorite,
                                             row.get("description", ""), scope)
                ))
        except Exception as exc:
            QMessageBox.warning(self, "المهارات", str(exc))

    def preview_skill(self):
        url = self.skill_url.text().strip()
        if not url:
            QMessageBox.information(self, "معاينة المهارة", "أدخل رابط GitHub أولًا.")
            return
        self.preview_button.setEnabled(False)
        self.install_button.setEnabled(False)
        try:
            self.preview = self.manager.preview_skill_from_github(url)
            audit = self.preview.audit
            self.preview_text.setPlainText(
                "المهارة: {}\nالوصف: {}\nالمصدر: {}\nCommit: {}\nنتيجة الفحص: {}\nالملفات المتخطاة: {}\n\n{}".format(
                    self.preview.name, self.preview.description, self.preview.source_url,
                    self.preview.commit_sha or "غير متاح", audit.get("risk_level", "unknown"),
                    len(self.preview.skipped_files), self.manager.format_audit(audit),
                )
            )
            risk = audit.get("risk_level")
            self.install_button.setEnabled(risk not in {"critical", "unknown"})
        except Exception as exc:
            self.preview = None
            QMessageBox.warning(self, "فشل المعاينة", str(exc))
        finally:
            self.preview_button.setEnabled(True)

    def install_preview(self):
        if self.preview is None:
            return
        answer = QMessageBox.question(
            self, "تأكيد تثبيت المهارة",
            "سيتم نسخ ملفات المهارة إلى مجلد المستخدم. لن يتم تشغيل أي سكريبت. هل توافق؟",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = self.manager.install_skill_preview(self.preview)
            self.preview = None
            self.install_button.setEnabled(False)
            QMessageBox.information(self, "تم التثبيت", str(result))
            self.refresh_skills()
        except Exception as exc:
            QMessageBox.warning(self, "تعذر التثبيت", str(exc))

    def remove_selected_skill(self):
        item = self.skills.currentItem()
        if item is None:
            return
        name = item.text().split(" — ", 1)[0].replace(" ★", "")
        answer = QMessageBox.question(
            self, "إزالة المهارة",
            "إزالة مهارة المستخدم '{}'؟ المهارات المدمجة لا يمكن إزالتها.".format(name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.manager.uninstall_skill(name)
            self.refresh_skills()
        except Exception as exc:
            QMessageBox.warning(self, "تعذر الإزالة", str(exc))

    def open_catalog_source(self):
        item = self.catalog.currentItem()
        if item is None:
            return
        url = item.data(256)
        if url:
            QDesktopServices.openUrl(QUrl(url))
