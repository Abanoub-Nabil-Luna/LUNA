import { TalkingHead } from "../vendor/talkinghead/modules/talkinghead.mjs";
import { AilisPersonaAdapter } from "./ailis-persona-adapter.js";
import { MotionEngine } from "../vendor/motion-engine/src/index.js";
import { applyBehaviorEyeFrame as applyRawBehaviorEyeFrame } from "./behavior-bridge.js";
import { HumanMotionBridge, applyBehaviorGestureFrame } from "./human-motion-bridge.js";
import { createFrameBudget } from "./frame-budget.js";
import {
  configureLunaNaturalMotionOwnership,
  clearLunaScreenFocus,
  getLunaScreenFocusLockDurationMs
} from "./natural-motion-ownership.js";
import { buildLunaFacsCatalog } from "./luna-expression-catalog.js";
import { FACE_MORPH_GROUPS, clampFaceMorphValue, createDefaultFaceCalibrationProfile, getFaceMorphGroups, inspectFaceCalibrationRig, normalizeFaceCalibrationProfile } from "./face-calibration.js";
import { buildLunaGestureCatalog } from "./luna-gesture-catalog.js";
import { VirtualPropController } from "./virtual-props.js";
import { VirtualNotificationLayer } from "./virtual-notifications.js";
import { getMotionPreviewCatalog, playMotionPreview, resetMotionPreview } from "./motion-preview.js";
import { getAvatarStagePreset, normalizeAvatarStage } from "./stage-presets.js";
import { chooseSpeechGesture } from "./speech-gesture-selector.js";
import {
  createDefaultVirtualPropCalibration,
  normalizeVirtualPropCalibration,
} from "./virtual-prop-calibration.js";
import lunaModelUrl from "../assets/LUNA.glb?url";
import "./style.css";

const shell = document.getElementById("avatar-shell");
const mount = document.getElementById("avatar-canvas");
const modelInput = document.getElementById("model-file");
const loadButton = document.getElementById("load-model");
const resetButton = document.getElementById("reset-view");
const statusNode = document.getElementById("model-status");
const stateNode = document.getElementById("state-indicator");
const moodNode = document.getElementById("mood-readout");
const taskStateNode = document.getElementById("task-state-indicator");
const perfStatsNode = document.getElementById("perf-stats");
const perfModeEnabled = new URLSearchParams(window.location.search).has("perf");
if (perfModeEnabled && perfStatsNode) perfStatsNode.hidden = false;
const stagePresetSelect = document.getElementById("stage-preset");
const noticeNode = document.getElementById("notice");
const viewButtons = [...document.querySelectorAll("[data-avatar-view]")];
const calibrationButton = document.getElementById("calibrate-props");
const calibrationPanel = document.getElementById("prop-calibration");
const closeCalibrationButton = document.getElementById("close-prop-calibration");
const calibrationPropSelect = document.getElementById("calibration-prop");
const calibrationFields = document.getElementById("calibration-fields");
const calibrationStatus = document.getElementById("calibration-status");
const calibrationLeftButton = document.getElementById("calibration-left");
const calibrationRightButton = document.getElementById("calibration-right");
const previewPropButton = document.getElementById("preview-prop");
const resetPropCalibrationButton = document.getElementById("reset-prop-calibration");
const resetAllPropCalibrationButton = document.getElementById("reset-all-prop-calibration");
const motionPreviewButton = document.getElementById("preview-motion");
const motionPreviewPanel = document.getElementById("motion-preview");
const closeMotionPreviewButton = document.getElementById("close-motion-preview");
const previewExpressionSelect = document.getElementById("preview-expression");
const previewHeadSelect = document.getElementById("preview-head-gesture");
const previewHandsSelect = document.getElementById("preview-hand-gesture");
const previewMirrorHand = document.getElementById("preview-mirror-hand");
const motionPreviewStatus = document.getElementById("motion-preview-status");
const playPreviewExpressionButton = document.getElementById("play-preview-expression");
const playPreviewHeadButton = document.getElementById("play-preview-head");
const playPreviewHandsButton = document.getElementById("play-preview-hands");
const playPreviewComboButton = document.getElementById("play-preview-combo");
const resetPreviewMotionButton = document.getElementById("reset-preview-motion");
const faceCalibrationGroupSelect = document.getElementById("face-calibration-group");
const faceCalibrationFields = document.getElementById("face-calibration-fields");
const faceCalibrationRigStatus = document.getElementById("face-calibration-rig-status");
const faceCalibrationExpressionSelect = document.getElementById("face-calibration-expression");
const faceCalibrationExpressionSlider = document.getElementById("face-calibration-expression-scale");
const faceCalibrationExpressionValue = document.getElementById("face-calibration-expression-value");
const faceCalibrationApplyButton = document.getElementById("save-face-expression-calibration");
const resetFaceCalibrationButton = document.getElementById("reset-face-calibration");

let head = null;
let motion = null;
let virtualProps = null;
let sideNotifications = null;
let notificationTicker = null;
let webglAvailable = false;
// ميزانية الرسم: يملكها ملف الأداء (low/balanced/high) عبر set_performance_budget.
const frameBudget = createFrameBudget({ vendorDefaultFps: 24 });

function setFrameBudget({ fpsCap, paused } = {}) {
  if (fpsCap !== undefined) frameBudget.setFpsCap(fpsCap);
  if (paused !== undefined) frameBudget.setManualPaused(Boolean(paused));
  return frameBudget.state();
}
let modelReady = false;
let modelLoading = false;
let modelLoadError = "";
let loadedFileUrl = null;
let pendingState = null;
let lastDecisionSignature = "";
let activeVisemes = new Set();
let activeBehaviorEyeMorphs = new Set();
let currentView = "upper";
let currentAvatarState = "ready";
let noticeTimer = 0;
let screenFocusUntil = 0;
let lastSpeechGestureAt = -10;
let lastSpeechGestureName = "";
let calibrationHand = "right";
let activeFaceModelName = "luna-default";
const activeFaceCalibrationMorphs = new Set();
const humanMotionBridge = new HumanMotionBridge({ transitionMs: 145 });
const behaviorGestureState = {};
let lastPersonaGesture = "";
let lastPersonaGestureIntent = "";
let lastPersonaExpression = "";

const CALIBRATION_GROUPS = [
  { key: "position", title: "موضع الغرض من راحة اليد", min: -0.25, max: 0.25, step: 0.005, scale: 1, unit: "m" },
  { key: "rotation", title: "دوران الغرض", min: -180, max: 180, step: 1, scale: 180 / Math.PI, unit: "°" },
  { key: "target", title: "هدف الذراع (IK)", min: -0.75, max: 0.75, step: 0.01, scale: 1, unit: "m" },
];

const PROP_CALIBRATION_STORAGE_KEY = "veio.luna.virtual-prop-calibration.v1";

