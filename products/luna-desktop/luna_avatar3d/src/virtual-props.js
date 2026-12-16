import * as THREE from "three";
import {
  normalizeVirtualPropCalibration,
  VIRTUAL_PROP_HANDS,
  VIRTUAL_PROP_IDS,
} from "./virtual-prop-calibration.js";

const PROP_IDS = new Set(VIRTUAL_PROP_IDS);
const HANDS = new Set(VIRTUAL_PROP_HANDS);

function createMaterials() {
  return {
    body: new THREE.MeshStandardMaterial({ color: 0x142a3e, metalness: 0.58, roughness: 0.32 }),
    glass: new THREE.MeshStandardMaterial({ color: 0x06131f, metalness: 0.34, roughness: 0.16 }),
    accent: new THREE.MeshStandardMaterial({ color: 0x5bdfff, emissive: 0x092c39, metalness: 0.44, roughness: 0.25 }),
    ceramic: new THREE.MeshStandardMaterial({ color: 0xb8d5df, metalness: 0.08, roughness: 0.28 }),
    coffee: new THREE.MeshStandardMaterial({ color: 0x38251e, roughness: 0.92 }),
    steel: new THREE.MeshStandardMaterial({ color: 0x8ba6b2, metalness: 0.82, roughness: 0.22 }),
    beam: new THREE.MeshStandardMaterial({ color: 0xff5e6c, emissive: 0xff2331, metalness: 0, roughness: 0.4 }),
  };
}

function mesh(geometry, material, name) {
  const item = new THREE.Mesh(geometry, material);
  item.name = name;
  item.castShadow = false;
  item.receiveShadow = false;
  return item;
}

function buildPhone(scale, materials) {
  const root = new THREE.Group();
  root.name = "VEIO_PROP_PHONE";
  const body = mesh(new THREE.BoxGeometry(0.072 * scale, 0.145 * scale, 0.009 * scale), materials.body, "phone-body");
  const screen = mesh(new THREE.BoxGeometry(0.064 * scale, 0.132 * scale, 0.0015 * scale), materials.glass, "phone-screen");
  screen.position.z = 0.0055 * scale;
  const camera = mesh(new THREE.CircleGeometry(0.003 * scale, 12), materials.accent, "phone-camera");
  camera.position.set(-0.025 * scale, 0.064 * scale, 0.0065 * scale);
  root.add(body, screen, camera);
  return root;
}

function buildTablet(scale, materials) {
  const root = new THREE.Group();
  root.name = "VEIO_PROP_TABLET";
  const body = mesh(new THREE.BoxGeometry(0.13 * scale, 0.19 * scale, 0.009 * scale), materials.body, "tablet-body");
  const screen = mesh(new THREE.BoxGeometry(0.119 * scale, 0.176 * scale, 0.0015 * scale), materials.glass, "tablet-screen");
  screen.position.z = 0.0055 * scale;
  const indicator = mesh(new THREE.CircleGeometry(0.0025 * scale, 12), materials.accent, "tablet-camera");
  indicator.position.set(0, 0.089 * scale, 0.0065 * scale);
  root.add(body, screen, indicator);
  return root;
}

function buildCup(scale, materials) {
  const root = new THREE.Group();
  root.name = "VEIO_PROP_CUP";
  const body = mesh(new THREE.CylinderGeometry(0.035 * scale, 0.028 * scale, 0.09 * scale, 24, 1, true), materials.ceramic, "cup-body");
  body.position.y = 0.005 * scale;
  const base = mesh(new THREE.CylinderGeometry(0.028 * scale, 0.028 * scale, 0.008 * scale, 24), materials.ceramic, "cup-base");
  base.position.y = -0.041 * scale;
  const liquid = mesh(new THREE.CircleGeometry(0.032 * scale, 24), materials.coffee, "cup-coffee");
  liquid.rotation.x = -Math.PI / 2;
  liquid.position.y = 0.042 * scale;
  const handle = mesh(new THREE.TorusGeometry(0.027 * scale, 0.006 * scale, 8, 20, Math.PI * 1.72), materials.ceramic, "cup-handle");
  handle.position.set(0.039 * scale, 0.008 * scale, 0);
  handle.rotation.z = -Math.PI / 2;
  root.add(body, base, liquid, handle);
  return root;
}

function buildStylus(scale, materials) {
  const root = new THREE.Group();
  root.name = "VEIO_PROP_STYLUS";
  const barrel = mesh(new THREE.CylinderGeometry(0.0045 * scale, 0.0045 * scale, 0.15 * scale, 12), materials.steel, "stylus-barrel");
  barrel.rotation.z = Math.PI / 2;
  const tip = mesh(new THREE.ConeGeometry(0.0045 * scale, 0.016 * scale, 12), materials.body, "stylus-tip");
  tip.rotation.z = -Math.PI / 2;
  tip.position.x = 0.082 * scale;
  root.add(barrel, tip);
  return root;
}

