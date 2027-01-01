# Atelier motion

Atelier's motion is one glyph made of three opaque pieces: the texture tile (blue), the mesh block
(teal) and the material disc (copper), one for each kind of asset a modder edits. While work runs
they come apart and try to fit. On a real success they click into an A, on a warning they balance
into a `!`, and on a failure they cross into an X. The rules, including the ten invariants every
change must keep, are in `docs/motion-v2/SPEC.md`; the decisions behind them are in
`docs/motion-v2/DECISIONS.md`.

The glyph is presentation only. Application code owns project state, requests and results; the
glyph is told what happened and never decides it. A glyph that can't mount leaves its host's own
text and fallback icon in place, so the interface stays usable without it.

## The glyph

| File | Job |
| --- | --- |
| `assembly/pieces.js` | Geometry and poses: the mark's outlines, the fits, the row, Micro's small-mark poses, framing |
| `assembly/planner.js` | Clear routes between poses, planned in short slices, with common routes planned in idle time |
| `assembly/engine.js` | One engine per glyph on one shared clock: each state's choreography, tiers, Calm and Off |
| `assembly/glyph.js` | The renderer and the public API |
| `assembly/assembly.css` | The halo and the glyph's box |

`AtelierMotion.glyph.mount(host, {state, asset, size, reducedMotion, surface, still, fromPose})` returns
`{set(state, {asset, fromPose}), replay(), destroy(), state}`. States are `busy`, `info`, `success`,
`warning` and `error`. `asset` is `mesh`, `texture` or `material`, only with `busy`, and only when
the surface truly knows it. Call `success` only for a real `succeeded` result, never from a timer.
`surface` names the colour behind the glyph if it isn't the page background; `--glyph-halo` does
the same from CSS. `still` places a result without animating it. `fromPose` seeds the engine with
live glyph-canvas coordinates (for example from the export relay layer) so fresh `warning` (`!`),
`error` (`X`) and cancelled transitions animate directly from the live on-screen pieces. A glyph's
`reducedMotion` is fixed when it's mounted, so a caller that follows a change of motion setting
mounts it again.

`AtelierMotion.glyph.entrance(host, {size, onDone})` is the header logo's entrance: once per launch,
in Full motion, while the window is visible. It ends on the still mark and then calls `onDone`.
Where it doesn't play, it mounts nothing, calls `onDone` at once and returns `null`.

The host gets `data-atelier-motion="glyph"` and `data-glyph-state`, `data-glyph-asset` and
`data-glyph-tier`. The tier comes from the host's height: Stage from 96 px, Inline from 32 px, Micro
below. Below 48 px, Working is the row with each piece nudging 1.5 px, because the moving fits need
the whole canvas and draw too small there; loaders still run from 32 px. A glyph's time stops while
it's off screen, while the document is hidden and once it has settled, and a settled glyph asks for
no frames. A state set meanwhile plays when the glyph comes back.

**Interruption (D7).** Status text and controls update the moment a result arrives. The glyph lets
the piece already in flight land (640 ms at most), then moves to the new state; cutting a move off
mid-flight makes the pieces pop. A busy state that follows the same busy state carries on, and a
result never animates twice. Only busy loops; results form once and hold still.

**Gaits.** Each piece travels its own way when it moves on its own (`travelTo`): the tile
registers, landing past its seat and above it and dropping in; the mesh is weighted, rocking back,
travelling heavily and tipping forward as it lands; the disc is elastic, stretching along its path
and squashing as it lands. Each still lands within 640 ms. A gait is scaled down, or left out,
wherever it would bring a piece nearer another than its planned path does (`holdsClear` in the
planner). The mesh's tip and the disc's squash run on after the landing, drawn over the pose
(`engine.shown()`, `engine.bend`), so they never hold up a new state. Calm travels plainly.

**Layers and fades.** The pieces always stack tile, mesh, disc. Nothing in the glyph fades or
dissolves, except the cross-fade that stands in for movement in Off and under OS reduced motion.

## Motion setting

Settings has a Motion dial: Full, Calm and Off. `AtelierMotionPolicy` (`../preferences.js`)
exposes `mode()`, `tier()` and `allows(n)` (Full is 3, Calm 1, Off 0) and sets
`data-motion-mode` on the root. OS reduced motion forces Off, and Settings says so beside the dial.
Calm keeps the shape and the colour of each result without the flourish; Off shows stills.

