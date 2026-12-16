# -*- coding: utf-8 -*-
"""VEIO extension management: safe Agent Skills installs and MCP configuration.

Skills are declarative, untrusted guidance. MCP servers expose remote tools only
after explicit configuration and the existing central permission approval.
This module never imports or executes third-party Python packages.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote, unquote, urlparse

from .skills import SkillRegistry, SkillRegistryError
from .skill_security import scan_skill_directory
from .skill_creator import (
    SkillAuthoringError,
    create_skill_draft as _create_skill_draft,
    update_skill_evals as _update_skill_evals,
    validate_skill_draft as _validate_skill_draft,
    publish_skill_draft as _publish_skill_draft,
    package_skill_draft as _package_skill_draft,
)


MAX_ARCHIVE_BYTES = 12 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 3000
MAX_SKILL_FILES = 120
MAX_SKILL_FILE_BYTES = 128 * 1024
MAX_SKILL_TOTAL_BYTES = 3 * 1024 * 1024
ALLOWED_TEXT_SUFFIXES = {
    ".md", ".markdown", ".txt", ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd",
    ".py", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".json", ".yaml",
    ".yml", ".toml", ".ini", ".cfg", ".html", ".htm", ".svg", ".xml",
}
SENSITIVE_FILENAMES = {".env", ".npmrc", ".netrc", ".pypirc"}
LEGAL_TEXT_FILENAMES = {
    "license", "license.txt", "license.md", "notice", "notice.txt",
    "copying", "copying.txt",
}
RESERVED_MCP_NAMES = {"github", "context7", "graphify", "figma", "windows_mcp"}
BLOCKED_HEADERS = {
    "host", "content-length", "content-type", "accept", "connection",
    "transfer-encoding", "mcp-session-id", "origin",
}
DEFAULT_CATALOGS = (
    {
        "name": "Anthropic Agent Skills",
        "kind": "skills",
        "url": "https://github.com/anthropics/skills",
        "license": "Apache-2.0 (تحقق من ترخيص كل حزمة)",
        "description": "مهارات معيارية بصيغة SKILL.md، وليست إضافات Python قابلة للتنفيذ.",
    },
    {
        "name": "MCP Servers Directory",
        "kind": "mcp",
        "url": "https://github.com/mcpHQ/awesome-mcp-servers",
        "license": "MIT للمستودع الفهرسي؛ تراخيص الخوادم تختلف",
        "description": "فهرس لاكتشاف خوادم MCP؛ يجب فحص كل خادم وترخيصه قبل ربطه.",
    },
    {
        "name": "OpenVoiceOS Skill Lifecycle",
        "kind": "reference",
        "url": "https://github.com/OpenVoiceOS/ovos-core",
        "license": "راجع ترخيص المصدر upstream",
        "description": "مرجع لدورة حياة المهارات والتحديث؛ لا نثبت runtime الخاص به داخل VEIO.",
    },
    {
        "name": "Internal Comms",
        "kind": "communication",
        "url": "https://github.com/anthropics/skills/tree/main/skills/internal-comms",
        "license": "Apache-2.0",
        "description": "مهارة كتابة تحديثات العمل والرسائل والنشرات والأسئلة الشائعة؛ تم تكييف نسخة مدمجة داخل VEIO.",
    },
    {
        "name": "Study Guide Tutor",
        "kind": "learning",
        "url": "https://github.com/bassem-elsodany/study-guide-tutor-skill",
        "license": "Apache-2.0",
        "description": "منهج للمذاكرة المبنية على المصدر والاختبارات وبطاقات التذكر والمراجعة المتباعدة؛ نسخة VEIO مكيّفة لا تشغّل سكريبتات المصدر.",
    },
    {
        "name": "Google Accounts MCP",
        "kind": "google_workspace",
        "url": "https://github.com/snickery/google-accounts-mcp",
        "license": "MIT",
        "description": "خادم MCP غير رسمي يجمع Gmail وGoogle Drive وCalendar وTasks وContacts عبر Streamable HTTP مع Bearer auth؛ يتطلب OAuth وPython 3.12+ وخدمة منفصلة.",
    },
    {
        "name": "Obsidian MCP Server",
        "kind": "obsidian",
        "url": "https://github.com/cyanheads/obsidian-mcp-server",
        "license": "Apache-2.0",
        "description": "بحث وقراءة وتحرير ملاحظات Obsidian ووسومها وخصائصها عبر Streamable HTTP؛ يتطلب إضافة Local REST API ومفتاحها، ويدعم read-only وتقييد مسارات vault.",
    },
    {
        "name": "Actual Budget MCP",
        "kind": "actual_budget",
        "url": "https://github.com/agigante80/actual-mcp-server",
        "license": "MIT",
        "description": "تكامل ميزانية شخصية لإدارة الحسابات والمعاملات والجداول والقواعد؛ يدعم Streamable HTTP وBearer auth ووضع read-only.",
    },
    {
        "name": "Home Assistant MCP",
        "kind": "home_assistant",
        "url": "https://github.com/driin0/ha-mcp-server",
        "license": "AGPL-3.0",
        "description": "تحكم متقدم في المنزل الذكي عبر Streamable HTTP. الخادم واسع الصلاحيات ويستمع على كل الواجهات افتراضيًا؛ يتطلب Bearer secret وجدار حماية، مع تعطيل أدوات الأمن الفيزيائي مبدئيًا.",
    },
    {
        "name": "Mealie MCP",
        "kind": "mealie",
        "url": "https://github.com/mgummich/mcp-mealie",
        "license": "MIT",
        "description": "وصفات وقوائم تسوق وخطط وجبات. المشروع الذي تمت مراجعته يعمل عبر STDIO فقط؛ لا يمكن توصيله بعميل VEIO الحالي الذي يدعم Streamable HTTP.",
    },
    {
        "name": "Android Health Connect — HealthQuery",
        "kind": "health_connect",
        "url": "https://github.com/PaysanCorrezien/healthquery",
        "license": "MIT",
        "description": "مشروع مفتوح لمزامنة بيانات Android Health Connect إلى SQLite مستضافة ذاتيًا وتقديم ملخصات وبيانات للقراءة فقط عبر MCP. يحتاج تطبيق Android مرافقًا وDocker وخادم HTTPS خاصًا؛ ليس تكاملًا مفعّلًا تلقائيًا داخل VEIO.",
    },
    {
        "name": "Trip Planner Agent Skill",
        "kind": "travel_planner",
        "url": "https://github.com/skywain/trip-planner-skill",
        "license": "MIT",
        "description": "مرجع مفتوح لتخطيط السفر والتحقق من الدخول والرحلات والفنادق والساعات والميزانية. نسخة VEIO تحتفظ بمنهج التحقق فقط ولا تنسخ السكربتات أو الرندرات أو الأصول ولا تحجز أو تدفع.",
    },
    {
        "name": "Open Accountant — Personal Finance Skills",
        "kind": "personal_finance_skills",
        "url": "https://github.com/openaccountant/skills",
        "license": "MIT",
        "description": "مجموعة مهارات للميزانية الشخصية ومراجعة الإنفاق والأهداف والديون والاشتراكات. تكييف VEIO يزيل أدوات Wilson والسكربتات والتوصيات الضريبية الخاصة بدولة بعينها.",
    },
    {
        "name": "Community Agent Skills — Everyday Work",
        "kind": "everyday_agent_skills",
        "url": "https://github.com/Cutseven/community-agent-skills",
        "license": "MIT",
        "description": "مهارات يومية للبريد والاشتراكات والمهام والملفات والوجبات. تم تكييف فرز البريد فقط في هذه الدفعة؛ لا يتم تثبيت سكربتات أو أدوات خارجية تلقائيًا.",
    },
    {
        "name": "GitHub Native Read-only API",
        "kind": "github_native",
        "url": "https://github.com/github/github-mcp-server",
        "license": "عميل GitHub الأصلي في VEIO؛ مرجع GitHub MCP Server الرسمي MIT",
        "description": "قراءة المستودعات والقضايا وPull Requests والمجلدات والملفات النصية عبر GITHUB_TOKEN؛ لا توجد عمليات كتابة في هذا العميل.",
    },
    {
        "name": "Firecrawl MCP Server",
        "kind": "firecrawl",
        "url": "https://github.com/firecrawl/firecrawl-mcp-server",
        "license": "MIT",
        "description": "بحث واستخراج صفحات الويب عبر Hosted Streamable HTTP؛ الخطة المجانية بلا مفتاح توفر search وscrape وparse فقط.",
    },
    {
        "name": "Outlook Graph MCP",
        "kind": "outlook",
        "url": "https://github.com/mpalermiti/outlook-mcp",
        "license": "MIT",
        "description": "خادم مجتمع لحسابات Outlook.com وHotmail وLive الشخصية؛ Python 3.10+ مع Streamable HTTP محلي اختياري.",
    },
    {
        "name": "Supabase MCP",
        "kind": "supabase_local",
        "url": "https://github.com/supabase/mcp",
        "license": "Apache-2.0",
        "description": "خادم Supabase الرسمي؛ CLI المحلي يقدم subset محدودًا عبر http://127.0.0.1:54321/mcp ولا يستخدم OAuth 2.1.",
    },
    {
        "name": "Slack Skills and MCP",
        "kind": "slack",
        "url": "https://github.com/slackapi/slack-skills-plugin",
        "license": "MIT",
        "description": "ست مهارات رسمية لمراسلات Slack والبحث وWeb API وCLI وإنشاء التطبيقات وBlock Kit؛ خادم Slack المستضاف منفصل ويتطلب تطبيقًا معتمدًا وOAuth.",
    },
    {
        "name": "Atlassian MCP Server",
        "kind": "atlassian",
        "url": "https://github.com/atlassian/atlassian-mcp-server",
        "license": "Apache-2.0",
        "description": "الخادم الرسمي لـJira وConfluence وJSM وBitbucket وCompass وLoom عبر Streamable HTTP؛ يدعم OAuth 2.1 أو API tokens عند سماح مسؤول المؤسسة.",
    },
    {
        "name": "Discord MCP Server",
        "kind": "discord",
        "url": "https://github.com/SaseQ/discord-mcp",
        "license": "MIT",
        "description": "خادم مجتمعي لـDiscord Bot عبر Streamable HTTP محلي على المنفذ 8085؛ يحتاج DISCORD_TOKEN وصلاحيات بوت محدودة، ولا يقدم مصادقة HTTP مدمجة.",
    },
    {
        "name": "Telegram MCP Server",
        "kind": "telegram",
        "url": "https://github.com/safra36/telegram-mcp-server",
        "license": "MIT",
        "description": "خادم مجتمعي لحساب Telegram الشخصي، Node.js 20+، Streamable HTTP مع Bearer token، ووضع read-only يخفي أدوات الكتابة لكنه يحتاج حماية ملف الجلسة.",
    },
    {
        "name": "Trello MCP Server",
        "kind": "trello",
        "url": "https://github.com/atlassian/trello-mcp-server",
        "license": "Apache-2.0",
        "description": "الخادم الرسمي المستضاف لـTrello عبر OAuth 2.0؛ لا يدعم API-token auth، لذلك يبقى غير قابل للربط قبل دعم OAuth في VEIO.",
    },
    {
        "name": "WhatsApp MCP Stream",
        "kind": "whatsapp",
        "url": "https://github.com/loglux/whatsapp-mcp-stream",
        "license": "MIT",
        "description": "خادم مجتمعي عبر Baileys وStreamable HTTP، لكن README يذكر عدم وجود مصادقة مدمجة لخادم MCP؛ لا يوصى بتوصيله دون بوابة مصادقة مستقلة.",
    },
    {
        "name": "Todoist Official MCP",
        "kind": "todoist",
        "url": "https://github.com/todoist/todoist-mcp",
        "license": "MIT",
        "description": "خادم Todoist الرسمي المستضاف على https://ai.todoist.net/mcp عبر Streamable HTTP وOAuth؛ يدير المهام والمشروعات والبحث، ويحتاج موافقة حساب Todoist.",
    },
    {
        "name": "Microsoft 365 MCP",
        "kind": "microsoft365",
        "url": "https://github.com/sapientsai/microsoft365-mcp-server",
        "license": "MIT",
        "description": "خادم MCP مجتمعي موحّد لـOneDrive وTo Do والبريد والتقويم وجهات الاتصال وOneNote وSharePoint؛ يدعم Streamable HTTP وOAuth proxy لكل مستخدم، وفلتر personal وread-only.",
    },
    {
        "name": "Spotify Streamable MCP",
        "kind": "spotify",
        "url": "https://github.com/iceener/spotify-streamable-mcp-server",
        "license": "MIT",
        "description": "خادم Spotify عبر Streamable HTTP وOAuth proxy مع PKCE وتخزين مشفر للرموز. يمكنه التحكم في التشغيل وتعديل القوائم والمكتبة؛ يحتاج نشر نسخة مستقلة ومراجعة نطاقاته التسعة.",
    },
    {
        "name": "n8n Instance MCP",
        "kind": "n8n",
        "url": "https://github.com/n8n-io/n8n",
        "license": "n8n Sustainable Use License (fair-code)",
        "description": "خادم MCP مدمج في n8n عبر /mcp-server/http وتوكن Bearer؛ يتطلب n8n 2.18.4+ وتفعيل Instance-level MCP وعرض workflows التي تسمح للوكيل بالوصول إليها.",
    },
)


class ExtensionError(RuntimeError):
    """Safe, user-facing extension-management failure."""


@dataclass(frozen=True)
class SkillInstallPreview:
    source_url: str
    owner: str
    repository: str
    revision: str
    name: str
    description: str
    files: tuple[tuple[str, bytes], ...]
    skipped_files: tuple[str, ...]
    audit: dict[str, Any]
    commit_sha: str | None = None
    source_kind: str = "github"


@dataclass(frozen=True)
class ClaudePluginPreview:
    source_url: str
    name: str
    description: str
    version: str
    author: str
    skills: tuple[SkillInstallPreview, ...]
    commands_converted: int
    agents_converted: int
    mcp_servers: tuple[dict[str, Any], ...]
    hook_events: tuple[str, ...]
    unsupported_components: tuple[str, ...]
    revision: str = "local"
    commit_sha: str | None = None


class ExtensionManager:
    """Manages user-installed skills and custom MCP server definitions.

    Third-party Python plugins are intentionally not supported in-process.
    """

    def __init__(
        self,
        skills_root: str | Path,
        skill_registry: SkillRegistry | None,
        integrations_path: str | Path,
        integration_hub=None,
        env=None,
        http_session=None,
        state_path: str | Path | None = None,
    ):
        self.skills_root = Path(skills_root).expanduser()
        self.skill_registry = skill_registry
        self.integrations_path = Path(integrations_path).expanduser()
        self.integration_hub = integration_hub
        self.env = os.environ if env is None else env
        self.http_session = http_session
        self.state_path = Path(state_path).expanduser() if state_path is not None else self.skills_root.parent / "extensions_state.json"

    @staticmethod
    def catalog_sources() -> list[dict[str, str]]:
        return [dict(item) for item in DEFAULT_CATALOGS]

    def search_github_skill_repositories(self, query: str = "", limit: int = 12) -> list[dict[str, Any]]:
        """Search public GitHub repositories for Agent Skills collections."""
        term = str(query or "").strip()
        if len(term) > 80 or any(ord(ch) < 32 for ch in term):
            raise ExtensionError("عبارة البحث طويلة أو تحتوي محارف غير مسموحة.")
        try:
            count = max(1, min(int(limit), 20))
        except (TypeError, ValueError):
            count = 12
        search_terms = (term + " agent skills").strip() if term else "agent skills"
        url = (
            "https://api.github.com/search/repositories?q="
            + quote(search_terms, safe="")
            + f"&sort=stars&order=desc&per_page={count}"
        )
        try:
            response = self._session().get(
                url,
                headers={"Accept": "application/vnd.github+json", "User-Agent": "VEIO-Extensions"},
                timeout=(5, 15),
                allow_redirects=False,
            )
        except Exception as exc:
            raise ExtensionError(f"تعذر البحث في GitHub ({type(exc).__name__}).") from None
        status = getattr(response, "status_code", 0)
        if status == 403 or status == 429:
            raise ExtensionError("GitHub حدّ طلبات البحث مؤقتًا. جرّب بعد قليل أو استخدم رابط المستودع مباشرة.")
        if status != 200:
            raise ExtensionError(f"فشل البحث في GitHub (HTTP {status}).")
        try:
            payload = response.json()
            items = payload.get("items", [])
        except Exception:
            raise ExtensionError("استجابة بحث GitHub غير صالحة.") from None
        if not isinstance(items, list):
            raise ExtensionError("نتائج بحث GitHub غير صالحة.")
        rows = []
        for item in items[:count]:
            if not isinstance(item, dict):
                continue
            full_name = str(item.get("full_name", "") or "")
            try:
                owner, repository, _, _ = self._parse_github_source(
                    str(item.get("html_url", "") or "")
                )
            except ExtensionError:
                continue
            if full_name.casefold() != f"{owner}/{repository}".casefold():
                continue
            license_info = item.get("license") if isinstance(item.get("license"), dict) else {}
            rows.append({
                "full_name": full_name,
                "url": f"https://github.com/{owner}/{repository}",
                "description": str(item.get("description") or "لا يوجد وصف للمستودع.")[:500],
                "stars": max(0, int(item.get("stargazers_count") or 0)) if str(item.get("stargazers_count") or "0").isdigit() else 0,
                "default_branch": str(item.get("default_branch") or "main")[:200],
                "license": str(license_info.get("spdx_id") or "غير محدد"),
                "updated_at": str(item.get("updated_at") or ""),
            })
        return rows

    def search_github_mcp_repositories(self, query: str = "", limit: int = 12) -> list[dict[str, Any]]:
        """Search public GitHub repositories for MCP servers; discovery only, never auto-installs."""
        term = str(query or "").strip()
        if len(term) > 80 or any(ord(ch) < 32 for ch in term):
            raise ExtensionError("عبارة البحث طويلة أو تحتوي محارف غير مسموحة.")
        try:
            count = max(1, min(int(limit), 20))
        except (TypeError, ValueError):
            count = 12
        search_terms = (term + " MCP server").strip() if term else "MCP server"
        url = (
            "https://api.github.com/search/repositories?q="
            + quote(search_terms, safe="")
            + f"&sort=stars&order=desc&per_page={count}"
        )
        try:
            response = self._session().get(
                url,
                headers={"Accept": "application/vnd.github+json", "User-Agent": "VEIO-Extensions"},
                timeout=(5, 15),
                allow_redirects=False,
            )
        except Exception as exc:
            raise ExtensionError(f"تعذر البحث عن خوادم MCP في GitHub ({type(exc).__name__}).") from None
        status = getattr(response, "status_code", 0)
        if status in (403, 429):
            raise ExtensionError("GitHub حدّ طلبات البحث مؤقتًا. جرّب لاحقًا أو افتح مستودع المصدر مباشرة.")
        if status != 200:
            raise ExtensionError(f"فشل البحث عن خوادم MCP في GitHub (HTTP {status}).")
        try:
            payload = response.json()
            items = payload.get("items", [])
        except Exception:
            raise ExtensionError("استجابة بحث خوادم MCP من GitHub غير صالحة.") from None
        if not isinstance(items, list):
            raise ExtensionError("نتائج بحث خوادم MCP غير صالحة.")

        rows = []
        for item in items[:count]:
            if not isinstance(item, dict) or item.get("archived") is True:
                continue
            full_name = str(item.get("full_name", "") or "")
            try:
                owner, repository, _, _ = self._parse_github_source(
                    str(item.get("html_url", "") or "")
                )
            except ExtensionError:
                continue
            if full_name.casefold() != f"{owner}/{repository}".casefold():
                continue
            description = str(item.get("description") or "لا يوجد وصف للمستودع.")[:500]
            # Keep the search focused on MCP-related repositories instead of
            # turning arbitrary keyword matches into install suggestions.
            if "mcp" not in (full_name + " " + description).casefold() and "model context protocol" not in description.casefold():
                continue
            license_info = item.get("license") if isinstance(item.get("license"), dict) else {}
            rows.append({
                "full_name": full_name,
                "url": f"https://github.com/{owner}/{repository}",
                "description": description,
                "stars": max(0, int(item.get("stargazers_count") or 0)) if str(item.get("stargazers_count") or "0").isdigit() else 0,
                "default_branch": str(item.get("default_branch") or "main")[:200],
                "license": str(license_info.get("spdx_id") or "غير محدد"),
                "updated_at": str(item.get("updated_at") or ""),
            })
        return rows

    def list_repository_skills(self, repository_url: str, revision: str | None = None) -> list[dict[str, Any]]:
        """Inspect a repository tree and return exact folders containing SKILL.md."""
        owner, repository, linked_revision, linked_path = self._parse_github_source(repository_url, revision)
        if linked_path:
            raise ExtensionError("استخدم رابط المستودع نفسه عند استكشاف جميع المهارات.")
        selected_revision = linked_revision or self._default_branch(owner, repository)
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "VEIO-Extensions"}
        commit_url = (
            f"https://api.github.com/repos/{owner}/{repository}/commits/"
            f"{quote(selected_revision, safe='')}"
        )
        try:
            commit_response = self._session().get(
                commit_url, headers=headers, timeout=(5, 15), allow_redirects=False,
            )
        except Exception as exc:
            raise ExtensionError(f"تعذر تحديد إصدار المستودع ({type(exc).__name__}).") from None
        commit_status = getattr(commit_response, "status_code", 0)
        if commit_status == 403 or commit_status == 429:
            raise ExtensionError("GitHub حدّ طلبات الفحص مؤقتًا. استخدم رابط المهارة المباشر لاحقًا.")
        if commit_status != 200:
            raise ExtensionError(f"تعذر تحديد الفرع أو الإصدار (HTTP {commit_status}).")
        try:
            commit_payload = commit_response.json()
            tree_sha = str(commit_payload.get("commit", {}).get("tree", {}).get("sha", "") or "")
        except Exception:
            tree_sha = ""
        if not re.fullmatch(r"[0-9a-fA-F]{40}", tree_sha):
            raise ExtensionError("GitHub لم يرجع معرّف شجرة صالحًا لهذا الإصدار.")
        url = f"https://api.github.com/repos/{owner}/{repository}/git/trees/{tree_sha}?recursive=1"
        try:
            response = self._session().get(
                url,
                headers=headers,
                timeout=(5, 20),
                allow_redirects=False,
            )
        except Exception as exc:
            raise ExtensionError(f"تعذر فحص ملفات المستودع ({type(exc).__name__}).") from None
        status = getattr(response, "status_code", 0)
        if status == 403 or status == 429:
            raise ExtensionError("GitHub حدّ طلبات الفحص مؤقتًا. استخدم رابط المهارة المباشر لاحقًا.")
        if status != 200:
            raise ExtensionError(f"تعذر قراءة شجرة المستودع (HTTP {status}).")
        try:
            payload = response.json()
            entries = payload.get("tree", [])
            truncated = bool(payload.get("truncated", False))
        except Exception:
            raise ExtensionError("استجابة شجرة GitHub غير صالحة.") from None
        if not isinstance(entries, list):
            raise ExtensionError("قائمة ملفات GitHub غير صالحة.")
        found = {}
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("type") != "blob":
                continue
            path = str(entry.get("path", "") or "")
            pure = PurePosixPath(path)
            if pure.name.casefold() != "skill.md":
                continue
            try:
                parts = self._safe_archive_path(path)
            except ExtensionError:
                continue
            if len(parts) < 2:
                continue
            folder = PurePosixPath(*parts[:-1]).as_posix()
            name = PurePosixPath(folder).name
            if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
                continue
            skill_url = (
                f"https://github.com/{owner}/{repository}/tree/"
                f"{quote(selected_revision, safe='')}/{quote(folder, safe='/')}"
            )
            found[folder] = {
                "name": name,
                "folder": folder,
                "url": skill_url,
                "repository": f"{owner}/{repository}",
                "revision": selected_revision,
            }
        rows = [found[key] for key in sorted(found, key=str.casefold)]
        if truncated:
            for row in rows:
                row["tree_truncated"] = True
        return rows

    def _read_state(self) -> dict[str, Any]:
        path = self.state_path
        if path.is_symlink():
            raise ExtensionError("ملف تفضيلات الإضافات رابط رمزي؛ تم رفض استخدامه.")
        if not path.exists():
            return {"favorites": [], "ratings": {}}
        try:
            if not path.is_file() or path.stat().st_size > 256 * 1024:
                raise ExtensionError("ملف تفضيلات الإضافات غير صالح أو تجاوز الحجم.")
            value = json.loads(path.read_text(encoding="utf-8"))
        except ExtensionError:
            raise
        except (OSError, ValueError):
            raise ExtensionError("ملف تفضيلات الإضافات غير صالح؛ لم يتم استبداله.")
        if not isinstance(value, dict):
            raise ExtensionError("بنية تفضيلات الإضافات غير صالحة.")
        favorites = value.get("favorites", [])
        ratings = value.get("ratings", {})
        if not isinstance(favorites, list) or not isinstance(ratings, dict):
            raise ExtensionError("قائمة المفضلة أو التقييمات غير صالحة.")
        clean_favorites = [
            item for item in favorites
            if isinstance(item, str) and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", item)
        ][:500]
        clean_ratings = {}
        for name, rating in list(ratings.items())[:500]:
            if (
                isinstance(name, str)
                and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)
                and isinstance(rating, int)
                and not isinstance(rating, bool)
                and 1 <= rating <= 5
            ):
                clean_ratings[name] = rating
        return {"favorites": sorted(set(clean_favorites)), "ratings": clean_ratings}

    def _write_state(self, state: dict[str, Any]) -> None:
        path = self.state_path
        if path.is_symlink():
            raise ExtensionError("ملف تفضيلات الإضافات رابط رمزي؛ تم رفض تعديله.")
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = None
        try:
            fd, raw_temp = tempfile.mkstemp(prefix=".extensions-state-", suffix=".tmp", dir=str(path.parent))
            temp_path = Path(raw_temp)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(state, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(str(temp_path), str(path))
        except Exception as exc:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise ExtensionError(f"تعذر حفظ تفضيلات الإضافات ({type(exc).__name__}).") from None

    def get_skill_preferences(self, name: str) -> dict[str, Any]:
        key = str(name or "").strip()
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key):
            raise ExtensionError("اسم المهارة غير صالح.")
        state = self._read_state()
        return {"favorite": key in state["favorites"], "rating": state["ratings"].get(key)}

    def set_skill_favorite(self, name: str, favorite: bool) -> bool:
        key = str(name or "").strip()
        if not isinstance(favorite, bool):
            raise ExtensionError("قيمة المفضلة يجب أن تكون تشغيلًا أو إيقافًا.")
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key):
            raise ExtensionError("اسم المهارة غير صالح.")
        state = self._read_state()
        favorites = set(state["favorites"])
        if favorite:
            favorites.add(key)
        else:
            favorites.discard(key)
        state["favorites"] = sorted(favorites)
        self._write_state(state)
        return favorite

    def set_skill_rating(self, name: str, rating: int) -> int:
        key = str(name or "").strip()
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key):
            raise ExtensionError("اسم المهارة غير صالح.")
        if not isinstance(rating, int) or isinstance(rating, bool) or not 1 <= rating <= 5:
            raise ExtensionError("التقييم يجب أن يكون رقمًا من 1 إلى 5.")
        state = self._read_state()
        state["ratings"][key] = rating
        self._write_state(state)
        return rating

    @staticmethod
    def _category_for_skill(name: str, description: str, explicit: str = "") -> str:
        key = str(explicit or "").strip().lower()
        aliases = {
            "dev": "development", "coding": "development", "programming": "development",
            "ui": "design", "ux": "design", "visual": "design",
            "analysis": "research", "study": "research",
            "office": "productivity", "workflow": "productivity",
            "health": "wellness", "fitness": "wellness", "nutrition": "wellness",
            "sleep": "wellness", "mental-health": "wellness",
            "finance": "finance", "money": "finance", "budget": "finance",
            "personal-finance": "finance", "subscriptions": "finance",
            "email": "communication", "inbox": "communication",
            "travel-planning": "travel", "trip": "travel",
            "product-comparison": "shopping", "consumer-shopping": "shopping",
            "video": "media", "audio": "media", "image": "media",
        }
        key = aliases.get(key, key)
        allowed = {"development", "design", "research", "productivity", "media", "wellness", "finance", "communication", "travel", "shopping"}
        if key in allowed:
            return key
        text = f"{name} {description}".casefold()
        categories = (
            ("travel", ("travel", "trip", "vacation", "itinerary", "flight", "hotel", "visa")),
            ("shopping", ("shopping", "product", "compare products", "price comparison", "seller", "warranty")),
            ("wellness", ("health", "wellness", "fitness", "nutrition", "sleep", "mental", "medical", "medication", "meal", "grocery", "exercise")),
            ("finance", ("finance", "budget", "money", "subscription", "debt", "savings", "spending", "cashflow")),
            ("communication", ("communication", "email", "inbox", "mail", "messaging", "newsletter", "correspondence")),
            ("development", ("code", "coding", "program", "developer", "debug", "git", "test", "api", "software")),
            ("design", ("design", "figma", "ui", "ux", "css", "layout", "icon", "avatar", "visual")),
            ("research", ("research", "analyze", "analysis", "data", "paper", "academic", "science", "web search")),
            ("productivity", ("office", "document", "pdf", "docx", "spreadsheet", "calendar", "task", "plan", "life-admin", "appointment", "renewal", "bills")),
            ("media", ("image", "video", "audio", "music", "voice", "podcast", "animation", "photo")),
        )
        for category, words in categories:
            for word in words:
                pattern = r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])"
                if re.search(pattern, text):
                    return category
        return "other"

    @staticmethod
    def _parse_github_source(source_url: str, branch: str | None = None) -> tuple[str, str, str | None, str | None]:
        raw = str(source_url or "").strip()
        parsed = urlparse(raw)
        try:
            parsed_port = parsed.port
        except ValueError:
            raise ExtensionError("منفذ رابط GitHub غير صالح.") from None
        if (
            parsed.scheme != "https"
            or parsed.hostname != "github.com"
            or parsed.username is not None
            or parsed.password is not None
            or parsed_port not in (None, 443)
            or parsed.query
            or parsed.fragment
        ):
            raise ExtensionError("مصدر الإضافة يجب أن يكون رابط HTTPS مباشرًا من github.com بلا بيانات دخول أو معاملات.")
        parts = [unquote(part) for part in parsed.path.strip("/").split("/") if part]
        if len(parts) < 2:
            raise ExtensionError("استخدم رابط مستودع GitHub أو رابط مجلد المهارة داخله.")
        owner, repository = parts[0], parts[1]
        if repository.endswith(".git"):
            repository = repository[:-4]
        slug = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
        if not slug.fullmatch(owner) or not slug.fullmatch(repository) or owner in {".", ".."} or repository in {".", ".."}:
            raise ExtensionError("اسم مالك المستودع أو المستودع غير صالح.")
        revision = str(branch or "").strip() or None
        skill_path = None
        if len(parts) > 2:
            if parts[2] not in {"tree", "blob"} or len(parts) < 4:
                raise ExtensionError("صيغة الرابط غير مدعومة. استخدم /tree/branch/path أو رابط المستودع.")
            if revision is not None and revision != parts[3]:
                raise ExtensionError("الفرع في الرابط لا يطابق الفرع المحدد.")
            revision = parts[3]
            tail = parts[4:]
            if parts[2] == "blob":
                if not tail or tail[-1].casefold() != "skill.md":
                    raise ExtensionError("رابط blob يجب أن يشير إلى ملف SKILL.md.")
                tail = tail[:-1]
            if any(part in {"", ".", ".."} or "\\" in part or "\x00" in part for part in tail):
                raise ExtensionError("مسار المهارة داخل المستودع غير صالح.")
            skill_path = "/".join(tail) or None
        if revision and (
            not re.fullmatch(r"[A-Za-z0-9._/-]{1,200}", revision)
            or revision.startswith("-")
            or any(part in {".", ".."} for part in revision.split("/"))
        ):
            raise ExtensionError("اسم الفرع أو الإصدار غير صالح.")
        return owner, repository, revision, skill_path

    def _session(self):
        if self.http_session is not None:
            return self.http_session
        try:
            import requests
        except ImportError:
            raise ExtensionError("تثبيت GitHub يحتاج requests، وهي من اعتماديات VEIO الأساسية.") from None
        self.http_session = requests.Session()
        return self.http_session

    def _default_branch(self, owner: str, repository: str) -> str:
        url = f"https://api.github.com/repos/{owner}/{repository}"
        try:
            response = self._session().get(
                url,
                headers={"Accept": "application/vnd.github+json", "User-Agent": "VEIO-Extensions"},
                timeout=(5, 15),
                allow_redirects=False,
            )
        except Exception as exc:
            raise ExtensionError(f"تعذر الوصول إلى بيانات GitHub ({type(exc).__name__}).") from None
        status = getattr(response, "status_code", 0)
        if status != 200:
            raise ExtensionError(f"تعذر قراءة المستودع من GitHub (HTTP {status}).")
        try:
            branch = response.json().get("default_branch", "")
        except Exception:
            branch = ""
        if not isinstance(branch, str) or not branch or len(branch) > 200:
            raise ExtensionError("لم يرجع GitHub اسم فرع افتراضي صالحًا.")
        return branch

    def _resolve_commit_sha(self, owner: str, repository: str, revision: str) -> str | None:
        """Resolve a branch/tag to its exact commit SHA for provenance.

        Best-effort only: any failure (rate limit, offline, unexpected payload)
        returns None so the install path keeps today's availability; provenance
        then simply records commit_sha: null.
        """
        url = f"https://api.github.com/repos/{owner}/{repository}/commits/{quote(revision, safe='')}"
        try:
            response = self._session().get(
                url,
                headers={"Accept": "application/vnd.github+json", "User-Agent": "VEIO-Extensions"},
                timeout=(5, 15),
                allow_redirects=False,
            )
            status = getattr(response, "status_code", 0)
            if status != 200:
                return None
            payload = response.json()
            sha = payload.get("sha") if isinstance(payload, dict) else None
        except Exception:
            return None
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
            return None
        return sha

    def _download_archive(self, owner: str, repository: str, revision: str) -> bytes:
        encoded_revision = quote(revision, safe="/")
        url = f"https://codeload.github.com/{owner}/{repository}/zip/refs/heads/{encoded_revision}"
        if revision.startswith("refs/tags/"):
            url = f"https://codeload.github.com/{owner}/{repository}/zip/{quote(revision, safe='/')}"
        elif re.fullmatch(r"[0-9a-f]{40}", revision):
            url = f"https://codeload.github.com/{owner}/{repository}/zip/{encoded_revision}"
        try:
            response = self._session().get(
                url,
                headers={"User-Agent": "VEIO-Extensions", "Accept": "application/zip"},
                timeout=(5, 25),
                allow_redirects=False,
                stream=True,
            )
        except Exception as exc:
            raise ExtensionError(f"تعذر تنزيل أرشيف GitHub ({type(exc).__name__}).") from None
        final_url = str(getattr(response, "url", url) or url)
        final_host = (urlparse(final_url).hostname or "").lower()
        if final_host != "codeload.github.com":
            raise ExtensionError("تم رفض تحويل التنزيل إلى مضيف غير موثوق.")
        status = getattr(response, "status_code", 0)
        if status != 200:
            raise ExtensionError(f"تعذر تنزيل ملفات المستودع (HTTP {status}).")
        length = getattr(response, "headers", {}).get("Content-Length")
        try:
            if length and int(length) > MAX_ARCHIVE_BYTES:
                raise ExtensionError("أرشيف المستودع أكبر من الحد المسموح (12MB).")
        except (TypeError, ValueError):
            pass
        chunks = []
        total = 0
        iterator = getattr(response, "iter_content", None)
        try:
            stream = iterator(chunk_size=64 * 1024) if callable(iterator) else (getattr(response, "content", b""),)
            for chunk in stream:
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_ARCHIVE_BYTES:
                    raise ExtensionError("أرشيف المستودع تجاوز الحد المسموح (12MB).")
                chunks.append(bytes(chunk))
        except ExtensionError:
            raise
        except Exception as exc:
            raise ExtensionError(f"فشل قراءة أرشيف GitHub ({type(exc).__name__}).") from None
        payload = b"".join(chunks)
        if not payload:
            raise ExtensionError("أرشيف GitHub فارغ.")
        return payload

    @staticmethod
    def _safe_archive_path(raw_name: str) -> tuple[str, ...]:
        raw = str(raw_name or "")
        if "\\" in raw or "\x00" in raw:
            raise ExtensionError("الأرشيف يحتوي مسارًا غير آمن.")
        path = PurePosixPath(raw)
        parts = path.parts
        if path.is_absolute() or not parts or any(part in {"", ".", ".."} for part in parts):
            raise ExtensionError("الأرشيف يحتوي مسارًا خارج مجلد المستودع.")
        if len(parts) > 12:
            raise ExtensionError("الأرشيف يحتوي مسارًا عميقًا بصورة غير مسموحة.")
        reserved = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}
        for part in parts:
            if (
                part.endswith((".", " "))
                or any(char in '<>:"|?*' for char in part)
                or part.split(".", 1)[0].casefold() in reserved
            ):
                raise ExtensionError("الأرشيف يحتوي اسم ملف غير صالح على Windows.")
        return tuple(parts)

    @staticmethod
    def _read_manifest_metadata(content: bytes) -> tuple[str, str]:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeError:
            raise ExtensionError("ملف SKILL.md ليس نص UTF-8 صالحًا.") from None
        lines = text.splitlines()
        if not lines or lines[0].strip() != "---":
            raise ExtensionError("ملف SKILL.md لا يبدأ ببيانات Agent Skills القياسية.")
        end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
        if end is None:
            raise ExtensionError("بيانات YAML في SKILL.md غير مكتملة.")
        try:
            import yaml
            metadata = yaml.safe_load("\n".join(lines[1:end]))
        except ImportError:
            raise ExtensionError("PyYAML مطلوب لقراءة وصف المهارة.") from None
        except Exception as exc:
            raise ExtensionError(f"بيانات المهارة غير صالحة ({type(exc).__name__}).") from None
        if not isinstance(metadata, dict):
            raise ExtensionError("بيانات المهارة يجب أن تكون حقول YAML.")
        name, description = metadata.get("name"), metadata.get("description")
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) or len(name) > 64:
            raise ExtensionError("اسم المهارة غير مطابق لمعيار Agent Skills.")
        if not isinstance(description, str) or not description.strip() or len(description.strip()) > 1024:
            raise ExtensionError("وصف المهارة مفقود أو أطول من الحد المسموح.")
        return name, description.strip()

    def _build_skill_preview(
        self,
        selected: dict[str, bytes],
        skipped: list[str],
        *,
        source_url: str,
        owner: str,
        repository: str,
        revision: str,
        expected_folder_name: str | None = None,
        commit_sha: str | None = None,
        source_kind: str = "github",
    ) -> SkillInstallPreview:
        manifest = selected.get("SKILL.md")
        if manifest is None:
            raise ExtensionError("المجلد المحدد لا يحتوي ملف SKILL.md بحروفه القياسية.")
        name, description = self._read_manifest_metadata(manifest)
        if expected_folder_name and expected_folder_name.casefold() != name.casefold():
            raise ExtensionError("اسم مجلد المهارة لا يطابق الاسم الموجود في SKILL.md.")
        if len(selected) > MAX_SKILL_FILES:
            raise ExtensionError("المهارة تحتوي ملفات أكثر من الحد المسموح.")

        with tempfile.TemporaryDirectory(prefix="veio-skill-preview-") as temp:
            candidate_dir = Path(temp) / name
            candidate_dir.mkdir()
            for relative, data in selected.items():
                safe = PurePosixPath(relative)
                if safe.is_absolute() or any(part in {"", ".", ".."} for part in safe.parts):
                    raise ExtensionError("المعاينة تحتوي مسار ملف غير آمن.")
                target = candidate_dir.joinpath(*safe.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            try:
                SkillRegistry._parse_manifest(
                    candidate_dir / "SKILL.md", name, "user",
                    max_manifest_bytes=64 * 1024, max_body_chars=50_000,
                )
            except SkillRegistryError as exc:
                raise ExtensionError(f"ملف المهارة لا يطابق مواصفات VEIO: {exc}") from None
            audit = scan_skill_directory(candidate_dir)
        if audit.get("status") != "completed":
            raise ExtensionError("تعذر إكمال فحص أمان المهارة.")
        return SkillInstallPreview(
            source_url=str(source_url),
            owner=str(owner),
            repository=str(repository),
            revision=str(revision),
            name=name,
            description=description,
            files=tuple(sorted(selected.items())),
            skipped_files=tuple(sorted(skipped)),
            audit=audit,
            commit_sha=commit_sha,
            source_kind=source_kind,
        )

    @staticmethod
    def _select_skill_text_files(
        entries: dict[str, bytes],
    ) -> tuple[dict[str, bytes], list[str]]:
        selected: dict[str, bytes] = {}
        skipped: list[str] = []
        total = 0
        seen: set[str] = set()
        for raw_relative, data in entries.items():
            parts = ExtensionManager._safe_archive_path(str(raw_relative))
            relative = PurePosixPath(*parts).as_posix()
            key = relative.casefold()
            if key in seen:
                raise ExtensionError("المصدر يحتوي أسماء ملفات متكررة أو متعارضة على Windows.")
            seen.add(key)
            if Path(relative).name == ".veio-extension.json":
                skipped.append(relative)
                continue
            if not relative or relative.count("/") > 3:
                skipped.append(relative)
                continue
            top = relative.split("/", 1)[0]
            if "/" in relative and top not in {"references", "assets", "scripts"}:
                skipped.append(relative)
                continue
            suffix = Path(relative).suffix.lower()
            legal_text = Path(relative).name.lower() in LEGAL_TEXT_FILENAMES and "/" not in relative
            if (suffix not in ALLOWED_TEXT_SUFFIXES and not legal_text) or Path(relative).name.lower() in SENSITIVE_FILENAMES:
                skipped.append(relative)
                continue
            if legal_text and len(data) > 64 * 1024:
                skipped.append(relative)
                continue
            if len(data) > MAX_SKILL_FILE_BYTES:
                raise ExtensionError("أحد ملفات المهارة أكبر من الحد المسموح (128KB).")
            total += len(data)
            if total > MAX_SKILL_TOTAL_BYTES:
                raise ExtensionError("إجمالي ملفات المهارة تجاوز الحد المسموح (3MB).")
            if b"\x00" in data[:4096]:
                skipped.append(relative)
                continue
            try:
                data.decode("utf-8")
            except UnicodeError:
                skipped.append(relative)
                continue
            selected[relative] = data
        if len(selected) > MAX_SKILL_FILES:
            raise ExtensionError("المهارة تحتوي ملفات أكثر من الحد المسموح.")
        return selected, skipped

    def preview_skill_from_manifest(self, manifest_path: str | Path) -> SkillInstallPreview:
        """Import a selected SKILL.md and only its supported resource folders."""
        source = Path(manifest_path).expanduser()
        if source.is_symlink() or not source.is_file() or source.name.casefold() != "skill.md":
            raise ExtensionError("اختر ملفًا اسمه SKILL.md داخل مجلد المهارة.")
        root_raw = source.parent
        if root_raw.is_symlink():
            raise ExtensionError("مجلد ملف SKILL.md رابط رمزي؛ تم رفض الاستيراد.")
        try:
            root = root_raw.resolve(strict=True)
            raw_entries: dict[str, bytes] = {"SKILL.md": source.read_bytes()}
            total = len(raw_entries["SKILL.md"])
            if total > MAX_SKILL_FILE_BYTES:
                raise ExtensionError("ملف SKILL.md أكبر من الحد المسموح (128KB).")
            scanned = 0
            for current, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
                base = Path(current)
                for dirname in dirnames:
                    if (base / dirname).is_symlink():
                        raise ExtensionError("مجلد المهارة يحتوي رابطًا رمزيًا؛ تم رفض الاستيراد.")
                current_parts = base.relative_to(root).parts
                if not current_parts:
                    dirnames[:] = [
                        name for name in dirnames
                        if name in {"references", "assets", "scripts"}
                    ]
                elif len(current_parts) >= 3:
                    dirnames[:] = []
                for filename in filenames:
                    path = base / filename
                    if path == source:
                        continue
                    scanned += 1
                    if scanned > MAX_ARCHIVE_ENTRIES:
                        raise ExtensionError("المجلد يحتوي ملفات أكثر من حد الفحص.")
                    if path.is_symlink():
                        raise ExtensionError("المجلد يحتوي رابطًا رمزيًا؛ تم رفض الاستيراد.")
                    relative = path.relative_to(root).as_posix()
                    self._safe_archive_path(relative)
                    top = relative.split("/", 1)[0]
                    if "/" not in relative and Path(relative).name.lower() not in LEGAL_TEXT_FILENAMES:
                        continue
                    if "/" in relative and top not in {"references", "assets", "scripts"}:
                        continue
                    suffix = path.suffix.lower()
                    legal_text = "/" not in relative and Path(relative).name.lower() in LEGAL_TEXT_FILENAMES
                    if suffix not in ALLOWED_TEXT_SUFFIXES and not legal_text:
                        continue
                    size = path.stat().st_size
                    if size > (64 * 1024 if legal_text else MAX_SKILL_FILE_BYTES):
                        continue
                    total += size
                    if total > MAX_SKILL_TOTAL_BYTES:
                        raise ExtensionError("إجمالي ملفات المهارة تجاوز الحد المسموح (3MB).")
                    raw_entries[relative] = path.read_bytes()
        except ExtensionError:
            raise
        except OSError as exc:
            raise ExtensionError(f"تعذر قراءة ملف SKILL.md أو موارده ({type(exc).__name__}).") from None
        selected, skipped = self._select_skill_text_files(raw_entries)
        return self._build_skill_preview(
            selected,
            skipped,
            source_url="local-import://manifest",
            owner="local",
            repository=root.name,
            revision="local",
            expected_folder_name=None,
            source_kind="local",
        )

    def preview_skill_from_archive(self, archive_path: str | Path) -> SkillInstallPreview:
        """Inspect a user-selected local ZIP; no files are extracted or executed."""
        source = Path(archive_path).expanduser()
        if source.is_symlink() or not source.is_file():
            raise ExtensionError("اختر ملف ZIP محليًا صالحًا وغير مرتبط برابط رمزي.")
        try:
            if source.stat().st_size > MAX_ARCHIVE_BYTES:
                raise ExtensionError("حزمة المهارة أكبر من الحد المسموح (12MB).")
            archive = zipfile.ZipFile(source, "r")
        except (OSError, zipfile.BadZipFile):
            raise ExtensionError("تعذر فتح الملف؛ تأكد أنه ZIP صالح وغير تالف.") from None

        try:
            infos = archive.infolist()
            if not infos or len(infos) > MAX_ARCHIVE_ENTRIES:
                raise ExtensionError("حزمة المهارة فارغة أو تحتوي ملفات أكثر من حد الفحص.")
            indexed: dict[str, zipfile.ZipInfo] = {}
            candidates: set[str] = set()
            uncompressed_total = 0
            for info in infos:
                raw_name = info.filename.rstrip("/")
                if not raw_name:
                    continue
                parts = self._safe_archive_path(raw_name)
                relative = PurePosixPath(*parts).as_posix()
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    raise ExtensionError("الحزمة تحتوي رابطًا رمزيًا؛ تم رفض الاستيراد.")
                if info.is_dir():
                    continue
                if info.flag_bits & 0x1:
                    raise ExtensionError("الأرشيف المشفر غير مدعوم.")
                key = relative.casefold()
                if key in {item.casefold() for item in indexed}:
                    raise ExtensionError("الحزمة تحتوي مسارات مكررة أو متعارضة على Windows.")
                indexed[relative] = info
                uncompressed_total += max(0, int(info.file_size))
                if uncompressed_total > 64 * 1024 * 1024:
                    raise ExtensionError("حجم الملفات بعد فك الضغط يتجاوز الحد الآمن.")
                if PurePosixPath(relative).name == "SKILL.md":
                    parent = str(PurePosixPath(relative).parent)
                    candidates.add("" if parent == "." else parent)

            if len(candidates) != 1:
                raise ExtensionError(
                    "يجب أن يحتوي ZIP على مهارة واحدة فقط بملف SKILL.md واحد. "
                    "افصل المهارات المتعددة إلى حزم مستقلة."
                )
            candidate = next(iter(candidates))
            prefix = candidate + "/" if candidate else ""
            raw_entries: dict[str, bytes] = {}
            selected_total = 0
            for relative, info in indexed.items():
                if not relative.startswith(prefix):
                    continue
                selected_relative = relative[len(prefix):] if prefix else relative
                if not selected_relative or selected_relative == ".veio-extension.json":
                    continue
                if selected_relative.count("/") > 3:
                    continue
                top = selected_relative.split("/", 1)[0]
                if "/" in selected_relative and top not in {"references", "assets", "scripts"}:
                    continue
                suffix = Path(selected_relative).suffix.lower()
                if suffix not in ALLOWED_TEXT_SUFFIXES or Path(selected_relative).name.lower() in SENSITIVE_FILENAMES:
                    continue
                if info.file_size < 0 or info.file_size > MAX_SKILL_FILE_BYTES:
                    raise ExtensionError("أحد ملفات المهارة أكبر من الحد المسموح (128KB).")
                selected_total += info.file_size
                if selected_total > MAX_SKILL_TOTAL_BYTES:
                    raise ExtensionError("إجمالي ملفات المهارة تجاوز الحد المسموح (3MB).")
                if len(raw_entries) >= MAX_SKILL_FILES:
                    raise ExtensionError("المهارة تحتوي ملفات أكثر من الحد المسموح.")
                if info.file_size and info.compress_size == 0:
                    raise ExtensionError("الأرشيف يحتوي نسبة ضغط غير صالحة.")
                if info.compress_size and info.file_size > info.compress_size * 1000:
                    raise ExtensionError("الأرشيف يحتوي نسبة ضغط غير آمنة.")
                try:
                    raw_entries[selected_relative] = archive.read(info)
                except Exception as exc:
                    raise ExtensionError(f"تعذر قراءة ملف من الحزمة ({type(exc).__name__}).") from None
                if len(raw_entries[selected_relative]) != info.file_size:
                    raise ExtensionError("حجم ملف داخل الحزمة غير متطابق.")
        finally:
            archive.close()

        selected, skipped = self._select_skill_text_files(raw_entries)
        folder_name = PurePosixPath(candidate).name if candidate else None
        return self._build_skill_preview(
            selected,
            skipped,
            source_url="local-import://zip",
            owner="local",
            repository="zip",
            revision="local",
            expected_folder_name=folder_name,
            source_kind="local",
        )

    def preview_skill_from_directory(self, directory: str | Path) -> SkillInstallPreview:
        """Inspect a local skill folder without copying, importing, or executing scripts."""
        source = Path(directory).expanduser()
        if source.is_symlink() or not source.is_dir():
            raise ExtensionError("اختر مجلد مهارة محليًا صالحًا وغير مرتبط برابط رمزي.")
        try:
            root = source.resolve(strict=True)
        except OSError:
            raise ExtensionError("تعذر الوصول إلى مجلد المهارة المحدد.") from None

        raw_entries: dict[str, bytes] = {}
        scanned_entries = 0
        selected_total = 0
        try:
            for current, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
                current_path = Path(current)
                safe_dirs = []
                for dirname in dirnames:
                    child = current_path / dirname
                    if child.is_symlink():
                        raise ExtensionError("المجلد يحتوي رابطًا رمزيًا؛ تم رفض الاستيراد.")
                    safe_dirs.append(dirname)
                dirnames[:] = safe_dirs
                for filename in filenames:
                    scanned_entries += 1
                    if scanned_entries > MAX_ARCHIVE_ENTRIES:
                        raise ExtensionError("المجلد يحتوي ملفات أكثر من حد الفحص.")
                    path = current_path / filename
                    if path.is_symlink():
                        raise ExtensionError("المجلد يحتوي رابطًا رمزيًا؛ تم رفض الاستيراد.")
                    relative = path.relative_to(root).as_posix()
                    self._safe_archive_path(relative)
                    if relative == ".veio-extension.json" or relative.count("/") > 3:
                        continue
                    top = relative.split("/", 1)[0]
                    if "/" in relative and top not in {"references", "assets", "scripts"}:
                        continue
                    suffix = path.suffix.lower()
                    if suffix not in ALLOWED_TEXT_SUFFIXES or path.name.lower() in SENSITIVE_FILENAMES:
                        continue
                    try:
                        size = path.stat().st_size
                        if size > MAX_SKILL_FILE_BYTES:
                            raise ExtensionError("أحد ملفات المهارة أكبر من الحد المسموح (128KB).")
                        selected_total += size
                        if selected_total > MAX_SKILL_TOTAL_BYTES:
                            raise ExtensionError("إجمالي ملفات المهارة تجاوز الحد المسموح (3MB).")
                        if len(raw_entries) >= MAX_SKILL_FILES:
                            raise ExtensionError("المهارة تحتوي ملفات أكثر من الحد المسموح.")
                        raw_entries[relative] = path.read_bytes()
                    except ExtensionError:
                        raise
                    except OSError as exc:
                        raise ExtensionError(f"تعذر قراءة ملف من المجلد ({type(exc).__name__}).") from None
        except ExtensionError:
            raise
        except OSError as exc:
            raise ExtensionError(f"تعذر فحص مجلد المهارة ({type(exc).__name__}).") from None

        selected, skipped = self._select_skill_text_files(raw_entries)
        return self._build_skill_preview(
            selected,
            skipped,
            source_url="local-import://directory",
            owner="local",
            repository=root.name,
            revision="local",
            expected_folder_name=root.name,
            source_kind="local",
        )

    @staticmethod
    def _claude_frontmatter(markdown: str, fallback_name: str) -> tuple[dict[str, Any], str]:
        if len(markdown.encode("utf-8")) > MAX_SKILL_FILE_BYTES:
            raise ExtensionError("ملف Markdown الخاص بمكوّن Claude أكبر من الحد المسموح.")
        lines = markdown.splitlines()
        if lines and lines[0].strip() == "---":
            end = next((index for index in range(1, len(lines)) if lines[index].strip() == "---"), None)
            if end is None:
                raise ExtensionError("بيانات YAML في مكوّن Claude غير مكتملة.")
            try:
                import yaml
                metadata = yaml.safe_load("\n".join(lines[1:end]))
            except ImportError:
                raise ExtensionError("PyYAML مطلوب لقراءة مكوّن Claude.") from None
            except Exception as exc:
                raise ExtensionError(f"بيانات مكوّن Claude غير صالحة ({type(exc).__name__}).") from None
            if metadata is None:
                metadata = {}
            if not isinstance(metadata, dict):
                raise ExtensionError("مقدمة YAML في مكوّن Claude يجب أن تكون حقولًا.")
            body = "\n".join(lines[end + 1:]).strip()
        else:
            metadata = {}
            body = markdown.strip()
        name = str(metadata.get("name") or fallback_name).strip()
        description = str(metadata.get("description") or "").strip()
        if not description:
            first_heading = next((line.lstrip("# ").strip() for line in body.splitlines() if line.startswith("#")), "")
            description = first_heading or f"إرشادات مستوردة من Claude: {name}"
        return metadata, body

    @staticmethod
    def _claude_safe_slug(*parts: str) -> str:
        combined = "-".join(str(part or "") for part in parts)
        slug = re.sub(r"[^a-z0-9]+", "-", combined.lower()).strip("-")
        slug = re.sub(r"-+", "-", slug)[:64].rstrip("-")
        if not slug or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
            raise ExtensionError("تعذر إنشاء اسم مهارة صالح من مكوّن Claude.")
        return slug

    @classmethod
    def _normalize_claude_component(
        cls,
        markdown: str,
        *,
        plugin_name: str,
        component_name: str,
        component_type: str,
    ) -> tuple[str, str, str]:
        metadata, body = cls._claude_frontmatter(markdown, component_name)
        original_name = str(metadata.get("name") or component_name).strip()
        name = cls._claude_safe_slug(plugin_name, component_type, original_name)
        description = str(metadata.get("description") or "").strip()
        if not description:
            first_heading = next((line.lstrip("# ").strip() for line in body.splitlines() if line.startswith("#")), "")
            description = first_heading or f"إرشادات {component_type} مستوردة من إضافة Claude {plugin_name}."
        description = description[:1024].strip() or f"إرشادات مستوردة من Claude {plugin_name}."
        normalized: dict[str, Any] = {
            "name": name,
            "description": description,
        }
        license_name = metadata.get("license")
        if isinstance(license_name, str) and len(license_name) <= 256:
            normalized["license"] = license_name
        compatibility = metadata.get("compatibility")
        if isinstance(compatibility, str) and 1 <= len(compatibility) <= 500:
            normalized["compatibility"] = compatibility
        allowed_tools = metadata.get("allowed-tools")
        if isinstance(allowed_tools, list) and all(isinstance(item, str) for item in allowed_tools):
            normalized["allowed-tools"] = " ".join(allowed_tools)
        elif isinstance(allowed_tools, str):
            normalized["allowed-tools"] = allowed_tools[:2000]
        extra: dict[str, str] = {
            "source_platform": "claude-code",
            "source_component": component_type,
            "source_plugin": plugin_name,
            "source_component_name": original_name[:128],
        }
        version = metadata.get("version")
        if isinstance(version, (str, int, float)):
            extra["source_version"] = str(version)[:80]
        argument_hint = metadata.get("argument-hint")
        if isinstance(argument_hint, str):
            extra["argument_hint"] = argument_hint[:256]
        normalized["metadata"] = extra
        try:
            import yaml
            frontmatter = yaml.safe_dump(
                normalized, allow_unicode=True, sort_keys=False, default_flow_style=False
            ).strip()
        except ImportError:
            raise ExtensionError("PyYAML مطلوب لتحويل مكوّن Claude إلى مهارة VEIO.") from None
        caution = (
            f"> تم استيراد هذا المكوّن من Claude Code بوصفه إرشادات فقط ({component_type}). "
            "لا يتحول إلى أمر Slash قابل للتنفيذ أو وكيل فرعي مستقل داخل VEIO. "
            "أي allowed-tools أو صلاحيات مذكورة في المصدر لا تمنح صلاحيات داخل VEIO.\n\n"
        )
        if component_type == "command":
            caution += "> ملاحظة: المتغيرات مثل $ARGUMENTS و${CLAUDE_PLUGIN_ROOT} لا يتم توسيعها تلقائيًا؛ اطلب من المستخدم توضيح المدخلات عند الحاجة.\n\n"
        if component_type == "agent":
            caution += "> ملاحظة: هذا التحويل لا ينشئ عملية Agent معزولة ولا يفرض نموذج Claude أو صلاحياته الأصلية.\n\n"
        output = f"---\n{frontmatter}\n---\n\n{caution}{body}\n"
        return name, description, output

    def preview_claude_plugin_from_archive(
        self,
        archive_path: str | Path,
        fallback_name: str | None = None,
        source_url: str | None = None,
        revision: str = "local",
        commit_sha: str | None = None,
    ) -> ClaudePluginPreview:
        """Inspect a Claude Code plugin archive or directory and convert declarative guidance only."""
        source = Path(archive_path).expanduser()
        if source.is_dir():
            return self.preview_claude_plugin_from_directory(source)
        if source.is_symlink() or not source.is_file():
            raise ExtensionError("اختر ملف Claude Plugin ZIP صالحًا وغير مرتبط برابط رمزي.")
        try:
            if source.stat().st_size > MAX_ARCHIVE_BYTES:
                raise ExtensionError("حزمة Claude Plugin أكبر من الحد المسموح (12MB).")
            archive = zipfile.ZipFile(source, "r")
        except (OSError, zipfile.BadZipFile):
            raise ExtensionError("تعذر فتح Claude Plugin؛ تأكد أنه ZIP صالح وغير تالف.") from None

        entries: dict[str, bytes] = {}
        plugin_roots: set[str] = set()
        uncompressed_total = 0
        try:
            infos = archive.infolist()
            if not infos or len(infos) > MAX_ARCHIVE_ENTRIES:
                raise ExtensionError("حزمة Claude Plugin فارغة أو تحتوي ملفات أكثر من حد الفحص.")
            seen: set[str] = set()
            for info in infos:
                raw_name = info.filename.rstrip("/")
                if not raw_name:
                    continue
                parts = self._safe_archive_path(raw_name)
                relative = PurePosixPath(*parts).as_posix()
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    raise ExtensionError("حزمة Claude Plugin تحتوي رابطًا رمزيًا؛ تم رفض الاستيراد.")
                if info.is_dir():
                    continue
                if info.flag_bits & 0x1:
                    raise ExtensionError("أرشيف Claude Plugin المشفر غير مدعوم.")
                folded = relative.casefold()
                if folded in seen:
                    raise ExtensionError("حزمة Claude Plugin تحتوي مسارات مكررة أو متعارضة على Windows.")
                seen.add(folded)
                uncompressed_total += max(0, int(info.file_size))
                if uncompressed_total > 64 * 1024 * 1024:
                    raise ExtensionError("حجم Claude Plugin بعد فك الضغط يتجاوز الحد الآمن.")
                if relative.endswith("/.claude-plugin/plugin.json"):
                    plugin_roots.add(relative[:-len("/.claude-plugin/plugin.json")])
                elif relative == ".claude-plugin/plugin.json":
                    plugin_roots.add("")
                if info.file_size > MAX_SKILL_FILE_BYTES and (
                    relative.endswith(".md") or relative.endswith(".json")
                ):
                    raise ExtensionError("أحد ملفات تعريف Claude Plugin أكبر من الحد المسموح.")
                if info.file_size > MAX_SKILL_TOTAL_BYTES:
                    continue
                if info.file_size == 0:
                    entries[relative] = b""
                    continue
                suffix = Path(relative).suffix.lower()
                legal_text = Path(relative).name.lower() in LEGAL_TEXT_FILENAMES
                if suffix not in ALLOWED_TEXT_SUFFIXES and not legal_text:
                    continue
                if info.compress_size == 0 or info.file_size > info.compress_size * 1000:
                    raise ExtensionError("الأرشيف يحتوي نسبة ضغط غير آمنة.")
                try:
                    data = archive.read(info)
                    data.decode("utf-8")
                except UnicodeError:
                    continue
                except Exception as exc:
                    raise ExtensionError(f"تعذر قراءة ملف من Claude Plugin ({type(exc).__name__}).") from None
                if len(data) != info.file_size:
                    raise ExtensionError("حجم ملف داخل Claude Plugin غير متطابق.")
                entries[relative] = data
        finally:
            archive.close()

        if len(plugin_roots) > 1:
            raise ExtensionError("الأرشيف يحتوي أكثر من Claude Plugin؛ اختر حزمة مستقلة لكل إضافة.")
        if plugin_roots:
            plugin_root = next(iter(plugin_roots))
        else:
            roots = {PurePosixPath(path).parts[0] for path in entries if PurePosixPath(path).parts}
            plugin_markers = {
                "skills", "commands", "agents", "hooks", "output-styles",
                "outputStyles", "themes", "monitors", "workflows", "bin",
                ".mcp.json", ".lsp.json", "README.md", "README", "SKILL.md",
                "LICENSE", "LICENSE.txt", "LICENSE.md", "NOTICE", "NOTICE.txt",
                "CHANGELOG.md",
            }
            if roots and roots.issubset(plugin_markers):
                plugin_root = ""
            elif len(roots) == 1:
                plugin_root = next(iter(roots))
            else:
                raise ExtensionError("تعذر تحديد مجلد Claude Plugin واحد داخل الأرشيف.")

        prefix = plugin_root + "/" if plugin_root else ""
        package: dict[str, bytes] = {}
        for path, data in entries.items():
            if path.startswith(prefix):
                relative = path[len(prefix):] if prefix else path
                if relative:
                    package[relative] = data

        manifest_data = package.get(".claude-plugin/plugin.json")
        manifest: dict[str, Any] = {}
        if manifest_data is not None:
            try:
                manifest = json.loads(manifest_data.decode("utf-8"))
            except (UnicodeError, ValueError):
                raise ExtensionError("ملف .claude-plugin/plugin.json غير صالح.") from None
            if not isinstance(manifest, dict):
                raise ExtensionError("بيانات plugin.json يجب أن تكون كائن JSON.")
        inferred_name = PurePosixPath(plugin_root).name if plugin_root else (fallback_name or source.stem)
        raw_name = str(manifest.get("name") or inferred_name).strip().lower()
        plugin_name = self._claude_safe_slug(raw_name)
        description = str(manifest.get("description") or f"إضافة Claude Code مستوردة: {plugin_name}").strip()[:1024]
        version = str(manifest.get("version") or "")[:80]
        author_data = manifest.get("author")
        if isinstance(author_data, dict):
            author = str(author_data.get("name") or "")[:160]
        else:
            author = str(author_data or "")[:160]

        legal_files = {
            PurePosixPath(path).name.casefold(): data
            for path, data in package.items()
            if "/" not in path and PurePosixPath(path).name.casefold() in LEGAL_TEXT_FILENAMES
        }
        skill_paths = sorted(
            path for path in package
            if path == "SKILL.md" or (
                path.startswith("skills/") and PurePosixPath(path).name == "SKILL.md"
            )
        )
        previews: list[SkillInstallPreview] = []
        imported_names: set[str] = set()

        for skill_path in skill_paths:
            raw_markdown = package[skill_path].decode("utf-8")
            raw_folder = str(PurePosixPath(skill_path).parent)
            component_name = PurePosixPath(raw_folder).name if raw_folder != "." else plugin_name
            name, skill_description, normalized_md = self._normalize_claude_component(
                raw_markdown,
                plugin_name=plugin_name,
                component_name=component_name,
                component_type="skill",
            )
            if name in imported_names:
                continue
            imported_names.add(name)
            skill_prefix = raw_folder + "/" if raw_folder != "." else ""
            raw_files = {"SKILL.md": normalized_md.encode("utf-8")}
            for legal_name, legal_data in legal_files.items():
                if len(legal_data) <= 64 * 1024:
                    raw_files[legal_name] = legal_data
            for relative, data in package.items():
                if not relative.startswith(skill_prefix) or relative == skill_path:
                    continue
                nested = relative[len(skill_prefix):]
                if not nested or nested.count("/") > 3:
                    continue
                top = nested.split("/", 1)[0]
                if "/" in nested and top not in {"references", "assets", "scripts"}:
                    continue
                if len(data) > MAX_SKILL_FILE_BYTES:
                    continue
                raw_files[nested] = data
            selected, skipped = self._select_skill_text_files(raw_files)
            previews.append(self._build_skill_preview(
                selected,
                skipped,
                source_url="local-import://claude-plugin",
                owner="local",
                repository=plugin_name,
                revision="local",
                expected_folder_name=name,
                source_kind="claude_skill",
            ))

        commands_converted = 0
        agents_converted = 0
        for component_type, folder in (("command", "commands"), ("agent", "agents")):
            for path in sorted(package):
                if not path.startswith(folder + "/") or not path.lower().endswith(".md"):
                    continue
                raw = package[path].decode("utf-8")
                component_path = PurePosixPath(path).relative_to(folder).with_suffix("")
                component_name = component_path.as_posix().replace("/", "-")
                name, component_description, normalized_md = self._normalize_claude_component(
                    raw,
                    plugin_name=plugin_name,
                    component_name=component_name,
                    component_type=component_type,
                )
                if name in imported_names:
                    continue
                imported_names.add(name)
                component_files = {"SKILL.md": normalized_md.encode("utf-8")}
                for legal_name, legal_data in legal_files.items():
                    if len(legal_data) <= 64 * 1024:
                        component_files[legal_name] = legal_data
                selected, skipped = self._select_skill_text_files(component_files)
                previews.append(self._build_skill_preview(
                    selected,
                    skipped,
                    source_url="local-import://claude-plugin",
                    owner="local",
                    repository=plugin_name,
                    revision="local",
                    expected_folder_name=name,
                    source_kind=f"claude_{component_type}",
                ))
                if component_type == "command":
                    commands_converted += 1
                else:
                    agents_converted += 1

        mcp_servers: list[dict[str, Any]] = []
        parsed_mcp: Any = {}
        mcp_data = package.get(".mcp.json")
        if mcp_data is not None:
            try:
                parsed_mcp = json.loads(mcp_data.decode("utf-8"))
            except (UnicodeError, ValueError):
                raise ExtensionError("ملف .mcp.json غير صالح.")
            if isinstance(parsed_mcp, dict) and isinstance(parsed_mcp.get("mcpServers"), dict):
                parsed_mcp = parsed_mcp["mcpServers"]
            if not isinstance(parsed_mcp, dict):
                raise ExtensionError("ملف .mcp.json يجب أن يحتوي تعريفات خوادم MCP.")
        inline_mcp = manifest.get("mcpServers")
        if isinstance(inline_mcp, dict):
            parsed_mcp = {**parsed_mcp, **inline_mcp}
        for server_name, config in list(parsed_mcp.items())[:30]:
            if not isinstance(config, dict):
                continue
            server_type = str(config.get("type") or ("stdio" if config.get("command") else "http" if config.get("url") else "unknown"))[:30]
            endpoint = ""
            raw_endpoint = str(config.get("url") or "")
            if raw_endpoint and server_type in {"http", "sse"}:
                try:
                    parsed_endpoint = urlparse(raw_endpoint)
                    if parsed_endpoint.scheme in {"https", "http"} and parsed_endpoint.hostname:
                        host = parsed_endpoint.hostname
                        if ":" in host and not host.startswith("["):
                            host = f"[{host}]"
                        if parsed_endpoint.port:
                            host += f":{parsed_endpoint.port}"
                        # Never echo URL paths, query strings, fragments, or credentials:
                        # any of them may contain bearer tokens or API keys.
                        endpoint = f"{parsed_endpoint.scheme}://{host}"
                except Exception:
                    endpoint = ""
            env_data = config.get("env") if isinstance(config.get("env"), dict) else {}
            env_names = sorted(
                str(key)[:80] for key in env_data
                if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", str(key))
            )[:30]
            mcp_servers.append({
                "name": str(server_name)[:80],
                "type": server_type,
                "endpoint": endpoint,
                "requires_local_command": bool(config.get("command")),
                "environment_variables": env_names,
                "imported": False,
                "note": "تمت قراءة بيانات الاتصال فقط؛ لم يتم تشغيل الأمر أو الاتصال بالخادم. قيم الأسرار لا تُعرض.",
            })

        hooks: set[str] = set()
        hook_files = [package.get("hooks/hooks.json")]
        inline_hooks = manifest.get("hooks")
        if isinstance(inline_hooks, dict):
            hooks.update(str(key)[:80] for key in inline_hooks)
        for hooks_data in hook_files:
            if hooks_data is None:
                continue
            try:
                parsed_hooks = json.loads(hooks_data.decode("utf-8"))
            except (UnicodeError, ValueError):
                raise ExtensionError("ملف hooks/hooks.json غير صالح.")
            if isinstance(parsed_hooks, dict):
                hook_map = parsed_hooks.get("hooks", parsed_hooks)
                if isinstance(hook_map, dict):
                    hooks.update(str(key)[:80] for key in hook_map)
        unsupported = []
        for prefix_name, label in (
            ("output-styles/", "Output Styles"),
            ("outputStyles/", "Output Styles"),
            ("hooks/", "Hooks التنفيذية"),
            ("bin/", "ملفات تنفيذية"),
            ("workflows/", "Workflows التنفيذية"),
            ("monitors/", "Monitors"),
            ("themes/", "Themes"),
            (".lsp.json", "LSP servers"),
        ):
            if any(path.startswith(prefix_name) if prefix_name.endswith("/") else path == prefix_name for path in package):
                unsupported.append(label)
        if hooks:
            unsupported.append("Hooks: تُعرض كمرجع فقط ولا تُنفّذ")
        if any(path.startswith("agents/") for path in package):
            unsupported.append("تكوين Agent الأصلي (model/tools/permissionMode): غير محفوظ ولا يُفرض على VEIO")
        if mcp_servers:
            unsupported.append("MCP: معاينة يدوية فقط؛ لم يتم حفظ الخوادم أو الاتصال بها")
        if agents_converted:
            unsupported.append("Agents: حُوّلت إلى Skills إرشادية وليست Subagents مستقلة")
        if commands_converted:
            unsupported.append("Commands: حُوّلت إلى Skills إرشادية وليست أوامر Slash قابلة للتنفيذ")
        if not previews and not mcp_servers and not hooks:
            raise ExtensionError("لم يتم العثور على Skills أو Commands أو Agents أو تكاملات معروفة داخل الحزمة.")

        return ClaudePluginPreview(
            source_url=str(source_url or "local-import://claude-plugin"),
            name=plugin_name,
            description=description,
            version=version,
            author=author,
            skills=tuple(previews),
            commands_converted=commands_converted,
            agents_converted=agents_converted,
            mcp_servers=tuple(mcp_servers),
            hook_events=tuple(sorted(hooks)),
            unsupported_components=tuple(dict.fromkeys(unsupported)),
            revision=str(revision or "local")[:200],
            commit_sha=commit_sha if isinstance(commit_sha, str) and re.fullmatch(r"[0-9a-f]{40}", commit_sha) else None,
        )

    def preview_claude_plugin_from_github(
        self,
        source_url: str,
        branch: str | None = None,
    ) -> ClaudePluginPreview:
        """Download one explicitly selected Claude plugin folder from trusted GitHub."""
        owner, repository, revision, plugin_path = self._parse_github_source(source_url, branch)
        if plugin_path is not None:
            self._safe_archive_path(plugin_path)
        if plugin_path is None:
            raise ExtensionError(
                "اختر رابط مجلد الإضافة المحدد من GitHub (/tree/branch/path)، "
                "لأن المستودع قد يحتوي أكثر من Claude Plugin."
            )
        if not revision:
            revision = self._default_branch(owner, repository)
        commit_sha = self._resolve_commit_sha(owner, repository, revision)
        archive_bytes = self._download_archive(owner, repository, commit_sha or revision)
        try:
            archive = zipfile.ZipFile(io.BytesIO(archive_bytes), "r")
        except (zipfile.BadZipFile, OSError):
            raise ExtensionError("أرشيف GitHub الذي تم تنزيله ليس ZIP صالحًا.") from None

        try:
            infos = archive.infolist()
            if not infos or len(infos) > MAX_ARCHIVE_ENTRIES:
                raise ExtensionError("مستودع GitHub فارغ أو يحتوي ملفات أكثر من حد الفحص.")
            root_names: set[str] = set()
            indexed: dict[str, zipfile.ZipInfo] = {}
            seen_paths: set[str] = set()
            for info in infos:
                raw_name = info.filename.rstrip("/")
                if not raw_name:
                    continue
                parts = self._safe_archive_path(raw_name)
                root_names.add(parts[0])
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    raise ExtensionError("أرشيف GitHub يحتوي رابطًا رمزيًا؛ تم رفض الاستيراد.")
                if info.is_dir():
                    continue
                if info.flag_bits & 0x1:
                    raise ExtensionError("أرشيف GitHub المشفر غير مدعوم.")
                relative = PurePosixPath(*parts[1:]).as_posix()
                if not relative:
                    continue
                folded = relative.casefold()
                if folded in seen_paths:
                    raise ExtensionError("أرشيف GitHub يحتوي مسارات مكررة أو متعارضة على Windows.")
                seen_paths.add(folded)
                indexed[relative] = info
            if len(root_names) != 1:
                raise ExtensionError("بنية أرشيف GitHub غير متوقعة.")
            prefix = plugin_path.strip("/") + "/"
            matching = {
                relative[len(prefix):]: info
                for relative, info in indexed.items()
                if relative.startswith(prefix) and relative[len(prefix):]
            }
            if ".claude-plugin/plugin.json" not in matching:
                raise ExtensionError(
                    "المجلد المحدد لا يحتوي .claude-plugin/plugin.json. "
                    "استخدم رابط مجلد الإضافة نفسه وليس مجلد المستودع العام."
                )
            total = 0
            with tempfile.TemporaryDirectory(prefix="veio-claude-github-") as temp:
                selected_archive_path = Path(temp) / "claude-plugin.zip"
                try:
                    with zipfile.ZipFile(
                        selected_archive_path, "w", compression=zipfile.ZIP_DEFLATED
                    ) as selected_archive:
                        for relative, info in matching.items():
                            if info.file_size > MAX_SKILL_FILE_BYTES and (
                                relative.endswith(".md") or relative.endswith(".json")
                            ):
                                raise ExtensionError("أحد ملفات الإضافة أكبر من الحد المسموح (128KB).")
                            total += max(0, int(info.file_size))
                            if total > MAX_ARCHIVE_BYTES:
                                raise ExtensionError("حجم الإضافة المحددة تجاوز الحد المسموح (12MB).")
                            data = archive.read(info)
                            if len(data) != info.file_size:
                                raise ExtensionError("حجم أحد ملفات GitHub غير متطابق.")
                            selected_archive.writestr(relative, data)
                except ExtensionError:
                    raise
                except Exception as exc:
                    raise ExtensionError(f"تعذر تجهيز أرشيف الإضافة المحددة ({type(exc).__name__}).") from None
                fallback_name = PurePosixPath(plugin_path).name
                return self.preview_claude_plugin_from_archive(
                    selected_archive_path,
                    fallback_name=fallback_name,
                    source_url=str(source_url),
                    revision=revision,
                    commit_sha=commit_sha,
                )
        finally:
            archive.close()

    def preview_claude_plugin_from_directory(self, directory: str | Path) -> ClaudePluginPreview:
        """Package a selected Claude plugin folder into a bounded temporary ZIP for inspection."""
        source = Path(directory).expanduser()
        if source.is_symlink() or not source.is_dir():
            raise ExtensionError("اختر مجلد Claude Plugin صالحًا وغير مرتبط برابط رمزي.")
        try:
            root = source.resolve(strict=True)
        except OSError:
            raise ExtensionError("تعذر الوصول إلى مجلد Claude Plugin المحدد.") from None
        entries: list[tuple[str, bytes]] = []
        total = 0
        scanned = 0
        try:
            for current, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
                base = Path(current)
                for dirname in dirnames:
                    if (base / dirname).is_symlink():
                        raise ExtensionError("مجلد Claude Plugin يحتوي رابطًا رمزيًا؛ تم رفض الاستيراد.")
                dirnames[:] = [name for name in dirnames if not (base / name).is_symlink()]
                for filename in filenames:
                    scanned += 1
                    if scanned > MAX_ARCHIVE_ENTRIES:
                        raise ExtensionError("مجلد Claude Plugin يحتوي ملفات أكثر من حد الفحص.")
                    path = base / filename
                    if path.is_symlink():
                        raise ExtensionError("مجلد Claude Plugin يحتوي رابطًا رمزيًا؛ تم رفض الاستيراد.")
                    relative = path.relative_to(root).as_posix()
                    self._safe_archive_path(relative)
                    if (
                        Path(relative).suffix.lower() not in ALLOWED_TEXT_SUFFIXES
                        and Path(relative).name.lower() not in LEGAL_TEXT_FILENAMES
                    ):
                        continue
                    size = path.stat().st_size
                    if size > MAX_SKILL_FILE_BYTES:
                        if relative.endswith(".md") or relative.endswith(".json"):
                            raise ExtensionError("أحد ملفات Markdown أو JSON في الإضافة أكبر من الحد المسموح.")
                        continue
                    data = path.read_bytes()
                    try:
                        data.decode("utf-8")
                    except UnicodeError:
                        continue
                    total += len(data)
                    if total > MAX_ARCHIVE_BYTES:
                        raise ExtensionError("حجم ملفات Claude Plugin النصية تجاوز 12MB.")
                    entries.append((relative, data))
        except ExtensionError:
            raise
        except OSError as exc:
            raise ExtensionError(f"تعذر فحص مجلد Claude Plugin ({type(exc).__name__}).") from None

        if not entries:
            raise ExtensionError("مجلد Claude Plugin لا يحتوي ملفات نصية قابلة للفحص.")
        with tempfile.TemporaryDirectory(prefix="veio-claude-plugin-preview-") as temp:
            archive_path = Path(temp) / "claude-plugin.zip"
            try:
                with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                    for relative, data in entries:
                        archive.writestr(relative, data)
            except OSError as exc:
                raise ExtensionError(f"تعذر تجهيز معاينة Claude Plugin ({type(exc).__name__}).") from None
            return self.preview_claude_plugin_from_archive(archive_path, fallback_name=root.name)

    def install_claude_plugin_preview(
        self,
        preview: ClaudePluginPreview,
        allow_high_risk: bool = False,
    ) -> dict[str, Any]:
        """Install converted skill guidance only; commands, agents, MCP, and hooks stay inert."""
        if not isinstance(preview, ClaudePluginPreview) or not preview.skills:
            raise ExtensionError("معاينة Claude Plugin لا تحتوي مهارات قابلة للتثبيت.")
        risks = [str(item.audit.get("risk_level", "unknown")) for item in preview.skills]
        if any(level in {"critical", "unknown"} for level in risks):
            raise ExtensionError("تم رفض الحزمة بسبب مهارة تحمل مؤشرات حرجة أو نتيجة فحص غير معروفة.")
        if any(level == "high" or item.audit.get("truncated") for level, item in zip(risks, preview.skills)) and not allow_high_risk:
            raise ExtensionError("تحتوي الحزمة على مهارة مرتفعة الخطورة أو فحص غير مكتمل؛ يلزم تأكيد إضافي بعد مراجعتها.")

        root_raw = self.skills_root
        if root_raw.is_symlink():
            raise ExtensionError("مجلد مهارات المستخدم رابط رمزي؛ تم رفض التثبيت.")
        try:
            root_raw.mkdir(parents=True, exist_ok=True)
            root = root_raw.resolve(strict=True)
        except OSError as exc:
            raise ExtensionError(f"تعذر تجهيز مجلد المهارات ({type(exc).__name__}).") from None
        names = [item.name for item in preview.skills]
        if len(set(names)) != len(names):
            raise ExtensionError("الحزمة تحتوي أسماء مهارات متكررة.")
        if self.skill_registry is not None:
            existing = {item["name"] for item in self.skill_registry.list_skills()}
            conflict = existing.intersection(names)
            if conflict:
                raise ExtensionError("توجد مهارات بنفس الأسماء بالفعل: " + ", ".join(sorted(conflict)[:8]))
        destinations = [root / name for name in names]
        if any(path.exists() or path.is_symlink() for path in destinations):
            raise ExtensionError("يوجد مجلد مثبت مسبقًا باسم إحدى مهارات الحزمة؛ لم يتم تغيير شيء.")

        stage_root = Path(tempfile.mkdtemp(prefix=".veio-claude-import-", dir=str(root)))
        installed: list[Path] = []
        try:
            for item in preview.skills:
                stage = stage_root / item.name
                stage.mkdir()
                for relative, data in item.files:
                    safe = PurePosixPath(str(relative))
                    if "\\" in str(relative) or "\x00" in str(relative) or safe.is_absolute() or any(part in {"", ".", ".."} for part in safe.parts):
                        raise ExtensionError("المعاينة تحتوي مسار ملف غير آمن.")
                    target = stage.joinpath(*safe.parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                metadata = {
                    "manager": "VEIO Extension Manager",
                    "source": preview.source_url,
                    "source_kind": item.source_kind,
                    "repository": f"claude-plugin/{preview.name}",
                    "revision": preview.revision,
                    "commit_sha": preview.commit_sha,
                    "installed_name": item.name,
                    "claude_plugin": preview.name,
                    "installed_at": datetime.now(timezone.utc).isoformat(),
                }
                (stage / ".veio-extension.json").write_text(
                    json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                SkillRegistry._parse_manifest(
                    stage / "SKILL.md", item.name, "user",
                    max_manifest_bytes=64 * 1024, max_body_chars=50_000,
                )
                final_audit = scan_skill_directory(stage)
                if final_audit.get("risk_level") in {"critical", "unknown"}:
                    raise ExtensionError(f"فشل فحص الأمان النهائي للمهارة {item.name}.")
                if (final_audit.get("risk_level") == "high" or final_audit.get("truncated")) and not allow_high_risk:
                    raise ExtensionError(f"المهارة {item.name} تتطلب تأكيدًا إضافيًا بسبب الخطورة أو عدم اكتمال الفحص.")
            for item in preview.skills:
                destination = root / item.name
                os.replace(str(stage_root / item.name), str(destination))
                installed.append(destination)
        except Exception as exc:
            for destination in reversed(installed):
                shutil.rmtree(destination, ignore_errors=True)
            if isinstance(exc, ExtensionError):
                raise
            raise ExtensionError(f"فشل تثبيت حزمة Claude Plugin ({type(exc).__name__}).") from None
        finally:
            shutil.rmtree(stage_root, ignore_errors=True)

        if self.skill_registry is not None:
            self.skill_registry.refresh()
        return {
            "plugin": preview.name,
            "skills": names,
            "installed_count": len(names),
            "mcp_server_count": len(preview.mcp_servers),
            "hooks_listed": len(preview.hook_events),
            "message": "تم استيراد المهارات الإرشادية فقط. الأوامر والوكلاء وخوادم MCP والـHooks لم يتم تشغيلها.",
        }

    def preview_skill_from_github(self, source_url: str, branch: str | None = None) -> SkillInstallPreview:
        """Download, validate and audit one selected GitHub skill without installing it."""
        owner, repository, revision, skill_path = self._parse_github_source(source_url, branch)
        if revision is None:
            revision = self._default_branch(owner, repository)
        commit_sha = self._resolve_commit_sha(owner, repository, revision)
        archive_bytes = self._download_archive(owner, repository, commit_sha or revision)
        try:
            archive = zipfile.ZipFile(io.BytesIO(archive_bytes))
        except (zipfile.BadZipFile, OSError):
            raise ExtensionError("ملف GitHub الذي تم تنزيله ليس ZIP صالحًا.") from None

        try:
            infos = archive.infolist()
            if len(infos) > MAX_ARCHIVE_ENTRIES:
                raise ExtensionError("المستودع يحتوي عدد ملفات أكبر من حد الفحص.")
            root_names: set[str] = set()
            indexed: dict[str, zipfile.ZipInfo] = {}
            candidates = set()
            for info in infos:
                parts = self._safe_archive_path(info.filename.rstrip("/"))
                root_names.add(parts[0])
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    raise ExtensionError("الأرشيف يحتوي رابطًا رمزيًا؛ تم رفض تثبيت المهارة.")
                if info.is_dir():
                    continue
                if info.flag_bits & 0x1:
                    raise ExtensionError("الأرشيف المشفر غير مدعوم.")
                relative_parts = parts[1:]
                if not relative_parts:
                    continue
                relative = PurePosixPath(*relative_parts).as_posix()
                if relative in indexed:
                    raise ExtensionError("الأرشيف يحتوي مسار ملف مكررًا.")
                indexed[relative] = info
                if PurePosixPath(relative).name.casefold() == "skill.md":
                    parent = str(PurePosixPath(relative).parent)
                    candidates.add("" if parent == "." else parent)
            if len(root_names) != 1:
                raise ExtensionError("بنية أرشيف GitHub غير متوقعة.")

            if skill_path is not None:
                candidate = skill_path.strip("/")
                if candidate not in candidates:
                    raise ExtensionError("لم يتم العثور على SKILL.md في المجلد المحدد.")
            else:
                unique = sorted(candidates)
                if len(unique) != 1:
                    raise ExtensionError(
                        "المستودع يحتوي أكثر من مهارة أو لا يحتوي مهارة واضحة؛ أرسل رابط مجلد المهارة المحدد (/tree/branch/path)."
                    )
                candidate = unique[0]

            prefix = candidate + "/" if candidate else ""
            selected: dict[str, bytes] = {}
            skipped: list[str] = []
            selected_total = 0
            for path, info in indexed.items():
                if not path.startswith(prefix):
                    continue
                relative = path[len(prefix):] if prefix else path
                if not relative or relative.count("/") > 3:
                    skipped.append(relative or path)
                    continue
                top = relative.split("/", 1)[0]
                if "/" in relative and top not in {"references", "assets", "scripts"}:
                    skipped.append(relative)
                    continue
                suffix = Path(relative).suffix.lower()
                if suffix not in ALLOWED_TEXT_SUFFIXES or Path(relative).name.lower() in SENSITIVE_FILENAMES:
                    skipped.append(relative)
                    continue
                if info.file_size < 0 or info.file_size > MAX_SKILL_FILE_BYTES:
                    raise ExtensionError("أحد ملفات المهارة أكبر من الحد المسموح (128KB).")
                selected_total += info.file_size
                if selected_total > MAX_SKILL_TOTAL_BYTES:
                    raise ExtensionError("إجمالي ملفات المهارة تجاوز الحد المسموح (3MB).")
                if info.file_size and info.compress_size == 0:
                    raise ExtensionError("الأرشيف يحتوي نسبة ضغط غير صالحة.")
                if info.compress_size and info.file_size > info.compress_size * 1000:
                    raise ExtensionError("الأرشيف يحتوي نسبة ضغط غير آمنة.")
                try:
                    data = archive.read(info)
                except Exception as exc:
                    raise ExtensionError(f"تعذر قراءة ملف من الأرشيف ({type(exc).__name__}).") from None
                if len(data) != info.file_size or b"\x00" in data[:4096]:
                    raise ExtensionError("أحد ملفات المهارة ليس ملف نص UTF-8 صالحًا.")
                try:
                    data.decode("utf-8")
                except UnicodeError:
                    skipped.append(relative)
                    continue
                selected[relative] = data

            # Preserve repository-level license/notice files when a skill is
            # installed from a nested folder (for example Slack's MIT plugin).
            # Only a small allowlist of UTF-8 legal text files is copied.
            for legal_name in (
                "LICENSE", "LICENSE.txt", "LICENSE.md",
                "NOTICE", "NOTICE.txt", "COPYING", "COPYING.txt",
            ):
                legal_info = indexed.get(legal_name)
                if legal_info is None or legal_name in selected:
                    continue
                if legal_info.file_size < 0 or legal_info.file_size > 64 * 1024:
                    raise ExtensionError("ملف الترخيص في جذر المستودع أكبر من الحد المسموح.")
                if legal_info.file_size and legal_info.compress_size == 0:
                    raise ExtensionError("ملف الترخيص في جذر المستودع يحتوي نسبة ضغط غير صالحة.")
                if legal_info.compress_size and legal_info.file_size > legal_info.compress_size * 1000:
                    raise ExtensionError("ملف الترخيص في جذر المستودع يحتوي نسبة ضغط غير آمنة.")
                try:
                    legal_data = archive.read(legal_info)
                    legal_data.decode("utf-8")
                except Exception as exc:
                    raise ExtensionError(f"تعذر قراءة ملف الترخيص من المصدر ({type(exc).__name__}).") from None
                if len(legal_data) != legal_info.file_size or b"\x00" in legal_data[:4096]:
                    raise ExtensionError("ملف الترخيص في جذر المستودع ليس نص UTF-8 صالحًا.")
                selected_total += legal_info.file_size
                if selected_total > MAX_SKILL_TOTAL_BYTES:
                    raise ExtensionError("إجمالي ملفات المهارة والترخيص تجاوز الحد المسموح (3MB).")
                selected[legal_name] = legal_data
        finally:
            archive.close()

        return self._build_skill_preview(
            selected,
            skipped,
            source_url=source_url,
            owner=owner,
            repository=repository,
            revision=revision,
            expected_folder_name=PurePosixPath(candidate).name if candidate else None,
            commit_sha=commit_sha,
            source_kind="github",
        )

    def install_skill_preview(self, preview: SkillInstallPreview, allow_high_risk: bool = False) -> dict[str, Any]:
        """Install a reviewed preview atomically; scripts remain inert."""
        if not isinstance(preview, SkillInstallPreview):
            raise ExtensionError("معاينة المهارة غير صالحة أو منتهية.")
        risk = str(preview.audit.get("risk_level", "unknown"))
        if risk in {"critical", "unknown"}:
            raise ExtensionError("تم رفض المهارة بسبب مؤشرات حرجة أو نتيجة فحص غير معروفة.")
        if (risk == "high" or preview.audit.get("truncated")) and not allow_high_risk:
            raise ExtensionError("المهارة تحمل مؤشرات مرتفعة أو فحصًا غير مكتمل؛ يلزم تأكيد مراجعة إضافي.")
        if not preview.files or not any(name == "SKILL.md" for name, _ in preview.files):
            raise ExtensionError("المعاينة لا تحتوي ملف SKILL.md صالحًا.")

        if self.skill_registry is not None:
            existing = {item["name"]: item for item in self.skill_registry.list_skills()}
            current = existing.get(preview.name)
            if current and current.get("scope") != "user":
                raise ExtensionError("يوجد اسم مماثل لمهارة مدمجة أو موثوقة؛ لن نستبدلها.")
            if current:
                raise ExtensionError("المهارة مثبتة بالفعل. احذف نسخة المستخدم أولًا قبل تثبيت إصدار آخر.")

        root = self.skills_root
        if root.is_symlink():
            raise ExtensionError("مجلد مهارات المستخدم رابط رمزي؛ تم رفض التثبيت.")
        try:
            root.mkdir(parents=True, exist_ok=True)
            root = root.resolve(strict=True)
        except OSError as exc:
            raise ExtensionError(f"تعذر تجهيز مجلد المهارات ({type(exc).__name__}).") from None
        destination = root / preview.name
        if destination.exists() or destination.is_symlink():
            raise ExtensionError("مجلد المهارة موجود بالفعل.")
        temp_root = Path(tempfile.mkdtemp(prefix=".veio-extension-", dir=str(root)))
        staged = temp_root / preview.name
        try:
            staged.mkdir()
            for relative, data in preview.files:
                raw_relative = str(relative)
                safe = PurePosixPath(raw_relative)
                if "\\" in raw_relative or "\x00" in raw_relative or safe.is_absolute() or any(part in {"", ".", ".."} for part in safe.parts):
                    raise ExtensionError("المعاينة تحتوي مسار ملف غير آمن.")
                target = staged.joinpath(*safe.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            metadata = {
                "manager": "VEIO Extension Manager",
                "source": preview.source_url,
                "source_kind": preview.source_kind,
                "repository": f"{preview.owner}/{preview.repository}",
                "revision": preview.revision,
                "commit_sha": preview.commit_sha,
                "installed_name": preview.name,
                "installed_at": datetime.now(timezone.utc).isoformat(),
            }
            (staged / ".veio-extension.json").write_text(
                json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            SkillRegistry._parse_manifest(
                staged / "SKILL.md", preview.name, "user",
                max_manifest_bytes=64 * 1024, max_body_chars=50_000,
            )
            final_audit = scan_skill_directory(staged)
            if final_audit.get("risk_level") in {"critical", "unknown"}:
                raise ExtensionError("فشل فحص أمان الملفات بعد تجهيزها.")
            if (final_audit.get("risk_level") == "high" or final_audit.get("truncated")) and not allow_high_risk:
                raise ExtensionError("نتيجة الفحص بعد التجهيز تتطلب تأكيدًا إضافيًا.")
            os.replace(str(staged), str(destination))
        except ExtensionError:
            raise
        except Exception as exc:
            raise ExtensionError(f"فشل تثبيت المهارة ({type(exc).__name__}).") from None
        finally:
            shutil.rmtree(temp_root, ignore_errors=True)

        if self.skill_registry is not None:
            self.skill_registry.refresh()
        return {
            "name": preview.name,
            "description": preview.description,
            "risk_level": final_audit.get("risk_level", "unknown"),
            "installed_path": str(destination),
            "source": preview.source_url,
            "files": len(preview.files),
            "skipped_files": len(preview.skipped_files),
        }

    def update_installed_skill(self, name: str, allow_high_risk: bool = False) -> dict[str, Any]:
        """Fetch and atomically update a VEIO-managed skill from its recorded GitHub source."""
        key = str(name or "").strip()
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key):
            raise ExtensionError("اسم المهارة غير صالح.")
        root_raw = self.skills_root
        if root_raw.is_symlink():
            raise ExtensionError("مجلد مهارات المستخدم رابط رمزي؛ تم رفض التحديث.")
        try:
            root = root_raw.resolve(strict=True)
            target = root / key
            target.resolve(strict=True).relative_to(root)
        except (OSError, ValueError):
            raise ExtensionError("المهارة غير موجودة داخل مساحة المستخدم.")
        if target.is_symlink() or not target.is_dir():
            raise ExtensionError("المهارة غير مثبتة في مساحة المستخدم.")
        for path in target.rglob("*"):
            if path.is_symlink():
                raise ExtensionError("المهارة تحتوي رابطًا رمزيًا؛ تم رفض التحديث الآمن.")
        metadata_path = target / ".veio-extension.json"
        if metadata_path.is_symlink() or not metadata_path.is_file():
            raise ExtensionError("المهارة لم يثبتها مدير VEIO؛ لن نغيّر ملفاتها.")
        try:
            installed_metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ExtensionError("بيانات مصدر المهارة غير صالحة؛ لن يتم تحديثها.")
        if not isinstance(installed_metadata, dict) or installed_metadata.get("manager") != "VEIO Extension Manager":
            raise ExtensionError("المهارة ليست ضمن الإضافات التي يديرها VEIO.")
        source = str(installed_metadata.get("source", "") or "")
        if not source:
            raise ExtensionError("المهارة لا تحتوي رابط مصدر موثوقًا للتحديث.")
        source_kind = str(installed_metadata.get("source_kind") or "github")
        if source_kind != "github" or not source.startswith("https://github.com/"):
            raise ExtensionError("هذه المهارة مستوردة من الجهاز؛ لا يوجد مصدر GitHub مسجل لتحديثها تلقائيًا.")
        preview = self.preview_skill_from_github(source)
        if preview.name != key:
            raise ExtensionError("اسم المهارة في المصدر تغيّر؛ تم رفض استبدال المهارة الحالية.")
        risk = str(preview.audit.get("risk_level", "unknown"))
        if risk in {"critical", "unknown"}:
            raise ExtensionError("تم رفض التحديث بسبب مؤشرات أمان حرجة أو فحص غير معروف.")
        if (risk == "high" or preview.audit.get("truncated")) and not allow_high_risk:
            raise ExtensionError("التحديث يحمل مؤشرات مرتفعة أو فحصًا غير مكتمل؛ يلزم تأكيد إضافي.")

        current_files = {}
        current_total = 0
        for path in target.rglob("*"):
            if not path.is_file() or path.name == ".veio-extension.json":
                continue
            if path.stat().st_size > MAX_SKILL_FILE_BYTES:
                raise ExtensionError("المهارة الحالية تحتوي ملفًا يدويًا أكبر من حد التحديث؛ لم يتم تغييرها.")
            current_total += path.stat().st_size
            if current_total > MAX_SKILL_TOTAL_BYTES:
                raise ExtensionError("حجم مجلد المهارة الحالي تجاوز حد التحديث؛ لم يتم تغييره.")
            relative = path.relative_to(target).as_posix()
            current_files[relative] = path.read_bytes()
        new_files = dict(preview.files)
        current_digest = {
            relative: hashlib.sha256(data).hexdigest() for relative, data in current_files.items()
        }
        new_digest = {
            relative: hashlib.sha256(data).hexdigest() for relative, data in new_files.items()
        }
        if current_digest == new_digest:
            return {
                "name": key,
                "updated": False,
                "revision": preview.revision,
                "risk_level": risk,
                "message": "المهارة محدثة بالفعل؛ لا توجد تغييرات في الملفات.",
            }

        temp_root = Path(tempfile.mkdtemp(prefix=".veio-update-", dir=str(root)))
        staged = temp_root / "staged"
        backup = temp_root / "backup"
        moved_old = False
        installed_new = False
        preserve_backup = False
        try:
            staged.mkdir()
            for relative, data in preview.files:
                safe = PurePosixPath(relative)
                if safe.is_absolute() or any(part in {"", ".", ".."} for part in safe.parts):
                    raise ExtensionError("المصدر يحتوي مسار ملف غير آمن.")
                output = staged.joinpath(*safe.parts)
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(data)
            installed_metadata.update({
                "source": preview.source_url,
                "repository": f"{preview.owner}/{preview.repository}",
                "revision": preview.revision,
                "commit_sha": preview.commit_sha,
                "installed_name": key,
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "previous_revision": installed_metadata.get("revision", ""),
                "previous_commit_sha": installed_metadata.get("commit_sha"),
            })
            (staged / ".veio-extension.json").write_text(
                json.dumps(installed_metadata, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            SkillRegistry._parse_manifest(
                staged / "SKILL.md", key, "user",
                max_manifest_bytes=64 * 1024, max_body_chars=50_000,
            )
            final_audit = scan_skill_directory(staged)
            if final_audit.get("risk_level") in {"critical", "unknown"}:
                raise ExtensionError("فشل فحص الأمان بعد تجهيز الملفات الجديدة.")
            if (final_audit.get("risk_level") == "high" or final_audit.get("truncated")) and not allow_high_risk:
                raise ExtensionError("نتيجة الفحص النهائية تتطلب تأكيدًا إضافيًا.")
            os.replace(str(target), str(backup))
            moved_old = True
            os.replace(str(staged), str(target))
            installed_new = True
        except Exception as exc:
            if moved_old and not installed_new and backup.exists() and not target.exists():
                try:
                    os.replace(str(backup), str(target))
                except OSError:
                    preserve_backup = True
                    raise ExtensionError("فشل التحديث، وتعذر إرجاع النسخة السابقة تلقائيًا؛ احتفظ بمجلد النسخة الاحتياطية: " + str(backup)) from None
            if isinstance(exc, ExtensionError):
                raise
            raise ExtensionError(f"فشل تحديث المهارة ({type(exc).__name__}).") from None
        finally:
            if not preserve_backup:
                shutil.rmtree(temp_root, ignore_errors=True)

        return {
            "name": key,
            "updated": True,
            "revision": preview.revision,
            "risk_level": final_audit.get("risk_level", "unknown"),
            "files": len(preview.files),
            "message": "تم تحديث المهارة بعد فحص النسخة الجديدة واستبدالها ذريًا.",
        }

    def list_installed_skills(self) -> list[dict[str, Any]]:
        if self.skill_registry is None:
            return []
        self.skill_registry.refresh()
        state = self._read_state()
        favorites = set(state["favorites"])
        rows = []
        for item in self.skill_registry.list_skills():
            row = dict(item)
            row["managed_by_veio"] = item.get("scope") == "user"
            row["favorite"] = item["name"] in favorites
            row["rating"] = state["ratings"].get(item["name"])
            metadata = {}
            try:
                skill_metadata = self.skill_registry.get_skill_metadata(
                    item["name"], refresh=False
                )
                metadata = skill_metadata.get("metadata", {})
                if not isinstance(metadata, dict):
                    metadata = {}
            except (OSError, ValueError, SkillRegistryError, AttributeError):
                metadata = {}

            if row["managed_by_veio"]:
                skill_dir = self.skills_root / item["name"]
                origin = skill_dir / ".veio-extension.json"
                try:
                    data = json.loads(origin.read_text(encoding="utf-8"))
                    row["source"] = str(data.get("source", ""))[:300]
                    row["revision"] = str(data.get("revision", ""))[:200]
                    row["source_kind"] = str(data.get("source_kind") or "github")[:30]
                    row["can_update"] = (
                        row["source_kind"] == "github"
                        and row["source"].startswith("https://github.com/")
                    )
                    row["updated_at"] = str(data.get("updated_at", data.get("installed_at", "")))[:80]
                except (OSError, ValueError):
                    row["source"] = ""
                    row["revision"] = ""
                    row["source_kind"] = "unknown"
                    row["can_update"] = False
            row["category"] = self._category_for_skill(
                item["name"], item.get("description", ""), metadata.get("category", "")
            )
            rows.append(row)
        return rows


    def uninstall_skill(self, name: str) -> bool:
        key = str(name or "").strip()
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key):
            raise ExtensionError("اسم المهارة غير صالح.")
        root_raw = self.skills_root
        if root_raw.is_symlink():
            raise ExtensionError("مجلد مهارات المستخدم رابط رمزي؛ تم رفض الإزالة.")
        root = root_raw.resolve(strict=True)
        target = root / key
        if target.is_symlink() or not target.is_dir():
            raise ExtensionError("المهارة غير موجودة في مساحة المستخدم.")
        try:
            target.resolve(strict=True).relative_to(root)
        except (OSError, ValueError):
            raise ExtensionError("المسار خارج مجلد مهارات المستخدم.")
        if (target / "SKILL.md").is_symlink() or not (target / "SKILL.md").is_file():
            raise ExtensionError("لن تُحذف مجلدات لا تحمل بيان مهارة صالحًا.")
        if self.skill_registry is not None:
            row = next((x for x in self.skill_registry.list_skills() if x["name"] == key), None)
            if row and row.get("scope") != "user":
                raise ExtensionError("لا يمكن حذف مهارة مدمجة أو موثوقة من مدير إضافات المستخدم.")
        for path in target.rglob("*"):
            if path.is_symlink():
                raise ExtensionError("المهارة تحتوي رابطًا رمزيًا؛ تم رفض الإزالة الآمنة.")
        state = self._read_state()
        shutil.rmtree(target)
        state["favorites"] = [item for item in state["favorites"] if item != key]
        state["ratings"].pop(key, None)
        self._write_state(state)
        if self.skill_registry is not None:
            self.skill_registry.refresh()
        return True

    # --- إنشاء المهارات محليًا ----------------------------------------------------
    def create_skill_draft(
        self,
        name: str,
        description: str,
        instructions: str,
        license_name: str = "",
        compatibility: str = "",
        evals: Any = None,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """Create an inert local draft; it is not visible as an installed skill."""
        try:
            return _create_skill_draft(
                self.skills_root,
                name=name,
                description=description,
                instructions=instructions,
                license_name=license_name,
                compatibility=compatibility,
                evals=evals,
                approved=bool(confirmed),
            )
        except SkillAuthoringError as exc:
            raise ExtensionError(str(exc)) from None

    def update_skill_draft_evals(self, name: str, evals: Any) -> dict[str, Any]:
        """Save validated eval cases for a user-created skill draft."""
        try:
            return _update_skill_evals(self.skills_root, name, evals)
        except SkillAuthoringError as exc:
            raise ExtensionError(str(exc)) from None

    def validate_skill_draft(self, name: str) -> dict[str, Any]:
        """Validate SKILL.md, referenced files, evaluation schema and security signals."""
        try:
            return _validate_skill_draft(self.skills_root, name)
        except SkillAuthoringError as exc:
            raise ExtensionError(str(exc)) from None

    def publish_skill_draft(
        self,
        name: str,
        confirmed: bool = False,
        confirmed_high_risk: bool = False,
    ) -> dict[str, Any]:
        """Promote one draft only after explicit user confirmation and a completed audit."""
        try:
            result = _publish_skill_draft(
                self.skills_root,
                name,
                confirm=bool(confirmed),
                confirm_high_risk=bool(confirmed_high_risk),
                skill_registry=self.skill_registry,
                approved=bool(confirmed),
            )
            return result
        except SkillAuthoringError as exc:
            raise ExtensionError(str(exc)) from None

    def package_skill_draft(self, name: str, output_dir: str | Path) -> dict[str, Any]:
        """Create a validated .skill archive without running or installing its contents."""
        try:
            return _package_skill_draft(self.skills_root, name, output_dir)
        except SkillAuthoringError as exc:
            raise ExtensionError(str(exc)) from None

    def _read_integrations(self) -> dict[str, Any]:
        path = self.integrations_path
        if path.is_symlink():
            raise ExtensionError("ملف integrations.json رابط رمزي؛ تم رفض تعديله.")
        if not path.exists():
            return {}
        try:
            if not path.is_file() or path.stat().st_size > 512 * 1024:
                raise ExtensionError("ملف التكاملات ليس ملف JSON عاديًا أو تجاوز الحجم.")
            data = json.loads(path.read_text(encoding="utf-8"))
        except ExtensionError:
            raise
        except (OSError, ValueError):
            raise ExtensionError("ملف integrations.json غير صالح؛ لم يتم تغييره.") from None
        if not isinstance(data, dict):
            raise ExtensionError("الجذر في integrations.json يجب أن يكون كائن JSON.")
        return data

    def _write_integrations(self, data: dict[str, Any]) -> None:
        path = self.integrations_path
        if path.is_symlink():
            raise ExtensionError("ملف integrations.json رابط رمزي؛ تم رفض تعديله.")
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = None
        try:
            fd, raw_temp = tempfile.mkstemp(prefix=".integrations-", suffix=".tmp", dir=str(path.parent))
            temp_path = Path(raw_temp)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(data, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(str(temp_path), str(path))
        except Exception as exc:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise ExtensionError(f"تعذر حفظ إعدادات التكاملات ({type(exc).__name__}).") from None

    @staticmethod
    def _validate_mcp_definition(
        name: str,
        label: str,
        url: str,
        key_env: str,
        key_header: str,
        key_prefix: str,
        oauth_enabled: bool = False,
        oauth_client_id_env: str = "",
        oauth_client_secret_env: str = "",
        oauth_scope: str = "",
        oauth_auth_method: str = "none",
    ) -> dict[str, Any]:
        name = str(name or "").strip().lower()
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,39}", name) or name in RESERVED_MCP_NAMES:
            raise ExtensionError("اسم خادم MCP يجب أن يكون مميزًا وبحروف إنجليزية صغيرة، ولا يجوز أن يحجز اسمًا مدمجًا.")
        label = str(label or name).strip()
        if not label or len(label) > 120 or any(ord(ch) < 32 for ch in label):
            raise ExtensionError("اسم العرض مطلوب وبحد أقصى 120 حرفًا، ومن دون محارف تحكم.")
        raw_url = str(url or "")
        if urlparse(raw_url).query:
            raise ExtensionError("لا تضع مفاتيح أو معاملات سرية داخل عنوان MCP؛ استخدم متغير بيئة للمفتاح.")
        try:
            from luna_integrations import _validate_mcp_url
            safe_url = _validate_mcp_url(raw_url)
        except ImportError:
            parsed = urlparse(raw_url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
                raise ExtensionError("عنوان خادم MCP يجب أن يكون HTTPS صالحًا.") from None
            safe_url = raw_url
        except Exception as exc:
            raise ExtensionError(f"عنوان خادم MCP مرفوض ({type(exc).__name__}).") from None
        key_env = str(key_env or "").strip()
        if key_env and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", key_env):
            raise ExtensionError("اسم متغير البيئة للمفتاح غير صالح.")
        key_header = str(key_header or "Authorization").strip()
        if not re.fullmatch(r"[!#$%&'*+.^_\x60|~0-9A-Za-z-]{1,128}", key_header):
            raise ExtensionError("اسم ترويسة المصادقة غير صالح.")
        if key_header.lower() in BLOCKED_HEADERS:
            raise ExtensionError("ترويسة المصادقة تتعارض مع ترويسات البروتوكول المحجوزة.")
        raw_prefix = str(key_prefix or "")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_prefix):
            raise ExtensionError("بادئة المفتاح تحتوي محارف تحكم غير مسموحة.")
        key_prefix = raw_prefix[:80]

        oauth_enabled = bool(oauth_enabled)
        client_id_env = str(oauth_client_id_env or "").strip()
        client_secret_env = str(oauth_client_secret_env or "").strip()
        oauth_scope = str(oauth_scope or "").strip()
        oauth_auth_method = str(oauth_auth_method or "none").strip()
        def valid_env_name(value: str) -> bool:
            return not value or bool(
                re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", value)
            )
        if oauth_enabled:
            if urlparse(safe_url).scheme != "https":
                raise ExtensionError("OAuth يتطلب عنوان MCP عبر HTTPS.")
            if key_env:
                raise ExtensionError("اختر OAuth أو مفتاح API؛ لا تجمع طريقتي المصادقة في خادم واحد.")
            if not valid_env_name(client_id_env) or not valid_env_name(client_secret_env):
                raise ExtensionError("اسم متغير OAuth client ID أو secret غير صالح.")
            if oauth_auth_method not in {"none", "client_secret_post", "client_secret_basic"}:
                raise ExtensionError("طريقة مصادقة OAuth عند Token Endpoint غير مدعومة.")
            if client_secret_env and not client_id_env:
                raise ExtensionError("OAuth client secret يتطلب متغير OAuth client ID.")
            if client_id_env and oauth_auth_method in {"client_secret_post", "client_secret_basic"} and not client_secret_env:
                raise ExtensionError("طريقة OAuth المختارة تتطلب متغير client secret.")
            if oauth_auth_method == "none" and client_secret_env:
                raise ExtensionError("لا يمكن استخدام Client Secret مع طريقة OAuth none.")
            if len(oauth_scope) > 2000 or any(ord(ch) < 32 for ch in oauth_scope):
                raise ExtensionError("نطاق OAuth أطول من الحد أو يحتوي محارف تحكم.")
        elif client_id_env or client_secret_env or oauth_scope:
            raise ExtensionError("فعّل خيار OAuth قبل إدخال إعدادات عميل OAuth.")

        return {
            "name": name,
            "label": label,
            "url": safe_url,
            "key_env": key_env,
            "key_header": key_header,
            "key_prefix": key_prefix,
            "oauth_enabled": oauth_enabled,
            "oauth_client_id_env": client_id_env,
            "oauth_client_secret_env": client_secret_env,
            "oauth_scope": oauth_scope,
            "oauth_auth_method": oauth_auth_method,
        }

    def list_mcp_servers(self) -> list[dict[str, Any]]:
        data = self._read_integrations()
        servers = data.get("servers", [])
        if not isinstance(servers, list):
            return []
        rows = []
        for item in servers:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", ""))
            key_env = str(item.get("key_env", "") or "")
            oauth_enabled = item.get("oauth_enabled") is True
            oauth_status = {}
            if oauth_enabled and self.integration_hub is not None:
                try:
                    oauth_status = self.integration_hub.oauth_status(name)
                except Exception:
                    oauth_status = {}
            rows.append({
                "name": name,
                "label": str(item.get("label", name)),
                "url": str(item.get("url", "")),
                "key_env": key_env,
                "key_header": str(item.get("key_header", "Authorization")),
                "configured": (
                    bool(self.env.get(key_env)) if key_env else True
                ) and (
                    not oauth_enabled or bool(oauth_status.get("client_configured", True))
                ),
                "oauth_enabled": oauth_enabled,
                "oauth_session_saved": bool(oauth_status.get("session_saved")),
                "oauth_client_id_env": str(item.get("oauth_client_id_env", "") or ""),
                "oauth_client_secret_env": str(item.get("oauth_client_secret_env", "") or ""),
                "oauth_scope": str(item.get("oauth_scope", "") or ""),
                "oauth_auth_method": str(item.get("oauth_auth_method", "none") or "none"),
            })
        return rows

    def add_mcp_server(
        self,
        name: str,
        url: str,
        label: str = "",
        key_env: str = "",
        key_header: str = "Authorization",
        key_prefix: str = "Bearer ",
        oauth_enabled: bool = False,
        oauth_client_id_env: str = "",
        oauth_client_secret_env: str = "",
        oauth_scope: str = "",
        oauth_auth_method: str = "none",
    ) -> dict[str, Any]:
        record = self._validate_mcp_definition(
            name, label, url, key_env, key_header, key_prefix,
            oauth_enabled, oauth_client_id_env, oauth_client_secret_env,
            oauth_scope, oauth_auth_method,
        )
        data = self._read_integrations()
        servers = data.get("servers", [])
        if not isinstance(servers, list):
            raise ExtensionError("قائمة servers داخل integrations.json غير صالحة.")
        if any(isinstance(x, dict) and str(x.get("name", "")).lower() == record["name"] for x in servers):
            raise ExtensionError("يوجد خادم بهذا الاسم بالفعل؛ لم يتم استبدال أي إعداد.")
        servers.append(record)
        data["servers"] = servers
        self._write_integrations(data)
        self._reload_integration_hub()
        return record

    def connect_mcp_oauth(self, name: str) -> dict[str, Any]:
        key = str(name or "").strip().lower()
        if self.integration_hub is None:
            raise ExtensionError("محور التكاملات غير متاح داخل VEIO.")
        try:
            client = self.integration_hub.mcp(key)
            tools = client.list_tools()
        except Exception as exc:
            raise ExtensionError(f"تعذر ربط خادم MCP عبر OAuth ({type(exc).__name__}).") from None
        return {
            "name": key,
            "tool_count": len(tools),
            "tools": [
                str(item.get("name", "")) for item in tools[:100]
                if isinstance(item, dict)
            ],
        }

    def disconnect_mcp_oauth(self, name: str) -> bool:
        key = str(name or "").strip().lower()
        if self.integration_hub is None:
            raise ExtensionError("محور التكاملات غير متاح داخل VEIO.")
        try:
            return bool(self.integration_hub.clear_oauth_credentials(key))
        except Exception as exc:
            raise ExtensionError(f"تعذر فصل جلسة OAuth ({type(exc).__name__}).") from None

    def remove_mcp_server(self, name: str) -> bool:
        key = str(name or "").strip().lower()
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,39}", key) or key in RESERVED_MCP_NAMES:
            raise ExtensionError("اسم خادم MCP غير صالح أو محجوز.")
        data = self._read_integrations()
        servers = data.get("servers", [])
        if not isinstance(servers, list):
            raise ExtensionError("قائمة servers داخل integrations.json غير صالحة.")
        selected = next(
            (item for item in servers if isinstance(item, dict) and str(item.get("name", "")).lower() == key),
            None,
        )
        if selected is None:
            raise ExtensionError("خادم MCP غير موجود ضمن الإضافات المخصصة.")
        if selected.get("oauth_enabled") is True and self.integration_hub is not None:
            try:
                self.integration_hub.clear_oauth_credentials(key)
            except Exception as exc:
                raise ExtensionError(f"تعذر إزالة جلسة OAuth قبل حذف الخادم ({type(exc).__name__}).") from None
        remaining = [
            item for item in servers
            if not (isinstance(item, dict) and str(item.get("name", "")).lower() == key)
        ]
        data["servers"] = remaining
        self._write_integrations(data)
        self._reload_integration_hub()
        return True

    def _reload_integration_hub(self) -> None:
        if self.integration_hub is not None:
            reload_method = getattr(self.integration_hub, "reload_custom_config", None)
            if callable(reload_method):
                reload_method()

    @staticmethod
    def format_audit(audit: dict[str, Any]) -> str:
        if not isinstance(audit, dict):
            return "تعذر فحص المهارة."
        levels = {
            "safe": "لا توجد مؤشرات واضحة",
            "low": "مؤشرات منخفضة",
            "medium": "مؤشرات متوسطة",
            "high": "مؤشرات مرتفعة",
            "critical": "مؤشرات حرجة",
            "unknown": "غير معروف",
        }
        lines = [
            f"مستوى الفحص: {levels.get(audit.get('risk_level'), 'غير معروف')}",
            f"الملفات التي فُحصت: {audit.get('scanned_files', 0)}",
            f"درجة المؤشرات: {audit.get('risk_score', 0)}/100",
        ]
        if audit.get("truncated"):
            lines.append("تحذير: الفحص لم يكتمل بسبب حدود الموارد.")
        for finding in (audit.get("findings") or [])[:12]:
            lines.append(
                f"- [{finding.get('severity')}] {finding.get('rule_id')} — "
                f"{finding.get('file', '')}: {finding.get('description', '')}"
            )
        lines.append("المهارة تظل تعليمات غير موثوقة؛ لا يتم تشغيل سكريبتاتها ولا منحها صلاحيات.")
        return "\n".join(lines)


__all__ = [
    "ExtensionError", "ExtensionManager", "SkillInstallPreview",
    "ClaudePluginPreview", "DEFAULT_CATALOGS",
]
