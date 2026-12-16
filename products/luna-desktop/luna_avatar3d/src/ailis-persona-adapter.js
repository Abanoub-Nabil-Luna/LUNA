import {
  createPersonaSurfaceFromPayload,
  normalizePersonaSurfaceState,
} from "../vendor/ailis-character-runtime/persona-surface.js";
import { CharacterStateMachine } from "../vendor/ailis-character-runtime/character-state-machine.js";
import { mixExpressionsForSurface } from "../vendor/ailis-character-runtime/emotion-mixer.js";
import { CharacterSceneDirector } from "../vendor/ailis-character-runtime/scene-director.js";
import { surfaceToScreenplay } from "../vendor/ailis-character-runtime/chatvrm-amica-screenplay.js";

const ARABIC_EMOTION_HINTS = Object.freeze([
  [/(?:^|[^\p{L}])(?:مبسوط|فرحان|سعيد|حلو|رائع|ممتاز|شكرا|شكرًا)(?=$|[^\p{L}])/u, "happy"],
  [/(?:^|[^\p{L}])(?:زعلان|حزين|متضايق|آسف|اسف)(?=$|[^\p{L}])/u, "sad"],
  [/(?:^|[^\p{L}])(?:غضبان|غاضب|متنرفز)(?=$|[^\p{L}])/u, "angry"],
  [/(?:^|[^\p{L}])(?:مندهش|متفاجئ|مفاجأة)(?=$|[^\p{L}])/u, "surprised"],
  [/(?:^|[^\p{L}])(?:بفكر|خليني أفكر|دعني أفكر|ثانية|لحظة)(?=$|[^\p{L}])/u, "thinking"],
]);

function withArabicEmotionHint(payload = {}) {
  const source = payload.personaSurface || payload.persona_surface ||
    payload.persona_output || payload.personaOutput || payload.surface || {};
  if (source.emotion || source.emotion_hint || source.emotionHint) return payload;
  const text = String(source.text || payload.display_text || payload.speech_text || payload.raw_text || "");
  const match = ARABIC_EMOTION_HINTS.find(([pattern]) => pattern.test(text));
  if (!match) return payload;
  return {
    ...payload,
    personaSurface: { ...source, emotion: match[1] },
  };
}

/**
 * VEIO adapter around AILIS's MIT-licensed persona/state/expression/scene
 * components. It deliberately leaves renderer ownership with TalkingHead
 * and MotionEngine; callbacks are the only bridge into those systems.
 */
export class AilisPersonaAdapter {
  constructor({
    applyExpressionMix = null,
    applySceneMood = null,
    playMotion = null,
    initialSurface = {},
  } = {}) {
    this.applyExpressionMix = applyExpressionMix;
    this.applySceneMood = applySceneMood;
    this.playMotion = playMotion;
    this.stateMachine = new CharacterStateMachine();
    this.sceneDirector = new CharacterSceneDirector();
    this.currentSurface = normalizePersonaSurfaceState({
      emotion: "relaxed",
      taskState: "idle",
      gestureIntent: "none",
      intensity: 0.32,
      gazeTarget: "user",
      durationHint: "hold",
      ...initialSurface,
      source: "veio_init",
    });
    this.currentRoleState = this.stateMachine.transition(this.currentSurface);
    this.currentSceneMood = this.sceneDirector.createSceneMood(
      this.currentRoleState.state,
      this.currentRoleState.surface,
    );
  }

  applySurface(surface = {}, context = {}) {
    const normalized = normalizePersonaSurfaceState(surface, this.currentSurface);
    this.currentRoleState = this.stateMachine.transition(normalized, context);
    this.currentSurface = this.currentRoleState.surface;
    const expressionMix = mixExpressionsForSurface(this.currentSurface);
    const sceneMood = this.sceneDirector.createSceneMood(
      this.currentRoleState.state,
      this.currentSurface,
    );
    this.currentSceneMood = sceneMood;
    this.applyExpressionMix?.(expressionMix, {
      durationHint: this.currentSurface.durationHint,
      source: this.currentSurface.source,
    });
    this.applySceneMood?.(sceneMood, { source: this.currentSurface.source });
    return {
      surface: this.currentSurface,
      roleState: this.currentRoleState,
      expressionMix,
      sceneMood,
    };
  }

  applyPayload(payload = {}, context = {}) {
    const compatiblePayload = withArabicEmotionHint(payload);
    const surface = createPersonaSurfaceFromPayload(compatiblePayload, {
      ...context,
      previousSurface: this.currentSurface,
    });
    const result = this.applySurface(surface, context);
    const screenplay = surfaceToScreenplay(
      result.surface,
      compatiblePayload.display_text ||
        compatiblePayload.speech_text ||
        compatiblePayload.raw_text ||
        "",
    );
    const motion = String(result.surface.gestureIntent || "");
    const playedMotion = motion && motion !== "none"
      ? Boolean(this.playMotion?.(motion, { surface: result.surface }))
      : false;
    return { ...result, screenplay, motion, playedMotion };
  }

  getState() {
    return {
      surface: { ...this.currentSurface },
      roleState: { ...this.currentRoleState },
      sceneMood: { ...this.currentSceneMood },
    };
  }
}
