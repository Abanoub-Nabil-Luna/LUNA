import { describe, expect, it } from "vitest";
import { createFrameBudget } from "./frame-budget.js";

function makeFakeHead() {
  return {
    animFrameDur: 1000 / 24,
    isRunning: true,
    startCalls: 0,
    stopCalls: 0,
    start() {
      this.startCalls += 1;
      this.isRunning = true;
    },
    stop() {
      this.stopCalls += 1;
      this.isRunning = false;
    },
  };
}

describe("createFrameBudget", () => {
  it("applies the vendor default cadence on attach", () => {
    const head = makeFakeHead();
    const budget = createFrameBudget({ vendorDefaultFps: 24 });
    budget.attach(head);
    expect(head.animFrameDur).toBeCloseTo(1000 / 24, 9);
    budget.detach();
  });

  it("clamps the fps cap into the 10-60 range and 0 restores the vendor default", () => {
    const head = makeFakeHead();
    const budget = createFrameBudget({ vendorDefaultFps: 24 });
    budget.attach(head);
    budget.setFpsCap(300);
    expect(head.animFrameDur).toBeCloseTo(1000 / 60, 9);
    budget.setFpsCap(1);
    expect(head.animFrameDur).toBeCloseTo(1000 / 10, 9);
    budget.setFpsCap(0);
    expect(head.animFrameDur).toBeCloseTo(1000 / 24, 9);
    budget.setFpsCap(-5);
    expect(head.animFrameDur).toBeCloseTo(1000 / 24, 9);
    budget.detach();
  });

  it("stops the RAF loop on manual pause and resumes on unpause", () => {
    const head = makeFakeHead();
    const budget = createFrameBudget({ vendorDefaultFps: 24 });
    budget.attach(head);
    head.start();
    budget.setManualPaused(true);
    expect(head.isRunning).toBe(false);
    budget.setManualPaused(false);
    expect(head.isRunning).toBe(true);
    budget.detach();
  });

  it("stops the RAF loop while the page is hidden and resumes when visible", () => {
    const head = makeFakeHead();
    const budget = createFrameBudget({ vendorDefaultFps: 24 });
    budget.attach(head);
    head.start();
    budget.setHidden(true);
    expect(head.isRunning).toBe(false);
    budget.setHidden(false);
    expect(head.isRunning).toBe(true);
    budget.detach();
  });

  it("keeps the loop stopped until every pause condition clears", () => {
    const head = makeFakeHead();
    const budget = createFrameBudget({ vendorDefaultFps: 24 });
    budget.attach(head);
    head.start();
    budget.setManualPaused(true);
    budget.setHidden(true);
    expect(head.isRunning).toBe(false);
    budget.setManualPaused(false);
    expect(head.isRunning).toBe(false);
    budget.setHidden(false);
    expect(head.isRunning).toBe(true);
    budget.detach();
  });

  it("restores the vendor default and resumes the loop on detach", () => {
    const head = makeFakeHead();
    const budget = createFrameBudget({ vendorDefaultFps: 24 });
    budget.attach(head);
    budget.setFpsCap(12);
    budget.setManualPaused(true);
    expect(head.isRunning).toBe(false);
    budget.detach();
    expect(head.animFrameDur).toBeCloseTo(1000 / 24, 9);
    expect(head.isRunning).toBe(true);
  });

  it("re-asserts cap and pause state after the vendor restarts its loop", () => {
    const head = makeFakeHead();
    const budget = createFrameBudget({ vendorDefaultFps: 24 });
    budget.attach(head);
    budget.setFpsCap(15);
    budget.setHidden(true);
    expect(head.isRunning).toBe(false);
    head.animFrameDur = 1000 / 24;
    head.isRunning = true;
    budget.apply();
    expect(head.animFrameDur).toBeCloseTo(1000 / 15, 9);
    expect(head.isRunning).toBe(false);
    budget.setHidden(false);
    expect(head.isRunning).toBe(true);
    budget.detach();
  });

  it("is safe to call without ever attaching a head", () => {
    const budget = createFrameBudget({ vendorDefaultFps: 24 });
    expect(() => {
      budget.detach();
      budget.setFpsCap(30);
      budget.setManualPaused(true);
      budget.detach();
    }).not.toThrow();
  });
});
