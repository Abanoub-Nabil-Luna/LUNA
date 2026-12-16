# LUNA model provenance

## Selected base asset

- Source model: Microsoft Rocketbox Female_Adult_07
- Published conversion: 927tanmay/react-ai-voice-avatar/assets/avatars/ananya.glb
- Pinned source commit: fc1398c2f8ba600c3676a5277684ed4f3e2731d7
- Git blob SHA-1: 41e05337ee06a1b12dc9e76ecce07508ea7fdd1a
- Source size: 4,480,100 bytes (4.27 MiB)
- Geometry: 5,441 vertices, 8,308 triangles, 3 primitives
- Textures: 5 PNG images, approximately 1.65 MB encoded
- Original license: Microsoft Rocketbox MIT License; see MICROSOFT_ROCKETBOX_LICENSE.md

## Verified GLB contents

The pinned source is a GLB 2.0 with one skinned mesh, 82 nodes, and 67 morph
targets per primitive. The target set contains all 52 standard ARKit blendshapes
and all 15 Oculus visemes. The humanoid skin includes the expected body joints,
toes, and eye joints; the Armature root is a root node in the default scene.

TalkingHead v1.7.0 defaults to a root node named Armature and directly looks up
LeftEye and RightEye. The published conversion used the names Bip01, Bip01 LEye,
and Bip01 REye, so VEIO renames only those three glTF node names. Mesh geometry,
skin weights, textures, and morph data are left intact.

## Preparation

From modules/avatar3d, run npm run prepare:model.

The script fetches the file from the immutable source commit, verifies the Git
blob SHA-1 and original byte length, patches the three node names, validates the
skeleton and all 67 facial channels, and stores assets/LUNA.glb locally. The
generated binary is ignored by Git to avoid a large binary transfer through
source-control tooling.

The first preparation needs an internet connection. After the model has been
cached, VEIO tests, builds, calibration, and runtime use the local copy. Vite
inlines this sub-10-MiB model into the packaged renderer, so the running desktop
application does not fetch the model from the internet or read a sibling file URL.

## Scope

This is a technically compatible base/prototype, not a final art-direction
approval for LUNA's appearance. It can be replaced with another properly licensed
GLB that passes the same validation contract. The Rocketbox conversion script is
available in tools/blender/convert-rocketbox.py for preparing other Rocketbox
facial FBX variants.
