import * as THREE from "three";

/**
 * Side notifications: small floating panels rendered next to LUNA in 3D space.
 *
 * Panels are parented to the avatar's armature (so they follow her) and stack
 * from the newest at the top. Text is drawn to a canvas texture when a DOM is
 * available; without one the panel still renders as a tinted plate, which
 * keeps the layer testable in Node. Expiry is deterministic through
 * update(nowMs); a ttlMs of 0 keeps a panel until it is removed or capped out.
 */

const TONE_COLORS = Object.freeze({
  online: 0x54e2c2,
  warning: 0xffca74,
  danger: 0xff7895,
  neutral: 0x5bdfff,
});

const NOTIFICATION_TONES = Object.freeze(Object.keys(TONE_COLORS));
const CANVAS_WIDTH = 512;
const CANVAS_HEIGHT = 128;

function createDefaultPanelTexture(title, body, toneHex) {
  if (typeof document === "undefined") return null;
  try {
    const canvas = document.createElement("canvas");
    canvas.width = CANVAS_WIDTH;
    canvas.height = CANVAS_HEIGHT;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    ctx.fillStyle = "rgba(4, 16, 28, 0.82)";
    ctx.fillRect(0, 0, CANVAS_WIDTH, CANVAS_HEIGHT);
    ctx.fillStyle = "#" + toneHex.toString(16).padStart(6, "0");
    ctx.font = "600 40px sans-serif";
    ctx.textBaseline = "top";
    ctx.fillText(title || "LUNA", 26, 16);
    ctx.fillStyle = "rgba(220, 240, 250, 0.92)";
    ctx.font = "28px sans-serif";
    ctx.fillText(body, 26, 72, CANVAS_WIDTH - 52);
    return new THREE.CanvasTexture(canvas);
  } catch {
    return null;
  }
}

export class VirtualNotificationLayer {
  constructor(parent, options = {}) {
    if (!parent || typeof parent.add !== "function") {
      throw new TypeError("A THREE.Object3D parent is required.");
    }
    this.options = {
      maxVisible: 3,
      width: 0.42,
      height: 0.115,
      gap: 0.025,
      // Armature-local placement (metres): to her left, chest height, in front.
      // Exact values belong to on-device calibration like the hand props.
      offset: [0.5, 1.05, -0.62],
      ttlMs: 6000,
      createTexture: null,
      ...options,
    };
    this.parent = parent;
    this.group = new THREE.Group();
    this.group.name = "VEIO_SIDE_NOTIFICATIONS";
    this.group.position.fromArray(this.options.offset);
    this.parent.add(this.group);
    this.items = [];
    this._nextId = 1;
  }

  get size() {
    return this.items.length;
  }

  notify(notification = {}, nowMs = null) {
    const title = String(notification.title ?? "").slice(0, 48);
    const body = String(notification.body ?? "").slice(0, 180);
    const tone = NOTIFICATION_TONES.includes(notification.tone) ? notification.tone : "neutral";
    const requested = Number.isFinite(Number(notification.ttlMs))
      ? Math.max(0, Number(notification.ttlMs))
      : this.options.ttlMs;
    const now = Number.isFinite(Number(nowMs)) ? Number(nowMs) : Date.now();
    const item = {
      id: this._nextId++,
      tone,
      expiresAt: requested > 0 ? now + requested : null,
      object: this._buildPanel(title, body, tone),
    };
    this.group.add(item.object);
    this.items.unshift(item);
    while (this.items.length > Math.max(1, this.options.maxVisible)) {
      this._disposeItem(this.items.pop());
    }
    this._relayout();
    return { id: item.id, remove: () => this.remove(item.id) };
  }

  remove(id) {
    const index = this.items.findIndex((item) => item.id === id);
    if (index === -1) return false;
    this._disposeItem(this.items[index]);
    this.items.splice(index, 1);
    this._relayout();
    return true;
  }

  /** Drop every expired panel; returns how many were removed. */
  update(nowMs = null) {
    const now = Number.isFinite(Number(nowMs)) ? Number(nowMs) : Date.now();
    const expired = this.items.filter((item) => item.expiresAt !== null && item.expiresAt <= now);
    for (const item of expired) this.remove(item.id);
    return expired.length;
  }

  clearAll() {
    while (this.items.length) this._disposeItem(this.items.pop());
  }

  dispose() {
    this.clearAll();
    this.parent.remove(this.group);
    this.parent = null;
  }

  _relayout() {
    const step = this.options.height + this.options.gap;
    this.items.forEach((item, index) => {
      item.object.position.set(0, index ? -index * step : 0, 0);
    });
  }

  _buildPanel(title, body, tone) {
    const { width, height } = this.options;
    const toneHex = TONE_COLORS[tone];
    const group = new THREE.Group();
    group.name = "VEIO_NOTIFICATION";

    const backdropGeometry = new THREE.PlaneGeometry(width, height);
    const backdropMaterial = new THREE.MeshBasicMaterial({
      color: 0x06131f,
      transparent: true,
      opacity: 0.74,
      depthWrite: false,
    });
    const backdrop = new THREE.Mesh(backdropGeometry, backdropMaterial);
    backdrop.name = "notification-backdrop";

    // RTL layout: the accent bar sits on the right edge of the panel.
    const edgeGeometry = new THREE.PlaneGeometry(0.006, height * 0.7);
    const edgeMaterial = new THREE.MeshBasicMaterial({
      color: toneHex,
      transparent: true,
      opacity: 0.9,
      depthWrite: false,
    });
    const edge = new THREE.Mesh(edgeGeometry, edgeMaterial);
    edge.name = "notification-edge";
    edge.position.x = width / 2 - 0.008;

    group.add(backdrop, edge);
    const geometries = [backdropGeometry, edgeGeometry];
    const materials = [backdropMaterial, edgeMaterial];

    const texture = (this.options.createTexture || createDefaultPanelTexture)(title, body, toneHex);
    if (texture) {
      const textGeometry = new THREE.PlaneGeometry(width * 0.96, height * 0.9);
      const textMaterial = new THREE.MeshBasicMaterial({ map: texture, transparent: true, depthWrite: false });
      const textPlane = new THREE.Mesh(textGeometry, textMaterial);
      textPlane.name = "notification-text";
      textPlane.position.z = 0.0012;
      group.add(textPlane);
      geometries.push(textGeometry);
      materials.push(textMaterial);
    }

    group.userData.veioGeometries = geometries;
    group.userData.veioMaterials = materials;
    return group;
  }

  _disposeItem(item) {
    const object = item.object;
    object.parent?.remove(object);
    for (const geometry of object.userData.veioGeometries || []) geometry.dispose?.();
    for (const material of object.userData.veioMaterials || []) {
      material.map?.dispose?.();
      material.dispose?.();
    }
  }
}