function buildLaser(scale, materials) {
  const root = new THREE.Group();
  root.name = "VEIO_PROP_LASER";
  const barrel = mesh(new THREE.CylinderGeometry(0.008 * scale, 0.008 * scale, 0.115 * scale, 14), materials.body, "laser-barrel");
  barrel.rotation.z = Math.PI / 2;
  const emitter = mesh(new THREE.CylinderGeometry(0.005 * scale, 0.005 * scale, 0.014 * scale, 12), materials.steel, "laser-emitter");
  emitter.rotation.z = Math.PI / 2;
  emitter.position.x = 0.062 * scale;
  const button = mesh(new THREE.SphereGeometry(0.005 * scale, 10, 10), materials.accent, "laser-button");
  button.position.set(-0.01 * scale, 0.009 * scale, 0);
  const beam = mesh(new THREE.CylinderGeometry(0.0016 * scale, 0.0034 * scale, 0.85 * scale, 8, 1, true), materials.beam, "laser-beam");
  beam.rotation.z = -Math.PI / 2;
  beam.position.x = 0.5 * scale;
  root.add(barrel, emitter, button, beam);
  return root;
}

function buildCard(scale, materials) {
  const root = new THREE.Group();
  root.name = "VEIO_PROP_CARD";
  const face = mesh(new THREE.BoxGeometry(0.105 * scale, 0.148 * scale, 0.0022 * scale), materials.glass, "card-face");
  const frame = mesh(new THREE.BoxGeometry(0.111 * scale, 0.154 * scale, 0.0016 * scale), materials.accent, "card-frame");
  frame.position.z = -0.0012 * scale;
  const stripe = mesh(new THREE.BoxGeometry(0.088 * scale, 0.006 * scale, 0.0024 * scale), materials.accent, "card-stripe");
  stripe.position.y = 0.05 * scale;
  root.add(frame, face, stripe);
  return root;
}

const BUILDERS = {
  phone: buildPhone,
  tablet: buildTablet,
  cup: buildCup,
  stylus: buildStylus,
  laser: buildLaser,
  card: buildCard,
};

/**
 * Lightweight, procedural hand props for the bundled TalkingHead renderer.
 *
 * Objects are created in memory; no model assets or network fetches are used.
 * The IK target and palm transforms are intentionally configurable because the
 * final LUNA rig still needs visual hand-pose calibration.
 */
export class VirtualPropController {
  constructor(head, options = {}) {
    if (!head?.armature) throw new TypeError("A loaded TalkingHead armature is required.");
    this.head = head;
    this.options = {
      scale: Number.isFinite(Number(options.scale)) ? Number(options.scale) : 1,
      gripDurationMs: 650,
      ikIterations: 16,
      ...options,
    };
    this.calibration = normalizeVirtualPropCalibration(options.calibration);
    this.active = null;
  }

  static get availableProps() {
    return [...PROP_IDS];
  }

  get status() {
    return this.active
      ? { active: true, prop: this.active.id, hand: this.active.hand, ikApplied: this.active.ikApplied }
      : { active: false, prop: null, hand: null, ikApplied: false };
  }

  _handBone(hand) {
    const boneName = (hand === "left" ? "Left" : "Right") + "Hand";
    const bone = this.head.armature.getObjectByName(boneName);
    if (!bone) throw new Error(`The avatar rig is missing the ${boneName} bone.`);
    return bone;
  }

  _build(id) {
    const heightScale = Math.max(0.72, Math.min(1.45, Number(this.head.avatarHeight || 1.7) / 1.7));
    const customScale = Math.max(0.75, Math.min(1.25, Number(this.options.scale) || 1));
    const materials = createMaterials();
    const object = BUILDERS[id](heightScale * customScale, materials);
    object.userData.veioMaterials = Object.values(materials);
    return object;
  }

  _targetFor(hand, calibratedTarget) {
    // Targets are relative to the shoulder root and are calibrated per prop/hand.
    const fallback = hand === "left" ? [0.18, -0.29, 0.18] : [-0.18, -0.29, 0.18];
    const target = Array.isArray(calibratedTarget) ? calibratedTarget : fallback;
    return new THREE.Vector3(...target);
  }

