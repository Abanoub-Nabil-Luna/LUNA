function clamp01(value) {
  const number = Number(value);
  return Number.isFinite(number) ? Math.max(0, Math.min(1, number)) : 0;
}

function clampPace(value) {
  const number = Number(value);
  return Number.isFinite(number) ? Math.max(0.65, Math.min(1.5, number)) : 1;
}

/**
 * Select a restrained co-speech gesture from the existing MotionEngine catalog.
 * This is a deterministic presentation heuristic, not inferred emotion.
 */
export function chooseSpeechGesture({
  energy = 0,
  emphasis = 0,
  pause = 0,
  pace = 1,
  headMotionBlocked = false,
  previousName = "",
} = {}) {
  const level = clamp01(energy);
  const stress = clamp01(emphasis);
  const rest = clamp01(pause);
  const rate = clampPace(pace);

  if (stress < 0.72 || level < 0.48 || rest >= 0.45) return null;

  if (level < 0.62) {
    if (headMotionBlocked) {
      return { channel: "hands", name: "soft_emphasis", confidence: 0.84 };
    }
    return {
      channel: "head",
      name: rest >= 0.2 ? "tilt" : "nod_small",
      confidence: 0.86,
    };
  }

  let candidates;
  if (level >= 0.82 && stress >= 0.84) {
    candidates = ["explain", "present", "soft_emphasis"];
  } else if (rest >= 0.22) {
    candidates = ["open_palms", "present", "soft_emphasis"];
  } else if (rate >= 1.18) {
    candidates = ["point", "soft_emphasis", "explain"];
  } else if (stress >= 0.9) {
    candidates = ["point", "present", "soft_emphasis"];
  } else {
    candidates = ["soft_emphasis", "present", "explain"];
  }

  const previous = String(previousName || "").trim();
  const selected = candidates.find((name) => name !== previous) || candidates[0];
  return {
    channel: "hands",
    name: selected,
    confidence: level >= 0.82 ? 0.94 : 0.88,
  };
}
