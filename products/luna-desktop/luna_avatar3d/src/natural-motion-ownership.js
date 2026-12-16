/**
 * Keep one owner for LUNA's ambient blink, gaze, breathing and head motion.
 *
 * TalkingHead ships its own idle animations for these same channels. LUNA's
 * renderer-neutral behavior engine already produces calibrated values and is
 * the source of truth for VEIO, so the duplicate TalkingHead tracks are
 * removed before an avatar is loaded. Pose, mouth and miscellaneous facial
 * animations remain available to TalkingHead.
 */

export const LUNA_OWNED_TALKINGHEAD_ANIMATIONS = Object.freeze([
  "breathing",
  "head",
  "eyes",
  "blink"
]);

const OWNED_ANIMATIONS = new Set(LUNA_OWNED_TALKINGHEAD_ANIMATIONS);
const OWNED_EYE_BASELINES = Object.freeze([
  "eyeBlinkLeft",
  "eyeBlinkRight",
  "eyesLookDown",
  "eyesLookUp",
  "eyesLookLeft",
  "eyesLookRight"
]);

/**
 * Remove only the TalkingHead tracks that compete with VEIO's live behavior
 * frame. This is intentionally applied to every mood so a later mood change
 * cannot silently re-enable a second blink or breathing clock.
 *
 * @param {object|null} head TalkingHead instance.
 * @returns {{ok:boolean, removedByMood:object, removedQueued:number, reason?:string}}
 */
export function configureLunaNaturalMotionOwnership(head) {
  if (!head || !head.animMoods || typeof head.animMoods !== "object") {
    return {
      ok: false,
      removedByMood: {},
      removedQueued: 0,
      reason: "talkinghead_moods_unavailable"
    };
  }

  const removedByMood = {};
  for (const [moodName, mood] of Object.entries(head.animMoods)) {
    if (!mood || typeof mood !== "object") continue;

    if (Array.isArray(mood.anims)) {
      const before = mood.anims.length;
      mood.anims = mood.anims.filter((animation) =>
        !OWNED_ANIMATIONS.has(String(animation?.name || "").toLowerCase())
      );
      removedByMood[moodName] = before - mood.anims.length;
    }

    if (mood.baseline && typeof mood.baseline === "object") {
      for (const channel of OWNED_EYE_BASELINES) {
        delete mood.baseline[channel];
      }
    }
  }

  let removedQueued = 0;
  if (Array.isArray(head.animQueue)) {
    const before = head.animQueue.length;
    head.animQueue = head.animQueue.filter((animation) =>
      !OWNED_ANIMATIONS.has(String(animation?.template?.name || "").toLowerCase())
    );
    removedQueued = before - head.animQueue.length;
  }

  return { ok: true, removedByMood, removedQueued };
}


/**
 * Cancel a temporary screen-focus animation when the avatar is disabled.
 * Release only the lookAt channels; the behavior bridge separately owns its
 * head/body/chest channels and performs its own reset.
 *
 * @param {object|null} head TalkingHead instance.
 * @returns {{ok:boolean, removed:number}}
 */
export function clearLunaScreenFocus(head) {
  if (!head?.armature || typeof head.setValue !== "function") {
    return { ok: false, removed: 0 };
  }

  let removed = 0;
  if (Array.isArray(head.animQueue)) {
    const before = head.animQueue.length;
    head.animQueue = head.animQueue.filter((animation) =>
      String(animation?.template?.name || "").toLowerCase() !== "lookat"
    );
    removed = before - head.animQueue.length;
  }

  for (const channel of [
    "bodyRotateX",
    "bodyRotateY",
    "eyesLookDown",
    "eyesLookUp",
    "eyeLookOutLeft",
    "eyeLookInLeft",
    "eyeLookOutRight",
    "eyeLookInRight",
    "browInnerUp",
    "mouthLeft",
    "mouthRight"
  ]) {
    if (head.mtAvatar?.[channel]) head.setValue(channel, null, 0);
  }

  return { ok: true, removed };
}
/**
 * TalkingHead.lookAt() uses a 750 ms ramp followed by the requested hold.
 * Keep LUNA's competing head controller blocked for the entire timeline.
 *
 * @param {number} holdDurationMs Requested hold after the ramp.
 * @returns {number} Full lookAt timeline duration in milliseconds.
 */
export function getLunaScreenFocusLockDurationMs(holdDurationMs) {
  const requested = Number(holdDurationMs);
  const hold = Number.isFinite(requested) ? Math.max(0, requested) : 0;
  return 750 + hold;
}
