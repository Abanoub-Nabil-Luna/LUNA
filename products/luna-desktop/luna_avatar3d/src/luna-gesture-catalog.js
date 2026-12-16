import BASE_GESTURES from "../vendor/motion-engine/src/gestures.json" with { type: "json" };

/**
 * Build on MotionEngine's calibrated humanoid poses and overlays. The base
 * gesture/pose definitions remain unmodified and traceable to the vendored MIT
 * project; VEIO adds small conversational combinations only.
 */
export function buildLunaGestureCatalog() {
  const extraHands = {
    explain: {
      description: "A measured explanatory gesture: open the palms, then turn them slightly outward while laying out steps. Use for a real explanation, not every reply.",
      dt: [150, 700, 550, 650],
      rescale: [0, 1],
      vs: { gesture: [["palms_up", null, false, 650], ["palms_out", null, false, 520], ["palms_up", null, false, 420], null] },
      overlay: {
        bones: {
          "RightForeArm": { freq: 2.2, amp: [0.0, 0.035, 0.0], phase: 0.0 },
          "LeftForeArm": { freq: 2.2, amp: [0.0, -0.035, 0.0], phase: 0.0 }
        },
        delay: 650,
        duration: 1350
      }
    },
    present: {
      description: "Presenting a relevant item or area: extend one hand toward it, then relax into open palms. Use when directing attention to something visible.",
      dt: [180, 720, 480, 420],
      rescale: [0, 1],
      vs: { gesture: [["point_forward", null, true, 620], ["palms_out", null, false, 500], ["palms_out", null, false, 420], null] },
      overlay: {
        bones: { "RightForeArm": { freq: 1.8, amp: [0.04, 0.0, 0.025], phase: 0.0 } },
        delay: 620,
        duration: 1150
      }
    },
    soft_emphasis: {
      description: "A restrained one-hand emphasis beat while speaking a key point. It should be occasional and small.",
      dt: [130, 520, 420],
      rescale: [0, 1],
      vs: { gesture: [["hand_high", null, true, 480], ["palms_out", null, false, 360], null] }
    }
  };

  const extraHead = {
    look_around: {
      description: "A brief, natural glance to either side before returning attention to the person. Use when checking the surroundings, not as a repeated idle loop.",
      dt: [180, 520, 620, 520, 420],
      vs: {
        headMove: [0],
        headRotateY: [-0.10, -0.10, 0.10, 0.10, 0],
        headRotateZ: [0.012, 0.012, -0.012, -0.012, 0]
      }
    },
    perk_up: {
      description: "A small alert lift of the head and upper torso when attention is caught or a useful idea appears.",
      dt: [220, 420, 620],
      vs: {
        headMove: [0],
        headRotateX: [-0.045, -0.045, 0],
        bodyRotateX: [-0.018, -0.018, 0]
      }
    }
  };

  return {
    ...BASE_GESTURES,
    head: { ...BASE_GESTURES.head, ...extraHead },
    hands: { ...BASE_GESTURES.hands, ...extraHands },
    poses: { ...BASE_GESTURES.poses }
  };
}

export const LUNA_EXTRA_GESTURES = Object.freeze([
  "explain",
  "present",
  "soft_emphasis"
]);
