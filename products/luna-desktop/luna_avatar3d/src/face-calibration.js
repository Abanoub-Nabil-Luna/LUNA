/**
 * Per-model face calibration helpers for LUNA's TalkingHead / MotionEngine rig.
 *
 * Expression scales are attenuation-only (0..1): they may soften an upstream
 * FACS recipe for a particular model, but can never amplify it past its reviewed
 * AU limits. Raw morph sliders are temporary inspection overrides, not defaults.
 */

export const FACE_CALIBRATION_VERSION = 1;

export const FACE_MORPH_GROUPS = Object.freeze([
  {
    id: "brows",
    label: "الحواجب",
    channels: [
      ["browDownLeft", "خفض الحاجب الأيسر", 0.5],
      ["browDownRight", "خفض الحاجب الأيمن", 0.5],
      ["browInnerUp", "رفع منتصف الحاجبين", 0.6],
      ["browOuterUpLeft", "رفع طرف الحاجب الأيسر", 0.5],
      ["browOuterUpRight", "رفع طرف الحاجب الأيمن", 0.5],
    ],
  },
  {
    id: "eyes",
    label: "العينان والجفون",
    channels: [
      ["eyeBlinkLeft", "إغلاق العين اليسرى", 1],
      ["eyeBlinkRight", "إغلاق العين اليمنى", 1],
      ["eyeLookDownLeft", "النظر لأسفل يسارًا", 0.35],
      ["eyeLookDownRight", "النظر لأسفل يمينًا", 0.35],
      ["eyeLookInLeft", "تحريك العين اليسرى للداخل", 0.35],
      ["eyeLookInRight", "تحريك العين اليمنى للداخل", 0.35],
      ["eyeLookOutLeft", "تحريك العين اليسرى للخارج", 0.35],
      ["eyeLookOutRight", "تحريك العين اليمنى للخارج", 0.35],
      ["eyeLookUpLeft", "النظر لأعلى يسارًا", 0.35],
      ["eyeLookUpRight", "النظر لأعلى يمينًا", 0.35],
      ["eyeSquintLeft", "تضييق العين اليسرى", 0.4],
      ["eyeSquintRight", "تضييق العين اليمنى", 0.4],
      ["eyeWideLeft", "توسيع العين اليسرى", 0.35],
      ["eyeWideRight", "توسيع العين اليمنى", 0.35],
    ],
  },
  {
    id: "cheeks",
    label: "الخدان والأنف",
    channels: [
      ["cheekPuff", "نفخ الخدين", 0.35],
      ["cheekSquintLeft", "رفع الخد الأيسر", 0.4],
      ["cheekSquintRight", "رفع الخد الأيمن", 0.4],
      ["noseSneerLeft", "تجعيد الأنف يسارًا", 0.25],
      ["noseSneerRight", "تجعيد الأنف يمينًا", 0.25],
    ],
  },
  {
    id: "jaw",
    label: "الفك",
    channels: [
      ["jawForward", "دفع الفك للأمام", 0.25],
      ["jawLeft", "تحريك الفك لليسار", 0.2],
      ["jawOpen", "فتح الفك", 0.45],
      ["jawRight", "تحريك الفك لليمين", 0.2],
    ],
  },
  {
    id: "mouth",
    label: "الفم والشفتان",
    channels: [
      ["mouthClose", "إغلاق الشفتين", 0.35],
      ["mouthDimpleLeft", "غمازة يسار الفم", 0.45],
      ["mouthDimpleRight", "غمازة يمين الفم", 0.45],
      ["mouthFrownLeft", "خفض زاوية الفم اليسرى", 0.45],
      ["mouthFrownRight", "خفض زاوية الفم اليمنى", 0.45],
      ["mouthFunnel", "تدوير الفم", 0.22],
      ["mouthLeft", "سحب الفم لليسار", 0.3],
      ["mouthLowerDownLeft", "خفض الشفة السفلى يسارًا", 0.4],
      ["mouthLowerDownRight", "خفض الشفة السفلى يمينًا", 0.4],
      ["mouthPressLeft", "ضغط الشفة يسارًا", 0.35],
      ["mouthPressRight", "ضغط الشفة يمينًا", 0.35],
      ["mouthPucker", "ضم الشفتين", 0.2],
      ["mouthRight", "سحب الفم لليمين", 0.3],
      ["mouthRollLower", "لف الشفة السفلى", 0.25],
      ["mouthRollUpper", "لف الشفة العليا", 0.25],
      ["mouthShrugLower", "رفع الشفة السفلى", 0.18],
      ["mouthShrugUpper", "رفع الشفة العليا", 0.18],
      ["mouthSmileLeft", "ابتسامة يسار الفم", 0.5],
      ["mouthSmileRight", "ابتسامة يمين الفم", 0.5],
      ["mouthStretchLeft", "مد الفم يسارًا", 0.3],
      ["mouthStretchRight", "مد الفم يمينًا", 0.3],
      ["mouthUpperUpLeft", "رفع الشفة العليا يسارًا", 0.28],
      ["mouthUpperUpRight", "رفع الشفة العليا يمينًا", 0.28],
    ],
  },
  {
    id: "tongue",
    label: "اللسان",
    channels: [
      ["tongueOut", "إظهار اللسان", 0.18],
    ],
  },
]);

