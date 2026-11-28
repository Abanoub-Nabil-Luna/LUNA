"""Bridge between the desktop proactive timer and the core ProactiveEngine.

The desktop keeps its QTimer; every fire goes through the engine, which
enforces the shared ContextPolicy (gaming mode blocks proactive), the
minimum interval, a per-hour limit, and one pending suggestion at a
time. The coordinator never talks to the network and never captures the
screen by itself: it only decides whether the desktop may run its
existing screen check.
"""
from __future__ import annotations

import time
from typing import Callable, Optional

from luna_ayo_modules.policy import ContextPolicy
from luna_ayo_modules.proactive import ProactiveEngine, Suggestion

SCREEN_CHECK_KEY = "screen_check"


class ProactiveCoordinator:
    def __init__(self, policy: ContextPolicy, bus=None,
                 clock: Callable[[], float] = time.time):
        self._engine = ProactiveEngine(
            policy, bus=bus, clock=clock, cooldown_s=0.0, max_per_hour=1,
        )
        self._engine.register_source(self._screen_check_source)
        self._interval = 60

    def _screen_check_source(self) -> Suggestion:
        return Suggestion(
            key=SCREEN_CHECK_KEY,
            text="فحص الشاشة الاستباقي",
            reason="مرت {} ثانية على آخر فحص استباقي.".format(self._interval),
            action_type="screen_check",
        )

    def configure(self, enabled: bool, interval_s: float) -> None:
        interval = max(float(interval_s), ProactiveEngine.MIN_INTERVAL)
        self._interval = int(interval)
        if enabled:
            self._engine.max_per_hour = max(1, int(3600 / interval) + 1)
            self._engine.enable(interval)
        else:
            self._engine.disable()

    @property
    def enabled(self) -> bool:
        return self._engine.enabled

    def tick(self) -> Optional[Suggestion]:
        return self._engine.tick()

    def respond(self, key: str, accepted: bool) -> Optional[Suggestion]:
        return self._engine.respond(key, accepted)

    def pause(self) -> None:
        self._engine.pause()

    def resume(self) -> None:
        self._engine.resume()
