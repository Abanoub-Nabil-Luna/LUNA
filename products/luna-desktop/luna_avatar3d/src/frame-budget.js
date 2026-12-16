/**
 * Real frame budget for the TalkingHead render loop (VEIO performance modes).
 *
 * The vendor loop already skips heavy renders below `animFrameDur`, and
 * `start()`/`stop()` control the whole RAF cycle. This module owns both knobs
 * from one place so a performance profile can cap the render cadence, and the
 * page can fully stop animating while it is not on screen — without touching
 * the vendor file.
 */
const MIN_FPS = 10;
const MAX_FPS = 60;

export function createFrameBudget({ vendorDefaultFps = 24 } = {}) {
  let head = null;
  let fpsCap = 0;
  let manualPaused = false;
  let hiddenPaused = false;

  const clampFps = value => Math.max(MIN_FPS, Math.min(MAX_FPS, Math.floor(Number(value) || 0)));

  function apply() {
    if (!head) return false;
    const fps = fpsCap > 0 ? clampFps(fpsCap) : clampFps(vendorDefaultFps);
    if (Number.isFinite(head.animFrameDur)) head.animFrameDur = 1000 / fps;
    const shouldRun = !manualPaused && !hiddenPaused;
    if (shouldRun && head.isRunning !== true) {
      if (typeof head.start === "function") head.start();
    } else if (!shouldRun && head.isRunning !== false) {
      if (typeof head.stop === "function") head.stop();
    }
    return true;
  }

  return {
    attach(nextHead) {
      this.detach();
      if (!nextHead || typeof nextHead !== "object") return false;
      head = nextHead;
      apply();
      return true;
    },
    detach() {
      if (head) {
        if (Number.isFinite(head.animFrameDur)) head.animFrameDur = 1000 / clampFps(vendorDefaultFps);
        if (typeof head.start === "function" && head.isRunning !== true) head.start();
      }
      head = null;
      fpsCap = 0;
      manualPaused = false;
      hiddenPaused = false;
    },
    setFpsCap(value) {
      const fps = Number(value);
      fpsCap = Number.isFinite(fps) && fps > 0 ? clampFps(fps) : 0;
      apply();
      return this.state().fpsCap;
    },
    setManualPaused(paused) {
      manualPaused = Boolean(paused);
      apply();
      return this.state();
    },
    setHidden(hidden) {
      hiddenPaused = Boolean(hidden);
      apply();
      return this.state();
    },
    apply,
    state() {
      return {
        fpsCap,
        effectiveFps: fpsCap > 0 ? clampFps(fpsCap) : clampFps(vendorDefaultFps),
        manualPaused,
        hiddenPaused,
        running: Boolean(head) && !(manualPaused || hiddenPaused),
      };
    },
  };
}
