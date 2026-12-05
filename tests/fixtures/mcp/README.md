# Synthetic MCP texture fixture

The template is an original 8×8 opaque BGRA8 gradient texture with one inline mip. It was authored from scratch using UAssetAPI's programmatic package writer from the UAssetToolRivals revision pinned by Atelier. The pixel bytes are generated as B = 40 + 10 × row, G = 20 + 20 × column, R = 200, A = 255. The checked-in JSON is the input to UAssetTool's `from_json` in the smoke check. The check makes two named packages and builds a synthetic source IoStore before the adapter starts.

The synthetic `global.utoc` and `global.ucas` hold a single uncompressed ScriptObjects chunk written by UAssetToolRivals' IoStore writer. Its name batch lists `/Script/Engine` and `Texture2D`. The two records use the native script-import hash for the corresponding paths, with Engine as Texture2D's outer. There is no game data in these files. They give the native unpacker the same two class names for source extraction and package readback. The generated mod carries only the selected texture, and the separate fixture global container is reused for readback.

Run the [MCP smoke](../../mcp_texture_smoke.py) with its `--tools` option and a verified Atelier toolchain to rebuild the source and mod and check the recovered pixels.