function readSavedPropCalibration() {
  try {
    const raw = window.localStorage.getItem(PROP_CALIBRATION_STORAGE_KEY);
    return raw ? JSON.parse(raw) : createDefaultVirtualPropCalibration();
  } catch {
    // file:// WebEngine profiles may disable storage; safe defaults still work.
    return createDefaultVirtualPropCalibration();
  }
}

function persistPropCalibration(calibration) {
  try {
    window.localStorage.setItem(PROP_CALIBRATION_STORAGE_KEY, JSON.stringify(calibration));
    return true;
  } catch {
    // Calibration remains active for this renderer session even without storage.
    return false;
  }
}

function showNotice(message) {
  noticeNode.textContent = String(message || "");
  noticeNode.classList.add("visible");
  window.clearTimeout(noticeTimer);
  noticeTimer = window.setTimeout(() => noticeNode.classList.remove("visible"), 4800);
}

function setModelStatus(message) {
  statusNode.textContent = String(message || "");
}

const STAGE_STORAGE_KEY = "veio.luna.avatar-stage.v1";

function setStagePreset(value, persist = true) {
  const preset = getAvatarStagePreset(value);
  shell.dataset.stage = preset.id;
  if (stagePresetSelect) stagePresetSelect.value = preset.id;
  if (persist) {
    try {
      window.localStorage.setItem(STAGE_STORAGE_KEY, preset.id);
    } catch {
      // Scene selection remains active for this session without local storage.
    }
  }
  return preset;
}

function restoreStagePreset() {
  let saved = "frost";
  try {
    saved = normalizeAvatarStage(window.localStorage.getItem(STAGE_STORAGE_KEY));
  } catch {
    saved = "frost";
  }
  setStagePreset(saved, false);
}

function setTaskStateLabel(presentation = {}) {
  if (!taskStateNode) return;
  const labels = {
    working: "جارٍ العمل",
    planned: "مخطط",
    needs_approval: "بانتظار الموافقة",
    uncertain: "غير مؤكد",
    completed: "اكتملت المهمة",
    failed: "تعذرت المهمة",
    blocked: "متوقفة",
    expired: "انتهت المهلة",
  };
  const state = String(presentation?.task_state || "idle").toLowerCase();
  const label = labels[state];
  taskStateNode.hidden = !label;
  taskStateNode.textContent = label || "";
  taskStateNode.dataset.state = label ? state : "idle";
}

function setStateLabel(state, emotion, presentation = {}) {
  const labels = {
    ready: "ONLINE",
    listening: "LISTENING",
    thinking: "THINKING",
    speaking: "SPEAKING",
    error: "ATTENTION",
    offline: "OFFLINE"
  };
  stateNode.textContent = labels[state] || "ONLINE";
  moodNode.textContent = String(emotion || "NEUTRAL").toUpperCase();
  setTaskStateLabel(presentation);
}

function setView(view) {
  if (!["full", "mid", "upper", "head"].includes(view)) return;
  currentView = view;
  for (const button of viewButtons) {
    button.classList.toggle("selected", button.dataset.avatarView === view);
    button.setAttribute("aria-pressed", String(button.dataset.avatarView === view));
  }
  if (head && head.armature) head.setView(view);
}

function applyDecision(decision, { blockHead = false } = {}) {
  if (!motion || !decision || !decision.answers) return;
  const signature = decision.sequence === undefined
    ? JSON.stringify(decision.answers)
    : String(decision.sequence);
  if (signature === lastDecisionSignature) return;
  lastDecisionSignature = signature;

  const speaker = decision.speaker === "user" ? "user" : "avatar";
  // MotionEngine 2.3.2 owns FACS validation, confidence thresholds,
  // head/hand channels, gesture cooldowns and neutral relaxation.
  if (blockHead) {
    const headless = { ...decision.answers };
    delete headless.head;
    if (!Object.keys(headless).length) return;
    motion.director.apply(headless, speaker);
  } else {
    motion.director.apply(decision.answers, speaker);
  }
  motion.director.scheduleRelax();
}

const OCULUS_TO_MORPH = {
  PP: "viseme_PP",
  FF: "viseme_FF",
  TH: "viseme_TH",
  DD: "viseme_DD",
  KK: "viseme_kk",
  CH: "viseme_CH",
  SS: "viseme_SS",
  NN: "viseme_nn",
  RR: "viseme_RR",
  AA: "viseme_aa",
  E: "viseme_E",
  I: "viseme_I",
  O: "viseme_O",
  U: "viseme_U"
};

const VRM_TO_MORPH = {
  aa: "viseme_aa",
  ee: "viseme_E",
  ih: "viseme_I",
  oh: "viseme_O",
  ou: "viseme_U"
};

function applyVisemes(frame) {
  if (!head || !head.armature || !frame) return;
  const target = new Map();
  for (const [name, value] of Object.entries(frame.oculus_visemes || {})) {
    const morph = OCULUS_TO_MORPH[String(name).toUpperCase()];
    if (morph) target.set(morph, Math.max(0, Math.min(1, Number(value) || 0)));
  }
  if (!target.size) {
    for (const [name, morph] of Object.entries(VRM_TO_MORPH)) {
      const value = Number(frame.vrm_expressions?.[name] || 0);
      if (value > 0.001) target.set(morph, Math.max(0, Math.min(1, value)));
    }
  }

  for (const morph of activeVisemes) {
    if (!target.has(morph)) head.setValue(morph, 0, 0);
  }
  for (const [morph, value] of target) {
    head.setValue(morph, value, 0);
  }
  activeVisemes = new Set(target.keys());
}

function applySpeechEmphasis(frame, { headMotionBlocked = false } = {}) {
  if (!motion || frame?.state !== "speaking") return false;
  const body = frame.body_motion || {};
  const energy = Math.max(0, Math.min(1, Number(body.speech_energy) || 0));
  const emphasis = Math.max(0, Math.min(1, Number(body.speech_emphasis) || 0));
  const pause = Math.max(0, Math.min(1, Number(body.speech_pause) || 0));
  const pace = Math.max(0.65, Math.min(1.5, Number(body.speech_pace) || 1));
  if (emphasis < 0.72 || energy < 0.48 || pause >= 0.45) return false;
  const now = Number(frame.time) || 0;
  const cooldown = 2.35 / Math.max(0.8, Math.min(1.3, pace));
  if (now - lastSpeechGestureAt < cooldown) return false;
  const action = chooseSpeechGesture({
    energy,
    emphasis,
    pause,
    pace,
    headMotionBlocked,
    previousName: lastSpeechGestureName,
  });
  if (!action) return false;
  const answer = {
    [action.channel]: { choice: action.name, confidence: action.confidence },
  };
  const applied = motion.director.apply(answer, "avatar").some((item) => item.applied);
  if (applied) {
    lastSpeechGestureAt = now;
    lastSpeechGestureName = action.name;
  }
  return applied;
}

