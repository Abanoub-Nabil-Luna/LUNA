/**
 * Bridge VEIO's renderer-neutral human-motion frames into TalkingHead's
 * calibrated humanoid motion channels.
 *
 * The Python behavior engine owns timing and variation. TalkingHead owns the
 * actual rig animation and interpolation. This bridge only translates the
 * normalized frame; it does not create a second animation clock.
 */

const toRad = (degrees) => (degrees * Math.PI) / 180;
const ROTATION_CHANNELS = Object.freeze([
  "bodyRotateX",
  "bodyRotateY",
  "bodyRotateZ",
  "headRotateX",
  "headRotateY",
  "headRotateZ"
]);

const FRAME_GESTURES = Object.freeze({
  wave: { channel: "hands", name: "wave" },
  celebrate: { channel: "hands", name: "celebrate" },
  shrug: { channel: "hands", name: "shrug" },
  open_palms: { channel: "hands", name: "open_palms" },
  hand_raise: { channel: "hands", name: "hand_raise" },
  point: { channel: "hands", name: "point" },
  wait: { channel: "hands", name: "wait" },
  think: { channel: "hands", name: "think" },
  facepalm: { channel: "hands", name: "facepalm" },
  hand_on_heart: { channel: "hands", name: "hand_on_heart" },
  explain: { channel: "hands", name: "explain" },
  present: { channel: "hands", name: "present" },
  soft_emphasis: { channel: "hands", name: "soft_emphasis" },
  look_around: { channel: "head", name: "look_around" },
  perk_up: { channel: "head", name: "perk_up" },
  nod: { channel: "head", name: "nod" },
  shake: { channel: "head", name: "shake" },
  tilt: { channel: "head", name: "tilt" }
});

function finite(value, fallback = 0) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function clamp(value, min, max, fallback = 0) {
  return Math.max(min, Math.min(max, finite(value, fallback)));
}

/**
 * Convert the Python AvatarFrame into small TalkingHead rotation values.
 * Values are radians because TalkingHead applies these channels as quaternion
 * deltas. Body motion intentionally follows the head at a lower amplitude.
 */
export function resolveHumanMotionTargets(frame) {
  const head = frame?.head_rotation && typeof frame.head_rotation === "object"
    ? frame.head_rotation
    : {};
  const body = frame?.body_motion && typeof frame.body_motion === "object"
    ? frame.body_motion
    : {};

  const pitch = toRad(clamp(head.pitch, -9, 9));
  const yaw = toRad(clamp(head.yaw, -12, 12));
  const roll = toRad(clamp(head.roll, -8, 8));
  const breath = clamp(body.breath, 0, 1, 0.5);
  const lean = clamp(body.lean, -0.15, 0.15);
  const shoulderSway = clamp(body.shoulder_sway, -0.025, 0.025);

  return {
    headRotateX: pitch,
    headRotateY: yaw,
    headRotateZ: roll,
    bodyRotateX: clamp(lean + pitch * 0.10, -0.15, 0.15),
    bodyRotateY: clamp(yaw * 0.12, -0.04, 0.04),
    bodyRotateZ: shoulderSway,
    // Keep breathing visibly subtle; TalkingHead's own idle breath is
    // superseded only while the live VEIO frame is being supplied.
    chestInhale: 0.42 + breath * 0.16
  };
}

export class HumanMotionBridge {
  constructor({ transitionMs = 150 } = {}) {
    this.transitionMs = Math.max(0, Math.min(500, finite(transitionMs, 150)));
    this.activeChannels = new Set();
  }

  apply(
    head,
    frame,
    { headGestureActive = false, headMotionBlocked = false } = {}
  ) {
    if (!head?.armature || !head.mtAvatar || typeof head.setValue !== "function") {
      return { ok: false, reason: "avatar_not_ready", applied: [] };
    }

    if (frame?.enabled === false || frame?.state === "offline") {
      this.reset(head);
      return {
        ok: true,
        reason: frame?.enabled === false ? "disabled" : "offline",
        applied: []
      };
    }

    const targets = resolveHumanMotionTargets(frame);
    const nextChannels = new Set();
    const applied = [];
    const rotationBlocked = headGestureActive === true || headMotionBlocked === true;

    for (const [channel, value] of Object.entries(targets)) {
      const entry = head.mtAvatar[channel];
      if (!entry) continue;
      if (rotationBlocked && ROTATION_CHANNELS.includes(channel)) continue;

      nextChannels.add(channel);
      const pending = Number(entry.system);
      const current = Number(entry.value);
      const alreadyTargeted = entry.system !== null && Number.isFinite(pending)
        && Math.abs(pending - value) < 0.003;
      const alreadyAtValue = entry.system === null && Number.isFinite(current)
        && Math.abs(current - value) < 0.003;
      if (alreadyTargeted || alreadyAtValue) continue;

      head.setValue(channel, value, this.transitionMs);
      applied.push(channel);
    }

    // Release channels that were controlled on the previous frame but are
    // now owned by a discrete MotionEngine head gesture or no longer present.
    for (const channel of this.activeChannels) {
      if (nextChannels.has(channel)) continue;
      if (head.mtAvatar[channel]) head.setValue(channel, null);
    }

    this.activeChannels = nextChannels;
    return {
      ok: true,
      applied,
      suppressed: rotationBlocked ? [...ROTATION_CHANNELS] : []
    };
  }

  reset(head) {
    if (!head?.mtAvatar || typeof head.setValue !== "function") {
      this.activeChannels.clear();
      return false;
    }
    for (const channel of this.activeChannels) {
      if (head.mtAvatar[channel]) head.setValue(channel, null);
    }
    this.activeChannels.clear();
    return true;
  }
}

/**
 * Play the discrete gesture named by the procedural behavior frame, when its
 * equivalent exists in MotionEngine. A Director decision on the same channel
 * always wins, and an active gesture is never cut off by a second controller.
 */
export function applyBehaviorGestureFrame(engine, frame, state = {}, decision = null) {
  const name = String(frame?.gesture || "").trim().toLowerCase();
  if (!name || name === "none" || name === "neutral") {
    state.lastGesture = "";
    return { ok: true, applied: false, reason: "no_gesture" };
  }
  if (state.lastGesture === name) {
    return { ok: true, applied: false, reason: "already_applied" };
  }

  state.lastGesture = name;
  const mapped = FRAME_GESTURES[name];
  if (!mapped || !engine?.body) {
    return { ok: false, applied: false, reason: "gesture_not_supported", name };
  }

  const selectedByDirector = decision?.answers?.[mapped.channel]?.choice;
  if (selectedByDirector && selectedByDirector !== "none") {
    return { ok: true, applied: false, reason: "director_has_priority", name };
  }

  if (engine.body.channelOf(name) !== mapped.channel) {
    return { ok: false, applied: false, reason: "gesture_not_in_catalog", name };
  }
  if (engine.body.current?.[mapped.channel]) {
    return { ok: true, applied: false, reason: "channel_busy", name };
  }

  try {
    const result = engine.body.play(mapped.name);
    if (result && typeof result.catch === "function") result.catch(() => {});
    return { ok: true, applied: true, channel: mapped.channel, name };
  } catch {
    return { ok: false, applied: false, reason: "gesture_play_failed", name };
  }
}

export const HUMAN_MOTION_GESTURE_MAP = FRAME_GESTURES;