export const FACE_MORPH_CHANNELS = Object.freeze(
  FACE_MORPH_GROUPS.flatMap((group) =>
    group.channels.map(([name, label, max]) => Object.freeze({ name, label, max, group: group.id }))
  )
);

const FACE_MORPH_MAX = new Map(FACE_MORPH_CHANNELS.map((item) => [item.name, item.max]));

export const DEFAULT_EXPRESSION_SCALES = Object.freeze({
  happy: 1,
  sad: 1,
  surprise: 1,
  fear: 1,
  angry: 1,
  disgust: 1,
  contempt: 1,
  laugh: 1,
  excited: 1,
  amused: 1,
  wistful: 1,
  tender: 1,
  love: 1,
  proud: 1,
  relieved: 1,
  shy: 1,
  curious: 1,
  skeptical: 1,
  confused: 1,
  pensive: 1,
  nervous: 1,
  disappointed: 1,
  sleepy: 1,
  pain: 1,
  pleading: 1,
  wink: 1,
  kiss: 1,
  tongue_out: 1,
  raise_eyebrows: 1,
  open_mouth: 1,
  close_eyes: 1,
  squint: 1,
  eyeroll: 1,
  yawn: 1,
  side_glance: 1,
  look_left: 1,
  look_right: 1,
  look_up: 1,
  look_down: 1,
  smirk_left: 1,
  smirk_right: 1,
  one_brow_left: 1,
  one_brow_right: 1,
  embarrassed: 1,
  uncertain: 1,
  skeptical_smile: 1,
  skeptical_smile_right: 1,
});

export function createDefaultFaceCalibrationProfile(modelKey = "luna-default") {
  return {
    version: FACE_CALIBRATION_VERSION,
    modelKey: String(modelKey || "luna-default"),
    expressionScales: {},
  };
}

export function normalizeFaceCalibrationProfile(raw, modelKey = "luna-default") {
  const normalized = createDefaultFaceCalibrationProfile(modelKey);
  if (!raw || typeof raw !== "object" || Array.isArray(raw) || raw.version !== FACE_CALIBRATION_VERSION) {
    return normalized;
  }
  const scales = raw.expressionScales;
  if (!scales || typeof scales !== "object" || Array.isArray(scales)) return normalized;
  for (const [name, value] of Object.entries(scales)) {
    if (!Object.hasOwn(DEFAULT_EXPRESSION_SCALES, name)) continue;
    const number = Number(value);
    if (!Number.isFinite(number)) continue;
    normalized.expressionScales[name] = Math.max(0, Math.min(1, number));
  }
  return normalized;
}

export function getExpressionScale(profile, expressionName) {
  const normalized = normalizeFaceCalibrationProfile(profile);
  return normalized.expressionScales[expressionName] ?? DEFAULT_EXPRESSION_SCALES[expressionName] ?? 1;
}