const PERSONA_GESTURE_TO_MOTION = Object.freeze({
  greeting: "wave",
  farewell: "wave",
  listening: "nod_small",
  thinking: "think",
  approval: "nod",
  success: "thumbs_up",
  celebrate: "celebrate",
  comfort: "hand_on_heart",
  apologize: "bow",
  surprised: "hand_raise",
  angry: "shake",
  working: "point",
});

const personaAdapter = new AilisPersonaAdapter({
  applyExpressionMix(mix) {
    if (!motion?.face?.facs?.expressions) return;
    const best = Object.entries(mix || {})
      .filter(([name, weight]) => motion.face.facs.expressions[name] && Number(weight) > 0.02)
      .sort((a, b) => b[1] - a[1])[0];
    if (best && best[0] !== lastPersonaExpression) {
      lastPersonaExpression = best[0];
      motion.face.play(best[0]);
    }
  },
  applySceneMood(mood) {
    if (!shell || !mood) return;
    shell.dataset.personaState = String(mood.state || "idle");
    shell.style.setProperty("--luna-persona-background", String(mood.background || "#071827"));
  },
  playMotion(intent) {
    if (!motion?.body || currentAvatarState === "speaking" || lastPersonaGestureIntent === intent) return false;
    lastPersonaGestureIntent = intent;
    const name = PERSONA_GESTURE_TO_MOTION[intent];
    if (!name || !motion.body.names.includes(name) || lastPersonaGesture === name) return false;
    lastPersonaGesture = name;
    void motion.body.play(name).finally(() => {
      if (lastPersonaGesture === name) lastPersonaGesture = "";
    });
    return true;
  },
});

function applyState(payload) {
  if (!payload || typeof payload !== "object") return;
  pendingState = payload;
  const frame = payload.frame || {};
  currentAvatarState = payload.state || frame.state || "ready";
  setStateLabel(currentAvatarState, frame.emotion, frame.presentation || {});
  const personaInput = payload.personaSurface || payload.persona_surface ||
    frame.personaSurface || frame.persona_surface || frame.presentation;
  if (personaInput || frame.emotion || frame.presentation?.task_state) {
    const rawTaskState = personaInput?.taskState || personaInput?.task_state ||
      frame.presentation?.task_state || frame.state || "idle";
    const taskState = ({
      ready: "idle",
      offline: "idle",
      planned: "thinking",
      needs_approval: "waiting_approval",
      completed: "happy_success",
      error: "blocked",
    })[String(rawTaskState).toLowerCase()] || rawTaskState;
    personaAdapter.applyPayload({
      ...payload,
      personaSurface: {
        ...(personaInput && typeof personaInput === "object" ? personaInput : {}),
        emotion: personaInput?.emotion || frame.emotion,
        taskState,
        gestureIntent: personaInput?.gestureIntent || personaInput?.gesture_intent,
        text: personaInput?.text || frame.text || frame.transcript || "",
      },
      display_text: payload.display_text || frame.text || frame.transcript || "",
    });
    const activeIntent = personaAdapter.getState().surface.gestureIntent;
    if (activeIntent === "none") lastPersonaGestureIntent = "";
  }

  if (!head || !head.armature || !motion) return;

  applyVisemes(frame);
  if (frame.enabled === false || frame.state === "offline") {
    // Disabled/offline means a genuinely static pose, not a neutral frame that
    // keeps writing chest/head channels or lets MotionEngine gestures continue.
    screenFocusUntil = 0;
    clearLunaScreenFocus(head);
    motion.body.stop();
    lastPersonaGesture = "";
    lastPersonaGestureIntent = "";
    lastPersonaExpression = "";
    motion.face.reset();
    humanMotionBridge.reset(head);
    activeBehaviorEyeMorphs = applyBehaviorEyeFrame(head, frame, activeBehaviorEyeMorphs);
    behaviorGestureState.lastGesture = "";
    lastDecisionSignature = "";
    return;
  }

  const screenFocusActive = Date.now() < screenFocusUntil;
  applyDecision(
    payload.decision
      ? { ...payload.decision, sequence: payload.decision_id }
      : null,
    { blockHead: screenFocusActive }
  );

  applySpeechEmphasis(frame, { headMotionBlocked: screenFocusActive });
  const behaviorDecision = screenFocusActive
    ? {
        answers: {
          ...(payload.decision?.answers || {}),
          head: { choice: "screen_focus" }
        }
      }
    : payload.decision || null;
  applyBehaviorGestureFrame(motion, frame, behaviorGestureState, behaviorDecision);
  humanMotionBridge.apply(head, frame, {
    headGestureActive: Boolean(motion.body.current.head),
    headMotionBlocked: screenFocusActive
  });
  activeBehaviorEyeMorphs = applyBehaviorEyeFrame(head, frame, activeBehaviorEyeMorphs);
}

function applyBehaviorEyeFrame(head, frame, activeBehaviorEyeMorphs) {
  return applyRawBehaviorEyeFrame(head, frame, activeBehaviorEyeMorphs, { skipGaze: Date.now() < screenFocusUntil });
}

