import BASE_FACS from "../vendor/motion-engine/src/facs.json" with { type: "json" };
import LUNA_EXTRAS from "./luna-facs-extras.json" with { type: "json" };
import { applyFaceCalibrationToCatalog, createDefaultFaceCalibrationProfile } from "./face-calibration.js";

/**
 * Extend MotionEngine's MIT FACS library without replacing its AU mappings,
 * beat envelopes, expression limits, or upstream recipes.
 */
export function buildLunaFacsCatalog(profile = createDefaultFaceCalibrationProfile()) {
  const catalog = {
    ...BASE_FACS,
    expressions: {
      ...BASE_FACS.expressions,
      ...LUNA_EXTRAS.expressions
    }
  };
  return applyFaceCalibrationToCatalog(catalog, profile);
}

export const LUNA_EXPRESSION_NAMES = Object.freeze([
  "smirk_left",
  "smirk_right",
  "one_brow_left",
  "one_brow_right",
  "embarrassed",
  "uncertain",
  "skeptical_smile",
  "skeptical_smile_right"
]);
