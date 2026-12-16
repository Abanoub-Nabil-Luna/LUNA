/**
 * Safe manual preview helpers for the existing MotionEngine catalogs.
 * This is a thin UI bridge: TalkingHead/MotionEngine remain the only runtime.
 */

export function getMotionPreviewCatalog(engine) {
  const expressions = engine?.face?.facs?.expressions;
  const gestures = engine?.body?.gestures;
  if (!expressions || !gestures) {
    return { expressions: [], head: [], hands: [] };
  }

  const describedNames = (source) =>
    Object.entries(source)
      .filter(([name, item]) => (
        name &&
        !name.startsWith("_") &&
        item &&
        typeof item === "object" &&
        typeof item.description === "string" &&
        item.description.trim()
      ))
      .map(([name]) => name)
      .sort((a, b) => a.localeCompare(b));

  return {
    expressions: describedNames(expressions),
    head: describedNames(gestures.head || {}),
    hands: describedNames(gestures.hands || {}),
  };
}

export function playMotionPreview(engine, request = {}) {
  if (!engine?.face || !engine?.body) {
    return { ok: false, reason: "avatar_not_ready", applied: {} };
  }

  const catalog = getMotionPreviewCatalog(engine);
  const applied = { expression: false, head: false, hands: false };
  const errors = [];

  if (request.expression) {
    if (!catalog.expressions.includes(request.expression)) {
      errors.push("unknown_expression");
    } else {
      applied.expression = engine.face.play(request.expression) === true;
    }
  }

  if (request.head) {
    if (!catalog.head.includes(request.head)) {
      errors.push("unknown_head_gesture");
    } else {
      try {
        void Promise.resolve(engine.body.play(request.head)).catch(() => {});
        applied.head = true;
      } catch {
        errors.push("head_gesture_failed");
      }
    }
  }

  if (request.hands) {
    if (!catalog.hands.includes(request.hands)) {
      errors.push("unknown_hand_gesture");
    } else {
      try {
        void Promise.resolve(engine.body.play(request.hands, {
          mirror: request.mirror === true,
        })).catch(() => {});
        applied.hands = true;
      } catch {
        errors.push("hand_gesture_failed");
      }
    }
  }

  return {
    ok: Object.values(applied).some(Boolean),
    applied,
    errors,
  };
}

export function resetMotionPreview(engine) {
  if (!engine?.face || !engine?.body) return false;
  engine.body.stop();
  // Clear one-shot eyebrow/smirk beats too; switching moods alone does not cancel them.
  engine.face.reset?.();
  if (engine.face.names?.includes("neutral")) {
    return engine.face.play("neutral") === true;
  }
  return true;
}