function faceCalibrationStorageKey(modelName = activeFaceModelName) {
  const slug = String(modelName || "luna-default").toLowerCase().replace(/[^a-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 72) || "luna-default";
  return "veio.luna.face-calibration.v1." + slug;
}

function readSavedFaceCalibration(modelName = activeFaceModelName) {
  try {
    const raw = window.localStorage.getItem(faceCalibrationStorageKey(modelName));
    return normalizeFaceCalibrationProfile(raw ? JSON.parse(raw) : null, modelName);
  } catch {
    return createDefaultFaceCalibrationProfile(modelName);
  }
}

function writeSavedFaceCalibration(profile, modelName = activeFaceModelName) {
  try {
    const normalized = normalizeFaceCalibrationProfile(profile, modelName);
    window.localStorage.setItem(faceCalibrationStorageKey(modelName), JSON.stringify(normalized));
    return { ok: true, profile: normalized };
  } catch {
    return { ok: false, profile: normalizeFaceCalibrationProfile(profile, modelName) };
  }
}

function createMotionEngine(head, modelName = activeFaceModelName, faceCalibrationOverride = null) {
  const faceCalibration = faceCalibrationOverride
    ? normalizeFaceCalibrationProfile(faceCalibrationOverride, modelName)
    : readSavedFaceCalibration(modelName);
  const engine = new MotionEngine(head, {
    face: {
      facs: buildLunaFacsCatalog(faceCalibration),
      fade: 460,
      sustain: 0.76,
      speechMouth: 0.22,
      speechSmile: 0.42
    },
    body: {
      gestures: buildLunaGestureCatalog(),
      fadeIn: 620,
      fadeOut: 900,
      cutFade: 120,
      settle: 760
    },
    director: {
      minConfidence: { expression: 0.28, head: 0.42, hands: 0.50 },
      cooldown: { head: 1900, hands: 3000 },
      relaxAfter: 4200
    }
  });
  // LUNA plays audio in Qt, so expose its real state to MotionEngine's Director.
  engine.director.busy = () => currentAvatarState === "speaking";
  engine.director.talking = () => currentAvatarState === "speaking";
  return engine;
}

function initializeTalkingHead() {
  try {
    head = new TalkingHead(mount, {
      modelPixelRatio: 0.9,
      modelFPS: 24,
      cameraView: currentView,
      cameraRotateEnable: true,
      cameraPanEnable: false,
      cameraZoomEnable: true,
      dracoEnabled: false,
      avatarMute: true,
      // وضع القياس (?perf=1): لوحة FPS حقيقية من حلقة رسم TalkingHead نفسها.
      statsNode: perfModeEnabled && perfStatsNode ? perfStatsNode : null,
      statsStyle: perfModeEnabled ? "position:relative;top:auto;left:auto;" : null,
      // LUNA's behavior engine owns blink, gaze, breathing and head motion.
      avatarIdleEyeContact: 0,
      avatarIdleHeadMove: 0,
      avatarSpeakingEyeContact: 0,
      avatarSpeakingHeadMove: 0
    });
    const naturalMotion = configureLunaNaturalMotionOwnership(head);
    if (!naturalMotion.ok) {
      throw new Error("Unable to establish a single LUNA natural-motion controller.");
    }
    frameBudget.attach(head);
    webglAvailable = true;
    setModelStatus("TALKINGHEAD v1.7.0 · PREPARING LUNA");
  } catch (error) {
    console.error("TalkingHead WebGL initialization failed:", error);
    webglAvailable = false;
    setModelStatus("WEBGL UNAVAILABLE");
    showNotice("تعذر تشغيل محرك 3D على هذا الجهاز. سيظل أفاتار Qt الاحتياطي متاحًا.");
  }
}

async function loadModelUrl(nextUrl, fileName, ownsObjectUrl = false) {
  if (!head || !webglAvailable) {
    modelReady = false;
    modelLoading = false;
    modelLoadError = "WebGL is unavailable.";
    if (ownsObjectUrl) URL.revokeObjectURL(nextUrl);
    showNotice("عارض 3D غير متاح حاليًا؛ استخدم أفاتار Qt الاحتياطي.");
    return;
  }
  if (!String(fileName || "").toLowerCase().endsWith(".glb")) {
    modelReady = false;
    modelLoading = false;
    modelLoadError = "TalkingHead requires a GLB file.";
    if (ownsObjectUrl) URL.revokeObjectURL(nextUrl);
    showNotice("TalkingHead يحتاج ملف GLB كاملًا.");
    return;
  }

  const previousModelReady = modelReady;
  modelLoading = true;
  if (!previousModelReady) modelReady = false;
  modelLoadError = "";
  setModelStatus("LOADING · " + fileName.toUpperCase().slice(0, 22));
  showNotice("جارٍ تحميل الشخصية محليًا. الملف لا يُرفع إلى أي خادم.");
  if (virtualProps) {
    virtualProps.dispose();
    virtualProps = null;
  }
  stopNotificationTicker();
  if (sideNotifications) {
    sideNotifications.dispose();
    sideNotifications = null;
  }
  if (motion) {
    clearTemporaryFaceCalibrationMorphs();
    motion.dispose();
    motion = null;
  }
  if (motionPreviewPanel && !motionPreviewPanel.hidden) renderMotionPreviewOptions();
  humanMotionBridge.reset(head);
  behaviorGestureState.lastGesture = "";

  try {
    await head.showAvatar({
      url: nextUrl,
      body: "F",
      avatarMood: "neutral",
      lipsyncLang: "en"
    });

    if (loadedFileUrl) URL.revokeObjectURL(loadedFileUrl);
    loadedFileUrl = ownsObjectUrl ? nextUrl : null;
    lastDecisionSignature = "";
    activeVisemes.clear();
    activeBehaviorEyeMorphs = new Set();
    activeFaceModelName = String(fileName || "luna-default");
    motion = createMotionEngine(head, activeFaceModelName, profile);
    lastPersonaGesture = "";
    lastPersonaGestureIntent = "";
    lastPersonaExpression = "";
    virtualProps = new VirtualPropController(head, { calibration: readSavedPropCalibration() });
    try {
      sideNotifications = new VirtualNotificationLayer(head.armature);
      startNotificationTicker();
    } catch {
      sideNotifications = null;
    }
    motion.face.play("neutral");
    lastPersonaExpression = "neutral";
    head.setView(currentView);
    // إعادة تأكيد ميزانية الرسم بعد أن يعيد الـvendor تشغيل الحلقة مع الموديل الجديد.
    frameBudget.apply();
    modelReady = true;
    modelLoading = false;
    if (motionPreviewPanel && !motionPreviewPanel.hidden) renderMotionPreviewOptions();
    modelLoadError = "";
    setModelStatus("LUNA MODEL READY · " + fileName.toUpperCase().slice(0, 18));
    showNotice("تم تحميل الهيكل ثلاثي الأبعاد. تعبيرات FACS وحركات الرأس واليدين جاهزة.");
    if (pendingState) applyState(pendingState);
  } catch (error) {
    console.error("TalkingHead model load failed:", error);
    modelReady = false;
    modelLoading = false;
    modelLoadError = String(error?.message || "GLB model failed to load");
    if (motionPreviewPanel && !motionPreviewPanel.hidden) renderMotionPreviewOptions();
    if (ownsObjectUrl) URL.revokeObjectURL(nextUrl);
    if (head?.armature && !motion) {
      try { motion = createMotionEngine(head); } catch { motion = null; }
    }
    setModelStatus("MODEL LOAD FAILED");
    showNotice("الملف لا يطابق هيكل TalkingHead المطلوب: " + (error?.message || "GLB غير متوافق"));
  }
}

async function loadModelFile(file) {
  if (!file || !String(file.name || "").toLowerCase().endsWith(".glb")) {
    showNotice("TalkingHead يحتاج ملف GLB كاملًا.");
    return false;
  }
  const nextUrl = URL.createObjectURL(file);
  return loadModelUrl(nextUrl, file.name, true);
}

async function loadModelBase64(encoded, fileName) {
  const name = String(fileName || "LUNA.glb");
  const payload = String(encoded || "");
  if (!name.toLowerCase().endsWith(".glb") || !payload || payload.length > 14 * 1024 * 1024) {
    showNotice("ملف GLB المحلي غير صالح أو أكبر من 10 MiB.");
    return false;
  }
  try {
    const binary = atob(payload);
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) {
      bytes[index] = binary.charCodeAt(index);
    }
    const file = new File([bytes], name, { type: "model/gltf-binary" });
    return await loadModelFile(file);
  } catch (error) {
    showNotice("تعذر قراءة ملف GLB المحلي: " + String(error?.message || "بيانات غير صالحة"));
    return false;
  }
}

