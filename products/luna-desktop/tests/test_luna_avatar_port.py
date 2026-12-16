"""Tests for the ported LUNA behavior, identity and runtime bridge."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from luna_avatar.behavior import (
    AvatarFrame, LunaAvatarBehaviorEngine, build_approximate_viseme_timeline,
)
from luna_avatar.identity import load_identity_manager, validate_manifest
from luna_avatar.performance import resolve_profile
from luna_avatar.runtime_bridge import AvatarRuntimeBridge, resolve_avatar_reaction


class FakeAvatar:
    def __init__(self):
        self.state = "ready"
        self.emotions = []
        self.gestures = []

    def set_state(self, state):
        self.state = state

    def set_emotion(self, emotion):
        self.emotions.append(emotion)

    def play_gesture(self, gesture):
        self.gestures.append(gesture)


def test_behavior_engine_produces_bounded_frames():
    engine = LunaAvatarBehaviorEngine(seed=7)
    assert engine.set_state("thinking") is True
    frame = engine.step(0.06)
    assert isinstance(frame, AvatarFrame)
    assert frame.state == "thinking"
    values = frame.to_dict()
    assert values["state"] == "thinking"


def test_arabic_text_creates_approximate_viseme_timeline():
    frames = build_approximate_viseme_timeline("أهلًا يا لونا", 1200)
    assert frames
    assert all("time_ms" in item and "viseme" in item for item in frames)
    assert frames == sorted(frames, key=lambda item: item["time_ms"])


def test_identity_registry_has_licensed_luna_baseline_only(tmp_path):
    manager = load_identity_manager(persist_path=tmp_path / "identity.json")
    model_variants = manager.variants("model")
    assert len(model_variants) == 1
    assert model_variants[0].license.startswith("MIT")
    assert manager.active_look()["model"] == "rocketbox-baseline"
    manager.save()
    reloaded = load_identity_manager(persist_path=tmp_path / "identity.json")
    assert reloaded.load() is True
    assert reloaded.active_look() == manager.active_look()


def test_identity_manifest_rejects_missing_provenance():
    assert validate_manifest({"version": 1, "slots": {}})


def test_runtime_bridge_maps_activity_and_suppresses_repeats():
    avatar = FakeAvatar()
    now = [10.0]
    bridge = AvatarRuntimeBridge(avatar, clock=lambda: now[0], min_repeat_interval=1.5)
    assert bridge.announce("thinking") is True
    assert avatar.state == "thinking"
    assert bridge.announce("thinking") is False
    now[0] += 2
    assert bridge.announce("task_completed") is True
    assert avatar.state == "ready"
    assert avatar.emotions[-1] == "proud"
    assert avatar.gestures[-1] == "nod"
    assert bridge.stats()["suppressed"] == 1


def test_unknown_avatar_activity_is_not_invented():
    assert resolve_avatar_reaction("not-a-real-activity") is None


def test_eight_gigabyte_device_gets_balanced_profile():
    profile = resolve_profile(total_ram_gb=8.0)
    assert profile.name == "balanced"
    assert profile.behavior_tick_ms == 60
    assert profile.renderer_fps_cap == 45
