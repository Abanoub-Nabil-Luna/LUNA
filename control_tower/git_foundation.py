import subprocess
from pathlib import Path
from typing import Optional


class GitFoundation:
    """Read-only Git inspection and quality checks for the local repository."""

    def __init__(self, repository: Path):
        self.repository = Path(repository)

    def _run(self, args: list[str], timeout: int = 20) -> str:
        if not self.repository.is_dir():
            raise ValueError("Git repository path does not exist.")
        allowed = {"status", "branch", "log", "diff", "remote", "rev-parse", "show"}
        if not args or args[0] not in allowed:
            raise ValueError("This read-only Git foundation does not allow that command.")
        result = subprocess.run(
            ["git", "-C", str(self.repository), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "Git command failed.")
        return result.stdout

    def status(self) -> str:
        return self._run(["status", "--short", "--branch"])

    def branches(self) -> str:
        return self._run(["branch", "--all", "--no-color"])

    def history(self, limit: int = 20) -> str:
        limit = max(1, min(limit, 100))
        return self._run(["log", "-n", str(limit), "--date=iso", "--pretty=format:%H|%ad|%s"])

    def diff(self, staged: bool = False) -> str:
        args = ["diff", "--stat"]
        if staged:
            args.append("--cached")
        return self._run(args)

    def diff_detail(self, staged: bool = False) -> str:
        args = ["diff"]
        if staged:
            args.append("--cached")
        return self._run(args)

    def current_branch(self) -> str:
        return self._run(["rev-parse", "--abbrev-ref", "HEAD"]).strip()

    def quality_report(self) -> dict:
        """Return a non-mutating snapshot; never stages, commits, fetches, or resets."""
        root = self._run(["rev-parse", "--show-toplevel"]).strip()
        branch = self.current_branch()
        head = self._run(["rev-parse", "--short", "HEAD"]).strip()
        status = self._run(["status", "--porcelain=v1", "--untracked-files=normal"])
        staged = unstaged = untracked = 0
        for line in status.splitlines():
            if line.startswith("??"):
                untracked += 1
                continue
            if len(line) >= 2:
                staged += int(line[0] not in (" ", "?"))
                unstaged += int(line[1] not in (" ", "?"))

        checks = []
        checks.append({"name": "Git repository", "status": "PASS", "detail": root})
        checks.append({"name": "Current branch", "status": "WARN" if branch == "HEAD" else "PASS",
                       "detail": "Detached HEAD" if branch == "HEAD" else branch})
        checks.append({"name": "Working tree", "status": "WARN" if status else "PASS",
                       "detail": "{} staged, {} unstaged, {} untracked".format(staged, unstaged, untracked)})

        whitespace_errors = []
        for label, args in (
            ("unstaged", ["diff", "--check"]),
            ("staged", ["diff", "--cached", "--check"]),
        ):
            result = subprocess.run(
                ["git", "-C", str(self.repository), *args],
                capture_output=True, text=True, timeout=20, check=False,
            )
            if result.returncode != 0:
                detail = (result.stdout + result.stderr).strip()
                whitespace_errors.append("{}: {}".format(label, detail or "git diff --check failed"))
        checks.append({
            "name": "Whitespace errors",
            "status": "FAIL" if whitespace_errors else "PASS",
            "detail": "\n".join(whitespace_errors) if whitespace_errors else "No whitespace errors in staged or unstaged diff.",
        })
        return {
            "repository": root,
            "branch": branch,
            "head": head,
            "staged_changes": staged,
            "unstaged_changes": unstaged,
            "untracked_files": untracked,
            "checks": checks,
            "read_only": True,
        }