function lookAtScreen(x, y, duration = 850) {
  if (!modelReady || !head || !head.armature) return false;
  const px = Number(x), py = Number(y);
  const ms = Math.max(100, Math.min(2500, Number(duration) || 850));
  if (!Number.isFinite(px) || !Number.isFinite(py)) return false;
  // The TalkingHead lookAt timeline is [750 ms ramp, then ms hold].
  // Keep LUNA's head controller blocked for the complete animation lifetime.
  screenFocusUntil = Date.now() + getLunaScreenFocusLockDurationMs(ms);
  // A previously active MotionEngine head gesture must not fight this focus target.
  motion?.body?.stop("head");
  head.lookAt(px, py, ms);
  return true;
}

function showVirtualProp(prop, hand = "right") {
  if (!modelReady || !virtualProps) return { active: false, error: "avatar_not_ready" };
  try {
    return virtualProps.show(prop, hand);
  } catch (error) {
    showNotice("تعذر إظهار الغرض الافتراضي: " + (error?.message || "خطأ غير معروف"));
    return { active: false, error: String(error?.message || "virtual_prop_error") };
  }
}

function clearVirtualProp() {
  if (!virtualProps) return false;
  return virtualProps.clear();
}

function transferVirtualProp(hand = null) {
  if (!modelReady || !virtualProps) return { active: false, error: "avatar_not_ready" };
  try {
    return virtualProps.transfer(hand);
  } catch (error) {
    showNotice("تعذر تبديل الغرض بين اليدين: " + (error?.message || "خطأ غير معروف"));
    return { ...virtualProps.status, error: String(error?.message || "virtual_prop_transfer_error") };
  }
}

function startNotificationTicker() {
  if (notificationTicker || typeof window === "undefined" || typeof window.setInterval !== "function") return;
  notificationTicker = window.setInterval(() => {
    if (sideNotifications) sideNotifications.update();
  }, 600);
}

function stopNotificationTicker() {
  if (notificationTicker && typeof window !== "undefined" && typeof window.clearInterval === "function") {
    window.clearInterval(notificationTicker);
  }
  notificationTicker = null;
}

function notifySidePanel(notification) {
  if (!modelReady || !sideNotifications) return { ok: false, error: "avatar_not_ready" };
  try {
    const handle = sideNotifications.notify(notification || {});
    return { ok: true, id: handle.id };
  } catch (error) {
    return { ok: false, error: String(error?.message || "side_notification_error") };
  }
}

function clearSideNotifications() {
  if (!sideNotifications) return false;
  sideNotifications.clearAll();
  return true;
}

function getCurrentPropCalibration() {
  return virtualProps
    ? virtualProps.getCalibration()
    : normalizeVirtualPropCalibration(readSavedPropCalibration());
}

function commitPropCalibration(calibration) {
  try {
    const normalized = virtualProps
      ? virtualProps.setCalibration(calibration)
      : normalizeVirtualPropCalibration(calibration);
    const persisted = persistPropCalibration(normalized);
    return { normalized, persisted };
  } catch (error) {
    calibrationStatus.textContent =
      "تعذر تطبيق المعايرة: " + String(error?.message || "خطأ في IK");
    return null;
  }
}

function formatCalibrationValue(value, unit) {
  const digits = unit === "°" ? 0 : 3;
  return Number(value).toFixed(digits) + unit;
}

function renderPropCalibrationControls() {
  if (!calibrationFields || !calibrationPropSelect) return;
  const calibration = getCurrentPropCalibration();
  const profile = calibration.props[calibrationPropSelect.value][calibrationHand];
  calibrationFields.replaceChildren();

  for (const groupConfig of CALIBRATION_GROUPS) {
    const group = document.createElement("section");
    group.className = "calibration-group";
    const heading = document.createElement("div");
    heading.className = "calibration-group-title";
    heading.textContent = groupConfig.title;
    group.append(heading);

    ["X", "Y", "Z"].forEach((axis, index) => {
      const row = document.createElement("label");
      row.className = "calibration-axis";
      const axisName = document.createElement("span");
      axisName.textContent = axis;
      const input = document.createElement("input");
      input.type = "range";
      input.min = String(groupConfig.min);
      input.max = String(groupConfig.max);
      input.step = String(groupConfig.step);
      const currentValue = profile[groupConfig.key][index] * groupConfig.scale;
      input.value = String(currentValue);
      input.setAttribute("aria-label", groupConfig.title + " " + axis);
      const output = document.createElement("output");
      output.textContent = formatCalibrationValue(currentValue, groupConfig.unit);

      input.addEventListener("input", () => {
        const next = getCurrentPropCalibration();
        const value = Number(input.value);
        next.props[calibrationPropSelect.value][calibrationHand][groupConfig.key][index] =
          groupConfig.key === "rotation" ? value * Math.PI / 180 : value;
        const saved = commitPropCalibration(next);
        if (!saved) {
          renderPropCalibrationControls();
          return;
        }
        output.textContent = formatCalibrationValue(value, groupConfig.unit);
        calibrationStatus.textContent = virtualProps?.active?.id === calibrationPropSelect.value
          && virtualProps?.active?.hand === calibrationHand
          ? "تم تطبيق التعديل على الغرض المعروض."
          : "تم حفظ المعايرة. اضغط «تجربة الإمساك» لمعاينتها.";
        if (!saved.persisted) {
          calibrationStatus.textContent += " التخزين الدائم غير متاح؛ ستبقى القيم لهذه الجلسة فقط.";
        }
      });

      row.append(axisName, input, output);
      group.append(row);
    });
    calibrationFields.append(group);
  }
}

function selectCalibrationHand(hand) {
  calibrationHand = hand === "left" ? "left" : "right";
  calibrationLeftButton?.classList.toggle("selected", calibrationHand === "left");
  calibrationRightButton?.classList.toggle("selected", calibrationHand === "right");
  calibrationLeftButton?.setAttribute("aria-pressed", String(calibrationHand === "left"));
  calibrationRightButton?.setAttribute("aria-pressed", String(calibrationHand === "right"));
  renderPropCalibrationControls();
}

function openPropCalibration() {
  if (!calibrationPanel) return;
  if (motionPreviewPanel && !motionPreviewPanel.hidden) {
    motionPreviewPanel.hidden = true;
    if (currentAvatarState !== "speaking") {
    clearTemporaryFaceCalibrationMorphs();
    resetAvatarMotionPreview();
  }
  }
  calibrationPanel.hidden = false;
  renderPropCalibrationControls();
  calibrationStatus.textContent = modelReady
    ? "عدّل المحاور ثم جرّب الإمساك. تُحفظ الإعدادات محليًا عند توفر تخزين WebEngine."
    : "يمكنك ضبط القيم الآن؛ حمّل موديل LUNA متوافقًا لمعاينة القبضة ثلاثية الأبعاد.";
}