  _solveGrip(hand, calibratedTarget) {
    if (typeof this.head.ikSolve !== "function") return false;
    const prefix = hand === "left" ? "Left" : "Right";
    const limits = hand === "left"
      ? [
          { link: "LeftHand", minx: -0.5, maxx: 0.5, miny: -1, maxy: 1, minz: -0.5, maxz: 0.5 },
          { link: "LeftForeArm", minx: -0.5, maxx: 1.5, miny: -1.5, maxy: 1.5, minz: -0.5, maxz: 3 },
          { link: "LeftArm", minx: -1.5, maxx: 1.5, miny: -1.5, maxy: 1.5, minz: -1, maxz: 3 },
        ]
      : [
          { link: "RightHand", minx: -0.5, maxx: 0.5, miny: -1, maxy: 1, minz: -0.5, maxz: 0.5, maxAngle: 0.1 },
          { link: "RightForeArm", minx: -0.5, maxx: 1.5, miny: -1.5, maxy: 1.5, minz: -3, maxz: 0.5, maxAngle: 0.2 },
          { link: "RightArm", minx: -1.5, maxx: 1.5, miny: 0, maxy: 0, minz: -1, maxz: 3 },
        ];
    this.head.ikSolve({
      iterations: this.options.ikIterations,
      root: prefix + "Shoulder",
      effector: prefix + "HandMiddle1",
      links: limits,
    }, this._targetFor(hand, calibratedTarget), true, this.options.gripDurationMs);
    return true;
  }

  show(id, hand = "right") {
    const propId = String(id || "").trim().toLowerCase();
    const selectedHand = String(hand || "right").trim().toLowerCase();
    if (!PROP_IDS.has(propId)) throw new RangeError("Unsupported virtual prop.");
    if (!HANDS.has(selectedHand)) throw new RangeError("Hand must be 'left' or 'right'.");

    const handBone = this._handBone(selectedHand);
    this.clear();

    const object = this._build(propId);
    const profile = this.calibration.props[propId][selectedHand];
    object.position.fromArray(profile.position);
    object.rotation.set(...profile.rotation);
    handBone.add(object);
    this.active = { id: propId, hand: selectedHand, object, handBone, ikApplied: false };

    // The built-in "ok" pose curls the other fingers; the existing IK then
    // moves the palm toward the prop. Final grip tuning belongs to rig calibration.
    try {
      if (typeof this.head.playGesture === "function") {
        this.head.playGesture("ok", 0, selectedHand === "right", this.options.gripDurationMs);
      }
      this.active.ikApplied = this._solveGrip(selectedHand, profile.target);
      return this.status;
    } catch (error) {
      this.clear();
      throw error;
    }
  }

  /**
   * Move the active prop to the other hand (or an explicit one) in one call.
   * If the new grip fails, the original hand is restored so the avatar is
   * never left empty-handed after a failed hand-over.
   */
  transfer(hand = null) {
    if (!this.active) return this.status;
    const targetHand = String(hand || (this.active.hand === "right" ? "left" : "right")).trim().toLowerCase();
    if (!HANDS.has(targetHand)) throw new RangeError("Hand must be 'left' or 'right'.");
    const previous = { id: this.active.id, hand: this.active.hand };
    if (targetHand === previous.hand) return this.status;
    try {
      return this.show(previous.id, targetHand);
    } catch (error) {
      try {
        this.show(previous.id, previous.hand);
      } catch {
        // Restoring the original grip failed too; surface the transfer error.
      }
      throw error;
    }
  }

  getCalibration() {
    return normalizeVirtualPropCalibration(this.calibration);
  }

  setCalibration(value) {
    const previous = this.calibration;
    const next = normalizeVirtualPropCalibration(value);
    this.calibration = next;

    if (this.active) {
      const profile = next.props[this.active.id][this.active.hand];
      this.active.object.position.fromArray(profile.position);
      this.active.object.rotation.set(...profile.rotation);
      try {
        this.active.ikApplied = this._solveGrip(this.active.hand, profile.target);
      } catch (error) {
        this.calibration = previous;
        const fallback = previous.props[this.active.id][this.active.hand];
        this.active.object.position.fromArray(fallback.position);
        this.active.object.rotation.set(...fallback.rotation);
        try {
          this.active.ikApplied = this._solveGrip(this.active.hand, fallback.target);
        } catch {
          this.active.ikApplied = false;
        }
        throw error;
      }
    }

    return this.getCalibration();
  }

  clear() {
    if (!this.active) return false;
    const { object } = this.active;
    object.parent?.remove(object);
    object.traverse((node) => {
      if (node.isMesh) node.geometry?.dispose?.();
    });
    for (const material of object.userData.veioMaterials || []) material.dispose?.();
    this.active = null;
    if (typeof this.head.stopGesture === "function") {
      this.head.stopGesture(this.options.gripDurationMs);
    }
    return true;
  }

  dispose() {
    this.clear();
    this.head = null;
  }
}
