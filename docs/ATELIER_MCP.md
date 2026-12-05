# Local texture editing with MCP

This source-only adapter serves four tools over local stdio. It reads the exact, operator-approved texture paths from the Atelier asset index. A preview is a PNG texture bake from the original. Saved edits are project PNGs with Atelier's recolour recipe. The package builder produces cooked texture IoStore files in the scratch export directory.

## Set up an isolated instance

1. Use the same revision for this guide and the source checkout. Set up its Python environment using [Development](DEVELOPMENT.md#recreate-the-environment) or the [Linux guide](LINUX.md#run-from-source). In that virtual environment install `python -m pip install -r requirements-mcp.txt`.
2. Run the following from the checkout with a fresh absolute scratch path. Substitute your own path and the exact, case-sensitive texture asset paths confirmed in Library. Repeat `--asset` to approve each path. Use Atelier's indexed path without an extension or `/Game/Marvel/` prefix. Leave `--paks` out only for deliberately prepared fixtures.

   Bash:

   ```bash
   export ATELIER_DATA_DIR='/absolute/path/to/new-atelier-mcp-data'
   python -m atelier.mcp_stdio init --project 'Texture Lab' \
     --asset UI/Textures/img_empty \
     --paks '/absolute/path/to/source/Paks'
   ```

   PowerShell:

   ```powershell
   $env:ATELIER_DATA_DIR = 'D:\AtelierDev\local-mcp'
   python -m atelier.mcp_stdio init --project 'Texture Lab' --asset UI/Textures/img_empty --paks 'D:\Game\Marvel\Content\Paks'
   ```

3. For real asset extraction and export, install the [pinned native tools](../toolchain/README.md) with `python scripts/toolchain.py install --dest <absolute-scratch-dir>/Tools` and run `python scripts/toolchain.py verify --dest <absolute-scratch-dir>/Tools`. Use an authorised source Paks directory for reads. Obtain the matching AES key and mapping through the [first-run guide](USER_GUIDE.md#first-run-setup) using a separate setup instance if needed. Put the permitted mapping into `Tools/Mappings` under the scratch root and add `aes_key` to the scratch `mr_config.json` locally when required. Preserve the `paks` value created by init. Keep this directory, the mapping and settings private. Do not point a desktop session at the MCP instance or copy a desktop config into it.
4. Start one Codex invocation with session-scoped config. The child needs the checkout as its working directory and the scratch path in its environment. Use absolute paths and replace the examples. In TOML use forward slashes for Windows paths or escape backslashes. The following syntax is shown for Bash:

   ```bash
   codex \
     -c 'mcp_servers.atelier_textures.command="/absolute/checkout/.venv/bin/python"' \
     -c 'mcp_servers.atelier_textures.args=["-m","atelier.mcp_stdio","serve"]' \
     -c 'mcp_servers.atelier_textures.cwd="/absolute/checkout"' \
     -c 'mcp_servers.atelier_textures.env.ATELIER_DATA_DIR="/absolute/path/to/new-atelier-mcp-data"' \
     -c 'mcp_servers.atelier_textures.tool_timeout_sec=300'
   ```

   Use `.venv/Scripts/python.exe` on Windows. Each Codex invocation supplies these settings explicitly. The stdio server validates the marker and project before loading Atelier. Successful saves survive a restart. Preview identities are held for the current process and a maximum of 24 outstanding previews.

## Run the task

| Tool | Required arguments | Evidence and next action |
| --- | --- | --- |
| `find_texture` | `project`, `asset` | Exact path and texture kind, saved state and hand-edit flag. Use the exact project name from init. |
| `preview_texture_recolour` | `project`, `asset`, `colour` (`#RRGGBB`), `mode` (`multiply`, `screen`, `overlay`, `soft_light`, `hue`, `color`), `strength` (0–1) | Inspect the PNG image content and note its `preview_id`. It leaves the project unchanged. |
| `save_texture_recolour` | `project`, `asset`, `preview_id` | Explicitly saves the reviewed bake. A hand-edited PNG requires separate approval and `replace_hand_edit: true` for that same preview. If the original or edit changed after preview, make a fresh preview. |
| `export_texture_mod` | `project`, `selected_assets` (1–32 distinct saved exact paths), `name` (letters, digits, `_`, `-`) | Returns selected paths, actual applied/skipped details and the cooked artifacts with file sizes and SHA-256. Reuse requires a new output name. |

The export directory is `assets/exported/<name>` under the instance. Keep the `.pak`, `.utoc` and `.ucas` together. A mixed build may report skips, which require review before sharing. Existing names are reserved case-insensitively. This adapter does no install, desktop-project fallback, project ZIP export or patch-baseline recording. For a material, colour regions, tone curve, HDR, mesh, audio, remote operation or a rendered-model preview, consult the [workflow map](ATELIER_AGENT_WORKFLOW.md) for supported runners.

## Proof and limits

Run `python tests/mcp_texture_smoke.py` from the source environment for SDK stdio initialize, list, invalid arguments and isolation checks. For the complete round trip run `python tests/mcp_texture_smoke.py --tools <verified-Tools-directory> --report-dir <new-report-directory>`. The native runner builds from the [synthetic 8×8 fixture](../tests/fixtures/mcp/README.md), previews and saves two edits, exports one, verifies the other is absent from the cooked IoStore inventory, and decodes the exported pixels. It writes the receipt, preview, readback and server log under the specified report directory. Omit the report option to use temporary storage.

The [native game-source smoke](../tests/native_smoke.py) is a separate Windows-oriented round trip with configured game source files. Record the client, tool version, fixture provenance, package format and evidence. SDK protocol, Codex configuration parsing, Codex tool calls, packaged desktop behaviour and live-game checks each provide different evidence.
