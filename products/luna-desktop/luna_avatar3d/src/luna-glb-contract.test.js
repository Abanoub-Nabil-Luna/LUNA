import { describe, expect, it } from "vitest";
import { sparsifyMorphTargets } from "../scripts/sparsify-morph-targets.mjs";
import {
  inspectLunaGlb,
  LUNA_ARKIT_CHANNELS,
  LUNA_VISEME_CHANNELS,
  LUNA_REQUIRED_BONES,
  LUNA_BREATHING_SUPPORT_BONES
} from "./luna-glb-contract.js";

function makeGlbDocument({ missingMorph = null, zeroMorph = null, missingBone = null, externalImage = false, vertexCount = 1, extraTongueMesh = false } = {}) {
  const names = [...LUNA_ARKIT_CHANNELS, ...LUNA_VISEME_CHANNELS]
    .filter(name => name !== missingMorph);
  const accessors = [];
  const bufferViews = [];
  const binaryParts = [];

  const baseBytes = vertexCount * 12;
  const morphBytes = vertexCount * 12;
  bufferViews.push({ buffer: 0, byteOffset: 0, byteLength: baseBytes });
  accessors.push({
    bufferView: 0,
    componentType: 5126,
    count: vertexCount,
    type: "VEC3",
    min: [-1, 0, 0],
    max: [1, 0, 0]
  });
  const targets = names.map(name => {
    const accessorIndex = accessors.length;
    const viewIndex = bufferViews.length;
    const zero = name === zeroMorph || name === "viseme_sil";
    const values = Buffer.alloc(morphBytes);
    values.writeFloatLE(zero ? 0 : 0.01, 0);
    binaryParts.push(values);
    bufferViews.push({
      buffer: 0,
      byteOffset: baseBytes + (viewIndex - 1) * morphBytes,
      byteLength: morphBytes
    });
    accessors.push({
      bufferView: viewIndex,
      componentType: 5126,
      count: vertexCount,
      type: "VEC3",
      min: zero ? [0, 0, 0] : [0.01, 0, 0],
      max: zero ? [0, 0, 0] : [0.01, 0, 0]
    });
    return { POSITION: accessorIndex };
  });

  const boneNames = LUNA_REQUIRED_BONES.filter(name => name !== missingBone);
  const nodes = [{ name: "Armature", children: [] }];
  for (const name of boneNames) {
    nodes.push({ name });
    nodes[0].children.push(nodes.length - 1);
  }
  nodes.push({ name: "Face", mesh: 0, skin: 0 });
  const skinJoints = boneNames.map(name => nodes.findIndex(node => node.name === name));
  const binary = Buffer.concat([Buffer.alloc(baseBytes), ...binaryParts]);
  const document = {
    asset: { version: "2.0", generator: "LUNA final model contract test" },
    scene: 0,
    scenes: [{ nodes: [0] }],
    nodes,
    skins: [{ joints: skinJoints, skeleton: 0 }],
    buffers: [{ byteLength: binary.length }],
    bufferViews,
    meshes: [{
      name: "LUNA_Face",
      extras: { targetNames: names },
      primitives: [{
        attributes: { POSITION: 0 },
        targets
      }]
    }],
    accessors
  };
  if (externalImage) document.images = [{ uri: "face.png" }];
  if (extraTongueMesh) document.meshes.push({ name: "Human.tongue", primitives: [{ attributes: { POSITION: 0 } }] });
  return { document, binary };
}

function toGlb({ document, binary }) {
  const source = Buffer.from(JSON.stringify(document), "utf8");
  const jsonLength = Math.ceil(source.length / 4) * 4;
  const jsonChunk = Buffer.alloc(jsonLength, 0x20);
  source.copy(jsonChunk);
  const totalLength = 12 + 8 + jsonLength + 8 + binary.length;
  const output = Buffer.alloc(totalLength);
  output.writeUInt32LE(0x46546c67, 0);
  output.writeUInt32LE(2, 4);
  output.writeUInt32LE(totalLength, 8);
  output.writeUInt32LE(jsonLength, 12);
  output.writeUInt32LE(0x4e4f534a, 16);
  jsonChunk.copy(output, 20);
  output.writeUInt32LE(binary.length, 20 + jsonLength);
  output.writeUInt32LE(0x004e4942, 24 + jsonLength);
  binary.copy(output, 28 + jsonLength);
  return output;
}

