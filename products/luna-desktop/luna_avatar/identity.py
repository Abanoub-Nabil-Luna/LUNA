"""Character identity + customization registry for LUNA.

The final artistic identity (face, hair, outfits, accessories) is still pending
an approved asset — the Rocketbox GLB is the technical baseline. This module is
the *acceptance and switching layer* any future asset drops into:

- every variant must carry provenance (source + license), per the repository
  rule of never adopting unlicensed assets;
- a look is a complete mapping of all slots, validated before it becomes
  active, so the avatar can never end up half-dressed;
- switching is atomic with a revert path, and the active look persists
  atomically (same tmp+replace pattern as the rest of the project).

The renderer consumes ``rig_hints`` (shape keys / bone / node names) when the
selected asset actually provides them; absent names are reported by
``missing_rig_requirements`` instead of being silently ignored.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

IDENTITY_SLOTS = ("model", "hair", "outfit", "accessory")
SLOT_LABELS_AR = {
    "model": "الجسم والوجه",
    "hair": "الشعر",
    "outfit": "الملابس",
    "accessory": "الإكسسوارات",
}
MANIFEST_VERSION = 1


@dataclass(frozen=True)
class IdentityVariant:
    id: str
    label_ar: str
    slot: str
    source: str
    license: str
    asset_path: str | None = None
    shapekeys: tuple[str, ...] = ()
    bones: tuple[str, ...] = ()

    def provenance(self) -> dict[str, str]:
        return {"source": self.source, "license": self.license}


def _parse_variant(slot: str, raw: object, errors: list[str]) -> IdentityVariant | None:
    if not isinstance(raw, dict):
        errors.append(f"{slot}: variant entry must be an object.")
        return None
    variant_id = str(raw.get("id", "")).strip()
    label = str(raw.get("label_ar", "")).strip()
    source = str(raw.get("source", "")).strip()
    license_name = str(raw.get("license", "")).strip()
    if not variant_id:
        errors.append(f"{slot}: variant missing 'id'.")
        return None
    if not label:
        errors.append(f"{slot}/{variant_id}: missing Arabic label 'label_ar'.")
    if not source or not license_name:
        # Provenance is mandatory: no anonymous or unlicensed assets.
        errors.append(f"{slot}/{variant_id}: provenance requires 'source' and 'license'.")
    shapekeys = tuple(str(k) for k in raw.get("shapekeys", []) or [])
    bones = tuple(str(k) for k in raw.get("bones", []) or [])
    asset_path = str(raw.get("asset_path")) if raw.get("asset_path") else None
    return IdentityVariant(
        id=variant_id,
        label_ar=label,
        slot=slot,
        source=source,
        license=license_name,
        asset_path=asset_path,
        shapekeys=shapekeys,
        bones=bones,
    )


def validate_manifest(manifest: object) -> list[str]:
    """Validate an identity manifest; returns the list of problems (empty=ok)."""
    errors: list[str] = []
    if not isinstance(manifest, dict):
        return ["manifest must be an object."]
    if manifest.get("version") != MANIFEST_VERSION:
        errors.append(f"manifest version must be {MANIFEST_VERSION}.")
    slots = manifest.get("slots")
    if not isinstance(slots, dict):
        errors.append("manifest must contain a 'slots' object.")
        return errors
    for slot in IDENTITY_SLOTS:
        entries = slots.get(slot)
        if not isinstance(entries, list) or not entries:
            errors.append(f"slot '{slot}' must be a non-empty list of variants.")
            continue
        seen: set[str] = set()
        for raw in entries:
            variant = _parse_variant(slot, raw, errors)
            if variant is None:
                continue
            if variant.id in seen:
                errors.append(f"slot '{slot}': duplicate variant id '{variant.id}'.")
            seen.add(variant.id)
    return errors


class AvatarIdentityManager:
    """Active-look registry with validation, revert and atomic persistence."""

    def __init__(self, manifest: object, *, persist_path: str | Path | None = None) -> None:
        errors = validate_manifest(manifest)
        if errors:
            raise ValueError("Invalid identity manifest: " + "; ".join(errors))
        assert isinstance(manifest, dict)
        self._variants: dict[str, dict[str, IdentityVariant]] = {}
        slots = manifest["slots"]
        for slot in IDENTITY_SLOTS:
            parsed: dict[str, IdentityVariant] = {}
            for raw in slots[slot]:
                variant = _parse_variant(slot, raw, [])
                assert variant is not None  # validated above
                parsed[variant.id] = variant
            self._variants[slot] = parsed
        self.persist_path = Path(persist_path) if persist_path else None
        # First variant of every slot is the shipped default (baseline look).
        self._active: dict[str, str] = {
            slot: next(iter(self._variants[slot])) for slot in IDENTITY_SLOTS
        }
        self._previous: dict[str, str] | None = None

    # ── queries ──────────────────────────────────────────────────────────
    def variants(self, slot: str) -> list[IdentityVariant]:
        self._require_slot(slot)
        return list(self._variants[slot].values())

    def active_look(self) -> dict[str, str]:
        return dict(self._active)

    def variant(self, slot: str, variant_id: str) -> IdentityVariant:
        self._require_slot(slot)
        try:
            return self._variants[slot][variant_id]
        except KeyError as error:
            raise KeyError(f"Unknown {slot} variant: {variant_id!r}.") from error

    def missing_rig_requirements(self, available_shapekeys=(), available_bones=()) -> list[str]:
        """Report rig hints the current look needs but the loaded rig lacks."""
        have_keys = {str(k) for k in available_shapekeys}
        have_bones = {str(b) for b in available_bones}
        missing: list[str] = []
        for slot in IDENTITY_SLOTS:
            variant = self.variant(slot, self._active[slot])
            for key in variant.shapekeys:
                if key not in have_keys:
                    missing.append(f"{slot}/{variant.id}: missing shapekey {key}")
            for bone in variant.bones:
                if bone not in have_bones:
                    missing.append(f"{slot}/{variant.id}: missing bone {bone}")
        return missing

    # ── switching ────────────────────────────────────────────────────────
    def _require_slot(self, slot: str) -> None:
        if slot not in IDENTITY_SLOTS:
            raise KeyError(f"Unknown identity slot: {slot!r}. Expected {IDENTITY_SLOTS}.")

    def set_variant(self, slot: str, variant_id: str) -> dict[str, str]:
        """Switch one slot atomically. Unknown ids raise and change nothing."""
        self._require_slot(slot)
        candidate = self.variant(slot, variant_id)  # raises on unknown id
        previous = dict(self._active)
        self._previous = previous
        self._active[slot] = candidate.id
        return self.active_look()

    def revert(self) -> dict[str, str] | None:
        """Undo the last switch; returns the restored look or None."""
        if self._previous is None:
            return None
        self._active = dict(self._previous)
        self._previous = None
        return self.active_look()

    # ── persistence ──────────────────────────────────────────────────────
    def to_dict(self) -> dict[str, object]:
        return {"version": MANIFEST_VERSION, "active": dict(self._active)}

    def save(self) -> bool:
        if self.persist_path is None:
            return False
        self.persist_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.persist_path.with_suffix(self.persist_path.suffix + ".tmp")
        tmp_path.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(tmp_path, self.persist_path)
        return True

    def load(self) -> bool:
        if self.persist_path is None or not self.persist_path.exists():
            return False
        try:
            data = json.loads(self.persist_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if not isinstance(data, dict) or data.get("version") != MANIFEST_VERSION:
            return False
        active = data.get("active")
        if not isinstance(active, dict):
            return False
        for slot in IDENTITY_SLOTS:
            variant_id = str(active.get(slot, "")).strip()
            if variant_id in self._variants[slot]:
                self._active[slot] = variant_id
        return True


__all__ = [
    "AvatarIdentityManager",
    "DEFAULT_MANIFEST_PATH",
    "IDENTITY_SLOTS",
    "IdentityVariant",
    "MANIFEST_VERSION",
    "SLOT_LABELS_AR",
    "load_identity_manager",
    "validate_manifest",
]

DEFAULT_MANIFEST_PATH = Path(__file__).resolve().parent / "luna_avatar_identity_manifest.json"


def load_identity_manager(manifest_path: str | Path | None = None, *, persist_path: str | Path | None = None) -> AvatarIdentityManager:
    """Build a ready manager from the bundled manifest (fail-closed).

    A missing or invalid manifest raises instead of silently degrading, so the
    caller decides the fallback — the avatar never runs a half-known look.
    """
    target = Path(manifest_path) if manifest_path else DEFAULT_MANIFEST_PATH
    raw = json.loads(target.read_text(encoding="utf-8"))
    errors = validate_manifest(raw)
    if errors:
        raise ValueError("Invalid identity manifest (" + str(target) + "): " + "; ".join(errors))
    return AvatarIdentityManager(raw, persist_path=persist_path)
