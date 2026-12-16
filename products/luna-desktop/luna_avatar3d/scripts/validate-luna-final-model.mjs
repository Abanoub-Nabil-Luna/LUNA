#!/usr/bin/env node
/**
 * Validate a user-exported final LUNA GLB without modifying the source file.
 *
 * Usage:
 *   npm run validate:final -- "C:\\path\\to\\LUNA_FINAL.glb"
 */
import { readFile } from "node:fs/promises";
import path from "node:path";
import { inspectLunaGlb } from "../src/luna-glb-contract.js";

const inputPath = process.argv.slice(2).find(value => !value.startsWith("--"));
if (!inputPath) {
  console.error('Usage: npm run validate:final -- "path/to/LUNA_FINAL.glb"');
  process.exitCode = 2;
} else {
  try {
    const absolutePath = path.resolve(inputPath);
    const bytes = await readFile(absolutePath);
    const report = inspectLunaGlb(bytes);
    console.log(JSON.stringify({
      file: absolutePath,
      ...report
    }, null, 2));

    if (!report.valid) {
      console.error("\nLUNA final model is NOT ready for the TalkingHead calibration panel.");
      process.exitCode = 1;
    } else {
      console.log("\nGLB contract passed. Windows visual acceptance is still required.");
    }
  } catch (error) {
    console.error("[LUNA final GLB] " + (error?.message || String(error)));
    process.exitCode = 1;
  }
}
