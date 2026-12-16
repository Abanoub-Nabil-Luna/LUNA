import { describe, expect, it, vi } from "vitest";
import { buildLunaGestureCatalog } from "./luna-gesture-catalog.js";
import {
  HumanMotionBridge,
  HUMAN_MOTION_GESTURE_MAP,
  applyBehaviorGestureFrame,
  resolveHumanMotionTargets
} from "./human-motion-bridge.js";

const FRAME = {
  state: "listening",
  head_rotation: { pitch: 6, yaw: -10, roll: 4 },
  body_motion: { breath: 0.5, lean: 0.04, shoulder_sway: -0.012 }
};

function fakeHead() {
  const channels = [
    "headRotateX", "headRotateY", "headRotateZ",
    "bodyRotateX", "bodyRotateY", "bodyRotateZ", "chestInhale"
  ];
  const mtAvatar = Object.fromEntries(channels.map(name => [
    name,
    { value: 0, system: null }
  ]));
  return {
    armature: {},
    mtAvatar,
    setValue: vi.fn((name, value, ms) => {
      mtAvatar[name].system = value;
      mtAvatar[name].systemd = ms;
    })
  };
}

describe("resolveHumanMotionTargets", () => {
  it("converts bounded human head/body motion into TalkingHead radians", () => {
    const targets = resolveHumanMotionTargets(FRAME);
    expect(targets.headRotateX).toBeCloseTo(6 * Math.PI / 180);
    expect(targets.headRotateY).toBeCloseTo(-10 * Math.PI / 180);
    expect(targets.headRotateZ).toBeCloseTo(4 * Math.PI / 180);
    expect(targets.bodyRotateX).toBeCloseTo(0.04 + (6 * Math.PI / 180) * 0.1);
    expect(targets.bodyRotateY).toBeCloseTo((-10 * Math.PI / 180) * 0.12);
    expect(targets.bodyRotateZ).toBe(-0.012);
    expect(targets.chestInhale).toBeCloseTo(0.5);
  });

  it("clamps excessive and invalid values to safe neutral ranges", () => {
    const targets = resolveHumanMotionTargets({
      head_rotation: { pitch: 999, yaw: -999, roll: "bad" },
      body_motion: { breath: 9, lean: -9, shoulder_sway: 4 }
    });
    expect(targets.headRotateX).toBeCloseTo(9 * Math.PI / 180);
    expect(targets.headRotateY).toBeCloseTo(-12 * Math.PI / 180);
    expect(targets.headRotateZ).toBe(0);
    expect(targets.bodyRotateX).toBeCloseTo(-0.15 + (9 * Math.PI / 180) * 0.10);
    expect(targets.bodyRotateZ).toBe(0.025);
    expect(targets.chestInhale).toBeCloseTo(0.58);
  });

  it("provides a safe neutral frame when fields are missing", () => {
    const targets = resolveHumanMotionTargets({});
    expect(targets.headRotateX).toBe(0);
    expect(targets.bodyRotateZ).toBe(0);
    expect(targets.chestInhale).toBeCloseTo(0.5);
  });
});

