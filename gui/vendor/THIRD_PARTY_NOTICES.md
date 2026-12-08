# Bundled frontend dependencies

These local dependencies are included in the source tree and in desktop builds
through `Atelier.spec`'s `gui` data directory. Preserve the linked license files
when redistributing them.

| Local files | Version or source snapshot | Source | License |
| --- | --- | --- | --- |
| `three/three.core.min.js`, `three/three.module.min.js`, `three/jsm/` | Three.js r185 / 0.185.0 (revision declared by the bundled core) | [three.js r185](https://github.com/mrdoob/three.js/tree/r185) | [MIT](three/LICENSE) |
| `three/jsm/loaders/KTX2Loader.js` and its local imports | Three.js r185 dependency snapshot | [Sources and SHA-256 hashes](three/jsm/libs/KTX2_SOURCES.md) | [Three.js MIT](three/LICENSE), [ktx-parse MIT](three/jsm/libs/ktx-parse.LICENSE), [zstddec MIT and Zstandard BSD-3-Clause](three/jsm/libs/zstddec.LICENSE) |
| `meshoptimizer/meshopt_decoder.mjs` | meshoptimizer 1.3 | [Pinned upstream module](https://github.com/zeux/meshoptimizer/blob/f0a684f11ead064e176775c9b796f82a55910e92/js/meshopt_decoder.mjs) | [MIT](meshoptimizer/LICENSE.md) |
| `tanstack-virtual/virtual-core.js` | @tanstack/virtual-core 3.19.13 | [Package and bundling details](tanstack-virtual/README.md) | [MIT](tanstack-virtual/LICENSE) |
| `gltf-validator/gltf_validator.dart.js` | Khronos glTF Validator 2.0.0-dev.3.10 | [Package and checksum](gltf-validator/README.md) | [Apache 2.0](gltf-validator/LICENSE), [upstream notices](gltf-validator/NOTICES) |
| `inter/InterVariable.woff2` | Inter v4.1 variable font (Inter and Inter Display), downloaded 2026-11-07 | [Source and SHA-256](inter/README.md) | [SIL Open Font License 1.1](inter/OFL.txt) |
| `fragment-mono/FragmentMono-Latin.woff2` | Latin subset from the identity sheet v1.0, copied 2026-10-28 | [Source and SHA-256](fragment-mono/README.md) | [SIL Open Font License 1.1](fragment-mono/OFL.txt) |
| `material-symbols/symbols.js` | Material Symbols Sharp paths from commit `49d4db35df873165d6bd6ba09b063c7dafbac2f4` | [Per-symbol source URLs and hashes](material-symbols/sources.json) | [Apache 2.0](material-symbols/LICENSE) |

Atelier's adapter preserves existing icon aliases while using the Material Symbols
paths. Adapted animation artwork and its provenance are documented separately in
the [motion inventory](../motion/README.md).

## Adapted colour editing logic

Atelier's batch RGB intensity option and Widget Blueprint colour discovery adapt
parts of Rivals VFX Editor by Saturn at revision `dd77e123f11f7c6a147eaad9b6b157b8e78fa1a1`.
See [colour transforms](https://github.com/0xSaturno/rivals-vfx-editor/blob/dd77e123f11f7c6a147eaad9b6b157b8e78fa1a1/RVFXE/src/utils/color.ts),
[property discovery](https://github.com/0xSaturno/rivals-vfx-editor/blob/dd77e123f11f7c6a147eaad9b6b157b8e78fa1a1/RVFXE/src/services/colorParser.ts)
and the [MIT licence](rivals-vfx-editor/LICENSE).