Settings also has Preview motion (`motion-preview.js`): real glyphs at 16, 48 and 128 px, the five
states, the three loaders and the logo's entrance. **Inspect logo assembly** uses
`AtelierNorthStar.drawPreview` for explicit playback and still frames (`1670 ms` impact, `1810 ms`
halftone screen, `2200 ms` total). The camera is local to Settings. The header uses `mount`,
expressive `Full` launches play the full-viewport `#atelier-boot-stage` 1A boot overlay once
(skipping any duplicate 32 px entrance), and a fresh clean export uses `playStage` (resuming at
`STAGE_FIT = 1180 ms` from the live relay choreography's `fromPose` when relayed pieces arrived)
while its live `data-glyph-tier` is `stage`. During a live Full export, docked relay pieces
escalate from a single-piece Solo rhythm through a coupled Duo duet to a full 3-body Triad orbit
and morph as distinct piece kinds and additional assets arrive; fresh `warning` (`!`) and `error`
(`X`) outcomes hand off directly from those live pieces into the SVG glyph, while reopened
receipts, `Off`, High Contrast, `forced-colors` and OS reduced motion remain still.
See the [North Star](../../docs/north-star/README.md).

`AtelierFoley` (`foley.js`) plays [optional motion sounds](../../docs/motion-v2/SPEC.md#6-sound-optional-off-by-default-full-motion-only).
The source effects were generated with OpenAI Sound. The porcelain, steel and digital layers were
trimmed, mixed and levelled into `foley.wav` (48 kHz mono, 16-bit PCM). Keep the
millisecond offsets and lengths in `cues` aligned with the WAV and leave silence
between regions. The two switch directions share one cooldown. `complete100()`
plays a short progress pulse. `click()` plays the full success chime once for
glyphs finishing together. All cues default to off and require `AtelierMotion.isExpressive()`.

## Where the glyph appears

| File | Surface |
| --- | --- |
| `springs.js` | Unified expressive policy gate `AtelierMotion.isExpressive()` (`Full` + `data-palette !== 'contrast'` + `!document.hidden` + `prefers-reduced-motion: no-preference` + `forced-colors: none`), analytical spring solver `AtelierMotion.springs` (`pop` `ζ=0.66, ω=14, 340 ms`; `snappy` `ζ=0.74, ω=16, 260 ms`; `bouncy` `ζ=0.56, ω=13, 420 ms`; `jelly` `ζ=0.54, ω=14, 400 ms`), slot-based runner `AtelierMotion.animate(el, frames, opts, slot)`, and top-layer-safe GPU sparks `AtelierMotion.sparks.{burst, clear}` |
| `export-feedback-ui.js` / `.css` | The Build button and operation toasts. A result holds 1.8 s, then the button's icon comes back |
| `material-save-ui.js` / `.css` | The glyph beside a Save button while it runs, and its result in a toast |
| `asset-handoff.js` | 4-phase parabolic Bézier window-to-tray flights (`sealAt 0.44`, `launchAt 0.58`, `landAt 0.92`; `680–740 ms` morph/fold, `480 ms` pop, `280 ms` return) wired across all 11 saving editors. Retiring contour plates are pixel-optional, flights host inside the top open `<dialog>` (falling back to `body`), `flyCascade(specs, staggerMs)` runs up to 3 concurrent flights, and `audio` uses its own `#AA98E8` pill-waveform piece silhouette. An overdue tray refresh cannot resurrect a retired window. |
| `toast-glyph.js` | A plain toast's icon becomes the small glyph, with the icon kept as the fallback |
| `spinner-glyph.js` / `.css` | Every `.spinner` is the Micro glyph, working; the plain ring in `style.css` shows only if it can't mount |
| `empty-glyph.js` / `.css` | The still glyph in empty places: the three pieces at rest (with a one-shot `12 px` sequential hop `teal → blue → disc`, `45 ms` stagger, under expressive `Full`), or the X when a place couldn't load |
| `empty-assets-ui.js` | The Mod tray's empty state, shown only when the application confirms the project is empty |
| `config-discovery.js` / `.css` | The setup-status check in Settings: the working glyph, Inline, while the request runs |
| `logo-entrance-ui.js` | Plays the `2200 ms` `#atelier-boot-stage` 1A boot overlay once on expressive `Full` launches (skipping any duplicate 32 px entrance and handing off cleanly to `#startup-splash` on cold indexing); falls back to the miniature ~1.1 s B1 header entrance if North Star boot is absent |
| `viewport-poster.js` | Model Studio opened from costume artwork: the artwork waits on the stage while the model decodes |
| `surface-adapters.js` | Startup beside the counted bar, the index failure notice and the update button in the topbar |
| `progress-disc.js` | Every counted bar and the Activity ring: the material disc rolls the fill forward to the count (SPEC §4.10), stretching up to `34%` (`0.34`) with a `400 ms` `jelly` settle in expressive `Full`, plus a `1.30×` pop, 4 sparks, and optional `complete100()` chime on live arrival at `100%` |
| `motion-preview.js` / `.css` | Settings: Preview motion |
| `../job-tools.js` | Activity rows: a glyph per job, kept across refreshes |
| `../mod-open.js` | Open a mod: a glyph per outcome row |
| `../viewport.js` | The 3D viewport's loader at Stage, on the dark stage |
| `../add-asset.js` | The selected texture, mesh or material loader beside the status while a custom asset is prepared |
| `../bulk-edit.js` | A rolling disc follows the review job's counts. Material saves use the material loader; other batches use the general working glyph |
| `../app.js` (`editorWorking`) | Beside an editor's Save while its own request runs: saves and resets, the material editor's replace (material loader) and its uploads, bakes and packs (texture loader), and texture export options (texture loader). Overlapping requests share one glyph. Opening an editor shows none |
| `../viewport-recolour.js` | The texture loader beside the status while a recolour saves |
| `../mesh-edit.js` | The mesh loader beside the status while a mesh replacement runs |
| `../s-maps.js` | A Mod tray progress row with the texture loader while S maps are planned and processed |

`docs/motion-v2/SURFACE_MAP.md` lists every surface with its tier and states.

## Colour and timing

`inks.js` (`AtelierInks`) is the colour maths: sRGB fitting and CIELAB distance. `../theme.js` uses
it to fit `--charge` to the card surface and `--charge-raised` to raised surfaces, and sets
`data-glyph-surface` (dark or light) on the root. `charge.css` holds the unmeasured defaults and the
edited corner, a plain triangle in the charge colour on edited rows, cards and portraits.

`timing.js` loads after `tokens.css` and before the controllers. It exposes `AtelierMotion.ease`,
`AtelierMotion.beatMs` (from `--motion-beat`), `AtelierMotion.exitMs` and `AtelierMotion.springMs`.
`enhancements.js` / `.css` provides canonical `microPiece` silhouettes (including `audio` `#AA98E8`
alongside `texture`, `mesh`, `material`, `vfx` and `other`) and the live 6 px `compositionStrip`.

## Continuity and polish

`AtelierMotion.polish.mount(host, {state, frames, duration})` (`../polish.js`) returns `setState`,
`destroy` and a completion promise. Replacing or removing a host cancels its previous effect; page
hide and reduced motion release active effects. View Transition names are transient and cleaned up
after completion or cancellation. The request or close a transition belongs to never waits for it.

`AtelierAIMotion.trace()` in `../ai-motion.js` owns the clipped bracket in Linked colours,
the Mod tray line or update edge and the return line in Review mod. Each is a single
decorative layer in Full. The tray compares paths within a project before choosing
a row or one summary cue. The review waits for explicit inclusion and revalidation.

`AtelierPolish.seat()` seats saved edits in the Workspace's Your mod dock, including Undo;
an existing edit only reseats when its saved version changes. `foldAway()` is the tray's inert
departing copy, reused by Restore and unpinning. Newly pinned folders get the short settle;
filters, label refreshes and initial hydration do not replay it. Quick Preview reuses the
top-edge image reveal after the image loads, as do Assembly View's texture thumbnails and the dye
preview when it arrives on its plate. Catalogue art's sharper copy (`../catalogue-art.js`) opens over
the original with the image swap an edited texture uses, but only when it finishes while the art is
on screen; one that was already waiting swaps in at once. A job that starts while Activity is open seats into the list
with `seat()`, its glyph taking the squash. Off and OS reduced motion show these changes at once.
Job glyphs and review bars are removed on hide, failure or completion, and resume the same
operation when its dialog reopens. Result notifications keep their existing ownership.

## Checks

Each flag runs one part of `tests/browser_smoke.py --report-dir <folder>`:

| Flag | Covers |
| --- | --- |
| `--north-star-only` | Brand controls, close-up, receipt tier changes, interrupted playback and the original identity sheet checksum |
| `--glyph-only` | Planner and clearance baselines, the glyph's promises and Preview motion, on the bare page in `tests/glyph_fixture.py` |
| `--assembly-only` | Glyph states, tiers and mounting rules in the app |
| `--glyph-surfaces-only` | Spinners, toasts, empty grids, Activity and the counted ring |
| `--working-panels-only` | Export, material save and the viewport loader, with their real hooks |
| `--asset-package-only` | Source pixels, package silhouette, exact tray routing, quiet fallback and retiring versus persistent editors |
| `--surfaces-only` | Startup, the index failure notice, the update button and folder icons |
| `--inks-dial-only` | Charge fitting on every preset and the Motion dial |
| `--logo-only`, `--empty-assets-only` | The logo entrance and the Mod tray's empty state |
| `--polish-only`, `--retired-only` | Continuity, and that the retired surfaces stay gone |
| `--motion-placements-only` | Custom assets, batch counts/saves, dock slots, pins, Quick Preview, editor and export-option loaders, recolour, mesh replacement, S maps, the dye preview, upscaled artwork, Activity rows and the replaced fades; Full, Calm, Off and lifecycle checks. Also included in `--polish-only`. Assembly View's thumbnails are in `--assembly-only` |
| `--showcase-only` | Showcase views and the success click |

`tests/test_inks.py` runs the colour maths in Node. `tests/desktop_smoke.py` and
`tests/frozen_smoke.py` probe the glyph in WebView2 and in the frozen bundle.
