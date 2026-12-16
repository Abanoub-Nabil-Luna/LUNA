"""Optional Sigstore verification and safe intake for signed VEIO Python plugins.

This module reuses the official Sigstore verifier and the existing Eryx plugin
runtime. It does not implement signature cryptography or execute package code.
"""
from __future__ import annotations

import hashlib
from io import BytesIO
import json
import re
import stat
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from .plugin_runtime import (
    ENTRYPOINT_NAME,
    MANIFEST_NAME,
    MAX_MANIFEST_BYTES,
    MAX_SOURCE_BYTES,
    PLUGIN_ID_RE,
    WasmPluginRuntime,
)


GITHUB_OIDC_ISSUER = "https://token.actions.githubusercontent.com"
GITHUB_RELEASE_TRIGGER = "release"
MAX_SIGNED_PLUGIN_ARCHIVE_BYTES = 512 * 1024
MAX_SIGSTORE_BUNDLE_BYTES = 1024 * 1024
REPOSITORY_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,98}[A-Za-z0-9])?/[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,98}[A-Za-z0-9])?$")
WORKFLOW_PATH_PREFIX = ".github/workflows/"


class PluginSignatureError(RuntimeError):
    """A signed plugin package failed identity, signature, or archive validation."""


class PluginSignatureRuntimeUnavailable(PluginSignatureError):
    """The optional Sigstore verifier is not installed or has an incompatible API."""


