#!/usr/bin/env node
/**
 * Prepare LUNA's local, offline LUNA avatar.
 * The pinned MIT Rocketbox conversion is verified and patched for TalkingHead.
 */
import { createHash } from "node:crypto";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { inspectLunaGlb } from "../src/luna-glb-contract.js";

const AVATAR_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const MODEL_PATH = path.join(AVATAR_ROOT, "assets", "LUNA.glb");
const SOURCE_COMMIT = "fc1398c2f8ba600c3676a5277684ed4f3e2731d7";
const SOURCE_GIT_BLOB_SHA1 = "41e05337ee06a1b12dc9e76ecce07508ea7fdd1a";
const SOURCE_SIZE_BYTES = 4_480_100;
const MAX_INLINE_MODEL_BYTES = 8 * 1024 * 1024; // Keep the committed avatar asset small enough for the repository.
const SOURCE_URL =
  "https://raw.githubusercontent.com/927tanmay/react-ai-voice-avatar/" +
  SOURCE_COMMIT +
  "/assets/avatars/ananya.glb";
function gitBlobSha1(bytes) {
  const header = Buffer.from("blob " + bytes.length + "\0", "utf8");
  return createHash("sha1").update(header).update(bytes).digest("hex");
}

function parseGlb(bytes) {
  if (bytes.length < 20 || bytes.toString("ascii", 0, 4) !== "glTF") {
    throw new Error("LUNA model is not a binary glTF (GLB) file.");
  }
  if (bytes.readUInt32LE(4) !== 2 || bytes.readUInt32LE(8) !== bytes.length) {
    throw new Error("LUNA model has an invalid GLB 2.0 header or file length.");
  }
  const jsonLength = bytes.readUInt32LE(12);
  if (bytes.readUInt32LE(16) !== 0x4e4f534a || 20 + jsonLength > bytes.length) {
    throw new Error("LUNA model is missing its GLB JSON chunk.");
  }
  const json = JSON.parse(
    bytes.subarray(20, 20 + jsonLength).toString("utf8").replace(/\0+$/g, "").trim()
  );
  return { json, jsonLength };
}

function writeGlb(json, sourceBytes, oldJsonLength) {
  const jsonBytes = Buffer.from(JSON.stringify(json), "utf8");
  const paddedLength = Math.ceil(jsonBytes.length / 4) * 4;
  const jsonChunk = Buffer.alloc(paddedLength, 0x20);
  jsonBytes.copy(jsonChunk);
  const tail = sourceBytes.subarray(20 + oldJsonLength);
  const output = Buffer.alloc(20 + paddedLength + tail.length);
  output.write("glTF", 0, "ascii");
  output.writeUInt32LE(2, 4);
  output.writeUInt32LE(output.length, 8);
  output.writeUInt32LE(paddedLength, 12);
  output.writeUInt32LE(0x4e4f534a, 16);
  jsonChunk.copy(output, 20);
  tail.copy(output, 20 + paddedLength);
  return output;
}

function patchTalkingHeadNames(sourceBytes) {
  const { json, jsonLength } = parseGlb(sourceBytes);
  const replacements = new Map([
    ["Bip01", "Armature"],
    ["Bip01 LEye", "LeftEye"],
    ["Bip01 REye", "RightEye"]
  ]);
  const renamed = new Set();
  for (const node of json.nodes ?? []) {
    if (replacements.has(node.name)) {
      renamed.add(node.name);
      node.name = replacements.get(node.name);
    }
  }
  if (renamed.size !== replacements.size) {
    throw new Error("Pinned Rocketbox GLB is missing the expected root or eye node names.");
  }
  return writeGlb(json, sourceBytes, jsonLength);
}

function validateModel(bytes) {
  const report = inspectLunaGlb(bytes);
  if (!report.valid) {
    throw new Error("LUNA GLB contract failed:\n- " + report.issues.join("\n- "));
  }
  return {
    arkit: report.facial.arkitPresent,
    visemes: report.facial.visemesPresent,
    nodes: report.skeleton.nodeCount
  };
}

async function prepare() {
  const force = process.argv.includes("--refresh");
  if (!force) {
    try {
      const cached = await readFile(MODEL_PATH);
      const details = validateModel(cached);
      console.log(
        "Using cached local LUNA model: " +
        (cached.length / 1024 / 1024).toFixed(2) + " MiB; " +
        details.arkit + " ARKit + " + details.visemes + " visemes."
      );
      return;
    } catch (error) {
      if (error?.code !== "ENOENT") {
        throw new Error(
          "Existing LUNA.glb is not a compatible model. Replace it with a compatible GLB, " +
          "or run npm run prepare:model -- --refresh to restore the pinned model.\n" +
          error.message
        );
      }
    }
  }

  console.log("Fetching the pinned MIT Rocketbox LUNA base model (one-time setup)...");
  const response = await fetch(SOURCE_URL, { redirect: "follow" });
  if (!response.ok) {
    throw new Error("Model download failed: HTTP " + response.status + " from the pinned source.");
  }
  const sourceBytes = Buffer.from(await response.arrayBuffer());
  if (sourceBytes.length !== SOURCE_SIZE_BYTES) {
    throw new Error(
      "Pinned model size mismatch: expected " + SOURCE_SIZE_BYTES + ", got " + sourceBytes.length + "."
    );
  }
  const actualSha = gitBlobSha1(sourceBytes);
  if (actualSha !== SOURCE_GIT_BLOB_SHA1) {
    throw new Error(
      "Pinned model integrity check failed: expected " + SOURCE_GIT_BLOB_SHA1 + ", got " + actualSha + "."
    );
  }
  const prepared = patchTalkingHeadNames(sourceBytes);
  const details = validateModel(prepared);
  if (prepared.length > MAX_INLINE_MODEL_BYTES) {
    throw new Error(
      "Prepared LUNA.glb is too large to inline in the repository: " +
      prepared.length + " bytes exceeds MAX_INLINE_MODEL_BYTES (" + MAX_INLINE_MODEL_BYTES + ")."
    );
  }
  await mkdir(path.dirname(MODEL_PATH), { recursive: true });
  await writeFile(MODEL_PATH, prepared);
  console.log(
    "Prepared LUNA.glb: " + (prepared.length / 1024 / 1024).toFixed(2) + " MiB; " +
    details.arkit + " ARKit + " + details.visemes + " visemes; root and eye nodes renamed."
  );
}

prepare().catch((error) => {
  console.error("[LUNA LUNA model] " + (error.stack ?? error.message));
  process.exitCode = 1;
});
