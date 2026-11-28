"""Safe, check-only release discovery for LUNA.

This module can read the local version and query the public GitHub Releases API.
It never downloads assets, executes installers, changes files, or applies updates.
"""
import json
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


_VERSION = re.compile(r"^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z.-]+))?$")


def parse_version(value: str):
    match = _VERSION.fullmatch(str(value or "").strip())
    if not match:
        raise ValueError("Version must use MAJOR.MINOR.PATCH with an optional prerelease suffix.")
    major, minor, patch, prerelease = match.groups()
    return (int(major), int(minor), int(patch), (1, "") if prerelease is None else (0, prerelease))


class ReleaseManager:
    def __init__(self, repository: Path, owner_repo: str):
        self.repository = Path(repository).resolve()
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", owner_repo):
            raise ValueError("Invalid GitHub repository identifier.")
        self.owner_repo = owner_repo

    def local_version(self) -> str:
        path = self.repository / "VERSION"
        if not path.is_file():
            raise FileNotFoundError("VERSION file is missing.")
        value = path.read_text(encoding="utf-8").strip()
        parse_version(value)
        return value

    def check_for_update(self, timeout: float = 5.0) -> dict:
        current = self.local_version()
        endpoint = "https://api.github.com/repos/{}/releases/latest".format(self.owner_repo)
        request = Request(endpoint, headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "LUNA-Control-Tower-Update-Check",
        })
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, OSError, UnicodeError, json.JSONDecodeError) as exc:
            return {
                "status": "error",
                "current_version": current,
                "latest_version": None,
                "release_url": None,
                "detail": "Could not check GitHub Releases: {}".format(type(exc).__name__),
                "check_only": True,
            }

        latest = str(payload.get("tag_name", "")).strip()
        try:
            current_key = parse_version(current)
            latest_key = parse_version(latest)
        except ValueError:
            return {
                "status": "invalid_release",
                "current_version": current,
                "latest_version": latest or None,
                "release_url": None,
                "detail": "Latest GitHub release tag is not a supported semantic version.",
                "check_only": True,
            }

        url = payload.get("html_url", "")
        expected_prefix = "https://github.com/{}/releases/tag/".format(self.owner_repo)
        if not isinstance(url, str) or not url.startswith(expected_prefix):
            url = None

        status = "update_available" if latest_key > current_key else "up_to_date"
        return {
            "status": status,
            "current_version": current,
            "latest_version": latest,
            "release_url": url,
            "detail": "A newer stable release is available." if status == "update_available"
                      else "The local version is current or newer.",
            "check_only": True,
        }
