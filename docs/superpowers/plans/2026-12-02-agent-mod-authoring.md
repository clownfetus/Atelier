# Agent mod authoring implementation plan

**Goal.** From one prompt in a local MCP client, make a costume recolour that the user can open in Atelier and export as a Marvel Rivals mod.

**First prompt.** “Make the red panels on default Spider-Man orange (#FF6A00) and the blue panels emerald (#18D858). Keep the black webbing and white goggles. Export the mod and show me what changed.”

**User deliverables.** An ordinary named Atelier project, labelled before/after texture previews, a list of the affected suit surfaces and the local paths to the three exported files. Surface names and asset IDs come from the installed game. An agent should be able to repeat the workflow on another supported costume without code changes.

**Architecture.** The MCP host starts a small Python process over stdio. That process calls the user's already-running Atelier instance over loopback HTTP. Atelier remains the sole owner of project writes, native tools, job state and exports. The host supplies the model. Keep the adapter's Python client independent of MCP so a future JSON CLI can call it too. [MCP server guide](https://modelcontextprotocol.io/docs/develop/build-server)

**Baseline.** Based on Atelier `8637c46`. The user-facing specification for the first mod is the [first recolour tutorial](../../tutorials/first-recolour.md). The native [texture round-trip test](../../../tests/native_smoke.py) is the starting point for export verification.

## Scope and estimates

| Delivery | What the user can do | Rough engineering effort |
| --- | --- | --- |
| Source prototype | In a configured dev environment, recolour one known base-colour texture through MCP and export it. | 1–2 days |
| Usable source MVP | Start from a costume name, discover its surfaces, author the complete recolour, inspect previews and receive a checked export. | 3–6 additional days |
| Packaged Windows support | Connect an MCP host to an installed Atelier using a shipped helper and a documented configuration. | 1–3 additional days |

These estimates assume one engineer, access to indexed game data and working native texture tools. Costume and material identification is the largest uncertainty. A whole-model screenshot, game installation, original mesh authoring and Linux release packaging are follow-ups with their own acceptance tests.

## Proposed MCP tools

Names below define the initial public contract. `project` is an explicit project name and `game_rel` is Atelier's canonical asset path. Put stable fields in structured results and return previews as labelled MCP image content so the agent can inspect them. [MCP tool results](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)

| Tool | Inputs | Result |
| --- | --- | --- |
| `atelier_status` | None | Product, API revision, readiness and action to take if setup or indexing is incomplete. |
| `create_project` | `name` | New project name. Existing-name conflicts are explicit. The desktop keeps its current selection. |
| `find_costume` | `query` | Candidates with hero, costume name, skin ID, indexed availability and ambiguity or indexing status. |
| `inspect_costume` | `project, skin_id` | Mesh and slot → material → base-colour texture, with full IDs, shared users within the inspected costume, and unresolved bindings. |
| `inspect_texture` | `project, game_rel` | Original thumbnail, detected source colours, edit state and eligibility for region recolouring. |
| `preview_recolour` | `project, game_rel, regions` | Labelled original and proposed PNGs, plus a revision identifying the previewed inputs. |
| `apply_recolour` | `project, game_rel, regions, revision` | Saved texture, recipe and saved revision, or a specific stale-preview or conflicting-edit result. |
| `export_mod` | `project, mod_name, textures[{game_rel, saved_revision}]` | Export-only job ID for the exact saved edits. |
| `get_export` | `project, job_id?` | Job state and progress, then verified package coverage and artifact paths. With no ID, list recent exports for that project so a disconnected client can resume. |

## Implementation milestones

### 1. Prove one real edit through MCP

- [ ] Add the optional adapter in `agent/pyproject.toml` and `agent/src/atelier_mcp/{client,server}.py`. Use the official Python MCP SDK and pin the version exercised by the protocol test. Register operations individually. The HTTP client uses `127.0.0.1`, reads `ATELIER_PORT` (default `8767`), disables redirects and writes diagnostics to stderr.
- [ ] Extend `/api/app_info` in `atelier/web/routes.py` with product identity and agent API revision. Derive readiness from selected prerequisite/index fields. Keep game keys and setup values out of tool output. Return actionable messages for a stopped app, older backend or missing game data.
- [ ] Add optional `activate: false` to project creation, preserving the existing desktop default. Pin each project operation to its URL-encoded `X-Atelier-Project`. Use the running app's normal locks and busy responses. Keep existing projects editable in the desktop while the agent works in its named project.
- [ ] Wire a known game-relative path through the existing detect, preview and save routes and the background export route. Treat this first build as provisional until milestone 4 establishes package coverage.
- [ ] **Pass when** a real stdio client can initialise, list tools, create project B while project A stays selected, change one known texture in B, and retrieve its exported files after a terminal job result. Add adapter transport tests under `agent/tests/` and backend project-isolation tests under `tests/`. Include an incompatible server and a project name with spaces or accents.

### 2. Resolve a costume name to editable surfaces

- [ ] Build `find_costume` on Atelier's grouped search and catalogue in `atelier/search.py` and `atelier/web/routes.py`. Use exact IDs after selection. Return candidate names when a query matches multiple costumes and an indexing state when results are incomplete.
- [ ] Add a read-only costume inspection operation in `atelier/web/routes_viewport.py`. Use `atelier/handlers/meshstudio.py` to enumerate the actual cooked slots or native material layout, then reuse the viewport's material and texture-role resolution. Today the binding route expects the renderer to supply a slot list, so passing a mesh path alone is insufficient.
- [ ] Emit full mesh, material and texture paths. Group shared textures once for editing and show every known surface they affect in this costume. Allow unresolved slots in the response. If a requested surface or chroma cannot be resolved uniquely, return the choices or the missing evidence before editing.
- [ ] **Pass when** the tutorial query identifies skin `1036001` and exposes Body, Head, Equip and Equip 02. Cover duplicate names, a shared diffuse, a meshless variant and an unavailable base-colour map. A second costume fixture must resolve through the same code without Spider-Man-specific IDs. [Binding implementation](../../../atelier/handlers/meshstudio.py)

### 3. Make the reviewed edit reproducible

- [ ] Use the existing `texture_recolour.recipe` and region renderer for both preview and save. Each region carries `source`, `colour`, `mode`, `strength` and `tolerance`. For the tutorial use hue blending and tolerance `0.35`. Send only the source colours present on each surface.
- [ ] Bind the preview revision to the project, texture, source, current edit state and normalised recipe. Recheck it inside the backend's project write scope before saving. A retry of an already-saved identical edit should return that saved state. Preserve hand-painted edits and flag competing inputs such as an authored DDS that would take precedence at export.
- [ ] Apply once per unique texture and report individual outcomes. If a later texture fails, the agent can show which edits were saved, refresh that texture's preview and resume. The agent supplies the complete intended texture list to export only after all requested surfaces are accounted for.
- [ ] **Pass when** preview leaves project edits untouched, the approved bake reproduces it at matching resolution, repeating the apply leaves the same pixels, and changing the recipe, project or texture after preview yields an actionable result. Check protected neutrals and a hand-edited texture. [Recolour routes](../../../atelier/web/routes_viewport.py) · [Existing blend tests](../../../tests/test_texture_recolour.py)

### 4. Prove the mod contains what the agent promised

- [ ] Keep export on the normal background job path in `atelier/web/routes.py`. Check the saved revisions inside the worker's project scope before staging. Set export-only in the adapter and make the backend reject a colliding output name for agent exports under the publication lock. Preserve the desktop replacement workflow. A timed-out submission should lead the adapter to look up recent project jobs before retrying.
- [ ] Add structured texture staging outcomes with full `game_rel` values in `atelier/handlers/texture.py` alongside the existing display strings. Carry them through the job result. Those strings currently use basenames and two different packages can share one.
- [ ] Check the freshly built trio and inspect its container indexes while the build still owns the files. Reuse the mount-aware index reading in `atelier/install_conflicts.py` and expected path conversion in `atelier/paths.py`. A verified result requires a succeeded job, three readable companion files, every requested texture staged and present, and zero skipped requested edits. Return requested, present, missing, skipped and artifact paths. Preserve the backend's job state separately from the coverage result.
- [ ] Add `tests/native_agent_recolour.py` using the isolated-data pattern in `tests/native_smoke.py`. Drive the actual MCP process, unpack the produced bundle and decode the four expected textures. Compare changed panel samples with the expected baked PNGs using codec-appropriate tolerances. Check protected neutral samples against the originals. Exercise a skipped texture, duplicate basenames, a busy build, a disconnected client and a same-name export from a second project in focused tests.
- [ ] **Pass when** the exact first prompt works in an MCP host from a fresh project, an artist can reopen that project in Model Studio, the read-back passes, and the summary includes previews, affected surfaces and the three artifact paths. Record in-game appearance only after a separate game check.

**Verification commands to deliver.** With the optional adapter installed in the test environment, run `python -m unittest discover -s agent/tests` for the protocol contracts. Run `python -m unittest discover -s tests -p "test_agent_*.py"` for backend regressions. For native acceptance, start Atelier with an isolated, configured development data directory and run `python tests/native_agent_recolour.py --port 8767` against it. The deterministic smoke should exit successfully only after validating the on-disk trio. Run the natural-language prompt separately in a real host to catch tool descriptions that lead the agent to choose the wrong action.

### 5. Ship the connection

- [ ] After the source MVP passes, package the adapter as a separate stdio-capable helper alongside the windowed desktop executable. Include it in the Windows installer and updater. Add host configuration with executable and arguments supplied separately, an explicit port option, and a troubleshooting example to `docs/DEVELOPMENT.md` and the user guide.
- [ ] **Pass when** a clean Windows installation with spaces in its install path and no Python on PATH completes the same prompt in a real MCP host. Repeat the handshake after an Atelier update. Publish Linux support once its packaged helper passes the equivalent test.

## After recolours

Prioritise **replacement artwork** next. Reuse target discovery and export verification, accept a supplied image and verify the pixels survive packaging. Then add **material parameter and effect edits** using existing preview/apply workflows and per-parameter read-back. Add **mesh edits** as a separate milestone with Blender import, material-slot, skeleton and LOD checks. A full-costume Model Studio capture would benefit all three stages by letting the agent review placement, seams and shared surfaces.
