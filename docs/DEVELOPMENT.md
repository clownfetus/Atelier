# Local development and reliability checks

Atelier uses Bottle, vanilla JavaScript, Three.js and pywebview. Start with
the [source launch steps](#run-from-source) and the [pinned prerequisites](#recreate-the-environment).
The [documentation index](README.md) points to the owner of each workflow. For interface changes use the [design system](DESIGN_SYSTEM.md) and [North Star acceptance criteria](north-star/README.md). For evidence tied to earlier versions, see [historical verification](#historical-verification).

Run the full browser suite for interface changes. For focused checks,
`tests/browser_smoke.py --glyph-only --report-dir <folder>` covers the assembly
glyph and **Preview motion**. `--glyph-surfaces-only` covers the surrounding
interface motion. `--showcase-only` checks Showcase materials, camera restoration
and audio behaviour using synthetic geometry and a simulated playback clock.
`tests/run_checks.py --suite test_progress_and_foley.py` checks the motion sounds
with Chromium's WAV decoder and silent output, including the two switch directions,
cooldowns and interruptions.

Desktop upgrades retain the existing WebView profile. The launcher uses a URL
derived from the bundled HTML, and both HTML and frontend assets disable HTTP
storage, so an old cached page cannot mix with the new scripts and styles.
`tests/test_frontend_cache.py` checks the HTML, conditional responses and CSS.
On an idle launch with an active project, the Library opens “What’s new”
after an upgrade or offers a newer release when available. Check both in
parallel with startup. Local notes take priority over a simultaneous update.
Setup, project selection and user input leave notices in Menu.
The notes dialog reads the bundled `CHANGELOG.md` offline and
records `changelog_version` in app settings when dismissed. Fresh setup establishes
the initial version without an unread notice. Keep the numbered release section in the
changelog in sync with `version`; `Unreleased` entries never appear in the popup.
Run `tests/browser_smoke.py --updates-only --report-dir <folder>` and
`tests/run_checks.py --suite test_changelog.py` for the upgrade and dismissal checks.
The frozen smoke checks the first native navigation before reloading, and accepts
`--profile-source <old-_webview-directory>` to test an existing profile. Add
`--expected-theme dark` to verify the saved theme, and
`--expect-storage-canary` when that profile was seeded with localStorage key
`atelier.upgrade-canary` set to `preserve-me`. Profiles are copied into isolated
test data; the supplied original is never changed.

## Run from source

Set up [Python and the toolchain](#recreate-the-environment) first. Windows
uses the PowerShell launcher below. For Linux, follow the [Linux source setup](LINUX.md#run-from-source).

```powershell
.\scripts\Start-AtelierDev.ps1                      # browser mode, use the private URL printed on launch
.\scripts\Start-AtelierDev.ps1 -Mode Desktop        # the real pywebview window
```

In browser mode, open the one-time link in the terminal. The link is exchanged for a
session cookie, so reloading the page in that browser works until the server stops.
Desktop mode handles this automatically. Keep the launch link private.

For scripted clients such as Hero Audit or the real-model checks, add `-Automation`
to the browser command (on Linux use `python tests/dev_server.py --automation` with
`ATELIER_DATA_DIR` set). In the client terminal, set `ATELIER_DEV_SESSION` to the
temporary file path printed by that run and pass the matching origin, for example
`--url http://127.0.0.1:8767`. The file grants API access for that run. Keep it out of
reports and source control. The runner removes it on normal shutdown.

The first run builds the native tools into the data folder (default `%USERPROFILE%\AtelierDev\default`,
see [Native tools](#native-tools)). Use one instance per data directory. Both modes support
`-Port`; the default is 8767, so an isolated review can use `-Port 8778` beside an installed
Atelier. Direct executable launches accept the equivalent `ATELIER_PORT` (1–65535). Desktop mode
enables developer tools. The source frontend is served with caching disabled: reload after
JavaScript/CSS changes; restart Python after backend changes.

`ATELIER_DATA_DIR` relocates configuration, projects, caches, exports, logs and the browser
profile; GUI files still load from the checkout. Use a normal local folder **outside AppData**:
sandboxed or packaged terminals can have AppData writes silently redirected. Point Settings at a
**development test-mods folder**, never the game's real mods folder.

## Recreate the environment

| Need | Version | Why |
|---|---|---|
| Python | 3.15, 64-bit | the app (pinned in `requirements*.txt`) |
| .NET SDK | [10.0.404](../global.json) | builds AtelierNative and UAssetTool from source |
| CMake + MSVC, **or** WSL with `build-essential cmake mingw-w64` | any current | the two small C/C++ libraries (CUE4Parse-Natives, libooz) |
| Node.js | LTS | JavaScript regression checks only |
| Microsoft Edge WebView2 | Evergreen | the Windows desktop shell |
| Inno Setup | 6.7.3 (pinned) | installers only; `scripts\bootstrap_windows.ps1` provisions it |

```powershell
py -3.15 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m playwright install chromium
```

`scripts\bootstrap_windows.ps1` does the same plus Inno Setup and the toolchain checks.

## Native tools

Every native tool is listed in [`toolchain/tools.lock.json`](../toolchain/tools.lock.json) with its
source and SHA-256 hashes; none are committed. See [`toolchain/README.md`](../toolchain/README.md).

```powershell
.\.venv\Scripts\python.exe scripts\toolchain.py install --dest Tools   # fetch + build + verify
.\.venv\Scripts\python.exe scripts\toolchain.py verify  --dest Tools   # hashes + command probes
.\.venv\Scripts\python.exe scripts\toolchain.py outdated              # newer upstream releases
```

An older AtelierNative binary can still load the existing labels. Build
`atelier-native` with `scripts/toolchain.py build --only atelier-native` to
enable cooked accessory labels in a source checkout.

Run `python tests/native_morph_check.py Tools/AtelierNative/AtelierNative.exe`
on Windows or omit `.exe` on Linux to check the independent morph reader.
`AtelierNative morph-check` accepts buffers up to 64 MiB with at most 4,096 targets,
65,536 batches and 64 vertices per batch. A target can reference up to one million
vertices. Packed and referenced vertices each have a two-million limit, counting
repeated ranges on each use. The reader checks a 60-second budget while streaming
the report and replaces the destination only after completing at most 256 MiB of JSON.

On first run, select your Marvel Rivals installation. The wizard fetches the
current key and mapping when available. See [first-run setup](USER_GUIDE.md#first-run-setup)
for manual setup and Blender paths.

### Viewer navigation

Use `gui/viewer-rail.js` and `gui/viewer-navigation.css` for the common
right-hand tools. The Studio controller in `gui/viewport-compact.js` routes
the active task to Assembly. Use `open_model_tool` from
`tests/viewer_navigation.py` to reach a control in a browser check. Verify
the first pick after resizing, a second pick, keyboard focus and the camera
after a handoff. Exercise the split and zoom with both texture layers loaded.

The other editors use `AtelierViewerRail.mount` with one controls column
and the shared rules in `gui/editor-navigation.css`. Assign each section
to one or more tools with `data-tool-pane`. The rail owns `data-tool-hidden`.
Keep eligibility, search filters and pending reads independent of this flag.
Use `open_editor_tool` and `open_edit_menu` in workflow tests. Run
`python tests/run_checks.py --suite test_editor_rails.py` and the focused
browser scenarios for the affected editors. Check a narrow window with the
panel open and again after Escape. In asset context menus, test both pointer
activation and Shift+F10 with arrow keys.

### Inspecting a cooked material with Shader Oracle

Use a configured Windows scratch `ATELIER_DATA_DIR` with rebuilt `atelier-native`
and `retoc-shaders` tools plus the pinned `oracle-dxc` files. The private reader
exits after the query. The regular preview reader keeps its existing settings.
See [Inspect a pixel](USER_GUIDE.md#inspect-a-pixel-with-shader-oracle) for the
Model Studio workflow.

```powershell
.\.venv\Scripts\python.exe tests\native_shader_oracle.py --inspect
.\.venv\Scripts\python.exe tests\native_shader_oracle.py
.\.venv\Scripts\python.exe tests\native_shader_oracle.py --asset Characters/1026/1026101/Materials/MI_1026101_Body
.\.venv\Scripts\python.exe tests\native_shader_oracle.py --evaluate
```

`--inspect` shows the material chain, cooked resource metadata and the candidate
maps listed in the owning package. Select exact identifiers from those results
with `--quality`, `--vertex-factory`, `--shader-type`, `--permutation` and, where
present, `--pipeline`. The default fixture selects the SM6 no-lightmap BasePass
pixel shader for the unlimited GPU skin vertex factory and permutation 0 on
`MI_1028500_Weapon_01`. The cooked quality sentinel `Num` is preserved literally.

The material and package must agree on the owner and package ID. The package's
optional list of maps can be empty. When populated it must include the selected
map. In every case the [shader reader](../toolchain/README.md) checks the entire
ordered stage table in the matching Marvel Chunk0 archive. Read the winning
patch first and keep older containers mounted for unchanged shader groups.
The optional depth pass must come from the same map and vertex factory.

`--evaluate` uses the same fixed selector as Model Studio. It reports supported
outputs, sampled resources and parameter names. The reader verifies the Material
buffer layout, texture and sampler bindings, then resolves saved overrides from
child to parent. [Preshader evaluation](../atelier/shader_preshaders.py) supports
direct parameters, swizzles and a bounded set of scalar transforms from the
[UE 5.3 preshader instruction set](https://dev.epicgames.com/documentation/unreal-engine/API/Runtime/Engine/Shader/UE__Shader__EPreshaderOpcode?application_version=5.3).
Unresolved lanes remain unknown. The runtime update set establishes membership.
Before assigning colour banks, the evaluator tests 42 individual RGB lanes
against 14 region and bank combinations plus an undyed control. The resulting
palette represents saved or draft values. Frame-time overrides are unknown.

The [slicer](../atelier/shader_slice.py) walks the live dependencies of each
output independently. It emits WebGL2 arithmetic from a fixed set of operations.
Unrecognised live operations, texture coordinates, resource pairs or view inputs
make that output unavailable. A second UV pair is accepted for a verified
`ShadowColor(UV1)` binding on geometry that supplies it. The eye pass verifies
six bindings and calculates the sample coordinates for each one from the same
head-on view, including displacement and iris scaling. The normal inspection
uses a flat tangent frame. Roughness inspection uses a head-on view while Studio
lighting supplies a camera direction in the mesh tangent frame. The static glow
term excludes rim lighting, exposure and scene effects. The depth mask shows
the verified red-channel input before scene-dependent coverage.

Run the synthetic suites with `tests/run_checks.py` and the `test_shader_*.py`
suite names. For the independent Windows check install Playwright Chromium and
provide LLVM-MinGW clang++ on PATH or with `--compiler`.

```powershell
.\.venv\Scripts\python.exe tests\native_shader_render.py --compiler C:\llvm-mingw\bin\clang++.exe
```

This developer test checks the full pixel programme digest before using Direct3D
12 WARP on a 32×32 triangle. It compares controlled float targets with the CPU
and browser evaluators. It also checks a mirrored second UV set on hair and
dependent eye samples with changes to iris size, refraction and pupil position. If a
patch changes a digest, review the entire fixture signature, resource bindings
and reference conditions before updating the test. The desktop application
never runs this harness or a game's binary shader. Keep shader files, listings,
asset dumps and project data outside the repository.

## Keeping Repatch texture history current

An Unreal `.usmap` describes how to decode properties. Paths can change even when
that schema stays the same. Repatch uses full game texture paths, material instance
paths and texture parameter names. Keep the current mapping for writing and use
older mappings only for reading supported older packages.

- On original game material reads, Atelier records mounted character Texture2D slots
  in `_state/texture-history.sqlite3`. Before saving a newly built, complete game index,
  it checks which observed paths disappeared. Failed builds cannot retire links.
  On repair, the current game material decides where the slot points today.
- The bundled `atelier/texture_bindings.json.gz` covers users without local history.
  Run `python scripts/update_texture_bindings.py` with a clean, configured game and
  native reader before and after content updates to extend it. If a previous game
  is no longer available, use `--previous-cache <old _cache directory>` with a
  matching clean index and original native material previews. Only cached materials
  can be recovered this way. Use `--output <file>` for a separate catalogue.
- [Additional move data](../atelier/vendor/mods_no_worky/NOTICE.md) comes from
  Mods No Worky. Run `python scripts/import_texture_moves.py moved-textures.tsv.gz`
  with the pinned input and a complete game index. This pairs each unambiguous
  character move with one live Texture2D slot, including character VFX. A link
  supported only by this table must still match the verified stock texture at
  repair time. Review the input checksum, build and attribution together on updates.
- Review additions as path and slot metadata only. Never ship caches, keys, material
  values or images. Both forms of history retain earlier names through repeated moves.
  New textures need a catalogue entry or an observed binding before they disappear.

Run `python -m unittest discover -s tests -p "test_folder*.py"`,
`python -m unittest tests.test_texture_repair tests.test_repair_import_scan` and the
`--mod-repair-only` browser smoke. For a native check, use an isolated data directory
and copies of an old texture override, an old material and a current mod. Compare input
hashes and verify the packed inventory and changed slots after unpacking. Check
conflicts and skipped items in the report before any in-game testing.

## Build a release

Successful `Checks` runs for pushes to `main` now queue an automatic patch release.
The release lock combines pending pushes, resolves the latest passing main commit,
and increments the latest published patch version. Every build job uses that exact
commit. A final main-head check skips publication if a newer commit superseded it.
Failed checks, pull requests, fork runs and an already published commit cannot publish.

Known UI surfaces use the focused workflows in `scripts/release_check_scope.py`,
running two isolated browser groups concurrently. Update/startup and workspace/save
coverage remain mandatory. Changes outside the named UI regions, shared styles,
dependencies, build infrastructure or backend code use full browser coverage.
Packaged app, signed update, upgrade and rollback checks still gate publication.

Windows releases reuse a successful main CI backend receipt only when the commit,
run attempt, complete suite list, Python and installed packages match. Tests that
consume the newly generated version/changelog run again. Missing or expired artifacts
fall back to all backend tests. Linux continues to run its platform checks.

For a manual release, run **Release Atelier** in GitHub Actions with the desired
version. `full_browser` forces full coverage; `verify_only` builds and verifies
without creating a tag or release; disabling `publish` leaves a draft. Manual,
tag-triggered and automatic releases share the same serialized release queue.

```powershell
.\BUILD.bat                    # Windows: dist\AtelierSetup.exe
```

On Linux: `.venv/bin/python scripts/build.py --platform linux` (see [LINUX.md](LINUX.md)).
`scripts/build.py` checks the interpreter, installs the toolchain, freezes with
`packaging/Atelier.spec`, stages and audits the tools, and packages. Every step fails the build.

## Automated checks

### Agent skills and SDK stdio

The [Checks workflow](../.github/workflows/checks.yml) runs these checks in
**Agent skills and SDK stdio** on Windows. The job checks out and logs the exact PR
head SHA (or the push SHA on `main`). Install the optional MCP SDK in your source
venv to repeat the protocol fixture locally.

```text
python tests/atelier_agent_skills.py
python tests/atelier_skill_pack.py
python -m pip install -r requirements.txt -r requirements-mcp.txt
python tests/mcp_texture_smoke.py --report-dir mcp-sdk-report
```

Choose a fresh report path on repeat runs. The first script verifies local links,
the three skill packages and the tool names in the workflow map. The second
round-trips both the combined archive and the standalone skill packs. The SDK script
starts a local stdio process over an isolated protocol fixture and records the
result and stderr in the `mcp-sdk-report` artifact. Use the actual run and attempt
when recording [Agent skill maintenance](../.agents/skills/atelier-release-verification/references/release-gates.md#agent-skill-maintenance).

```text
gh run list --repo clownfetus/Atelier --workflow checks.yml --commit <full-sha>
gh api repos/clownfetus/Atelier/actions/runs/<run-id> --jq '{run_attempt,head_sha,status,conclusion,html_url}'
gh run view <run-id> --repo clownfetus/Atelier --json jobs
```

Use the [native fixture runner](ATELIER_MCP.md#proof-and-limits) for cooked package
readback and the [local setup](ATELIER_MCP.md#set-up-an-isolated-instance) for a
Codex client test. Record those results with their platform, client and source SHA.

### Project backups

`atelier/backups.py` is standard library only, so its tests run without the pinned
packages: `python -m unittest tests.test_backups`. `tests/test_backup_routes.py` goes
through the Bottle app. The content store, manifests and limits are described in the
module docstring. Settings live in `<data>/_preferences/settings.json`
(`atelier/kept_settings.py`), which **Reset data** leaves alone; keep `_preferences` out
of `api_reset_data`. An isolated instance (`ATELIER_DATA_DIR`, as `tests/run_checks.py`
and review builds use) defaults its backups to a sibling `<data folder> Backups` folder,
not the real `Documents/Atelier Backups`; `ATELIER_BACKUP_DIR` sets the folder outright.
The export ZIP and backups share one file list, `atelier/project_files.py`.

### Feature switches

Small interface ideas ship switched off in normal Atelier and can be turned on under
**Settings → Behaviour & motion → Try new features**. Add one with `features.register(...)`
in `atelier/features.py` (its docstring has the steps) and check it with
`window.atelierFeature('name')` in the interface. The value is loaded at startup, so a change
applies when Atelier restarts. Choices are kept beside the backup settings in
`<data>/_preferences/settings.json` and survive **Reset data**. Routes: `GET /api/features`,
`POST /api/features {name, enabled}`. Tests: `python -m unittest tests.test_features`.

### Verified material links

`atelier/asset_evidence.py` caches compact installed facts under the configured
data directory. The project overlay and short-lived reviews stay separate.
`atelier/handlers/material_pairing.py` checks the installed actors, section use,
direct package users and exact shader inputs. It supplies the editor, paired
save and **Review mod**. A matching basename grants no write access.

Use [the resolver fixtures](../tests/test_material_pairing.py) for ambiguous
slots, changed inputs, independent edits and expiry. Check [publication
failures and later project changes](../tests/test_asset_final_review.py).
The two material files are published together. Intensity metadata is a
separate step. Keep its warnings and check what was saved before retrying.

With isolated game data and a fresh report directory outside the checkout,
run `python tests/native_material_pairing.py --report-dir <new-report>`.
[The section check](../tests/asset_surface_real_checks.py) uses the source
automation server with a separate empty `Pilot-...` project. See the
[runner map](ATELIER_AGENT_WORKFLOW.md) for its flags. Stop that server
before reusing its data for native checks. Use a fresh application cache
per cold trial of [the installed benchmark](../tests/benchmark_asset_installed.py).
Record warm timings and process starts separately. A read-only native inspection
or a browser fixture cannot establish in-game parity.

### Blender export and Live Bridge

Run the native Blender suite with an installed Blender 4.2 LTS or 5.x executable.
The suite uses generated scenes to check portable assembly, weapon attachments,
visibility modifiers, shaders, animation transfer and the packaged Live Bridge.
The **Checks** workflow runs it on pinned Blender 4.2 and 5.2 builds when
Blender-related files change.

```powershell
python scripts/check_blender.py --blender "C:/Path/To/blender.exe" --report-dir _logs/blender
```

### Experimental compressed Model Studio previews

Browser-source development only: add `?preview_meshopt=1` to the application
URL and reopen Model Studio. Normal launches stay uncompressed. The opt-in
requests a lossless meshoptimizer encoding of eligible GLB buffer views from
`/api/model_gltf`; it does not change the on-disk GLB, game/Blender imports,
portable exports or mod packaging. The browser retries uncompressed on a
decoder failure, and the server serves the original for unsupported inputs,
oversized previews, encoder errors or outputs that aren't smaller.

Run `python tests/preview_meshopt_browser.py` with Playwright Chromium installed.
It hits the actual preview route and renderer with generated skinned meshes,
checks exact decoded buffer views, clip metadata and sampled attachment
transforms, then alternates both modes after first load. Use `--chromium` to
select a locally installed Chromium or `--fixture` with an existing
self-contained GLB. This does not check installed game files.

On one Linux cloud run (Chromium with software WebGL, five warm timings per
mode), the 14,400- and 129,600-vertex fixtures transferred 43% and 44% fewer
bytes but took **longer** through the next animation frame: 28.9 → 52.5 ms and
145.0 → 245.5 ms, respectively. The measured time includes compression on each
request, transport, parsing and submitting the first render. This is not
evidence of a local speed-up, or a fix for pointer lag. Keep the experiment off
by default; retest on representative Windows and Linux desktop hardware before
considering a default.
### Library thumbnail scheduling

Inspired by [PDF.js’s visible-first queue](https://github.com/mozilla/pdf.js/blob/master/web/pdf_rendering_queue.js),
without copying its code. The virtual Library sends only missing previews in the visible range, identified
by a per-tab token and increasing generation. The shared cache and two native
workers deduplicate previews by exact path. A jump retires that tab's unclaimed
old work only; another tab or an explicit requester can still need it. Already
claimed batches finish, and the existing status poll recovers missed ready
events. Browsing and thumbnail generation are read-only for project assets.

Run `python tests/test_thumbnails.py` and
`python tests/browser_smoke.py --library-only --report-dir <folder>`. To measure
the cold queue rather than PNG download or browser paint, run
`python tests/thumbnail_priority_bench.py --runs 16`. It submits three fast jumps
between 16-card ranges with a 22 ms simulated decoder and reports time until
four destination files are cached, cached request latency and distinct decodes.
In a local Linux run, the destination's median improved 465.6 to 66.5 ms and
p95 improved 496.9 to 99.8 ms; cached medians were 0.43 and 0.37 ms. These
are controlled scheduler metrics, not installed-game or disk benchmarks.

### Assembly View

`gui/assembly-data.js` keeps package-path relationships separate from display
labels. Connected editing accepts material links from mesh imports and cooked
costume component slots. Name-based recolour matches stay visibly unverified.
`texture_sources` preserves custom slot URLs and identifies derived eye defaults.
Mesh and costume previews open in Assembly View. Browse materials opens the
grouped material list and Hide panels gives the model the full canvas. Assembly
uses the existing colour controls, UV inspector, animation controller and asset
editors.

`/api/assembly_thumbnail` limits card images to 160px. The client loads visible
cards with two readers, aborts obsolete requests and retains at most 48 previews.
`/api/assembly_references` reads direct VFX package imports on explicit request;
it does not scan the library for filename matches or index reverse dependencies.

```powershell
.\.venv\Scripts\python.exe tests/test_assembly.py
.\.venv\Scripts\python.exe tests/browser_smoke.py --assembly-only --report-dir '<report-directory>'
```

The focused browser checks use labelled synthetic geometry with real Three.js
raycasting and HTTP fixtures. They exercise texture relationships, custom slot
handoffs, camera retention, uncertainty, panels, themes and reduced motion.
Native Blender execution and in-game appearance remain separate validation.

For real-character validation, start `tests/dev_server.py` with configured,
isolated `ATELIER_DATA_DIR`, a fresh active test project and `test-mods` as its
mods destination, then run:

```powershell
.\.venv\Scripts\python.exe tests/assembly_real_checks.py --url 'http://127.0.0.1:8892' `
  --data-dir '<isolated-data-directory>' --report-dir '<new-report-directory>'
```

The default character is Magik `1029304`. Native game requests are unmocked;
read-only observation hooks expose the selected triangle, camera and decode count.
The check saves a material colour and authored normal image into the test project,
verifies exact import-table links, exercises editor returns and UV inspection,
and checks compact geometry actions. It records screenshots and source hashes,
and verifies that game container timestamps and the empty mods destination stay
unchanged. See [the real-character verification](archive/verification/2026-10-22/assembly-verification-2026-10-22.md).

### Named asset additions

`atelier/added_assets.py` prepares and verifies new texture, material-instance
and mesh packages before one recoverable project publication. Each addition has
an `<asset>.asset.json` record pointing to its project-owned original under
`.atelier/added-assets/<id>/`. The regular extraction resolver reads these sources
before consulting game caches. Library browsing includes their project folders;
project trash moves the source package and editor files together.

Texture templates are renamed before the image is injected: a JSON round trip
after injection can discard inline mip data. Native verification compares decoded
pixels from the original and renamed templates after encoding the same image.

```powershell
.\.venv\Scripts\python.exe tests/run_checks.py --suite test_added_assets.py --suite test_project_trash.py
.\.venv\Scripts\python.exe tests/browser_smoke.py --add-assets-only --report-dir 'D:\AtelierDev\add-assets\browser'
$env:ATELIER_DATA_DIR = 'D:\AtelierDev\phase-0-1'
.\.venv\Scripts\python.exe tests/native_added_assets.py --report-dir 'D:\AtelierDev\add-assets\native-new'
```

The opt-in native check uses a new report project and builds a mod containing all
three added types without installing it. It also checks the renamed mesh's
skeleton, materials and LOD count. In-game loading remains a separate check.

### Material replacement

`_atelier_material_source` inside a saved material JSON records its donor. Export
decodes the current vanilla donor, retains its complete import graph and cooked
payload, renames its package/export identity to the target, then applies saved
parameters and custom textures. The marker never enters the compiled package.
When a replacement carries over the original material's project `_D` texture,
`_atelier_replacement_diffuse` records its package, object and destination slot.
Export reapplies that link before custom slot images. The edited texture itself
is included through its own Mod tray selection.
Donor project edits are not read. Parent chains are checked for recursion before
save and export. Default restoration reads pristine data before publication;
the material and cleared texture/dye/intensity options share one recoverable
project transaction.

```powershell
.\.venv\Scripts\python.exe tests/run_checks.py --suite test_material_replacement.py --suite test_material_original.py --suite test_custom_textures.py
.\.venv\Scripts\python.exe tests/browser_smoke.py --material-replacement-only --report-dir 'D:\AtelierDev\material-replacement\browser'
$env:ATELIER_DATA_DIR = 'D:\AtelierDev\phase-0-1'
.\.venv\Scripts\python.exe tests/native_material_replacement.py --report-dir 'D:\AtelierDev\material-replacement\native'
```

The native check writes only a new report/project/export directory and application
caches; it never installs a mod. A real cross-character build/readback verified
target identity, donor parent/package references, textures, parameters, static
switches and the opaque cooked shader payload. Readback without base-game
containers labels external imports `Export_N/Object`; their package identities
and reference indices remain verifiable. In-game appearance is not established.

### VFX Motionboard

The existing Niagara editor mounts `gui/vfx-motionboard.js` over
`vfxEditor.groups`. Its timeline, point inspector and legacy gradient/numeric
controls call the same `vfxVal`, `vfxStop`, `vfxAlpha` and `vfxInten` operations.
`vfx-motionboard-data.js` shares uniform LUT sampling and conservative binding
interpretation between the tracks and the bounded Canvas 2D particle proxy.
The Colour panel samples the native table at editable stop times during
original comparison. A zero intensity keeps an in-memory copy of the RGB
ratios for a return drag or undo. Only the actual stops are exported.
For standalone RichCurve assets, `gui/curve-graph.js` draws the current keys
and a Hermite approximation for cubic segments. Display samples never
replace saved keys. MPCs use their named colour and scalar fields.

The playhead is normalized LUT input, synchronized across tracks. Preview duration,
60 fps stepping, speed and looping do not establish Niagara seconds or actual
particle age. Editing stops have fixed uniform positions; editing a value uses
the existing linear LUT rebuilder and retains each native sample/channel count.
Original comparison reads complete unmodified LUT samples, independently of saved
edits. Unchanged curves are never resampled just by opening or saving the editor.
Resetting a saved track removes its override; with no overrides export copies the
original cooked package and companions unchanged.

`read_vfx` adds `original_stops`, `original_samples`, source exports, optional input
domain, precise binding evidence and unsupported/unmatched-edit counts. Groups
merge only identical full LUTs with matching dimensions/domains. Old sidecars still
match by shared export indices. Each saved group keeps its original
fields for export indices, stops, sample count and channels. If resampling
would change an untouched channel, the sidecar also stores a versioned
`_atelier_vfx_luts` receipt. It binds the original samples, export identity,
time domain and selected controls to the edit. Intentionally changed channels
are rebuilt at native resolution. Other columns are copied at float32 precision.

A manual selection can address every member of an identical colour track by
export index, numbered object name and owner even when script bindings are
mixed. A matching class and owner must be visible in both native views for
this identity check. It grants no automatic colour selection. Stale or
missing receipts on lossy edits require a backup, restore and fresh edit.
Save and export validate
finite native-float values and actual export dimensions, preserve unrelated
sidecar metadata, and retain unavailable older edits with an explicit export
error rather than silently dropping them. Labels use a source/mapping-sensitive
`vfx_labels4` cache that distinguishes `ResolvedDataInterfaces` names from owner
fallbacks and retains every binding of a clone group.

Burst, trail, smoke and continuous arrangements are explicit artistic proxies.
Only one unambiguous supported named binding is assigned automatically per input.
Unknown/mixed bindings require manual preview choices; sample-based colour,
emission and opacity categories remain labelled as inferred. Size and density use
one comparison scale; opacity/negative size/rates are clamped and HDR normalized
only for display. There is no emitter execution, shader reconstruction, collision,
texture rendering or arbitrary binary rewriting.

Hide/isolate/order/filter and proxy settings live only in a bounded local view
cache. They cannot make a project dirty or change export. Playback stops scheduling
frames while hidden, covered by another dialog or in a background document;
closing disconnects observers/listeners and disposes the view. Save replies remain
project/editor-bound and preserve newer drafts. Unsaved VFX and in-flight saves
block export; whole-effect reset loads pristine data before removing saved edits.

```powershell
.\.venv\Scripts\python.exe tests/run_checks.py --suite test_motionboard.py --suite test_phase3.py --suite test_jobs_bulk.py
.\.venv\Scripts\python.exe tests/browser_smoke.py --motionboard-only --report-dir _work/motionboard/browser
$env:ATELIER_DATA_DIR = 'D:\AtelierDev\phase-0-1'
.\.venv\Scripts\python.exe tests/native_motionboard.py --report-dir _work/motionboard/native-new
```

The focused native check builds a new report project and never installs a mod.
For the explicit Luna Snow track on build 4300021, also run the following
with disposable application data. Choose a fresh report directory outside
the checkout, game, user profile data and application data. Set the mod
destination to the test-mods subdirectory of the disposable data folder.
Conflict checks create comparison copies there.

```powershell
.\.venv\Scripts\python.exe tests/native_vfx_channels.py --report-dir D:\AtelierReports\motionboard-channels-new
```

The first check edits one scalar, red and alpha while comparing all
green and blue samples with stock. The second checks that a mixed track is
excluded from selection by script input, then exercises an explicit whole-track
selection through Review mod and Export only. It reopens both the edited and
restored packages, checks every original sample in untouched channels and
requires a byte-identical reset.

Browser fixtures cover direct/legacy editing, comparison, compact/light/
dark layouts, playback/stepping, persistence, save failure/races, bulk handoff and
render suspension. In-game appearance remains unverified.

### Bulk material editing

**Bulk edit materials** appears when the filtered current folder contains
material instances. It selects those materials without importing them for review;
nested folders and other asset types are excluded. **Bulk materials** inside a
loaded material editor also offers the selected edited materials. Select all,
Clear selection and Ctrl/Cmd+A in the asset list support batches of up to 1,000.
Unsaved editor or viewer changes must be resolved before opening a batch.

Set opacity updates existing `Opacity` and `OpacityMultiplier` scalar overrides.
Set scalar matches an existing full parameter name without case sensitivity.
Missing overrides are listed as unchanged, rather than invented. Multiplication
and RGB replacement preserve unselected channels and numeric precision, including
UAssetAPI's signed-zero strings. RGB edits retain alpha.

Change parent accepts verified main-content `M_` or `MI_` assets. It keeps target
parameters and textures, appends isolated imports and their load-order dependencies,
and rejects cycles across proposed and saved project parents. The
`_atelier_material_parent` marker records the override. Export rebuilds current
game data, reapplies the parent, checks the chain again and omits the marker from
the compiled package. Replace material uses the existing vanilla donor workflow
and clears only affected custom texture, dye and intensity options.

Reviews expire after 15 minutes and share the existing recoverable batch writer.
Changed targets, canonical/legacy copies, parent dependencies and relevant project
options invalidate the review before publication. Old reviews have a bounded
snapshot budget; native tools, game packages and user projects are not changed by
the isolated checks.

```powershell
.\.venv\Scripts\python.exe tests/run_checks.py --suite test_material_bulk.py --suite test_jobs_bulk.py --suite test_material_replacement.py
.\.venv\Scripts\python.exe tests/browser_smoke.py --material-bulk-only --report-dir _work/material-bulk/browser
$env:ATELIER_DATA_DIR = 'D:\AtelierDev\phase-0-1'
.\.venv\Scripts\python.exe tests/native_material_bulk.py --report-dir _work/material-bulk/native-new
```

The native check uses a new project under its report directory and never installs
a mod. Two real material targets passed reparenting and a shared scalar edit,
then full donor replacement, with IoStore build/readback verifying target identity,
parent and texture paths, parameters, load-order dependencies and cooked shader
payload. This does not establish in-game appearance.

### Interface polish and continuity

```powershell
.\.venv\Scripts\python.exe tests/browser_smoke.py --polish-only --report-dir 'D:\AtelierDev\polish\browser'
.\.venv\Scripts\python.exe tests/run_checks.py --suite test_presentation.py --report-dir 'D:\AtelierDev\polish\backend'
$env:ATELIER_DATA_DIR = 'D:\AtelierDev\polish\native'
.\.venv\Scripts\python.exe tests/desktop_smoke.py --fixtures
```

The polish browser fixtures label their synthetic hero artwork and saved color/
curve previews. They cover navigation/editor continuity, real toast lifecycle,
collation/countdown pause, import outcomes, inert snapshots, preferences, fallback
navigation and both themes at 1024×768 and 1400×900. `test_presentation.py` checks
launch-cache validation/System resolution, read-only saved previews, metadata-only
roster responses and completed-container progress. Native smoke reads the actual
DWM dark-caption state and the next-launch cache; custom caption color is checked
only on Windows versions that expose that attribute. These source checks do not
rebuild or install the packaged application.

### Model viewer and standing idles

The viewer uses `gui/viewport-inspection.js` for camera framing, picking, lighting,
Original/Edited comparison, dye overlays and showcase capture. Original material
reads bypass project edits; original textures and dye composites use dedicated
cache paths. Display modes never become project edits. The wipe supports both
dragging its vertical divider and the keyboard-accessible range control.

`gui/viewport-effects.js` owns the fading grid, soft floor shadow, silhouette
outline, linear display transitions and optional emissive bloom. Fit eases to the
visible bounds; double-click frames a part. Click selects a material, and its
Edit button opens the existing editor. Bloom starts off and releases its bounded
render targets when disabled or closed. Stage backdrops can be a theme gradient,
a chosen plain colour, or a transparency checker; PNG and WebP preserve alpha.
Reduced motion settles transitions immediately. The checked implementation
inventory is in `docs/archive/planning/goal-list-2026-10-16.md`.

Pass `--viewer-checks` to `tests/frozen_smoke.py` to run the viewer interaction,
shader, capture and cleanup checks in the packaged WebView2 shell. Optional
`--mesh <decoded.glb> --idle <decoded-idle.json>` verifies real geometry and idle
playback. Packaged viewer files must match the source used by the checks.

`gui/viewport-animation.js` plays real bone tracks using Three.js AnimationMixer.
Standing idle candidates come from the local pak index. Playback checks the mesh's
bone hierarchy and converts motion through the mesh's actual exported bind matrices.
Unmatched accessory bones retain their bind offsets and follow their parent. It supports
pause and Rest pose. Both forms prefer a compatible full-body Lobby idle,
including recognised costume hover clips. The viewer remembers a compatible
fallback while its first candidate stays the same. Manual pose selection
does not change that default. Stale loads are cancelled and playback stops
when the viewer closes. Camera rotation happens only during a
turntable capture. Poster PNG and 48-frame WebP downloads include a mod name and
palette; capture restores camera, controls and playback, and can be cancelled.
The preview retains the mesh exporter's unit bone scales and does not simulate
runtime cloth/hair physics. Native desktop captures use the WebView Save As dialog.

The animation decoder is the `animation` command of `AtelierNative`, built by
`scripts/toolchain.py install` with everything else. Browser checks against real geometry:

```powershell
.\.venv\Scripts\python.exe tests/browser_smoke.py --viewport-only --report-dir 'D:\AtelierDeviewer-checks'
```

No game assets,
animation tracks, keys or mappings belong in source control or release packages.
Use optional `--mesh <decoded.glb> --idle <decoded-idle.json>` with browser checks
to verify real game geometry, bone motion, pause and rest-pose restoration.

```powershell
.\.venv\Scripts\python.exe tests/run_checks.py --report-dir 'D:\AtelierDev\phase-0-1\checks'
.\.venv\Scripts\python.exe tests/browser_smoke.py --report-dir 'D:\AtelierDev\phase-0-1\browser-checks'
node --check gui/app.js
node --check gui/viewport.js
.\.venv\Scripts\python.exe -m pip check
git diff --check
```

`run_checks.py` copies the source into a fresh temporary directory for each suite. It never reads the development tools or user projects. Native-dependent legacy cases therefore explicitly skip. Use `--suite test_reliability.py` for focused backend failure tests. Logs, package versions, timings and exit codes are saved with the report.

Browser checks run the real frontend and Bottle server in temporary app data. They use named fixtures for game browsing and native/network services, plus actual project HTTP requests. They exercise failed/partial saves, retry, editing while a save is in flight, project headers, stale preview responses and SSE errors. Test-only viewport access is injected into the intercepted module; production JavaScript has no test hooks. Screenshots cover both themes at 1024×768, 1280×800, 1400×900 and 1920×1080. The visual baseline uses `gui/index.html`, `gui/style.css` and `gui/app.js` from commit `2a3f4e2` with deterministic fixture data.

The Phase 2 checks additionally cover color-pair contrast, fonts/logo, large folder symbols, keyboard menus, theme persistence/OS changes/blocked storage, material draft preservation and reduced motion. Offline catalogue tests verify source parsing, exact ID/name matching, ambiguity, cache reuse and failed updates. These tests never crawl RivalSkins or download game artwork.

Use these report directories for the current phase:

```powershell
.\.venv\Scripts\python.exe tests/run_checks.py --report-dir 'D:\AtelierDev\phase-2\checks'
.\.venv\Scripts\python.exe tests/browser_smoke.py `
  --report-dir 'D:\AtelierDev\phase-2\browser-checks' `
  --mesh 'D:\AtelierDev\phase-0-1\native-checks\mesh\Marvel\Content\Marvel\Characters\1029\1029100\Meshes\10291\SK_10291_1029100.glb'
.\scripts\Start-AtelierDev.ps1 -Mode Browser -Port 8770 -DataDir 'D:\AtelierDev\phase-0-1'
```

Follow the one-time link printed for port 8770, switch the appearance selector, browse Characters and a skin folder, then open a material/3D preview and verify export controls. The isolated destination remains `test-mods`. Optional portrait metadata checks run in the background at launch; the image cache is independent of projects and exports. Cached artwork works offline; uncached artwork falls back to a symbol if unavailable. Restart Python after changes to the catalogue parser or browse routes.

### Checking DXT1 texture exports

Rebuild UAssetTool after changing the patches. Older builds continue to encode
the whole image. Use an opaque 2048 × 2048 character diffuse with all four
package files for the native check. The test works on temporary copies.

```powershell
.\.venv\Scripts\python.exe scripts\toolchain.py build --only UAssetTool --dest Tools
.\.venv\Scripts\python.exe tests\native_dxt1.py --tool Tools\UAssetTool.exe --usmap $mapping --base $stockTexture
```

For a normal character `_D` PNG export, Atelier checks the cached package against
the current game index and container stamps. The injector accepts opaque square
power-of-two DXT1 textures from 128 to 4096 pixels with the original dimensions
and a complete, recognised mip layout. It compares exact decoded pixels with
the saved PNG and tracks each changed 4 × 4 block through the 2 × 2 box filter.
The normal encoder handles the whole image when more than one third of blocks
are affected at the top level or across the chain, or if any check fails.
Revisit the footprint calculation if the mip filter changes.

### Independent Windows DDS readback

For a change to BC7 DDS recovery, run Microsoft's standalone
[DirectXTex may2026 texdiag.exe](https://github.com/microsoft/DirectXTex/releases/download/may2026/texdiag.exe)
on Windows (x64). Save it outside the app and checkout. Verify SHA-256
`411c303c98ba73e4423376f717ac139347dd749bf80a7fc1a22368ab1088ff56`
with PowerShell `Get-FileHash -Algorithm SHA256` before using it.
[Source and licence](../tests/licenses/DirectXTex/PROVENANCE.md).

```powershell
.venv\Scripts\python.exe tests\windows_dds_oracle.py --texdiag C:\scratch\texdiag.exe --report-dir C:\scratch\dds-oracle
```

Use a new report directory each run. The harness verifies the executable hash
before launch. It runs Atelier's DDS recovery path with synthetic BC7 blocks and
a stub for the Unreal metadata probe, then independently checks dimensions,
format and RGBA against uncompressed references. It requires the 16 × 8 top mip
and the 8 × 4 result when the top mip is absent, and verifies the comparison
rejects the wrong level, swapped red/blue and overwritten alpha. See
`results.json` and command logs in the report directory. No game files or tools
are installed. This is not native cooked-mod or live-game evidence.

## Native checks

```powershell
$env:ATELIER_DATA_DIR = 'D:\AtelierDev\phase-0-1'
.\.venv\Scripts\python.exe tests/native_smoke.py
.\.venv\Scripts\python.exe tests/desktop_smoke.py
```

`native_smoke.py` reads a small real game texture, creates a new disposable project, edits it, builds the `.pak/.ucas/.utoc` set, publishes to a test folder, compares hashes, unpacks it and checks texture format/dimensions. The game's global container is copied into the readback fixture so native tools can resolve script imports. Reports stay under `native-checks`. This is a pipeline smoke test; it does not establish every texture format, game patch, material, world or mesh as compatible.

`desktop_smoke.py` opens and closes a hidden WebView2 window. It checks the real asset browser, symbols, font, logo, both themes, active project and viewport module; its middleware suppresses update downloads and thumbnail prefetch. The Phase 2 run loaded 69 root entries and 156 symbols. The report is `desktop-smoke.json`.

AtelierMesh was also exercised on `Characters/1029/1029100/Meshes/10291/SK_10291_1029100`. To repeat Chromium rendering/disposal checks with that decoded file:

```powershell
.\.venv\Scripts\python.exe tests/browser_smoke.py `
  --report-dir 'D:\AtelierDev\phase-0-1\browser-checks' `
  --mesh 'D:\AtelierDev\phase-0-1\native-checks\mesh\Marvel\Content\Marvel\Characters\1029\1029100\Meshes\10291\SK_10291_1029100.glb'
```

This checks geometry rendering and resource disposal through three open/close cycles. Its material API is deliberately stubbed: the screenshot is a geometry preview, not evidence of material fidelity.

## Packaging

For a clean committed source checkout, [PACKAGING.md](PACKAGING.md) describes the
review-package script, matching source archive, file manifest, checksums and the
actual frozen-executable smoke test. The direct PyInstaller command below remains
available for local iteration.

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm `
  --distpath 'D:\AtelierDev\phase-0-1\build\dist' `
  --workpath 'D:\AtelierDev\phase-0-1\build\work' Atelier.spec
```

The existing spec packages the GUI, vendor libraries and Blender scripts. Native tools remain external. Set `ATELIER_DATA_DIR` before launching the built executable to use the isolated tools/configuration. This command builds a local executable; it does not publish a release or run the installer.

For Phase 2 use `D:\AtelierDev\phase-2\build\dist` and `D:\AtelierDev\phase-2\build\work`. The GUI directory is included recursively, so the local font, symbol paths, theme modules, logo and catalogue seed need no additional packaging rule. Downloaded portraits remain external cache files. A local Phase 2 executable was built successfully; this is separate from testing the installed application or an installer upgrade.

### Project Galacta Skin Swapper template

Skin Swapper export (`atelier/skin_swapper.py`) needs Galacta's cooked config template,
`GAL_ConfigTemplate.uasset` and `.uexp`. Galacta allows it inside Atelier but not
elsewhere, and this repository is public, so it is never committed (`.gitignore`
blocks `GAL_ConfigTemplate.*` everywhere).

Installers require the complete pair. A custom native-tools path falls back to
the pair in the isolated data folder or application directory; it never combines halves from
different directories. `Setup-SkinSwapperTest.ps1 -ToolsFrom <installed-Atelier>`
copies the bundled pair automatically; `-Template` is only a publisher override.
Skin Swapper and Skin VFX read the optional fifth digit of the hero token in
`Meshes/10251/` or `SK_10251_1025001` as hero 1025, form 1. Both markers must
agree when present. The build derives the form from the game asset path.

Luna `SK_1031_1031305` exercises the cooked texture fallback, repeated slot keys,
and remapped/baked lower LODs. `tests/test_cooked_texture.py` uses labelled resource
tables and alpha-bearing cube faces; `tests/test_mesh_lods.py` verifies tracked
sculpts, normal/tangent transforms, atlas retention and topology rejection. The
LOD map follows the game's [FSkeletalMeshLODInfo contract](https://dev.epicgames.com/documentation/en-us/unreal-engine/API/Runtime/Engine/FSkeletalMeshLODInfo).
The opt-in `tests/native_model_workflows.py --mesh Characters/1031/1031305/Meshes/SK_1031_1031305`
checks real portable export, sculpt import, all four LODs, standard/Galacta
containers and mapped section visibility in isolated application data. In-game
rendering and the Galacta runtime remain separate checks.

- **Local and release builds:** put both files in `Tools/Galacta/`. `stage_tools.py`
  stages the pair when present (a lone half fails the build), the dist audit accepts
  exactly those two cooked files, and `Atelier.iss` requires both at compile time.
  A developer-only app bundle may omit them and report the format unavailable;
  a Windows installer cannot be built without them.
- **CI release candidates:** store each file base64-encoded in the repository
  secrets `GALACTA_TEMPLATE_UASSET_B64` and `GALACTA_TEMPLATE_UEXP_B64`, for example
  with `[Convert]::ToBase64String([IO.File]::ReadAllBytes('GAL_ConfigTemplate.uasset'))`.
  Both workflow jobs write them to `Tools/Galacta/` before staging.
- **Switching generation off (rule 5):** Project Galacta publishes the switch itself at
  `https://0xsaturno.github.io/ProjectGalacta/flags/skinswapper.json` as
  `{"enabled": true, "message": ""}`; nothing in this repository controls it. Atelier
  re-reads it when an export review offers the format (at most every six hours) and
  always before a Skin Swapper build, and saves it in `_state/skinswapper-flag.json`.
  This state survives cache cleanup and Reset Local Data; older `_cache` flag files are migrated.
  When it is off the review shows Galacta's message and builds are refused. When it
  can't be fetched, the last value Atelier got is used.

<a id="historical-verification"></a>

---

**Historical verification below.** These snapshots preserve commands and observations for the recorded versions and review setups. Use the [current environment](#recreate-the-environment), [agent runner register](ATELIER_AGENT_WORKFLOW.md#runner-and-link-register) and [release workflow](automatic-releases.md) for a new candidate. A passing historical check is not evidence for the current checkout.

## Phase 2 evidence

- 178 regression checks passed; two native-tool cases explicitly skipped in the isolated runner.
- 14 Chromium workflow/design checks passed, including a real decoded GLB and repeated preview cleanup.
- Native WebView2 loaded the real index, local assets and synchronized light/dark/system controls.
- All 744 distinct artwork URLs in the seed downloaded and passed image validation in the development cache (about 70 MB); ordinary launches fetch images lazily.
- Live Characters and Magik skin browsing produced no uncaught JavaScript errors. Screenshots are under `D:\AtelierDev\phase-2\live-preview`; deterministic comparisons are under `browser-checks`.
- Syntax checks, dependency consistency and `git diff --check` passed.

The native export round-trip evidence from Phase 1 remains in `D:\AtelierDev\phase-0-1\native-checks`; this phase does not change encoding or container publication. No additional in-game compatibility claim is made.

## Export animation follow-up (15 October 2026)

The Gemini export animation is integrated in `gui/motion/` with scoped CSS and
classic scripts; no Python API, export payload or packaging rule changed. Run
`tests/browser_smoke.py --report-dir D:/AtelierDev/phase-2/export-motion-checks`
to include the seven new export-motion groups. They use fixture export responses,
including partial success and failed installation, and never build/copy a real
mod. Browser evidence is in
`D:/AtelierDev/phase-2/export-motion-agent-checks/results.json` (20 groups, no
uncaught page errors). The 35 Phase 3 checks and 26 reliability checks also
passed. Native WebView2 verified static busy/success poses, reduced motion and
cleanup; its report remains `D:/AtelierDev/phase-0-1/desktop-smoke.json`.

Refresh the running source preview to load the new scripts. An executable built
before this change must be rebuilt using the packaging command above. The
animation checks are separate from the earlier native export round trip and
in-game release verification.

## Viewport animation follow-up (15 October 2026)

The 3D preview loader now has a 72px footprint. Export feedback is 20px in buttons
and 24px in notifications. Nine new browser groups cover the actual viewport
lifecycle with controlled geometry and deferred responses: readiness before
materials finish, empty/error states, stale replies, close/reopen, blocked
navigation, optional-script failures, reduced motion and cleanup.

The combined browser run passed **30 groups**, including a real decoded GLB and
three open/close disposal cycles. Results and desktop-size screenshots are in
`D:/AtelierDev/phase-2/viewport-motion-checks`. Native WebView2 verified the 72px
size, loading/empty/error/ready static states and teardown. Normal-zoom screenshots
of the source interface are in `D:/AtelierDev/phase-2/viewport-motion`; the loading
request is deliberately held by a browser fixture for these captures.

```powershell
.\.venv\Scripts\python.exe tests/browser_smoke.py `
  --report-dir 'D:\AtelierDev\phase-2\viewport-motion-checks' `
  --mesh 'D:\AtelierDev\phase-0-1\native-checks\mesh\Marvel\Content\Marvel\Characters\1029\1029100\Meshes\10291\SK_10291_1029100.glb'
```

This is a frontend-only change. Python endpoints, model decoding, materials and
mod formats are unchanged. The source preview is updated; the earlier packaged
executable does not include these motion changes until rebuilt.

## Folder animation follow-up (15 October 2026)

The Gemini folder flap is integrated as scoped CSS and an inline SVG template.
Generic folders open on hover/keyboard focus, including failed portrait fallbacks;
loaded portraits, category icons and asset previews keep their existing behavior.
The slot remains approximately 102px, with about 90px painted width. No backend
endpoint, mod format or additional runtime dependency changed.

```powershell
.\.venv\Scripts\python.exe tests/browser_smoke.py `
  --report-dir 'D:\AtelierDev\phase-2\folder-motion-checks'
.\.venv\Scripts\python.exe tests/run_checks.py `
  --suite test_phase3.py --suite test_reliability.py `
  --report-dir 'D:\AtelierDev\phase-2\folder-regression-checks'
$env:ATELIER_DATA_DIR = 'D:\AtelierDev\phase-0-1'
.\.venv\Scripts\python.exe tests/desktop_smoke.py
```

The combined browser run passed **34 groups**, including five folder groups for
eligibility/fallbacks, native navigation and keyboard input, pointer media/reduced
motion, both-theme sizing/clipping, and grid replacement. Screenshots and results
are in the browser report directory above, with no uncaught page errors. The 35
Phase 3 and 26 reliability checks passed. WebView2 confirmed the 101.83px folder
slot, static pose and reduced-motion styles; keyboard checks run in Chromium
because the native smoke window is hidden. JavaScript syntax, matching standalone
and inline SVG geometry, and `git diff --check` passed.

Refresh the source preview to see the animation. The previously packaged EXE
still requires a rebuild. This run did not repeat the earlier real-GLB decoding
check or perform in-game testing.

## Material-save animation follow-up (15 October 2026)

The Gemini save feedback now uses a 24px notification icon (about 21.5px painted
width), with a 240ms success reveal and static reduced-motion states. Both material
save paths report actual outcomes: intensity persistence warnings, failed requests,
partial viewport saves and newer dirty edits never receive an unconditional check.
The current `Saving…` text stays in place; no optional busy toast is added.

The dialog now captures its editor/project/submitted values before awaiting a
save, ignores duplicate in-flight Save clicks and keeps edits made during that
request open. Late responses cannot close or relabel a later editor. Viewport
completion releases its saving guard independently of stale-view detection while
keeping local status updates scoped to the originating view. Requests, payloads,
project headers, intensity persistence and mod formats are unchanged.

```powershell
.\.venv\Scripts\python.exe tests/browser_smoke.py `
  --report-dir 'D:\AtelierDev\phase-2\material-save-motion-checks'
.\.venv\Scripts\python.exe tests/run_checks.py `
  --suite test_phase3.py --suite test_reliability.py `
  --report-dir 'D:\AtelierDev\phase-2\material-save-regression-checks'
$env:ATELIER_DATA_DIR = 'D:\AtelierDev\phase-0-1'
.\.venv\Scripts\python.exe tests/desktop_smoke.py
```

The combined browser suite passed **41 groups**, with seven material-save groups
covering real frontend save hooks through intercepted responses, exact payloads,
project capture, retries, retained drafts, stale responses, notification failures,
safe text, fallback artwork, reduced motion, visibility and animation cleanup.
Additional stale-generation/project assertions passed in the focused material-save
run. No uncaught page errors were recorded. Current-interface light/dark screenshots
and results are in the browser report directory. These fixtures do not save real
materials or write game/mod output.

All **35 Phase 3 and 26 reliability checks** passed. Native WebView2 verified 24px
saving/success/warning/error static states and disposal; its report remains
`D:/AtelierDev/phase-0-1/desktop-smoke.json`. JavaScript syntax and diff whitespace
checks passed. Refresh the source preview for the changes; the packaged EXE has
not been rebuilt. The earlier real-GLB check was not repeated for this notification
change; in-game compatibility remains a separate release check.

## Asset-library feedback follow-up (15 October 2026)

Weapons folders now use a full-size crossed-swords symbol. Thirteen dedicated
icon color roles distinguish types in both themes, including home shortcut icons.
Folder pin controls and the context menu add persistent browser-profile shortcuts
above the home grid without changing project metadata or export selection.

The reported Storm thumbnails were already cached. Search rebuilt unimported
texture cards without assigning their image URLs; missed SSE and canceled batches
could also leave loading indicators indefinitely. `gui/thumbnails.js` now owns
each grid's image reads, bounded status recovery, failures and cleanup. Cached
images display immediately, slow reads are not restarted on every poll, and failed
previews expose a retry action. Image reads have a 30-second bound; queued work is
checked every two seconds for up to three minutes while its grid remains active.

The Python pipeline deduplicates shared-cache jobs across clients, limits active
batches, publishes validated PNGs atomically, emits `thumb_failed` as well as the
existing `thumb_ready`, and reserves the cache against Reset Data while running.
POST `/api/prefetch_thumbs` retains `ok`, `cached` and `count`, adding `pending`,
`failed`, `missing` and `errors`; optional `retry: true` bypasses its 30-second
failure cooldown. POST `/api/thumb_status` accepts the same `game_rels` list and
returns a read-only snapshot. `/api/thumb` retains shared-thumbnail-first, then
project-PNG priority and supports the existing `_project` context. No new runtime
dependency, import/export format or material-save payload was introduced.

```powershell
.\.venv\Scripts\python.exe tests/browser_smoke.py `
  --report-dir 'D:\AtelierDev\phase-2\library-feedback-checks'
.\.venv\Scripts\python.exe tests/run_checks.py `
  --suite test_thumbnails.py --suite test_phase3.py --suite test_reliability.py `
  --report-dir 'D:\AtelierDev\phase-2\library-feedback-regressions'
$env:ATELIER_DATA_DIR = 'D:\AtelierDev\phase-0-1'
.\.venv\Scripts\python.exe tests/desktop_smoke.py
```

Validation passed: **54 browser groups**, **8 thumbnail + 35 Phase 3 + 26 reliability
checks**, native WebView2 smoke, syntax and diff checks. Browser coverage includes
pin persistence/keyboard/search/storage failures, category colors/sizing, cached
previews after search, missed SSE, decode errors/retry, slow and hung image reads,
and abandoned requests. Backend decoder/extractor failures use controlled fixtures.

The live isolated server at port 8770 was restarted with these routes. Read-only
inspection confirmed all **36 Storm / Goddess of Thunder texture previews** load
with no visible spinners, including the reported normal map after filtering and
clearing search. Both-theme screenshots and measurements are in
`D:/AtelierDev/phase-2/library-feedback-live`. Preview screenshots use temporary
browser-profile pins; they do not populate the user's own home shortcuts.
The packaged EXE was not rebuilt; in-game compatibility was not retested.

## Professional studio styling (15 October 2026)

The visual refinement uses flatter asset cards, neutral charcoal/cool-grey
surfaces, muted but distinct category colors, 13px left-aligned names and compact
6–12px corner roles across controls, panels and dialogs. The toolbar is 56px.
Two-line name slots keep grid rows consistent; full text remains searchable,
available to assistive technology and in the existing hover title. Previews remain
134px within 156px cards, and category icon slots remain about 102px. Artwork is
not tinted, filtered or reduced.

Whole-card press scaling, portrait hover zoom, button shape changes and the 3D
button's hover lift were removed. Folder-flap interaction and functional loader,
save and export animations remain. Pins, project cards, sidebar empty states,
material segments and viewport actions share the restrained control styling.
This pass changes presentation only; Python routes, project data, mod formats and
frontend action handlers are unchanged.

```powershell
.\.venv\Scripts\python.exe tests/browser_smoke.py `
  --report-dir 'D:\AtelierDev\phase-2\studio-refinement-checks'
$env:ATELIER_DATA_DIR = 'D:\AtelierDev\phase-0-1'
.\.venv\Scripts\python.exe tests/desktop_smoke.py
```

All **54 browser groups** and the native WebView2 smoke passed. The browser suite
covers both themes at four desktop sizes, category
contrast, keyboard navigation, pins, previews, material drafts and functional
motion. Preview-size and stable press-geometry assertions extend those checks.
Live library screenshots and measurements are in
`D:/AtelierDev/phase-2/studio-refinement`; home, skin, texture, folder and material
views were inspected in both themes. The material dialog uses read-only fixture
responses, and screenshot pins live only in a temporary browser profile.
Category colors measure at least **4.54:1 light / 4.98:1 dark** against their
thumbnail surfaces. The live Storm folder still displays all 36 texture previews.
Refresh the source preview at port 8770. The packaged executable is not rebuilt.

## Sharp icons and framed cards (15 October 2026)

The static icon family now uses locally vendored Material Symbols Sharp, fill 0.
All 72 compatibility aliases remain. Compact controls use 24px optical artwork
at weight 400; 15 large asset aliases use 48px artwork at weight 300. Characters,
VFX, materials, textures, UI and plugins now use a hero mask, bolt, layers,
hatching, panel grid and chip. Source URLs and hashes record both optical sizes.
The generic folder uses official closed/open outlines with the existing keyboard,
pointer and reduced-motion behavior. Other functional motion components retain
their existing artwork and lifecycle.

At the user's request, asset cards again enclose previews and labels in a bordered
surface with 10px corners, superseding the transparent resting cards above.
The 134px previews, approximately 102px icon slots and category colors remain in
both themes. No backend, project format or action handler changes are part of this
follow-up.

```powershell
.\.venv\Scripts\python.exe tests/browser_smoke.py `
  --report-dir 'D:\AtelierDev\phase-2\sharp-icons-checks'
$env:ATELIER_DATA_DIR = 'D:\AtelierDev\phase-0-1'
.\.venv\Scripts\python.exe tests/desktop_smoke.py
```

All **54 browser groups** and native WebView2 smoke passed. Syntax and whitespace
checks passed. Live home and nested-folder views were reviewed in both themes;
all 36 Storm texture previews still loaded without page errors. Screenshots and
live measurements are in `D:/AtelierDev/phase-2/sharp-icons`; automated results
are in `D:/AtelierDev/phase-2/sharp-icons-checks/results.json`. The native report
is `D:/AtelierDev/phase-0-1/desktop-smoke.json`. Refresh the source preview at port
8770; the packaged executable has not been rebuilt.

## Folder coverage and motion polish (15 October 2026)

The new shared `gui/folder-icons.js` registry gives animation, audio/cues, maps,
lights and the remaining known engine/editor folder categories dedicated Sharp
symbols. All 67 folder entries currently returned by the live root browser are
covered. Unknown custom names and numeric hero/skin folders retain the generic
folder fallback; portraits still take priority. Full-name matching avoids changing
an unrelated folder merely because its name contains a category word.

Cards and home shortcuts share the registry. Existing v1 generic shortcuts gain
their current icon without changing storage shape, label, path or ordering. The
established home grouping stays independent of icon coverage. The icon bundle
has 98 aliases including all previous 72, with 41 large optical variants. There
are 22 theme-aware color families; related technical subtypes share a family.
Framed 156px cards, 134px previews and approximately 102px category slots remain.

Export, material-save and viewport feedback received geometry-only polish: square
tray/arrow, clipped-corner save cartridge, crisp outcomes and right-angle viewport
brackets. Standalone and embedded SVG geometry match. Controller lifecycle logic,
states, durations, slots, API calls and result handling are unchanged. The folder
animation already used the Sharp outlines from the previous pass.

```powershell
.\.venv\Scripts\python.exe tests/browser_smoke.py `
  --report-dir 'D:\AtelierDev\phase-2\folder-category-checks'
$env:ATELIER_DATA_DIR = 'D:\AtelierDev\phase-0-1'
.\.venv\Scripts\python.exe tests/desktop_smoke.py
```

All **54 browser groups** and native WebView2 smoke passed. The category checks
cover 39 icon types, all 22 color families at 4.5:1 or better in both themes,
large previews, 18px shortcut artwork, matching boundaries and old-pin upgrades.
The generic-folder tests use explicit unknown folder fixtures, independently of
the installed game's categories. Syntax, geometry consistency and whitespace
checks passed. Reports/screenshots are in `D:/AtelierDev/phase-2/folder-category-checks`
and `D:/AtelierDev/phase-2/folder-category-icons`; the latter includes motion state
contact sheets. Live reference captures use a read-only empty-sidebar response
fixture; they do not clear project assets. The packaged EXE is not rebuilt.

The six-set motion inventory now includes the supplied logo entrance and empty
Edited Assets artwork alongside export, viewport, folder and material-save
feedback. Their production files and guarded adapters are in `gui/motion/`;
[its README](../gui/motion/README.md) records lifecycle and fallback contracts.
The earlier web-upload packs remain handoff/reference files, not runtime assets.
The validation counts above describe the earlier four-set run only.

## Library, material and export workflow upgrades (15 October 2026)

`gui/library-tools.js` adds current-folder name/ID/path search, type and edited
status filters, natural/type/edited sorting and four thumbnail sizes. Sort/size
persist locally; navigation clears transient filters. Arrow/Home/End movement,
Enter, parent/history shortcuts and Space/P previews preserve normal editing
actions. Preview requests do not import assets. Edit All uses the same visible
texture set. Nested home pins retain their paths while displaying hero/skin/folder
context instead of ambiguous final-folder names.

The material editor groups colors, dye regions and scalars, marks unsaved values,
and compares against either the last saved project values or pristine game data.
The new GET `/api/material_original` reads original values without resetting the
project. Reference-value/revert controls change the draft; game reset remains a
separate action. The viewport adds saved-color swatches and unsaved counts.

`gui/export-review.js` reviews included/excluded changes and destination settings.
Project/selection/settings snapshots are rechecked at confirmation, overwrite and
retry. Material and viewport draft/save guards return focus to their editor.
`AtelierViewport.hasPendingEdits()` is a side-effect-free query;
`focusPendingEdits()` does not ask to discard. The existing build endpoint supplies
no percentage, so progress is indeterminate. Its window can be hidden/reopened;
the latest full result remains available for the session. Partial copy failure
retains the built-file result. Retries are manual and recheck overwrite conflicts.
Existing Python save/export payloads, project headers, sidecars and mod formats
are unchanged. Restart the source backend for the new comparison route.

```powershell
.\.venv\Scripts\python.exe tests/browser_smoke.py `
  --report-dir 'D:\AtelierDev\workflow-upgrades\browser-checks'
.\.venv\Scripts\python.exe tests/run_checks.py `
  --suite test_material_original.py --suite test_reliability.py --suite test_phase3.py --suite test_thumbnails.py `
  --report-dir 'D:\AtelierDev\workflow-upgrades\backend-checks'
$env:ATELIER_DATA_DIR = 'D:\AtelierDev\phase-0-1'
.\.venv\Scripts\python.exe tests/desktop_smoke.py
```

The browser runner includes `library_workflow_checks.py`,
`material_workflow_checks.py` and `export_review_checks.py`. These use temporary
projects and intercepted writes to exercise filters, persistence, keyboard focus,
read-only previews, draft comparisons, stale operations and export recovery.
`test_material_original.py` covers the original-data boundary independently.
The final combined run passed 75 browser check groups with no uncaught page errors,
including `empty_assets_motion_checks.py` and `logo_motion_checks.py`. The four
Python suites above passed 77 tests. JavaScript syntax, the DOM smoke and whitespace
checks passed. Native WebView2 loaded the real library and verified all six motion
components, their sizes, reduced-motion states and cleanup. Reports are in
`D:/AtelierDev/workflow-upgrades/{browser-checks,backend-checks}` and
`D:/AtelierDev/phase-0-1/desktop-smoke.json`.

A separate live check loaded all 36 Storm/Goddess of Thunder textures, opened a
project-image preview and read 10 original material colors plus 24 scalars. Hashes
of all eight files in the isolated development projects were unchanged. Both-theme
screenshots and results are in `D:/AtelierDev/workflow-upgrades/live-checks`.
The source server on port 8770 was restarted for the new comparison route. No
real mod was exported or installed during these checks; in-game compatibility and
the packaged EXE rebuild remain separate release work.

## Contribution packaging (15 October 2026)

Release preparation adds the reproducible [package script](PACKAGING.md), vendor
and runtime license notices, and the actual frozen-executable smoke. It also fixes
two thumbnail-status/Windows-path races and adds an opt-in desktop port override
without changing the normal port or data layout. The complete Python runner passes
202 tests, with two native-dependent cases explicitly skipped. Chromium passes
76 groups including a real decoded GLB; the frozen WebView2 smoke passes four
UI/backend groups with no page errors. The source/output reports are under
`D:/AtelierDev/release-candidate-2026-10-15/`; archive manifests identify the exact
source revision. The earlier per-phase counts above describe those earlier runs.

## Review and follow-up

See [RELIABILITY.md](RELIABILITY.md) for the fixes, evidence, API compatibility and remaining limitations. Before release, manually validate representative texture/material/dye, VFX/curve/text, world, Blender, locked-mod opening and repatch workflows with a supported game version. In-game verification remains a separate release gate.

## Native export, managed jobs and bulk editing (15 October 2026)

Activity now tracks imports, exports, repatches and bulk reviews/saves by project.
The desktop waits for managed work during close. A cancellable job stops its own
native child processes and discards private staging; once publication starts,
cancellation is disabled and shutdown waits for the file transaction to finish.
Restart marks unfinished jobs as interrupted, recovers publication journals in
configured output folders and removes owned private workspaces where possible.
Interrupted work is never resubmitted automatically. Inputs and passwords are not
stored in the job journal; terminal results remain available in Activity.

The optional `background: true` field on import/export/repatch requests returns a
job ID. Existing requests retain synchronous export/repatch behavior and legacy
import status. `GET /api/jobs`, `GET /api/jobs/<id>` and
`POST /api/jobs/<id>/cancel` use the same originating-project header as edits.
Restart Python to register these new routes; refreshing CSS/JS alone is insufficient.

Bulk VFX / curves offers selected edited assets or the filtered current folder.
Multiply can target color RGB, alpha or all channels/scalars; replacing RGB keeps
alpha. Curve times/interpolation/weights stay intact, with slopes scaled alongside
values or zeroed for constant RGB replacement. Niagara edits retain their export
indices and LUT dimensions. MPCs are visibly labelled as global. Reviews use a
temporary project copy, expire after 15 minutes and never write project edits.
Applying rejects any stale target before changing a file. A durable project-local
journal rolls back a failed/interrupted batch before subsequent project access.
Intensity metadata changes join that transaction; other export settings remain.

Real native verification exposed a pre-existing zero-scalar bug: changing a
material parameter omitted as zero retained its old unversioned header and
produced an unreadable export. Edited parameters now rebuild only their owning
header, preserving untouched nested headers. The same helper covers MPC defaults.

Validation for this follow-up:

- **225 Python checks passed**, with the two legacy native cases explicitly
  skipped by the isolated runner. Reports: `_work/native-jobs-bulk/backend-complete`.
- **81 Chromium groups passed**, including real decoded mesh rendering and three
  disposal cycles. The final UI changes also passed the focused real-HTTP bulk/job
  suite. Reports: `_work/native-jobs-bulk/browser-final` and `browser-latest`.
- A real hidden WebView2 close cancelled an owned child and persisted its final
  job state before process exit: `_work/native-jobs-bulk/desktop-final`.
- Storm `MI_1031306_Equip_01`: a changed `BaseTint`, zero-to-nonzero `AOIntensity`,
  painted 2048-square DXT1 texture and neutral 2048-square DXT5 ColorID survived
  build, isolated installation and unpack/decode. Material texture references,
  formats, dimensions, zero mask alpha and existing project hashes matched.
  This also ran through the managed native-child path with a persisted success
  result. Report: `D:/AtelierDev/native-jobs-bulk-2026-10-15/material-dye-managed`.
- A real `C_1032_6_601`, `MPC_1015_6_001` and `NS_103100_Body_01` passed bulk save,
  native export and readback of curve keys/tangents, MPC parameters and every
  changed Niagara LUT. Source projects and isolated installation hashes matched.
  Report: `D:/AtelierDev/native-jobs-bulk-2026-10-15/bulk-native-final`.
- JavaScript syntax, DOM smoke, dependency consistency and whitespace checks pass.

Repeat the focused and native checks with fresh report directories:

```powershell
.\.venv\Scripts\python.exe tests/browser_smoke.py --jobs-bulk-only --report-dir _work/jobs-browser
.\.venv\Scripts\python.exe tests/window_job_smoke.py --report-dir _work/jobs-desktop
$env:ATELIER_DATA_DIR = 'D:\AtelierDev\phase-0-1'
.\.venv\Scripts\python.exe tests/native_material_dye.py --report-dir 'D:\AtelierDev\new-material-check'
.\.venv\Scripts\python.exe tests/native_bulk_smoke.py --report-dir 'D:\AtelierDev\new-bulk-check'
```

All native installation checks target report-local `test-mods`, never live game
mods. These are storage/pipeline checks, not an in-game visual certification.
Managed job locks remain process-local: concurrent instances need separate data
directories. Legacy untracked callers and shader-index background work are not
converted into managed jobs. Repatch's optional import-into-project mode becomes
uncancellable when its legacy project writes start; it is not a bulk-save
transaction. No new packaged executable or installer was produced in this pass.

## Disposable Windows installer verification

`tests/installer_smoke.py` runs only in a deliberately configured GitHub-hosted
Windows runner, with `ATELIER_DISPOSABLE_INSTALLER_TEST=1` and a new report
directory beneath `RUNNER_TEMP`. Do not set hosted-runner variables on a local
machine to bypass this restriction. An existing Atelier uninstall registration
in either user or machine registry view causes refusal; the helper never renames
or restores the host's registration. Failed fixtures are left for VM disposal.

The `.github/workflows/windows-installer.yml` workflow runs on its verification
branch or by manual dispatch. It downloads the exact
candidate and previous installers, validates their hashes, and supplies this form
of invocation inside its disposable VM:

```powershell
python tests/installer_smoke.py `
  --installer "$env:RUNNER_TEMP/candidate/AtelierSetup.exe" `
  --previous-installer "$env:RUNNER_TEMP/previous/AtelierSetup.exe" `
  --previous-sha256 c4ddcb3741333b608f353681c1175de3502d847b4f5f8e8c9e2e4b7a746ba177 `
  --payload-manifest tests/fixtures/installer/studio-0.3.4-installerfix.json `
  --report-dir "$env:RUNNER_TEMP/installer-smoke"
```

The check exercises real clean installation, native WebView2 first launch,
running-app upgrade from the previous installer, same-version reinstallation,
and uninstall. It verifies manifest payload hashes, selected-directory detection,
stale program-file removal, synthetic project/configuration preservation, and
browser preference preservation before any reload of the upgraded first page.
Desktop and Start Menu shortcuts must target each installed fixture and disappear
on uninstall; reinstallation must replace the running native window's process.
Uninstall must remove every manifest program file except the retained seed file.
The previous application creates its own browser profile. No personal browser
cache or real game/project data is imported; this does not claim reproduction of
a historical stale HTTP cache. Python optimization must remain disabled because
functional checks use assertions.

Reports include a flushed `stages.jsonl`, `results.json` with both installers'
before/after SHA-256 hashes, installer logs, and native-window screenshots.
Page-error results cover errors observed after listeners attach, not all early
startup errors.
Native tests require WebView2 and Playwright's Python package for CDP attachment;
they do not launch a separate Playwright Chromium browser. Test success must come
from the workflow result, not from source inspection or a syntax parse.
Recent WebView2 releases ignore environment debugging flags for elevated apps.
After admission, the helper sets an `Atelier.exe`-specific HKLM WebView2 debugging
policy inside the disposable VM only; VM disposal removes it. The shipped
installer never adds this policy. See Microsoft's
[elevated-host override rules](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/security#for-an-elevated-host-app-use-appropriate-override-flags).

The installer's `PrepareToInstall` hook matches running Atelier processes to the
full executable path in the chosen installation directory. It requests normal
`WM_CLOSE` from matching main windows and waits on the process handles for up to
90 seconds, including when an Atelier window has already closed. Refusal or timeout
stops the update before any payload changes. `/NOCLOSEAPPLICATIONS` skips this hook.

This installer-side compatibility path is necessary for previously shipped
executables: changing only the new application's close handler cannot repair an
upgrade while the old executable is still running. Hosted tests must leave the
old application running so this behavior is exercised by the actual installer.

Verified release candidate (15 October 2026):
[workflow run 38804866757](https://github.com/tendo625/Atelier/actions/runs/38804866757)
passed on fresh Windows Server 2022 and 2025 VMs, using their existing WebView2
131 and 154 runtimes. Both passed all 14 packaging checks and the complete native
install/upgrade/reinstall/uninstall flow, including usable initial setup,
shortcuts, retained synthetic files/preferences, and replacement process IDs.
Each fresh install matched all 414 payload hashes; upgrades/reinstalls matched
413 program files while retaining the user-edited seed. Both uninstall checks
removed all 413 owned payload files. Installer logs report no required restart.
The exact tested EXE is 120,307,350 bytes, SHA-256
`3f11d382c23f75c3bde291a002bf4ae391a1e6fd7851b4eef814c4ff7b98ff80`.
Installer source is `6a92e6a310fcd0c88a7fc7e8924b4d65f7e0b24e`; its unchanged
application payload was built at `7f4898a6f5047942c425225f81fd71fc62b7cf8a`.
The test harness revision was `d5288ce9d21e54176aabb147dffd96a2f9963a0a`.
These checks used synthetic projects and fixtures; game rendering/export remains
outside the installer verification scope.


## Contextual Model Studio (16 October 2026)

The viewer is a separate editing workspace using local surface tokens in
`gui/viewport.css`. Header Save changes owns all pending colours, including
materials hidden by a different mesh choice. Select a part or material group
to reveal its inspector; Advanced parameters retains exact shader controls
and the existing full material editor. Model and View settings are exclusive
menus. Loading and save feedback is inline; closing or replacing a material
load still cancels browser and native work. Skins open with one mesh; combine
parts explicitly in Model. Rig identifiers are preserved when pairing chromas.

`tests/viewport_inspection_checks.py` covers grouped part drafts, entered hex
roundtrips through the ACES display curve, both themes, compact layouts,
menu dismissal/focus, camera framing, comparison, capture/restore/cancel,
bloom cleanup and real decoded idle tracks. `tests/native_viewer_smoke.py
--design-checks` uses configured game data to verify actual material matching,
mesh selection, original/wipe comparisons and standing-idle playback in the
packaged WebView2. All writes in the UI regression tests use disposable data
or intercepted save requests. Native design checks create only in-memory
colour drafts and revert them; they never save or install a game mod.

Native capture checks verify the actual encoded PNG/WebP before intercepting
the final download anchor, so Windows Save As itself is a manual check.
The standalone browser suite verifies actual downloads.

Model replacement import offers three independent options, all enabled initially:
keep the original skeleton, preserve compatible weights, and keep original morph
targets. Choices are stored on the replacement object in the saved Blender model
and respected by subsequent builds. Disabling the skeleton option still requires
matching bone names and hierarchy; disabling weights transfers all weights from
the original. Morph preservation decodes UE5 compressed GPU morph buffers, maps
their position and normal deltas to replacement geometry, updates cooked CPU
counts, and preserves original names and reference order. Saved rest positions,
vertex IDs and source LODs maintain correspondence through editing and decimation.
The preview GLB includes sparse morph accessors. Unsupported metadata layouts fail
validation before publication. Changed facial geometry still requires an in-game
animation review; automated checks do not establish facial likeness or rig quality.

`tests/test_morphs.py` covers known-format bit packing, malformed data, vertex
reordering, saved correspondence, UV seams, barycentric projection and quantized
counts. `AtelierNative morph-check` is an independent CUE4Parse-based verification
reader, used only by the checks. Native checks rebuild available LODs,
package and independently extract a mod, and compare its morph identities, CPU
counts, skeleton and decoded deltas against that reader.

## 0.4 release verification (16 October 2026)

The [final release workflow](https://github.com/clownfetus/Atelier/actions/runs/38870854575)
built application commit `8e26d87636c735320b553ffbfeeb12e8d901c55c` for Windows and Linux.
All 22 backend suites and 10 focused browser checks passed. The browser regression
imports consecutive textures and checks that the grid, thumbnails, banner and
existing sidebar rows retain their DOM identity.

Windows 2022 and 2025 passed clean install, running upgrade from 0.3.5, reinstall
and uninstall, including all 503 payload hashes and retained synthetic user data
and browser preferences. Linux passed its AppImage build and native startup on
Ubuntu 24.04; Wine-dependent asset workflows remain a separate runtime check.
The installer SHA-256 is
`9aa8fe4918b680337b233bdfb04584f01cd55acba4b6644e923275ba26af1cad`.
The AppImage SHA-256 is
`76717d20eebd47b6e25006e80e7928c314f32b5fd370a510af0263ad947aee9e`.
Release documentation changes after that build do not alter the tested payload.
The release assets include source, SHA256SUMS.txt and VERIFICATION.json.

## Trust workflow checks

`tests/test_project_trash.py` verifies byte-identical restoration, both project
layouts, metadata/selection, conflicts, interrupted deletion, retention and archive
exclusion. Trash lives inside `<project>/.atelier-trash`; remove/restore routes
use the existing project reservation and write lock.

Run `python tests/browser_smoke.py --trust-only --report-dir <folder>` for real
disposable-file Undo, themed confirmation paths and the three-panel setup.
These checks also run in the full browser suite. `tests/dom_checks.js` awaits
editor leave promises; it still rejects server calls after a declined answer.
Fixtures use a synthetic key, and no setup payloads or keys are logged.

`tests/test_search.py` covers HTTP UTF-8 decoding, accent-insensitive grouping,
caps/counts, index and catalogue replacement, and an active index builder. Its
550,000-row benchmark measures cached 3–4 character queries against a 100 ms
median budget. Search builds its own compact table without holding the index
builder's lock, and rebuilds it when either immutable generation changes.

`python tests/browser_smoke.py --find-only --report-dir <folder>` checks global
search keyboard/stale-response behavior, explicit folder scope, roster filters,
Continue and costume fallbacks. It is also included in the full browser suite.

## Custom texture native export verification (18 October 2026)

`tests/native_custom_textures.py` exercises the real UAssetTool, installed game
templates and current mapping, without substituting native calls or source data.
The 83.09-second Windows run passed all six check groups. Evidence, native tool
hashes, compiled/readback JSON, decoded images and the three built containers are
under `D:/AtelierDev/custom-texture-export-20261018/report`; `verification.txt`
summarizes the run and `results.json` records the exact material import links.

The source material was
`Characters/1015/1015502/Materials/MI_1015502_Equip_01`. Two 64×64 custom images
used its BaseColor (DXT1) and Normal (BC5) templates. After choosing a folder and
name, each image was replaced again to verify that its package location remained
saved. Both textures were then staged with the material, built through the
production `build_mod` path and unpacked using the native IoStore reader.

The chosen folder `/Game/Marvel/Atelier/NativeCustomCheck/UserChosen/Textures`
survived readback exactly. BaseColor still pointed to `T_ChosenPaint_D` and Normal
to `T_ChosenPaint_D_Normal`, both as Texture2D imports with the correct package
outer. Their parameter indices stayed -21 and -23 respectively. All other texture
parameters and material colours/scalars were retained. Both decoded textures kept
their dimensions, native formats and pixel hashes. Authored project hashes and
game container size/timestamp snapshots remained unchanged.

Rerun with configured isolated application data and a fresh report directory:

```powershell
$env:ATELIER_DATA_DIR = 'D:\AtelierDev\custom-texture-export-20261018\appdata'
.\.venv\Scripts\python.exe tests/native_custom_textures.py --report-dir 'D:\AtelierDev\custom-texture-native-new-report'
```

`--material`, `--slots`, `--folder` and `--name` select another case. The check
rejects an existing report directory and outputs inside the game's Paks folder.
It publishes only into the report, copies global script containers for readback,
and never installs into the game. This verifies native build/readback; it does
not constitute an in-game rendering test or coverage of other texture formats.

## Native model feature checks (21 October 2026)

`tests/native_viewer_smoke.py --source` runs the current checkout in a hidden
WebView2 window, using real game mesh, material, texture and animation routes.
The existing `--exe` mode still tests a packaged executable. Use configured,
isolated app data with an active project and a `test-mods` destination. Fresh
data must have completed setup, including its AES setting. Release notes are
acknowledged through their normal control before the model is opened.

```powershell
.\.venv\Scripts\python.exe tests/native_viewer_smoke.py --source `
  --data-root 'D:\AtelierDev\phase-0-1' `
  --report-dir 'D:\AtelierDev\new-native-viewer-check' --design-checks

$env:ATELIER_DATA_DIR = 'D:\AtelierDev\phase-0-1'
.\.venv\Scripts\python.exe tests/native_model_workflows.py `
  --report-dir 'D:\AtelierDev\new-native-model-check'
```

The model workflow creates a disposable project, exports a packed Blender scene,
authors a small geometric change, imports it on the original skeleton, builds
and unpacks all LODs, checks Skin Swapper when its template and publisher's flag
allow it, restores the original, and verifies section hiding/restoration. It
never installs a mod. `--mesh` selects another supported character mesh.
Reports must be new directories outside the game's Paks folder. The scripts
read the installed game; successful readback does not establish in-game rendering.

See [the feature verification report](archive/verification/2026-10-21/feature-verification-2026-10-21.md)
for results, the cold-preview and simplifier fixes, evidence locations and limits.

## Identity, HDR and Blender texture checks (22 October 2026)

`tests/native_identity.py` compares browser/Python identities across the installed
game's recognized ID folders and captures the actual legendary skin library.
`tests/native_blender_texture_choice.py` checks that disabling project texture
copies preserves existing paint, packs it in Blender and adds only model files.
`tests/native_hdr_textures.py` builds HDR cubemaps and a material into an isolated
mod, then checks every face/mip with the pinned independent CUE4Parse reader.
The latter needs the pinned .NET SDK and the CUE4Parse checkout that `scripts/toolchain.py install` uses.

All three accept `--data-dir` and a fresh `--report-dir`. Use configured,
isolated data, with a report-local test-mod destination for the HDR check.
See [results, commands and supported HDR layouts](archive/verification/2026-10-22/identity-hdr-blender-verification-2026-10-22.md).