class SigstorePluginVerifier:
    """Verify an archive using Sigstore's public APIs and a pinned GitHub Actions identity."""

    def __init__(self, *, sigstore_api: Any | None = None) -> None:
        self._sigstore_api = sigstore_api

    @classmethod
    def is_available(cls) -> bool:
        """Return whether the optional Sigstore API is importable and compatible."""
        try:
            cls()._load_api()
        except PluginSignatureRuntimeUnavailable:
            return False
        return True

    @staticmethod
    def _validate_identity(
        repository: str,
        workflow_name: str,
        workflow_path: str,
        workflow_ref: str,
    ) -> None:
        if not isinstance(repository, str) or not REPOSITORY_RE.fullmatch(repository):
            raise PluginSignatureError("اكتب مستودع GitHub بصيغة owner/repository صحيحة.")
        if (
            not isinstance(workflow_name, str)
            or not workflow_name.strip()
            or len(workflow_name) > 120
            or any(ord(char) < 32 for char in workflow_name)
        ):
            raise PluginSignatureError("اكتب اسم Workflow كما يظهر في خاصية name داخل ملف YAML.")
        if not isinstance(workflow_path, str) or not workflow_path.startswith(WORKFLOW_PATH_PREFIX):
            raise PluginSignatureError("مسار ملف Workflow يجب أن يبدأ بـ .github/workflows/.")
        if (
            len(workflow_path) > 240
            or "\\" in workflow_path
            or any(part in {"", ".", ".."} for part in workflow_path.split("/"))
            or not workflow_path.endswith((".yml", ".yaml"))
            or any(ord(char) < 32 for char in workflow_path)
        ):
            raise PluginSignatureError("مسار ملف Workflow غير صالح.")
        if not isinstance(workflow_ref, str) or not workflow_ref.startswith("refs/tags/"):
            raise PluginSignatureError("مرجع الإصدار يجب أن يكون refs/tags/<tag>.")
        tag = workflow_ref[len("refs/tags/"):]
        if (
            not tag
            or len(workflow_ref) > 250
            or tag.startswith("/")
            or tag.endswith("/")
            or "//" in tag
            or ".." in tag
            or any(char.isspace() or ord(char) < 32 for char in tag)
            or any(char in tag for char in "~^:?*[")
            or chr(92) in tag
        ):
            raise PluginSignatureError("اسم Tag الإصدار غير صالح.")

    def _load_api(self):
        if self._sigstore_api is not None:
            api = self._sigstore_api
        else:
            try:
                from sigstore.models import Bundle
                from sigstore.verify import Verifier, policy
            except Exception as exc:
                raise PluginSignatureRuntimeUnavailable(
                    "التحقق من التوقيع يحتاج الاعتماد الاختياري sigstore. لم يتم تثبيت الحزمة."
                ) from exc
            api = {"Bundle": Bundle, "Verifier": Verifier, "policy": policy}

        if isinstance(api, dict):
            bundle_type = api.get("Bundle")
            verifier_type = api.get("Verifier")
            policy_api = api.get("policy")
        else:
            bundle_type = getattr(api, "Bundle", None)
            verifier_type = getattr(api, "Verifier", None)
            policy_api = getattr(api, "policy", None)
        required = (
            callable(getattr(bundle_type, "from_json", None)),
            callable(getattr(verifier_type, "production", None)),
            callable(getattr(policy_api, "AllOf", None)),
            callable(getattr(policy_api, "OIDCIssuer", None)),
            callable(getattr(policy_api, "GitHubWorkflowTrigger", None)),
            callable(getattr(policy_api, "GitHubWorkflowRepository", None)),
            callable(getattr(policy_api, "GitHubWorkflowName", None)),
            callable(getattr(policy_api, "GitHubWorkflowRef", None)),
            callable(getattr(policy_api, "OIDCIssuerV2", None)),
            callable(getattr(policy_api, "OIDCBuildSignerURI", None)),
            callable(getattr(policy_api, "OIDCBuildConfigURI", None)),
            callable(getattr(policy_api, "OIDCBuildTrigger", None)),
            callable(getattr(policy_api, "OIDCSourceRepositoryURI", None)),
            callable(getattr(policy_api, "OIDCSourceRepositoryRef", None)),
        )
        if not all(required):
            raise PluginSignatureRuntimeUnavailable(
                "واجهة Sigstore المثبتة لا تطابق الواجهة العامة المطلوبة."
            )
        return bundle_type, verifier_type, policy_api

    def verify(
        self,
        archive_bytes: bytes,
        bundle_bytes: bytes,
        *,
        repository: str,
        workflow_name: str,
        workflow_path: str,
        workflow_ref: str,
    ) -> dict[str, Any]:
        """Verify exact archive bytes against a Sigstore bundle and strict release identity."""
        if not isinstance(archive_bytes, bytes) or not archive_bytes:
            raise PluginSignatureError("ملف ZIP فارغ أو غير صالح.")
        if len(archive_bytes) > MAX_SIGNED_PLUGIN_ARCHIVE_BYTES:
            raise PluginSignatureError("حجم حزمة الإضافة أكبر من الحد المسموح.")
        if not isinstance(bundle_bytes, bytes) or not bundle_bytes:
            raise PluginSignatureError("ملف Sigstore bundle فارغ أو غير صالح.")
        if len(bundle_bytes) > MAX_SIGSTORE_BUNDLE_BYTES:
            raise PluginSignatureError("ملف التوقيع أكبر من الحد المسموح.")

        self._validate_identity(repository, workflow_name, workflow_path, workflow_ref)
        bundle_type, verifier_type, policy_api = self._load_api()
        build_config_uri = f"https://github.com/{repository}/{workflow_path}@{workflow_ref}"
        source_repository_uri = f"https://github.com/{repository}"
        try:
            bundle = bundle_type.from_json(bundle_bytes)
            verifier = verifier_type.production(offline=False)
            identity_policy = policy_api.AllOf([
                policy_api.OIDCIssuer(GITHUB_OIDC_ISSUER),
                policy_api.GitHubWorkflowTrigger(GITHUB_RELEASE_TRIGGER),
                policy_api.GitHubWorkflowRepository(repository),
                policy_api.GitHubWorkflowName(workflow_name),
                policy_api.GitHubWorkflowRef(workflow_ref),
                policy_api.OIDCIssuerV2(GITHUB_OIDC_ISSUER),
                policy_api.OIDCBuildSignerURI(build_config_uri),
                policy_api.OIDCBuildConfigURI(build_config_uri),
                policy_api.OIDCBuildTrigger(GITHUB_RELEASE_TRIGGER),
                policy_api.OIDCSourceRepositoryURI(source_repository_uri),
                policy_api.OIDCSourceRepositoryRef(workflow_ref),
            ])
            verifier.verify_artifact(
                input_=archive_bytes,
                bundle=bundle,
                policy=identity_policy,
            )
        except PluginSignatureError:
            raise
        except Exception as exc:
            # Do not leak cryptographic internals or treat an invalid proof as success.
            raise PluginSignatureError(
                f"رفض Sigstore الحزمة أو هوية Workflow ({type(exc).__name__})."
            ) from None

        return {
            "verified": True,
            "method": "sigstore",
            "archive_sha256": hashlib.sha256(archive_bytes).hexdigest(),
            "repository": repository,
            "workflow_name": workflow_name,
            "workflow_path": workflow_path,
            "workflow_ref": workflow_ref,
            "workflow_trigger": GITHUB_RELEASE_TRIGGER,
            "oidc_issuer": GITHUB_OIDC_ISSUER,
        }


