"""Aggregated, local quality report for LUNA Control Tower."""
from datetime import datetime, timezone


def build_quality_report(git_report: dict, dependency_report: dict, version: str) -> dict:
    git_checks = list(git_report.get("checks", []))
    dependency_counts = dependency_report.get("counts", {})
    git_counts = {
        level: sum(item.get("status") == level for item in git_checks)
        for level in ("PASS", "WARN", "FAIL")
    }
    dep_counts = {
        level: int(dependency_counts.get(level, 0))
        for level in ("PASS", "WARN", "FAIL")
    }

    if git_counts["FAIL"] or dep_counts["FAIL"]:
        overall = "FAIL"
    elif (git_counts["WARN"] or dep_counts["WARN"]
          or git_report.get("staged_changes", 0)
          or git_report.get("unstaged_changes", 0)
          or git_report.get("untracked_files", 0)):
        overall = "WARN"
    else:
        overall = "PASS"

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "overall": overall,
        "version": version,
        "repository": git_report.get("repository", ""),
        "branch": git_report.get("branch", ""),
        "head": git_report.get("head", ""),
        "working_tree": {
            "staged": int(git_report.get("staged_changes", 0)),
            "unstaged": int(git_report.get("unstaged_changes", 0)),
            "untracked": int(git_report.get("untracked_files", 0)),
        },
        "git_counts": git_counts,
        "dependency_manifest_count": int(dependency_report.get("manifest_count", 0)),
        "dependency_counts": dep_counts,
        "git_checks": git_checks,
        "dependency_findings": [
            item for item in dependency_report.get("findings", [])
            if item.get("status") != "PASS"
        ],
        "scope": (
            "Local static quality summary only. It is not a CVE scan, license audit, "
            "runtime certification, or proof that external services are available."
        ),
    }