function closePropCalibration() {
  if (calibrationPanel) calibrationPanel.hidden = true;
}

function resetCurrentPropCalibration() {
  const defaults = createDefaultVirtualPropCalibration();
  const calibration = getCurrentPropCalibration();
  const prop = calibrationPropSelect.value;
  calibration.props[prop][calibrationHand] = defaults.props[prop][calibrationHand];
  const saved = commitPropCalibration(calibration);
  if (!saved) return;
  renderPropCalibrationControls();
  calibrationStatus.textContent = "تمت إعادة معايرة " + prop + " لليد " + calibrationHand + " إلى الوضع الافتراضي.";
  if (!saved.persisted) calibrationStatus.textContent += " التخزين الدائم غير متاح لهذه الجلسة.";
}

function resetAllPropCalibration() {
  const defaults = createDefaultVirtualPropCalibration();
  const saved = commitPropCalibration(defaults);
  if (!saved) return;
  renderPropCalibrationControls();
  calibrationStatus.textContent = "تمت إعادة جميع معايرات الأشياء الافتراضية.";
  if (!saved.persisted) calibrationStatus.textContent += " التخزين الدائم غير متاح لهذه الجلسة.";
}

const MOTION_PREVIEW_LABELS = {
  neutral: "الوضع الطبيعي",
  happy: "ابتسامة سعيدة",
  sad: "حزن",
  angry: "غضب",
  curious: "فضول",
  surprise: "دهشة",
  pensive: "تفكير",
  tender: "تعاطف",
  sleepy: "نعاس",
  wistful: "حنين",
  excited: "حماس",
  smirk_left: "ابتسامة جانبية يسار",
  smirk_right: "ابتسامة جانبية يمين",
  one_brow_left: "رفع الحاجب الأيسر",
  one_brow_right: "رفع الحاجب الأيمن",
  embarrassed: "إحراج وخجل",
  uncertain: "حيرة وتردد",
  skeptical_smile: "ابتسامة متشككة يسار",
  skeptical_smile_right: "ابتسامة متشككة يمين",
  nod: "إيماءة موافقة",
  nod_small: "إيماءة استماع صغيرة",
  shake: "هز الرأس بالرفض",
  tilt: "إمالة الرأس",
  explain: "إيماءة شرح",
  present: "تقديم وإشارة",
  soft_emphasis: "تأكيد خفيف",
  wave: "تلويح",
  shrug: "هز الكتفين",
  facepalm: "وضع اليد على الوجه",
  hand_on_heart: "اليد على القلب",
  think: "وضعية تفكير",
};

function motionPreviewLabel(name) {
  return MOTION_PREVIEW_LABELS[name] || String(name).replaceAll("_", " ");
}

function fillMotionPreviewSelect(select, names, preferred) {
  if (!select) return;
  const previous = select.value;
  select.replaceChildren();
  if (!names.length) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "غير متاح قبل تحميل الشخصية";
    select.append(option);
    select.disabled = true;
    return;
  }
  select.disabled = false;
  for (const name of names) {
    const option = document.createElement("option");
    option.value = name;
    option.textContent = motionPreviewLabel(name);
    select.append(option);
  }
  select.value = names.includes(previous)
    ? previous
    : names.includes(preferred) ? preferred : names[0];
}

function renderMotionPreviewOptions() {
  const catalog = modelReady
    ? getMotionPreviewCatalog(motion)
    : { expressions: [], head: [], hands: [] };
  fillMotionPreviewSelect(previewExpressionSelect, catalog.expressions, "smirk_left");
  fillMotionPreviewSelect(previewHeadSelect, catalog.head, "nod");
  fillMotionPreviewSelect(previewHandsSelect, catalog.hands, "wave");
  renderFaceCalibrationOptions(catalog.expressions);
}

function renderFaceCalibrationGroups() {
  if (!faceCalibrationGroupSelect) return;
  const previous = faceCalibrationGroupSelect.value;
  faceCalibrationGroupSelect.replaceChildren();
  for (const group of getFaceMorphGroups()) {
    const option = document.createElement("option");
    option.value = group.id;
    option.textContent = group.label;
    faceCalibrationGroupSelect.append(option);
  }
  faceCalibrationGroupSelect.value = FACE_MORPH_GROUPS.some((group) => group.id === previous)
    ? previous
    : "brows";
}

function renderFaceCalibrationChannels() {
  if (!faceCalibrationFields) return;
  faceCalibrationFields.replaceChildren();
  const groupId = faceCalibrationGroupSelect?.value || "brows";
  const group = getFaceMorphGroups().find((item) => item.id === groupId);
  const available = new Set(Object.keys(head?.mtAvatar || {}));
  if (!group) return;
  for (const channel of group.channels) {
    const row = document.createElement("label");
    row.className = "face-calibration-axis";
    const name = document.createElement("span");
    name.className = "face-calibration-axis-name";
    name.textContent = channel.label;
    const slider = document.createElement("input");
    slider.type = "range";
    slider.min = "0";
    slider.max = String(channel.max);
    slider.step = "0.01";
    slider.disabled = !modelReady || !available.has(channel.name) || currentAvatarState === "speaking";
    const fixed = head?.getFixedValue?.(channel.name);
    slider.value = String(Math.max(0, Math.min(channel.max, Number(fixed) || 0)));
    const readout = document.createElement("output");
    readout.textContent = Number(slider.value).toFixed(2);
    slider.addEventListener("input", () => {
      if (currentAvatarState === "speaking") {
        faceCalibrationRigStatus.textContent = "انتظر انتهاء الكلام قبل معايرة قنوات الوجه.";
        return;
      }
      const value = clampFaceMorphValue(channel.name, slider.value);
      if (value === null || !head?.mtAvatar?.[channel.name]) {
        readout.textContent = "غير متاح";
        return;
      }
      head.setFixedValue(channel.name, value);
      activeFaceCalibrationMorphs.add(channel.name);
      readout.textContent = value.toFixed(2);
    });
    row.append(name, slider, readout);
    faceCalibrationFields.append(row);
  }
}