class SignedPluginPackageManager:
    """Verify a signed ZIP before exposing its two allowed files to the existing runtime."""

    def __init__(
        self,
        runtime: WasmPluginRuntime,
        *,
        signature_verifier: SigstorePluginVerifier | Any | None = None,
    ) -> None:
        self.runtime = runtime
        self.signature_verifier = signature_verifier or SigstorePluginVerifier()

    @staticmethod
    def _read_regular_file(path_value: str | Path, *, limit: int, label: str) -> bytes:
        path = Path(path_value).expanduser().absolute()
        if path.is_symlink() or not path.is_file():
            raise PluginSignatureError(f"{label}: الملف غير موجود أو ليس ملفًا عاديًا.")
        try:
            size = path.stat().st_size
            if size <= 0 or size > limit:
                raise PluginSignatureError(f"{label}: حجم الملف خارج الحدود المسموحة.")
            data = path.read_bytes()
        except PluginSignatureError:
            raise
        except OSError:
            raise PluginSignatureError(f"{label}: تعذرت قراءة الملف.") from None
        if len(data) != size or len(data) > limit:
            raise PluginSignatureError(f"{label}: تغير الملف أثناء القراءة.")
        return data

    @staticmethod
    def _reject_json_constant(value: str):
        raise ValueError(f"non-standard JSON constant: {value}")

    @classmethod
    def _decode_archive(cls, archive_bytes: bytes) -> tuple[str, bytes, bytes]:
        """Read only exact manifest and source entries; never extract arbitrary ZIP paths."""
        try:
            with zipfile.ZipFile(BytesIO(archive_bytes), "r") as archive:
                entries = archive.infolist()
                allowed = {MANIFEST_NAME, ENTRYPOINT_NAME}
                names = [entry.filename for entry in entries]
                if len(entries) != 2 or len(set(names)) != 2 or set(names) != allowed:
                    raise PluginSignatureError(
                        "حزمة ZIP يجب أن تحتوي ملفي veio-plugin.json وplugin.py فقط."
                    )

                contents: dict[str, bytes] = {}
                for entry in entries:
                    mode = (entry.external_attr >> 16) & 0xFFFF
                    file_kind = stat.S_IFMT(mode)
                    if (
                        entry.is_dir()
                        or entry.flag_bits & 0x1
                        or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                        or file_kind not in (0, stat.S_IFREG)
                    ):
                        raise PluginSignatureError("حزمة ZIP تحتوي نوع ملف أو ضغطًا غير مسموح.")
                    limit = MAX_MANIFEST_BYTES if entry.filename == MANIFEST_NAME else MAX_SOURCE_BYTES
                    if entry.file_size <= 0 or entry.file_size > limit:
                        raise PluginSignatureError("أحد ملفات الإضافة يتجاوز الحد المسموح.")
                    with archive.open(entry, "r") as stream:
                        raw = stream.read(limit + 1)
                    if len(raw) != entry.file_size or len(raw) > limit:
                        raise PluginSignatureError("حجم ملف داخل ZIP غير مطابق أو غير آمن.")
                    contents[entry.filename] = raw
        except PluginSignatureError:
            raise
        except (OSError, ValueError, zipfile.BadZipFile, RuntimeError):
            raise PluginSignatureError("ملف ZIP تالف أو غير صالح.") from None

        try:
            manifest = json.loads(
                contents[MANIFEST_NAME].decode("utf-8"),
                parse_constant=cls._reject_json_constant,
            )
        except (UnicodeError, ValueError, TypeError, RecursionError):
            raise PluginSignatureError("ملف manifest داخل ZIP ليس JSON صالحًا.") from None
        plugin_id = manifest.get("id") if isinstance(manifest, dict) else None
        if not isinstance(plugin_id, str) or not PLUGIN_ID_RE.fullmatch(plugin_id):
            raise PluginSignatureError("معرّف الإضافة داخل manifest غير صالح.")
        return plugin_id, contents[MANIFEST_NAME], contents[ENTRYPOINT_NAME]

    def _verified_workspace(
        self,
        archive_path: str | Path,
        bundle_path: str | Path,
        *,
        repository: str,
        workflow_name: str,
        workflow_path: str,
        workflow_ref: str,
    ):
        archive_bytes = self._read_regular_file(
            archive_path, limit=MAX_SIGNED_PLUGIN_ARCHIVE_BYTES, label="حزمة ZIP"
        )
        bundle_bytes = self._read_regular_file(
            bundle_path, limit=MAX_SIGSTORE_BUNDLE_BYTES, label="Sigstore bundle"
        )
        verification = self.signature_verifier.verify(
            archive_bytes,
            bundle_bytes,
            repository=repository,
            workflow_name=workflow_name,
            workflow_path=workflow_path,
            workflow_ref=workflow_ref,
        )
        # No ZIP parsing or file write is attempted until the signature is accepted.
        plugin_id, manifest_bytes, source_bytes = self._decode_archive(archive_bytes)
        return archive_bytes, verification, plugin_id, manifest_bytes, source_bytes

    def preview_signed_archive(
        self,
        archive_path: str | Path,
        bundle_path: str | Path,
        *,
        repository: str,
        workflow_name: str,
        workflow_path: str,
        workflow_ref: str,
    ) -> dict[str, Any]:
        """Verify provenance, then validate/preview with the existing plugin contract."""
        _archive, verification, plugin_id, manifest_bytes, source_bytes = self._verified_workspace(
            archive_path,
            bundle_path,
            repository=repository,
            workflow_name=workflow_name,
            workflow_path=workflow_path,
            workflow_ref=workflow_ref,
        )
        with tempfile.TemporaryDirectory(prefix="veio-signed-plugin-preview-") as temp:
            folder = Path(temp) / plugin_id
            folder.mkdir()
            (folder / MANIFEST_NAME).write_bytes(manifest_bytes)
            (folder / ENTRYPOINT_NAME).write_bytes(source_bytes)
            preview = self.runtime.preview_plugin_directory(folder)
        return {
            **preview,
            "signature_verified": True,
            "signature_verification": verification,
            "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        }

    def install_signed_archive(
        self,
        archive_path: str | Path,
        bundle_path: str | Path,
        *,
        repository: str,
        workflow_name: str,
        workflow_path: str,
        workflow_ref: str,
        expected_source_sha256: str,
        expected_archive_sha256: str,
    ) -> dict[str, Any]:
        """Re-verify the exact reviewed archive before using the existing atomic installer."""
        _archive, verification, plugin_id, manifest_bytes, source_bytes = self._verified_workspace(
            archive_path,
            bundle_path,
            repository=repository,
            workflow_name=workflow_name,
            workflow_path=workflow_path,
            workflow_ref=workflow_ref,
        )
        source_sha256 = hashlib.sha256(source_bytes).hexdigest()
        if verification.get("archive_sha256") != expected_archive_sha256:
            raise PluginSignatureError("تغير ملف ZIP بعد المعاينة؛ أعد التحقق قبل التثبيت.")
        if source_sha256 != expected_source_sha256:
            raise PluginSignatureError("تغير كود الإضافة بعد المعاينة؛ أعد الفحص قبل التثبيت.")

        with tempfile.TemporaryDirectory(prefix="veio-signed-plugin-install-") as temp:
            folder = Path(temp) / plugin_id
            folder.mkdir()
            (folder / MANIFEST_NAME).write_bytes(manifest_bytes)
            (folder / ENTRYPOINT_NAME).write_bytes(source_bytes)
            installed = self.runtime.install_plugin_directory(
                folder, expected_source_sha256=expected_source_sha256
            )

        return {
            **installed,
            "signature_verified": True,
            "signature_verification": verification,
            "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        }
