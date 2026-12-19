# Atelier compatibility check · 18 December 2026

Scope: Atelier's current source with the interaction-continuity changes.
These are controlled contract and fixture checks, not a live Marvel Rivals
test. No upstream tools were upgraded and no game files were changed.

| Upstream | What was checked | Decision |
| --- | --- | --- |
| [Project Galacta 1.7.1](https://github.com/0xSaturno/ProjectGalacta/releases/tag/v1.7.1) | The [official notes](https://projectgalacta.dev/technical/changelog/) describe alternate-form Hero Gallery fixes and default-costume VFX inheritance. Tagged author docs retain the existing schema. All 91 export/setup/VFX fixture tests passed. A synthetic Magik export preserved the alternate-form ID and repeated skin ID; an explicitly supplied optional Lobby reference round-tripped separately. | No schema migration. The supported stock export remains Gameplay-only; this check did not enable Lobby export in that flow. Verify alternate-form display and costume-specific VFX precedence in Hero Gallery before claiming runtime compatibility. |
| [retoc v0.1.5](https://github.com/trumank/retoc/releases/tag/v0.1.5) and [retoc-rivals 4.3.0](https://github.com/natimerry/repak-rivals/releases/tag/v4.3.0) | Atelier uses the Rivals fork, not the upstream standalone release. The actual Linux 4.3.0 asset and extracted binary matched the [lock](../../toolchain/tools.lock.json); the native CLI contract probe and synthetic repair and packaging tests passed (59 passed, 2 skipped). | Keep the pinned fork and the separate patched Windows IoStore helper. Windows native and real cooked-asset round trips were not tested. |
| [CUE4Parse 1.2.2.202612](https://github.com/FabianFG/CUE4Parse/releases/tag/1.2.2.202612) | Upstream release commit matches Atelier's native source lock. Retain its local glTF compatibility changes. 49 unencrypted synthetic checks covered bone weights, texture decode/mips/cubes, mapping and texture-export tails. | No version change indicated. The native binary and real game assets were not tested. |

For the next upstream update, repeat the smallest relevant fixture first.
For the Galacta runtime check, use an existing alternate-form export with
separate Gameplay and Lobby meshes: verify Hero Gallery shown form, its
costume-specific VFX override, and unchanged export paths. For a future retoc
or CUE4Parse pin change, verify the exact platform binary and compare
unchanged and edited outputs separately before replacing a known-good pin.