function renderFaceCalibrationOptions(expressionNames = []) {
  if (faceCalibrationGroupSelect && !faceCalibrationGroupSelect.options.length) renderFaceCalibrationGroups();
  const previous = faceCalibrationExpressionSelect?.value || "happy";
  fillMotionPreviewSelect(faceCalibrationExpressionSelect, expressionNames.filter((name) => name !== "neutral"), "happy");
  if (faceCalibrationExpressionSelect && expressionNames.includes(previous)) {
    faceCalibrationExpressionSelect.value = previous;
  }
  updateFaceCalibrationExpressionReadout();
  const report = inspectFaceCalibrationRig(head, motion);
  if (faceCalibrationRigStatus) {
    if (!modelReady || !motion) {
      faceCalibrationRigStatus.textContent = "حمّل موديل GLB متوافقًا لبدء فحص قنوات الوجه.";
    } else {
      faceCalibrationRigStatus.textContent =
        "قنوات الوجه المتاحة: " + report.availableChannelCount + "/" + report.channelCount +
        " · قنوات التعبيرات المفقودة: " + report.missingExpressionMorphs.length +
        (report.missingExpressionMorphs.length ? " (" + report.missingExpressionMorphs.slice(0, 5).join("، ") + ")" : " · جميع أهداف FACS متاحة");
    }
  }
  renderFaceCalibrationChannels();
}

function updateFaceCalibrationExpressionReadout() {
  if (!faceCalibrationExpressionSelect || !faceCalibrationExpressionSlider) return;
  const profile = readSavedFaceCalibration();
  const name = faceCalibrationExpressionSelect.value;
  const scale = profile.expressionScales[name] ?? 1;
  faceCalibrationExpressionSlider.value = String(scale);
  updateFaceCalibrationExpressionValue();
}

function updateFaceCalibrationExpressionValue() {
  if (!faceCalibrationExpressionSlider || !faceCalibrationExpressionValue) return;
  faceCalibrationExpressionValue.textContent = Math.round(Number(faceCalibrationExpressionSlider.value) * 100) + "%";
}

function clearTemporaryFaceCalibrationMorphs() {
  if (head?.setFixedValue) {
    for (const name of activeFaceCalibrationMorphs) head.setFixedValue(name, null);
  }
  activeFaceCalibrationMorphs.clear();
}

function resetFaceCalibrationChannels() {
  if (currentAvatarState === "speaking") {
    if (faceCalibrationRigStatus) faceCalibrationRigStatus.textContent = "انتظر انتهاء الكلام قبل إعادة ضبط قنوات الوجه.";
    return false;
  }
  clearTemporaryFaceCalibrationMorphs();
  if (motion?.face) {
    motion.face.reset();
    motion.face.play("neutral");
    lastPersonaExpression = "neutral";
  }
  renderFaceCalibrationChannels();
  if (faceCalibrationRigStatus) faceCalibrationRigStatus.textContent = "تمت إزالة قيم المعاينة المؤقتة وإرجاع الوجه إلى الوضع الطبيعي.";
  return true;
}

function applyFaceExpressionCalibration() {
  if (!modelReady || !head || !motion) {
    if (faceCalibrationRigStatus) faceCalibrationRigStatus.textContent = "حمّل الشخصية ثلاثية الأبعاد أولًا.";
    return false;
  }
  if (currentAvatarState === "speaking") {
    if (faceCalibrationRigStatus) faceCalibrationRigStatus.textContent = "انتظر انتهاء الكلام قبل تطبيق معايرة الوجه.";
    return false;
  }
  const name = faceCalibrationExpressionSelect?.value;
  if (!name || !motion.face.facs.expressions[name]) return false;
  const profile = readSavedFaceCalibration();
  const scale = Math.max(0, Math.min(1, Number(faceCalibrationExpressionSlider?.value) || 0));
  profile.expressionScales[name] = scale;
  const saved = writeSavedFaceCalibration(profile);
  clearTemporaryFaceCalibrationMorphs();
  motion.dispose();
  motion = createMotionEngine(head, activeFaceModelName);
  motion.face.play("neutral");
  lastPersonaExpression = "neutral";
  playMotionPreview(motion, { expression: name });
  renderMotionPreviewOptions();
  if (faceCalibrationExpressionSelect) faceCalibrationExpressionSelect.value = name;
  if (faceCalibrationExpressionSlider) faceCalibrationExpressionSlider.value = String(scale);
  if (faceCalibrationExpressionValue) faceCalibrationExpressionValue.textContent = Math.round(scale * 100) + "%";
  if (faceCalibrationRigStatus) {
    faceCalibrationRigStatus.textContent = saved.ok
      ? "تم تطبيق وحفظ " + motionPreviewLabel(name) + " بنسبة " + Math.round(scale * 100) + "% لهذا الموديل على هذا الجهاز."
      : "تم تطبيق المعايرة لهذه الجلسة، لكن تعذر حفظها في التخزين المحلي.";
  }
  return true;
}

function openMotionPreview() {
  if (!motionPreviewPanel) return;
  if (calibrationPanel) calibrationPanel.hidden = true;
  motionPreviewPanel.hidden = false;
  renderMotionPreviewOptions();
  motionPreviewStatus.textContent = modelReady && motion
    ? "اختر تعبيرًا أو حركة، ثم جرّبها. جميع الخيارات مأخوذة من كتالوج المحرك الحالي."
    : "حمّل شخصية GLB متوافقة أولًا حتى نعرض التعبيرات والحركات المتاحة.";
}

function closeMotionPreview() {
  if (motionPreviewPanel) motionPreviewPanel.hidden = true;
  if (currentAvatarState !== "speaking") resetAvatarMotionPreview();
}

function runAvatarMotionPreview(request) {
  if (!modelReady || !motion) {
    if (motionPreviewStatus) motionPreviewStatus.textContent = "محرك الشخصية ثلاثي الأبعاد غير جاهز بعد.";
    return { ok: false, reason: "avatar_not_ready" };
  }
  if (currentAvatarState === "speaking") {
    motionPreviewStatus.textContent = "انتظر حتى ينتهي صوت LUNA قبل تجربة حركة يد أو تعبير جديد، حتى لا تتعارض المعاينة مع الكلام.";
    return { ok: false, reason: "avatar_speaking" };
  }

  if (request.expression) clearTemporaryFaceCalibrationMorphs();
  const result = playMotionPreview(motion, request);
  if (!result.ok) {
    motionPreviewStatus.textContent = result.errors?.length
      ? "تعذر تشغيل بعض الخيارات: " + result.errors.join("، ")
      : "لم يتم اختيار تعبير أو حركة صالحة.";
    return result;
  }

  const names = [];
  if (result.applied.expression) names.push(motionPreviewLabel(request.expression));
  if (result.applied.head) names.push(motionPreviewLabel(request.head));
  if (result.applied.hands) names.push(motionPreviewLabel(request.hands));
  motionPreviewStatus.textContent = "جارٍ تجربة: " + names.join(" + ") + ".";
  return result;
}

function resetAvatarMotionPreview() {
  if (!motion) {
    if (motionPreviewStatus) motionPreviewStatus.textContent = "حمّل الشخصية ثلاثية الأبعاد أولًا.";
    return false;
  }
  clearTemporaryFaceCalibrationMorphs();
  const reset = resetMotionPreview(motion);
  motionPreviewStatus.textContent = reset
    ? "تم إيقاف إيماءات الرأس واليدين وإرجاع الوجه إلى الوضع الطبيعي."
    : "تعذر إعادة ضبط حركة الشخصية.";
  return reset;
}

