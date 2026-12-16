# LUNA Avatar Runtime

This folder contains LUNA's local animated avatar host and the optional offline TalkingHead/MotionEngine 3D viewer.

## Runtime behavior

- The Qt avatar is the always-available fallback. It uses the LUNA behavior engine for state-aware breathing, blinking, gaze, expressions, gestures and approximate text-driven speech motion.
- The 3D viewer is optional and lazy. The app uses it only when the local page is built and QtWebEngine/WebGL are available; otherwise it stays on the animated Qt avatar.
- The 3D page runs from local files with remote access disabled. It uses pinned MIT TalkingHead and MotionEngine sources plus Three.js.
- The shipped model is the licensed Rocketbox technical baseline, not the final approved LUNA artistic identity. Aria is intentionally not included because its upstream license is unresolved.
- Users may load a compatible local GLB up to 10 MiB through the WebEngine page. The selected model is not uploaded or persisted.

## Build the optional 3D viewer

Requirements: Node.js 22+, npm, and a working WebGL-capable QtWebEngine installation.

From PowerShell:

```powershell
cd products/luna-desktop/luna_avatar3d
npm ci --no-audit --no-fund
npm run build
```

The first build downloads the pinned MIT Rocketbox model, verifies its immutable source and GLB contract, then embeds it in the local viewer. This is a one-time build-time download; the running desktop app does not fetch models or scripts from the internet. The generated `assets/LUNA.glb` and `dist/` output are local build artifacts and should not be committed.

To validate a user-owned final model without changing it:

```powershell
npm run prepare:model
node scripts/validate-luna-final-model.mjs "C:\\path\\to\\LUNA_FINAL.glb"
```

A generic GLB is not automatically a production avatar. The strict contract checks the humanoid rig, face mesh, 52 ARKit channels, 15 visemes, embedded resources and real vertex deformation.

## Python components

`luna_avatar/` contains:
- renderer-independent behavior engine and FACS catalogs;
- Qt animated fallback visual;
- TalkingHead host with local-only WebEngine policy and fallback;
- runtime activity bridge, identity registry and low-resource performance profiles.

The current desktop integration selects the balanced 8 GB profile (60 ms behavior tick, 45 FPS 3D cap). Actual FPS/RAM and Arabic lip-sync quality still require measurement on the target Windows laptop.

## Tests

- Python: `py -m pytest tests/test_luna_avatar_port.py -q`
- Viewer: `npm test`

These commands are added as test entry points; they have not been run in this work session.
