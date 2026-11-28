"""Offline, read-only audit for pip requirements manifests.

This module inspects dependency declarations only. It does not install packages,
contact package indexes, resolve transitive dependencies, or claim CVE/license coverage.
"""
from collections import defaultdict
from pathlib import Path
import re


_REQUIREMENT = re.compile(
    r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^]]+\])?\s*(.*)$"
)
_EXCLUDED_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules", "site-packages"}


def _normalise_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


class DependencyAuditor:
    """Read-only scanner for requirements*.txt files under a repository root."""

    def __init__(self, repository: Path):
        self.repository = Path(repository).resolve()

    def _manifest_paths(self):
        for path in self.repository.rglob("requirements*.txt"):
            if any(part in _EXCLUDED_DIRS for part in path.parts):
                continue
            if path.is_file():
                yield path

    def scan(self) -> dict:
        manifests = sorted(self._manifest_paths())
        findings = []
        declarations = defaultdict(list)
        visited = set()

        def add(level, code, manifest, line, detail):
            findings.append({
                "status": level,
                "code": code,
                "file": str(manifest.relative_to(self.repository)),
                "line": line,
                "detail": detail,
            })

        def scan_manifest(path, stack):
            try:
                resolved = path.resolve(strict=True)
                resolved.relative_to(self.repository)
            except (OSError, ValueError):
                add("FAIL", "INVALID_INCLUDE", stack[-1] if stack else path, 0,
                    "Included requirements file is missing or outside the repository.")
                return
            if resolved in stack:
                add("FAIL", "INCLUDE_CYCLE", path, 0, "Requirements include cycle detected.")
                return
            if resolved in visited:
                return
            visited.add(resolved)
            try:
                lines = resolved.read_text(encoding="utf-8-sig").splitlines()
            except (OSError, UnicodeError) as exc:
                add("FAIL", "UNREADABLE_MANIFEST", resolved, 0, str(exc))
                return

            for number, raw in enumerate(lines, 1):
                value = raw.strip()
                if not value or value.startswith("#"):
                    continue
                if value.startswith(("-r ", "--requirement ")):
                    include = value.split(None, 1)[1].strip()
                    scan_manifest(resolved.parent / include, stack + [resolved])
                    continue
                if value.startswith(("-c ", "--constraint ")):
                    include = value.split(None, 1)[1].strip()
                    scan_manifest(resolved.parent / include, stack + [resolved])
                    continue
                if value.startswith("#") or value.startswith("--"):
                    continue
                if value.startswith(("-e ", "--editable ")) or "git+" in value.lower():
                    add("WARN", "DIRECT_SOURCE", resolved, number,
                        "Editable/VCS dependency needs manual source and revision review.")
                    continue
                if value.startswith(("http://", "https://", "file://")) or " @ " in value:
                    add("WARN", "DIRECT_URL", resolved, number,
                        "Direct URL dependency is not reproducibly verified by this offline scan.")
                    continue

                # Ignore environment markers while analysing the version expression.
                requirement = value.split(";", 1)[0].strip()
                match = _REQUIREMENT.match(requirement)
                if not match:
                    add("WARN", "UNPARSED_REQUIREMENT", resolved, number,
                        "Declaration could not be safely classified; review it manually.")
                    continue

                name, specifier = match.groups()
                specifier = specifier.strip()
                normalised = _normalise_name(name)
                declarations[normalised].append((specifier, resolved, number))
                if not specifier:
                    add("WARN", "UNPINNED", resolved, number,
                        "{} has no version constraint.".format(name))
                elif specifier.startswith("==") and "*" not in specifier:
                    add("PASS", "EXACT_PIN", resolved, number,
                        "{} uses an exact version pin.".format(name))
                elif "<" in specifier:
                    add("PASS", "BOUNDED_RANGE", resolved, number,
                        "{} has an upper version bound.".format(name))
                else:
                    add("WARN", "OPEN_RANGE", resolved, number,
                        "{} has no explicit upper version bound.".format(name))

        for manifest in manifests:
            scan_manifest(manifest, [])

        for name, entries in declarations.items():
            specs = {entry[0] for entry in entries}
            if len(specs) > 1:
                first = entries[0]
                add("WARN", "CONFLICTING_DECLARATIONS", first[1], first[2],
                    "{} has multiple version declarations across manifests.".format(name))

        counts = {level: sum(item["status"] == level for item in findings)
                  for level in ("PASS", "WARN", "FAIL")}
        return {
            "repository": str(self.repository),
            "manifests": [str(path.relative_to(self.repository)) for path in manifests],
            "manifest_count": len(manifests),
            "counts": counts,
            "findings": findings,
            "read_only": True,
            "network_used": False,
            "scope": (
                "Static requirements-manifest review only. No package installation, "
                "network lookup, transitive resolution, CVE database, or license verification."
            ),
        }