function previewExpression() {
  return runAvatarMotionPreview({ expression: previewExpressionSelect?.value });
}

function previewHeadGesture() {
  return runAvatarMotionPreview({ head: previewHeadSelect?.value });
}

function previewHandGesture() {
  return runAvatarMotionPreview({
    hands: previewHandsSelect?.value,
    mirror: Boolean(previewMirrorHand?.checked),
  });
}

function previewCombinedMotion() {
  return runAvatarMotionPreview({
    expression: previewExpressionSelect?.value,
    head: previewHeadSelect?.value,
    hands: previewHandsSelect?.value,
    mirror: Boolean(previewMirrorHand?.checked),
  });
}

function resetView() {
  if (!head || !head.armature) return;
  setView("upper");
  // Natural gaze returns to the behavior engine's camera-centered target.
  showNotice("تمت إعادة ضبط زاوية الشخصية؛ النظرات الطبيعية مستمرة.");
}

stagePresetSelect?.addEventListener("change", () => setStagePreset(stagePresetSelect.value));
restoreStagePreset();

loadButton.addEventListener("click", () => modelInput.click());
modelInput.addEventListener("change", (event) => {
  const file = event.target.files?.[0];
  if (file) loadModelFile(file);
  modelInput.value = "";
});
resetButton.addEventListener("click", resetView);
calibrationButton?.addEventListener("click", openPropCalibration);
closeCalibrationButton?.addEventListener("click", closePropCalibration);
calibrationPropSelect?.addEventListener("change", renderPropCalibrationControls);
calibrationLeftButton?.addEventListener("click", () => selectCalibrationHand("left"));
calibrationRightButton?.addEventListener("click", () => selectCalibrationHand("right"));
previewPropButton?.addEventListener("click", () => {
  const result = showVirtualProp(calibrationPropSelect.value, calibrationHand);
  calibrationStatus.textContent = result?.active
    ? "تم عرض " + calibrationPropSelect.value + " في اليد " + calibrationHand + ". عدّل القيم لمعايرة القبضة."
    : "حمّل موديل LUNA متوافقًا أولًا لمعاينة الأشياء الافتراضية.";
});
resetPropCalibrationButton?.addEventListener("click", resetCurrentPropCalibration);
resetAllPropCalibrationButton?.addEventListener("click", resetAllPropCalibration);
motionPreviewButton?.addEventListener("click", openMotionPreview);
closeMotionPreviewButton?.addEventListener("click", closeMotionPreview);
playPreviewExpressionButton?.addEventListener("click", previewExpression);
playPreviewHeadButton?.addEventListener("click", previewHeadGesture);
playPreviewHandsButton?.addEventListener("click", previewHandGesture);
playPreviewComboButton?.addEventListener("click", previewCombinedMotion);
resetPreviewMotionButton?.addEventListener("click", resetAvatarMotionPreview);
faceCalibrationGroupSelect?.addEventListener("change", renderFaceCalibrationChannels);
faceCalibrationExpressionSelect?.addEventListener("change", updateFaceCalibrationExpressionReadout);
faceCalibrationExpressionSlider?.addEventListener("input", updateFaceCalibrationExpressionValue);
faceCalibrationApplyButton?.addEventListener("click", applyFaceExpressionCalibration);
resetFaceCalibrationButton?.addEventListener("click", resetFaceCalibrationChannels);
for (const button of viewButtons) {
  button.addEventListener("click", () => setView(button.dataset.avatarView));
}

window.addEventListener("dragover", (event) => event.preventDefault());
window.addEventListener("drop", (event) => {
  event.preventDefault();
  const file = event.dataTransfer?.files?.[0];
  if (file) loadModelFile(file);
});

window.VEIOAvatar = {
  applyState,
  loadModelFile,
  loadModelBase64,
  lookAtScreen,
  resetView,
  showVirtualProp,
  transferVirtualProp,
  clearVirtualProp,
  notifySidePanel,
  clearSideNotifications,
  getFaceCalibrationStatus() {
    return inspectFaceCalibrationRig(head, motion);
  },
  resetFaceCalibration() {
    resetFaceCalibrationChannels();
    return true;
  },
  getVirtualPropStatus() {
    return virtualProps ? virtualProps.status : { active: false, prop: null, hand: null };
  },
  getVirtualPropCalibration() {
    return virtualProps ? virtualProps.getCalibration() : null;
  },
  setVirtualPropCalibration(calibration) {
    if (!virtualProps) return null;
    const normalized = virtualProps.setCalibration(calibration);
    persistPropCalibration(normalized);
    return normalized;
  },
  resetVirtualPropCalibration() {
    if (!virtualProps) return null;
    const normalized = virtualProps.setCalibration(createDefaultVirtualPropCalibration());
    persistPropCalibration(normalized);
    return normalized;
  },
  getMotionPreviewCatalog() {
    return getMotionPreviewCatalog(motion);
  },
  previewMotion(request) {
    return runAvatarMotionPreview(request || {});
  },
  resetMotionPreview() {
    return resetAvatarMotionPreview();
  },
  getStatus() {
    return {
      webgl: webglAvailable,
      loaded: modelReady,
      loading: modelLoading,
      modelError: modelLoadError,
      mode: modelReady ? "talkinghead" : "waiting-for-glb",
      talkingHeadVersion: "v1.7.0",
      motionEngineVersion: "2.3.2",
      virtualProps: virtualProps ? virtualProps.status : { active: false, prop: null, hand: null },
      sideNotifications: sideNotifications ? sideNotifications.size : 0
    };
  },
  dispose() {
    humanMotionBridge.reset(head);
    behaviorGestureState.lastGesture = "";
    lastPersonaGesture = "";
    lastPersonaGestureIntent = "";
    lastPersonaExpression = "";
    stopNotificationTicker();
    if (sideNotifications) {
      sideNotifications.dispose();
      sideNotifications = null;
    }
    if (virtualProps) virtualProps.dispose();
    if (motion) motion.dispose();
    if (head) head.dispose();
    frameBudget.detach();
    motion = null;
    head = null;
    if (loadedFileUrl) URL.revokeObjectURL(loadedFileUrl);
    loadedFileUrl = null;
  },
  setFrameBudget
};

initializeTalkingHead();
if (webglAvailable) {
  // Vite inlines the GLB as a data URL, keeping the packaged file:// page offline.
  void loadModelUrl(lunaModelUrl, "LUNA.glb");
}

window.addEventListener("beforeunload", () => {
  window.VEIOAvatar.dispose();
});

document.addEventListener("visibilitychange", () => {
  frameBudget.setHidden(document.hidden);
});
