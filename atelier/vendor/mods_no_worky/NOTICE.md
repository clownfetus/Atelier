# Texture move data

The source of this catalogue is [Mods No Worky v1.0.0 by 0xSaturno](https://github.com/0xSaturno/mods-no-worky/tree/e371e1fa8bbc694dbb14696b08c23570b4c9a4ab),
licensed under [GPL-3.0](https://github.com/0xSaturno/mods-no-worky/blob/e371e1fa8bbc694dbb14696b08c23570b4c9a4ab/LICENSE).
The unmodified [input table](https://github.com/0xSaturno/mods-no-worky/blob/e371e1fa8bbc694dbb14696b08c23570b4c9a4ab/src/ModFixer.Core/Data/moved-textures.tsv.gz)
has SHA-256 32737a0a664848fc069a2e9f4ba9c2ad5b7c8586bd21fff87e27dbe2415449d1.

Atelier transformed this data on 13 December 2026 using
scripts/import_texture_moves.py and the installed S11.5 game (build 4190311).
Only character texture moves with an unambiguous, verified material parameter
are included. Each old texture maps to the material, slot and replacement texture.
Atelier checks the live material again when repairing a mod. The source and
generated catalogue are distributed under GPL-3.0. See the [repository licence](../../../LICENSE)
or the copy of LICENSE in this directory in a packaged build.
