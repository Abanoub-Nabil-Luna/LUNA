from __future__ import annotations

from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from luna_integrations.extensions import ExtensionManager
from luna_integrations.permissions import PermissionRequired
from luna_integrations.plugin_runtime import vet_marketplace_catalog, vet_marketplace_entry
from luna_integrations.skill_creator import create_skill_draft
from luna_integrations.skills import SkillRegistry


def test_extension_manager_lists_builtin_skills_and_catalog(tmp_path):
    registry = SkillRegistry(builtin_roots=[ROOT / "skills"], user_roots=[tmp_path / "skills"])
    manager = ExtensionManager(
        skills_root=tmp_path / "skills",
        skill_registry=registry,
        integrations_path=tmp_path / "integrations.json",
        state_path=tmp_path / "extensions.json",
    )
    rows = manager.list_installed_skills()
    assert len(rows) == 16
    assert any(row["name"] == "study-guide-tutor" for row in rows)
    assert any(item["kind"] == "skills" for item in manager.catalog_sources())
    assert any(item["kind"] == "mcp" for item in manager.catalog_sources())


def test_skill_draft_requires_explicit_local_write_approval(tmp_path):
    with pytest.raises(PermissionRequired):
        create_skill_draft(
            tmp_path / "skills",
            name="draft-helper",
            description="A small helper skill.",
            instructions="Use only supplied context.",
        )
    result = create_skill_draft(
        tmp_path / "skills",
        name="draft-helper",
        description="A small helper skill.",
        instructions="Use only supplied context.",
        approved=True,
    )
    assert result
    assert (tmp_path / "skills" / ".drafts" / "draft-helper" / "SKILL.md").is_file()


def test_marketplace_vetting_fails_closed_for_untrusted_entries():
    invalid = {
        "id": "unsafe-plugin",
        "version": "1.0",
        "origin_url": "http://example.invalid/plugin",
        "source_sha256": "0" * 64,
        "capabilities": ["filesystem"],
    }
    result = vet_marketplace_entry(invalid)
    assert result["verdict"] == "refused"
    assert result["reasons"]


def test_marketplace_vetting_accepts_only_metadata_ready_for_preview():
    valid = {
        "id": "safe-plugin",
        "version": "1.2.3",
        "origin_url": "https://example.invalid/plugin",
        "source_sha256": "a" * 64,
        "capabilities": [],
    }
    result = vet_marketplace_entry(valid)
    assert result["verdict"] == "eligible_for_preview"
    assert result["plugin_id"] == "safe-plugin"


def test_marketplace_catalog_has_a_hard_entry_limit():
    result = vet_marketplace_catalog([{}] * 501)
    assert result["verdict"] == "refused"
    assert not result["eligible"]