/**
 * Make a new catalog with per-expression attenuation. Never mutates the upstream
 * or LUNA catalog, and never scales an expression above its reviewed base values.
 */
export function applyFaceCalibrationToCatalog(catalog, profile) {
  if (!catalog || typeof catalog !== "object" || !catalog.expressions) {
    throw new TypeError("A FACS catalog with expressions is required.");
  }
  const normalized = normalizeFaceCalibrationProfile(profile);
  const expressions = {};
  for (const [name, expression] of Object.entries(catalog.expressions)) {
    const scale = normalized.expressionScales[name] ?? 1;
    const aus = expression?.aus && typeof expression.aus === "object"
      ? Object.fromEntries(Object.entries(expression.aus).map(([au, value]) => [au, value * scale]))
      : {};
    expressions[name] = { ...expression, aus };
  }
  return { ...catalog, expressions };
}

/** Values are restricted to conservative preview caps for this 52-channel rig. */
export function clampFaceMorphValue(name, value) {
  const max = FACE_MORPH_MAX.get(name);
  if (max === undefined) return null;
  const number = Number(value);
  if (!Number.isFinite(number)) return 0;
  return Math.max(0, Math.min(max, number));
}

export function inspectFaceCalibrationRig(head, motion) {
  const available = new Set(Object.keys(head?.mtAvatar || {}));
  const channels = FACE_MORPH_CHANNELS.map((channel) => ({
    ...channel,
    available: available.has(channel.name),
  }));
  const facs = motion?.face?.facs;
  const expressionCoverage = {};
  const required = new Set();
  if (facs?.expressions && facs?.au_map) {
    for (const [name, expression] of Object.entries(facs.expressions)) {
      const targets = new Set();
      for (const au of Object.keys(expression.aus || {})) {
        const baseAu = au.replace(/_[LR]$/, "");
        for (const morph of Object.keys(facs.au_map[baseAu] || {})) targets.add(morph);
      }
      for (const target of targets) required.add(target);
      const missing = [...targets].filter((target) => !available.has(target));
      expressionCoverage[name] = { total: targets.size, missing };
    }
  }
  const missing = [...required].filter((target) => !available.has(target));
  return {
    channelCount: channels.length,
    availableChannelCount: channels.filter((channel) => channel.available).length,
    missingChannels: channels.filter((channel) => !channel.available).map((channel) => channel.name),
    expressionCount: Object.keys(expressionCoverage).length,
    expressionCoverage,
    requiredMorphCount: required.size,
    missingExpressionMorphs: missing,
    channels,
  };
}

/** Validate scaled FACS values against the same AU limits and avoid rules as MotionEngine. */
export function validateCalibratedFacs(catalog) {
  const errors = [];
  if (!catalog?.expressions || !catalog?.au_limits) return ["FACS catalog is missing expressions or AU limits."];
  for (const [name, expression] of Object.entries(catalog.expressions)) {
    const levels = {};
    for (const [key, weight] of Object.entries(expression.aus || {})) {
      const au = key.replace(/_[LR]$/, "");
      levels[au] = Math.max(levels[au] || 0, weight);
    }
    for (const [au, level] of Object.entries(levels)) {
      const limit = catalog.au_limits[au];
      if (!limit) continue;
      const maximum = expression.kind === "beat" ? (limit.beatMax ?? limit.max) : limit.max;
      if (!Number.isFinite(level) || level > maximum + 1e-9) {
        errors.push(name + " exceeds " + au + " limit (" + level + " > " + maximum + ").");
      }
    }
    for (const rule of catalog.avoid || []) {
      const forbidden = Object.entries(rule.aus).every(([au, max]) => (levels[au] || 0) > max);
      if (forbidden) errors.push(name + " violates " + rule.note);
    }
  }
  return errors;
}

export function getFaceMorphGroups() {
  return FACE_MORPH_GROUPS.map((group) => ({
    id: group.id,
    label: group.label,
    channels: group.channels.map(([name, label, max]) => ({ name, label, max })),
  }));
}
