# Synthetic MCP texture fixture

The template is an original 8×8 opaque BGRA8 gradient texture with one inline mip. It was authored from scratch using UAssetAPI's programmatic package writer from the UAssetToolRivals revision pinned by Atelier. The pixel bytes are generated as B = 40 + 10 × row, G = 20 + 20 × column, R = 200, A = 255. The checked-in JSON is the input to UAssetTool's `from_json` in the smoke check. The check makes two named packages and builds a synthetic source IoStore before the adapter starts.

The material template is an original `MaterialInstanceConstant` with two linear RGBA vector values and a scalar authored in its own package. It was authored through the same programmatic writer. The smoke test creates a second material with an identical basename under another indexed folder and gives it a different scalar to distinguish the two. The approved original stays distinct from any project material edit and produces a display swatch only for the vector with RGB in range.

The synthetic `global.utoc` and `global.ucas` hold one uncompressed ScriptObjects chunk written by UAssetToolRivals' IoStore writer. Its name batch lists `/Script/Engine`, `Texture2D` and `MaterialInstanceConstant`. The records use the native script-import hashes with Engine as the outer of both classes. The fixture contains no game data. It supplies the names for original extraction and package readback.

Run the [MCP smoke](../../mcp_texture_smoke.py) with `--tools` and a verified Atelier toolchain to rebuild the source packets, inspect authored material values and check the selected cooked texture's recovered pixels.