describe("LUNA final GLB contract", () => {
  it("accepts a self-contained TalkingHead humanoid with 52 deforming ARKit channels and 15 viseme names", () => {
    const report = inspectLunaGlb(toGlb(makeGlbDocument()));
    expect(report.valid).toBe(true);
    expect(report.skeleton.missingNodes).toEqual([]);
    expect(report.skeleton.missingBreathingBones).toEqual([]);
    expect(report.skeleton.hasBreathingSupport).toBe(true);
    expect(report.skeleton.hasCompleteSkin).toBe(true);
    expect(report.skeleton.hasEyeControl).toBe(true);
    expect(report.skeleton.hasEyeGazeMorphFallback).toBe(true);
    expect(report.facial.arkitPresent).toBe(52);
    expect(report.facial.visemesPresent).toBe(15);
    expect(report.facial.bestFacePrimitive.nonDeforming).toEqual([]);
    expect(report.issues).toEqual([]);
  });

  it("rejects a file that has a facial morph name but no actual geometry deformation", () => {
    const report = inspectLunaGlb(toGlb(makeGlbDocument({ zeroMorph: "jawOpen" })));
    expect(report.valid).toBe(false);
    expect(report.facial.bestFacePrimitive.nonDeforming).toContain("jawOpen");
    expect(report.issues.some(issue => issue.includes("Neutral/no-op morph targets"))).toBe(true);
  });


  it("accepts a zero-delta tongueOut only when the model has no tongue geometry, and flags it as a warning", () => {
    const report = inspectLunaGlb(toGlb(makeGlbDocument({ zeroMorph: "tongueOut" })));
    expect(report.valid).toBe(true);
    expect(report.facial.bestFacePrimitive.nonDeforming).toEqual([]);
    expect(report.facial.bestFacePrimitive.tongueOutWithoutTongueGeometry).toBe(true);
    expect(report.warnings.some(warning => warning.includes("tongueOut"))).toBe(true);
  });

  it("still rejects a zero-delta tongueOut when the model actually ships tongue geometry", () => {
    const { document, binary } = makeGlbDocument({ zeroMorph: "tongueOut", extraTongueMesh: true });
    const report = inspectLunaGlb(toGlb({ document, binary }));
    expect(report.valid).toBe(false);
    expect(report.facial.bestFacePrimitive.nonDeforming).toContain("tongueOut");
  });

  it("reports missing facial targets instead of treating the model as compatible", () => {
    const report = inspectLunaGlb(toGlb(makeGlbDocument({ missingMorph: "viseme_FF" })));
    expect(report.valid).toBe(false);
    expect(report.facial.bestFacePrimitive.missingVisemes).toContain("viseme_FF");
  });

  it("reports the exact chestInhale support bone missing from a GLB", () => {
    const report = inspectLunaGlb(toGlb(makeGlbDocument({ missingBone: "LeftArm" })));
    expect(report.valid).toBe(false);
    expect(report.skeleton.hasBreathingSupport).toBe(false);
    expect(report.skeleton.missingBreathingBones).toEqual(["LeftArm"]);
    expect(report.issues).toContain(
      "Missing bones required by TalkingHead chestInhale breathing: LeftArm"
    );
  });

  it("rejects an incomplete humanoid skeleton and a face without its required joint set", () => {
    const report = inspectLunaGlb(toGlb(makeGlbDocument({ missingBone: "LeftHand" })));
    expect(report.valid).toBe(false);
    expect(report.skeleton.missingNodes).toContain("LeftHand");
    expect(report.skeleton.hasCompleteSkin).toBe(false);
  });

  it("rejects external files because the packaged VEIO renderer must be self-contained", () => {
    const report = inspectLunaGlb(toGlb(makeGlbDocument({ externalImage: true })));
    expect(report.valid).toBe(false);
    expect(report.externalResources).toEqual([
      { kind: "image", index: 0, uri: "face.png" }
    ]);
  });

  it("rejects malformed GLB input without throwing", () => {
    const report = inspectLunaGlb(Buffer.from("not a glb"));
    expect(report.valid).toBe(false);
    expect(report.issues[0]).toMatch(/too small|magic/i);
  });

  it("rejects morph accessors that escape their declared bufferView", () => {
    const fixture = makeGlbDocument();
    fixture.document.bufferViews[1].byteLength = 4;
    const report = inspectLunaGlb(toGlb(fixture));
    expect(report.valid).toBe(false);
    expect(report.issues.some(issue => issue.includes("valid position layout"))).toBe(true);
  });

  it("does not accept a normal-only change as a facial vertex deformation", () => {
    const fixture = makeGlbDocument();
    const firstTarget = fixture.document.meshes[0].primitives[0].targets[0];
    const normalAccessorIndex = fixture.document.accessors.length;
    const normalViewIndex = fixture.document.bufferViews.length;
    const normalOffset = fixture.binary.length;
    const normalDelta = Buffer.alloc(12);
    normalDelta.writeFloatLE(0.02, 0);
    fixture.binary = Buffer.concat([fixture.binary, normalDelta]);
    fixture.document.buffers[0].byteLength = fixture.binary.length;
    fixture.document.bufferViews.push({
      buffer: 0,
      byteOffset: normalOffset,
      byteLength: 12
    });
    fixture.document.accessors.push({
      bufferView: normalViewIndex,
      componentType: 5126,
      count: 1,
      type: "VEC3",
      min: [0.02, 0, 0],
      max: [0.02, 0, 0]
    });
    firstTarget.NORMAL = normalAccessorIndex;
    fixture.binary.writeFloatLE(0, 12);

    const report = inspectLunaGlb(toGlb(fixture));
    expect(report.valid).toBe(false);
    expect(report.facial.bestFacePrimitive.nonDeforming).toContain("browDownLeft");
  });

  it("rejects a non-object glTF JSON root without throwing", () => {
    const report = inspectLunaGlb(toGlb({ document: null, binary: Buffer.alloc(4) }));
    expect(report.valid).toBe(false);
    expect(report.issues[0]).toMatch(/document object/i);
  });

  it("requires the torso and arm bones driven by TalkingHead chestInhale", () => {
    expect(LUNA_BREATHING_SUPPORT_BONES).toEqual([
      "Spine1", "Neck", "LeftArm", "RightArm"
    ]);
    expect(LUNA_REQUIRED_BONES).toEqual(
      expect.arrayContaining(LUNA_BREATHING_SUPPORT_BONES)
    );
  });

  it("keeps the contract pinned to the renderer's exact channels and bones", () => {
    expect(LUNA_ARKIT_CHANNELS).toHaveLength(52);
    expect(LUNA_VISEME_CHANNELS).toHaveLength(15);
    expect(LUNA_REQUIRED_BONES).toContain("LeftHand");
    expect(LUNA_REQUIRED_BONES).toContain("RightFoot");
  });

  it("sparsifies dense ARKit and viseme targets without changing the strict GLB contract", () => {
    const input = toGlb(makeGlbDocument({ vertexCount: 100 }));
    const result = sparsifyMorphTargets(input);

    expect(result.bytes.length).toBeLessThan(input.length);
    expect(result.report.targetCount).toBe(67);
    expect(result.report.convertedAccessorCount).toBe(66);
    expect(result.report.neutralTargetCount).toBe(1);
    expect(result.report.validation.valid).toBe(true);
    expect(result.report.withinRuntimeBudget).toBe(true);

    const validated = inspectLunaGlb(result.bytes);
    expect(validated.valid).toBe(true);
    expect(validated.skeleton.hasEyeGazeMorphFallback).toBe(true);
    expect(validated.facial.bestFacePrimitive.nonDeforming).toEqual([]);
  });

  it("refuses to sparsify a required channel that has no actual vertex deformation", () => {
    const input = toGlb(makeGlbDocument({ zeroMorph: "jawOpen" }));
    expect(() => sparsifyMorphTargets(input)).toThrow(/jawOpen.*no non-zero POSITION deltas/i);
  });

  it("keeps viseme_sil as the only intentionally neutral target", () => {
    const result = sparsifyMorphTargets(toGlb(makeGlbDocument()));
    const validated = inspectLunaGlb(result.bytes);
    expect(validated.valid).toBe(true);
    expect(result.report.targets.find(item => item.name === "viseme_sil")).toEqual({
      name: "viseme_sil",
      nonzeroVertices: 0,
      sparseBytes: 0
    });
  });
});
