# Vendored avatar engines

This folder contains the upstream source required by VEIO's selected LUNA full-body avatar path. Keep upstream files under their original package paths; VEIO-specific integration belongs in `modules/avatar3d/src/` and `modules/core/luna_avatar_*.py`.

## Pinned engines

| Component | Upstream pin | License | Purpose |
|---|---|---|---|
| TalkingHead | `met4citizen/TalkingHead@v1.7.0` | MIT | Full-body Three.js/GLB humanoid renderer, bones, facial morph targets, speech hooks |
| MotionEngine | `lhupyn/motion-engine@v2.3.2` | MIT | FACS expressions, face scheduling, Director, head/hand gesture channels, motion calibration |

The exact upstream commit IDs, source paths, Git blob SHAs, local paths and adaptations are recorded in `UPSTREAM_MANIFEST.json`.

## Transferred source and tools

- TalkingHead runtime modules, English/German/Finnish/French/Lithuanian lip-sync modules, AudioWorklet, README and MIT license are under `talkinghead/`.
- MotionEngine runtime, FACS and gesture catalogs, original tests, TypeScript declarations, lint/type/format configs, README and MIT license are under `motion-engine/`.
- The MotionEngine facial/body calibration lab is under `motion-engine/lab/`; it is adapted to load a user-owned local GLB, bind only to `127.0.0.1`, and avoid CDN/remote Draco assets.
- The seven original TalkingHead Blender model-preparation scripts are under `../tools/blender/`.

## Build and verify

From `modules/avatar3d` on Windows with Node.js 22+:

```powershell
npm install --no-audit --no-fund
npm run test:motion
npm run lint:motion
npm run format:check:motion
npm run build
npm run lab:motion
```

The build output `dist/index.html` is bundled into VEIO's Windows package by `VEIO.spec`. PySide6-WebEngine is an optional runtime dependency; the Qt avatar remains as a fallback.

## Model assets intentionally not included

No upstream sample character is redistributed here:

- TalkingHead's `brunette.glb` is documented upstream as CC BY-NC 4.0.
- MotionEngine's `female_1.glb` is documented upstream as CC BY-NC-SA 4.0.
- TalkingHead's raw Mixamo FBX example animations/poses have separate distribution restrictions.

The final LUNA model must be owned by the user or licensed for VEIO distribution. TalkingHead expects a full-body GLB with a compatible Mixamo-style rig and ARKit/Oculus facial morph targets. The calibration lab reads `motion-engine/lab/models/LUNA.glb`; this file is not present yet.

## Why other avatar sources are not vendored here

- `ffunch/vrm-avatar-maker` was reviewed but not copied into this runtime path: its headless pipeline produces VRM 1.0 and uses MPFB2/Blender assets; the current selected TalkingHead renderer requires a tested Mixamo-compatible GLB and Oculus viseme morphs. Combining it without a conversion/compatibility test would create a second disconnected renderer path.
- HeadAudio and other audio-only viseme engines remain optional research candidates. The current TTS playback is owned by Qt, while those engines require a Web Audio stream. They should only be added with an actual audio-routing integration, not as unused files.

Do not modify the upstream vendor code to implement VEIO behavior. Add small adapters around it and update the manifest whenever a pinned upstream file must be adapted.
