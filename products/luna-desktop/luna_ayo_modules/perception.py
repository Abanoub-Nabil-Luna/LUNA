"""Layered perception: cheapest, most private layer first; screenshots/vision only when needed and allowed."""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from .events import EventBus
from .policy import ContextPolicy


@dataclass
class Observation:
    text: str
    confidence: float          # 0..1, as reported by the provider
    kind: str = "text"


@dataclass
class Request:
    question: str
    mode: str = "general"      # general | screen | crop | hover
    region: Optional[Tuple[int, int, int, int]] = None   # left, top, right, bottom
    allow_vision_upload: bool = False                    # explicit per-request consent


@dataclass
class Layer:
    name: str
    provider: Callable[[Request], Optional[Observation]]
    needs_capture: bool = False        # takes a screenshot / region image
    leaves_device: bool = False        # sends image or text off the PC
    needs_region: bool = False


@dataclass
class Result:
    observation: Optional[Observation]
    layer: Optional[str]
    trace: List[Dict[str, Any]] = field(default_factory=list)


class PerceptionRouter:
    """Layer order (default): window_meta -> accessibility -> text_extract -> crop_capture -> vision."""

    def __init__(self, layers: List[Layer], policy: ContextPolicy, bus: Optional[EventBus] = None,
                 threshold: float = 0.6):
        self.layers, self.policy, self.bus, self.threshold = layers, policy, bus, threshold

    def perceive(self, req: Request) -> Result:
        trace: List[Dict[str, Any]] = []
        best: Optional[Tuple[Observation, str]] = None
        for layer in self.layers:
            if layer.needs_capture and not self.policy.allow("screen_capture"):
                trace.append({"layer": layer.name, "skipped": self.policy.why_blocked("screen_capture")})
                continue
            if layer.needs_region and req.region is None:
                trace.append({"layer": layer.name, "skipped": "no region selected"})
                continue
            if layer.leaves_device and not req.allow_vision_upload:
                trace.append({"layer": layer.name, "skipped": "no consent to send image/text off device"})
                continue
            if self.bus:   # privacy indicator BEFORE anything is captured or sent
                self.bus.publish("perception.indicator", layer=layer.name,
                                 captures_screen=layer.needs_capture, leaves_device=layer.leaves_device)
            try:
                obs = layer.provider(req)
            except Exception as exc:  # noqa: BLE001
                trace.append({"layer": layer.name, "error": f"{type(exc).__name__}: {exc}"})
                continue
            if obs is None or not obs.text.strip():
                trace.append({"layer": layer.name, "empty": True})
                continue
            trace.append({"layer": layer.name, "confidence": obs.confidence})
            if best is None or obs.confidence > best[0].confidence:
                best = (obs, layer.name)
            if obs.confidence >= self.threshold:
                break
        res = Result(best[0] if best else None, best[1] if best else None, trace)
        if self.bus:
            self.bus.publish("perception.result", layer=res.layer, found=res.observation is not None,
                             trace=trace)
        return res