describe("HumanMotionBridge", () => {
  it("applies live motion to supported rig channels only", () => {
    const head = fakeHead();
    const bridge = new HumanMotionBridge({ transitionMs: 120 });
    const result = bridge.apply(head, FRAME);
    expect(result.ok).toBe(true);
    expect(result.applied).toEqual([
      "headRotateX", "headRotateY", "headRotateZ",
      "bodyRotateX", "bodyRotateY", "bodyRotateZ", "chestInhale"
    ]);
    expect(head.setValue).toHaveBeenCalledWith(
      "headRotateX", 6 * Math.PI / 180, 120
    );
  });

  it("releases the procedural pose while screen focus owns the head but keeps breathing", () => {
    const head = fakeHead();
    const bridge = new HumanMotionBridge();
    const result = bridge.apply(head, FRAME, { headMotionBlocked: true });

    expect(result.applied).toEqual(["chestInhale"]);
    expect(result.suppressed).toEqual(expect.arrayContaining([
      "headRotateX", "bodyRotateX", "bodyRotateY", "bodyRotateZ"
    ]));
    expect(head.setValue).not.toHaveBeenCalledWith("headRotateX", expect.any(Number), expect.any(Number));
    expect(head.setValue).toHaveBeenCalledWith("chestInhale", expect.any(Number), 150);
  });

  it("releases all owned channels when the behavior frame disables motion", () => {
    const head = fakeHead();
    const bridge = new HumanMotionBridge();
    bridge.apply(head, FRAME);
    const result = bridge.apply(head, { ...FRAME, enabled: false });

    expect(result).toMatchObject({ ok: true, reason: "disabled", applied: [] });
    expect(bridge.activeChannels.size).toBe(0);
    expect(head.setValue).toHaveBeenCalledWith("chestInhale", null);
    expect(head.setValue).toHaveBeenCalledWith("headRotateX", null);
  });

  it("releases upper-body rotation while MotionEngine owns a discrete head gesture", () => {
    const head = fakeHead();
    const bridge = new HumanMotionBridge();
    bridge.apply(head, FRAME);
    const result = bridge.apply(head, FRAME, { headGestureActive: true });

    expect(result.suppressed).toEqual(expect.arrayContaining([
      "headRotateX", "bodyRotateX"
    ]));
    for (const channel of [
      "headRotateX", "headRotateY", "headRotateZ",
      "bodyRotateX", "bodyRotateY", "bodyRotateZ"
    ]) {
      expect(head.setValue).toHaveBeenCalledWith(channel, null);
    }
    expect(head.setValue).not.toHaveBeenCalledWith("chestInhale", null);
    expect(bridge.activeChannels).toEqual(new Set(["chestInhale"]));
  });

  it("resumes procedural movement after the discrete gesture finishes", () => {
    const head = fakeHead();
    const bridge = new HumanMotionBridge();
    bridge.apply(head, FRAME, { headGestureActive: true });
    const result = bridge.apply(head, FRAME);
    expect(result.applied).toContain("headRotateX");
    expect(result.applied).toContain("bodyRotateX");
  });

  it("releases active overrides on reset and when the model goes offline", () => {
    const head = fakeHead();
    const bridge = new HumanMotionBridge();
    bridge.apply(head, FRAME);
    expect(bridge.reset(head)).toBe(true);
    expect(bridge.activeChannels.size).toBe(0);
    expect(head.setValue).toHaveBeenCalledWith("chestInhale", null);

    bridge.apply(head, FRAME);
    const result = bridge.apply(head, { state: "offline" });
    expect(result.reason).toBe("offline");
    expect(bridge.activeChannels.size).toBe(0);
  });

  it("ignores missing channels and renderers that are not ready", () => {
    const head = {
      armature: {},
      mtAvatar: { headRotateX: { value: 0, system: null } },
      setValue: vi.fn()
    };
    const bridge = new HumanMotionBridge();
    const result = bridge.apply(head, FRAME);
    expect(result.ok).toBe(true);
    expect(result.applied).toEqual(["headRotateX"]);
    expect(bridge.apply(null, FRAME).reason).toBe("avatar_not_ready");
  });
});

describe("applyBehaviorGestureFrame", () => {
  function fakeEngine({ busy = null } = {}) {
    return {
      body: {
        current: { head: null, hands: busy },
        channelOf: name => HUMAN_MOTION_GESTURE_MAP[name]?.channel || null,
        play: vi.fn(() => Promise.resolve(true))
      }
    };
  }


  it("maps every supported behavior gesture to a real active MotionEngine catalog entry", () => {
    const catalog = buildLunaGestureCatalog();
    for (const [name, mapped] of Object.entries(HUMAN_MOTION_GESTURE_MAP)) {
      expect(catalog[mapped.channel]?.[mapped.name], name).toBeDefined();
      expect(catalog[mapped.channel][mapped.name].description, name).toBeTruthy();
    }
  });

  it("maps procedural human gestures to existing MotionEngine channels", () => {
    const engine = fakeEngine();
    const state = {};
    const result = applyBehaviorGestureFrame(engine, { gesture: "wave" }, state);
    expect(result).toMatchObject({ ok: true, applied: true, channel: "hands", name: "wave" });
    expect(engine.body.play).toHaveBeenCalledWith("wave");
  });

  it("does not replay the same frame gesture every bridge tick", () => {
    const engine = fakeEngine();
    const state = {};
    applyBehaviorGestureFrame(engine, { gesture: "nod" }, state);
    const result = applyBehaviorGestureFrame(engine, { gesture: "nod" }, state);
    expect(result.reason).toBe("already_applied");
    expect(engine.body.play).toHaveBeenCalledTimes(1);
  });

  it("lets the MotionEngine Director win on the same channel", () => {
    const engine = fakeEngine();
    const result = applyBehaviorGestureFrame(
      engine,
      { gesture: "wave" },
      {},
      { answers: { hands: { choice: "open_palms" } } }
    );
    expect(result.reason).toBe("director_has_priority");
    expect(engine.body.play).not.toHaveBeenCalled();
  });

  it("does not interrupt a gesture already occupying the channel", () => {
    const engine = fakeEngine({ busy: "applause" });
    const result = applyBehaviorGestureFrame(engine, { gesture: "wave" }, {});
    expect(result.reason).toBe("channel_busy");
    expect(engine.body.play).not.toHaveBeenCalled();
  });

  it("ignores unknown locomotion names rather than inventing unsupported clips", () => {
    const engine = fakeEngine();
    const result = applyBehaviorGestureFrame(engine, { gesture: "dance" }, {});
    expect(result.reason).toBe("gesture_not_supported");
    expect(engine.body.play).not.toHaveBeenCalled();
  });

  it("clears the remembered gesture when the behavior engine returns to idle", () => {
    const engine = fakeEngine();
    const state = {};
    applyBehaviorGestureFrame(engine, { gesture: "wave" }, state);
    const result = applyBehaviorGestureFrame(engine, { gesture: "" }, state);
    expect(result.reason).toBe("no_gesture");
    expect(state.lastGesture).toBe("");
  });
});
