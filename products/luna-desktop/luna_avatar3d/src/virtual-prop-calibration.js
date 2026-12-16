export const VIRTUAL_PROP_IDS = Object.freeze(["phone", "tablet", "cup", "stylus", "laser", "card"]);
export const VIRTUAL_PROP_HANDS = Object.freeze(["left", "right"]);

const DEFAULT_PROFILES = {
  phone: {
    left: { position: [0, 0.035, 0.035], rotation: [Math.PI / 2, 0, 0], target: [0.18, -0.29, 0.18] },
    right: { position: [0, 0.035, 0.035], rotation: [Math.PI / 2, 0, 0], target: [-0.18, -0.29, 0.18] },
  },
  tablet: {
    left: { position: [0, 0.045, 0.045], rotation: [Math.PI / 2, 0, 0], target: [0.18, -0.29, 0.18] },
    right: { position: [0, 0.045, 0.045], rotation: [Math.PI / 2, 0, 0], target: [-0.18, -0.29, 0.18] },
  },
  cup: {
    left: { position: [0.025, 0.02, 0.025], rotation: [0, 0, 0], target: [0.18, -0.29, 0.18] },
    right: { position: [0.025, 0.02, 0.025], rotation: [0, 0, 0], target: [-0.18, -0.29, 0.18] },
  },
  stylus: {
    left: { position: [0, 0.025, 0.018], rotation: [0, 0, Math.PI / 2], target: [0.18, -0.29, 0.18] },
    right: { position: [0, 0.025, 0.018], rotation: [0, 0, Math.PI / 2], target: [-0.18, -0.29, 0.18] },
  },
  laser: {
    left: { position: [0, 0.02, 0.014], rotation: [0, 0, Math.PI / 2], target: [0.18, -0.29, 0.18] },
    right: { position: [0, 0.02, 0.014], rotation: [0, 0, Math.PI / 2], target: [-0.18, -0.29, 0.18] },
  },
  card: {
    left: { position: [0, 0.03, 0.04], rotation: [Math.PI / 2.4, 0, 0], target: [0.18, -0.29, 0.18] },
    right: { position: [0, 0.03, 0.04], rotation: [Math.PI / 2.4, 0, 0], target: [-0.18, -0.29, 0.18] },
  },
};

function readBoundedVector(value, fallback, min, max) {
  if (
    !Array.isArray(value) ||
    value.length !== 3 ||
    !value.every((item) => typeof item === "number" && Number.isFinite(item))
  ) {
    return [...fallback];
  }
  return value.map((item) => Math.max(min, Math.min(max, item)));
}

export function createDefaultVirtualPropCalibration() {
  return {
    version: 1,
    props: Object.fromEntries(
      VIRTUAL_PROP_IDS.map((prop) => [
        prop,
        Object.fromEntries(
          VIRTUAL_PROP_HANDS.map((hand) => [
            hand,
            {
              position: [...DEFAULT_PROFILES[prop][hand].position],
              rotation: [...DEFAULT_PROFILES[prop][hand].rotation],
              target: [...DEFAULT_PROFILES[prop][hand].target],
            },
          ]),
        ),
      ]),
    ),
  };
}

/**
 * Normalize user calibration data to a small, versioned and bounded schema.
 * Positions are hand-bone local offsets (metres); targets are shoulder-local
 * IK offsets (metres); rotations are Euler radians.
 */
export function normalizeVirtualPropCalibration(input) {
  const normalized = createDefaultVirtualPropCalibration();
  const sourceProps = input && typeof input === "object" ? input.props : null;
  if (!sourceProps || typeof sourceProps !== "object") return normalized;

  for (const prop of VIRTUAL_PROP_IDS) {
    const sourceProp = sourceProps[prop];
    if (!sourceProp || typeof sourceProp !== "object") continue;
    for (const hand of VIRTUAL_PROP_HANDS) {
      const source = sourceProp[hand];
      if (!source || typeof source !== "object") continue;
      const fallback = DEFAULT_PROFILES[prop][hand];
      normalized.props[prop][hand] = {
        position: readBoundedVector(source.position, fallback.position, -0.25, 0.25),
        rotation: readBoundedVector(source.rotation, fallback.rotation, -Math.PI, Math.PI),
        target: readBoundedVector(source.target, fallback.target, -0.75, 0.75),
      };
    }
  }
  return normalized;
}
