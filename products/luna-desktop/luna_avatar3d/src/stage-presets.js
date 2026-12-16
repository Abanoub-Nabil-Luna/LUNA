export const AVATAR_STAGE_PRESETS = Object.freeze({
  frost: Object.freeze({ id: "frost", label: "Frost" }),
  studio: Object.freeze({ id: "studio", label: "استوديو" }),
  warm: Object.freeze({ id: "warm", label: "دافئ" }),
  transparent: Object.freeze({ id: "transparent", label: "شفاف" }),
});

export function normalizeAvatarStage(value) {
  const key = String(value || "").trim().toLowerCase();
  return Object.hasOwn(AVATAR_STAGE_PRESETS, key) ? key : "frost";
}

export function getAvatarStagePreset(value) {
  return AVATAR_STAGE_PRESETS[normalizeAvatarStage(value)];
}
