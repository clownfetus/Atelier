# Local texture editing and material inspection with MCP

This source-only adapter serves local stdio tools for exact, operator-approved assets from the Atelier index. Texture preview returns a PNG bake from the original. Saved edits are project PNGs with Atelier's recolour recipe, and export builds cooked texture IoStore files in scratch. Material inspection reads authored values from the original cooked instance and leaves the project untouched.

## Set up an isolated instance

You can find this guide in **Settings → Export & tools → Agent connection (MCP)**
or by searching for **MCP** in the **Ctrl+K** command palette. Expand **Set up agent connection** to check the source interpreter and optional SDK, enter a new working folder, choose exact asset paths, and copy the setup command and Codex TOML. Nothing is executed or saved by the wizard. Run the setup command yourself, finish the native prerequisites below, and only then add the reviewed config to the client. Installed builds show the guide but cannot host MCP. If you already used the wizard's setup command, do not initialise the same folder again.

1. Use the same revision for this guide and the source checkout. Set up its Python environment using [Development](DEVELOPMENT.md#recreate-the-environment) or the [Linux guide](LINUX.md#run-from-source). In that virtual environment install `python -m pip install -r requirements-mcp.txt`.
2. Run the following from the checkout with a fresh absolute scratch path. Wherever a tool takes an asset, pass the case-sensitive Atelier index path confirmed in Library, including folders, such as `UI/Materials/MI_Example`. Supply it without the file extension or `/Game/Marvel/` prefix. The adapter has no basename lookup, display-name search or filesystem path input. Repeat `--asset` for texture editing and `--material` for read-only material inspection. A material-only instance uses `--material` without `--asset`. Leave `--paks` out only for deliberately prepared fixtures.

   Bash:

   ```bash
   export ATELIER_DATA_DIR='/absolute/path/to/new-atelier-mcp-data'
   python -m atelier.mcp_stdio init --project 'Texture Lab' \
     --asset UI/Textures/img_empty \
     --material UI/Materials/MI_Example \
     --paks '/absolute/path/to/source/Paks'
   ```

   PowerShell:

   ```powershell
   $env:ATELIER_DATA_DIR = 'D:\AtelierDev\local-mcp'
   python -m atelier.mcp_stdio init --project 'Texture Lab' --asset UI/Textures/img_empty --material UI/Materials/MI_Example --paks 'D:\Game\Marvel\Content\Paks'
   ```

3. For real asset extraction, inspection or export, install the [pinned native tools](../toolchain/README.md) with `python scripts/toolchain.py install --dest <absolute-scratch-dir>/Tools` and run `python scripts/toolchain.py verify --dest <absolute-scratch-dir>/Tools`. The Windows UAssetTool source build used the .NET 8 SDK. For the full toolchain, follow the [build prerequisites](DEVELOPMENT.md#recreate-the-environment). Use an authorised source Paks directory for reads. Obtain the matching AES key and mapping through the [first-run guide](USER_GUIDE.md#first-run-setup) using a separate setup instance if needed. Put the permitted mapping into `Tools/Mappings` under the scratch root and add `aes_key` to the scratch `mr_config.json` locally when required. Preserve the `paks` value created by init. Keep this directory, the mapping and settings private. Do not point a desktop session at the MCP instance or copy a desktop config into it.
## Connect a local MCP client

Use the following settings in a client that can launch a **local stdio** subprocess on the host with the source checkout. Match the field names to the client's own configuration; formats vary. No HTTP or remote endpoint is provided. Use the desktop workflow if the client cannot run the local process.

| Setting | Value |
| --- | --- |
| Transport | stdio |
| Command | Absolute path to the source environment's Python interpreter |
| Arguments | `-m`, `atelier.mcp_stdio`, `serve` (three separate arguments) |
| Working directory | Absolute path to the matching source checkout |
| Environment for this subprocess | `ATELIER_DATA_DIR`: absolute path to the separately initialised scratch workspace |
| Tool timeout | 300 seconds if supported |

Discover the tool list with the client's normal MCP interface. Check one approved path using `find_texture` or `inspect_material` for the selected asset type. Treat discovery, an actual tool result, and a model-driven client turn as separate evidence.

### Codex example

   For one Codex session, use the scoped command below. In TOML use forward slashes for Windows paths or escape backslashes. Bash:

   ```bash
   codex \
     -c 'mcp_servers.atelier_textures.command="/absolute/checkout/.venv/bin/python"' \
     -c 'mcp_servers.atelier_textures.args=["-m","atelier.mcp_stdio","serve"]' \
     -c 'mcp_servers.atelier_textures.cwd="/absolute/checkout"' \
     -c 'mcp_servers.atelier_textures.env.ATELIER_DATA_DIR="/absolute/path/to/new-atelier-mcp-data"' \
     -c 'mcp_servers.atelier_textures.tool_timeout_sec=300'
   ```

   For PowerShell 7, the same invocation uses forward slashes inside the TOML paths:

   ```powershell
   codex `
     -c 'mcp_servers.atelier_textures.command="D:/AtelierSource/.venv/Scripts/python.exe"' `
     -c 'mcp_servers.atelier_textures.args=["-m","atelier.mcp_stdio","serve"]' `
     -c 'mcp_servers.atelier_textures.cwd="D:/AtelierSource"' `
     -c 'mcp_servers.atelier_textures.env.ATELIER_DATA_DIR="D:/AtelierDev/local-mcp"' `
     -c 'mcp_servers.atelier_textures.tool_timeout_sec=300'
   ```

   To inspect how Codex reads these overrides, run `codex mcp get atelier_textures --json` with the same `-c` arguments. Confirm the interpreter, checkout and scratch directory. To verify the client workflow, have Codex call the tools and record the actual responses.

## Run the task

| Tool | Required arguments | Evidence and next action |
| --- | --- | --- |
| `find_texture` | `project`, `asset` | Exact path and texture kind, saved state and hand-edit flag. Use the exact project name from init. |
| `preview_texture_recolour` | `project`, `asset`, `colour` (`#RRGGBB`), `mode` (`multiply`, `screen`, `overlay`, `soft_light`, `hue`, `color`), `strength` (0–1) | Inspect the PNG and record its `preview_id`. The preview fits within 1024×1024 and leaves the project unchanged. |
| `save_texture_recolour` | `project`, `asset`, `preview_id` | Saves a full-resolution bake using the reviewed recipe. A hand-edited PNG requires separate approval and `replace_hand_edit: true` for that same preview. If the original or edit changed after preview, make a fresh preview. |
| `export_texture_mod` | `project`, `selected_assets` (1–32 distinct saved exact paths), `name` (1–48 characters, start with an ASCII letter or digit, then use letters, digits, `_` or `-`) | Returns selected paths, actual applied/skipped details and the cooked artifacts with file sizes and SHA-256. Choose a fresh output name for each build. Reserved device names such as `CON` also fail validation. |
| `inspect_material` | `project`, `asset` (exact indexed `MI_` material path approved with `--material`) | Returns the cooked `MaterialInstanceConstant`'s original authored vectors and scalars, index mount and container, and asset-only provenance. |

The texture export directory is `assets/exported/<name>` under the instance. Keep the `.pak`, `.utoc` and `.ucas` together. A build may report skips, which require review before sharing. Existing names are reserved case-insensitively.

Material inspection reports only the supported cooked instance's authored values. Extraction is restricted to the exact mounted entry in the indexed source container and may use the global script metadata to decode it. An unavailable container or missing exact entry returns an error even if a sibling container has the same path. Project replacements and inherited defaults are excluded. Mesh, component and texture-slot bindings remain unverified. The linear RGBA values remain in the response. Display hex is available only for finite values whose RGB channels fit 0–1. The response marks out-of-range RGB values with `swatch_status: out_of_range` and a null display hex, and marks non-finite components as null. Use the [workflow map](ATELIER_AGENT_WORKFLOW.md) for material editing, rendered preview and other desktop workflows.

## Recover a workflow

| What you see | Next step |
| --- | --- |
| The server fails to start | Check the source interpreter and optional SDK, the checkout working directory and the absolute path passed as `ATELIER_DATA_DIR`. Initialise a new empty scratch path if the existing directory is unmarked. If another server owns the configured instance, close that session before retrying. |
| Codex lists the tool but the invocation refuses to call it | Record the Codex version, client mode and actual refusal. A noninteractive `codex exec` run with `approvalPolicy: Never` may refuse a tool call. Use a client session that can present its normal approval flow, or check the SDK fixture independently and record the client check as blocked. |
| The project or exact asset is rejected | Use the project and the paths approved for that operation at init, including exact spelling and case. For a catalogued path that remains missing, check the authorised Paks source and, if required, the matching AES key, mapping and toolchain in scratch. |
| The indexed material container is missing, stale or changed while reading | Restore the expected scratch Paks, allow source updates to finish, and restart the scratch server before retrying. Check the mounted path again if the asset catalogue changed. |
| Material inspection cannot decode the original | Check the pinned native tools and matching mapping in scratch. Retry the exact material path once the original package can be read. Record unavailable values or bindings as unverified. |
| The preview is stale, expired or belongs to another asset | Make and inspect a fresh preview in the current session for the exact asset. Save with the new preview identity. Restarting a session keeps saved edits and clears outstanding preview identities. |
| The tool reports a hand edit | Keep the hand edit unless replacement is explicitly approved for that reviewed texture. If the user approves, send `replace_hand_edit: true` with the same valid preview identity. |
| Export reports a missing edit, skipped asset or an existing name | Recheck the selected saved paths and read the actual receipt before retrying. Keep the existing output, correct the missing edit or build prerequisite, then use a fresh export name. |

## Proof and limits

Run `python tests/mcp_texture_smoke.py` from the source environment for SDK stdio initialize, list, argument validation, material-only opt-in and isolation checks. The Windows **Agent skills and SDK stdio** job in [Checks](../.github/workflows/checks.yml) runs this protocol-only command with a report directory.

For an MCP dependency or transport change, run the protocol fixture twice from the same candidate's source environment. With the SDK pinned to 2.3.0, the default `ClientSession` path negotiates `2025-11-25`; setting `ATELIER_MCP_SMOKE_MODERN=1` selects the SDK `Client` path and requires `2026-07-28`. Use separate report directories for the two runs and record `mcp.protocolVersion` from each `result.json`:

```bash
python tests/mcp_texture_smoke.py --report-dir <legacy-report>
ATELIER_MCP_SMOKE_MODERN=1 python tests/mcp_texture_smoke.py --report-dir <modern-report>
```

PowerShell (use a clean test shell):

```powershell
$env:ATELIER_MCP_SMOKE_MODERN = '0'
python tests/mcp_texture_smoke.py --report-dir '<legacy-report>'
$env:ATELIER_MCP_SMOKE_MODERN = '1'
python tests/mcp_texture_smoke.py --report-dir '<modern-report>'
Remove-Item Env:ATELIER_MCP_SMOKE_MODERN
```

The Windows CI job at this revision runs the default protocol fixture; run the modern path separately unless the candidate's CI explicitly runs it. For a native tool or MCP bridge change, repeat both modes with verified tools and separate native reports.

For the cooked round trip run `python tests/mcp_texture_smoke.py --tools <verified-Tools-directory> --report-dir <new-report-directory>`. The native runner builds from the [synthetic fixture](../tests/fixtures/mcp/README.md). It verifies swatches, project isolation and rejection of missing or stale indexed source containers. It also previews and saves two 8×8 texture edits, exports one, verifies the other is absent from the cooked IoStore inventory, and decodes the exported pixels. It writes the receipt, preview, readback and server logs under the report directory. Omit the report option to use temporary storage.

On Windows at source `e9b6c03dd55304bd1cad24fe0c330f3a932becb8`, direct Codex App Server `mcpServer/tool/call` calls on the synthetic fixture returned original material values, refused an unapproved same-basename material and left project files unchanged during inspection. The texture calls previewed and saved both edits, exported only the selected edit and verified its saved pixels by native cooked readback. The independent Windows SDK native fixture also passed at that SHA. The earlier texture-only check at `2dd3c08cf4574937e1bc4813bc5db48dcc598250` used Codex App Server 0.167.0-alpha.4.1, Python 3.15 and UAssetTool v1.5.8-atelier.1+deb6f32.

Those Windows runs exercised direct calls from an App Server thread. Autonomous model-driven or TUI runs, the packaged desktop app, live game and phone access were unverified by that evidence. Recheck the current candidate before reporting a Windows verdict for it.

The [native game-source smoke](../tests/native_smoke.py) is a separate Windows-oriented round trip with configured game source files. Record the client, tool version, fixture provenance, package format and evidence. SDK protocol, Codex configuration parsing, Codex tool calls, packaged desktop behaviour and live-game checks each provide different evidence.
