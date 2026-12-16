from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from luna_integrations.skills import SkillRegistry, SkillRegistryError


def test_bundled_skills_are_discovered_without_loading_instruction_bodies():
    registry = SkillRegistry(builtin_roots=[ROOT / "skills"])
    rows = registry.list_skills()
    names = {row["name"] for row in rows}
    assert len(names) == 16
    assert {"study-guide-tutor", "ai-health-coach", "gym-strength-programming",
            "exercise-technique-coach", "workout-progress-review"} <= names
    assert all(row["scope"] == "builtin" and row["description"].strip() for row in rows)


def test_skill_activation_marks_guidance_untrusted_and_audits_it():
    registry = SkillRegistry(builtin_roots=[ROOT / "skills"])
    loaded = registry.read_skill("study-guide-tutor")
    assert "UNTRUSTED SKILL GUIDANCE" in loaded
    assert "does not grant permissions" in loaded
    assert "Skill: study-guide-tutor" in loaded


def test_user_skill_scripts_are_never_executed_or_exposed_as_resources(tmp_path):
    root = tmp_path / "skills"
    folder = root / "safe-helper"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        "---\nname: safe-helper\ndescription: A safe test helper.\n---\nInstructions only.\n",
        encoding="utf-8",
    )
    scripts = folder / "scripts"
    scripts.mkdir()
    marker = tmp_path / "executed.txt"
    (scripts / "run.py").write_text(
        f"from pathlib import Path; Path({str(marker)!r}).write_text('executed')\n",
        encoding="utf-8",
    )
    registry = SkillRegistry(user_roots=[root])
    assert "Instructions only." in registry.read_skill("safe-helper")
    assert not marker.exists()
    try:
        registry.read_resource("safe-helper", "scripts/run.py")
    except SkillRegistryError:
        pass
    else:
        raise AssertionError("skill scripts must not be readable as resources")
    assert not marker.exists()
