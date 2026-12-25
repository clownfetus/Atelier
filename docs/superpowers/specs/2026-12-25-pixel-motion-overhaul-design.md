# Atelier Pixel Motion Overhaul — Design Specification

**Date:** 2026-12-25  
**Base revision:** `7b48fb39` (Atelier 1.2.27) on branch `atelier_animation_overhaul`  
**Owner:** Thiago (product & taste sign-off)  
**Scope:** Full presentation-layer overhaul of **all** animations across Atelier 1.2.27 — hero/boot/glyph choreography, retiring-window-to-Mod-tray shrink flights, live export relay, everyday UI chrome, 16 brand-new animation moments, and targeted visual/styling polish — powered by one cohesive Google Pixel–inspired expressive spring system in `Full` mode while keeping `Calm`, `Off`, built-in High Contrast, OS reduced-motion, and forced-colours clean and accessible.

---

## 1. Intent and the Why

Atelier 1.2.27 currently stacks six separate motion layers (`gui/motion/assembly/`, `gui/motion/north-star.js`, `gui/motion/asset-handoff.js`, `gui/motion/enhancements.*`, `gui/polish.*` / `gui/continuity.*` / `gui/north-continuity.js`, and `gui/ai-glow.css` / `gui/ai-motion.js`). In day-to-day use:
- Everyday UI feels timid (120 ms / 6 px dialog slides, ~1 px folder emblem shifts, flat damped clip-paths).
- Retiring editor windows shrinking into the Mod tray (`asset-handoff.js`) morph linearly, stall before launch, fly in a flat straight line with zero arc or squash-and-stretch, land with a faint 1 px ring, and cover only Material/Mesh/Library-texture — leaving Curve, VFX, TexOpt, Recolour, Audio, Add Asset, S-Maps, and Bulk Edit without tray flights.
- Fast launches skip any real opening boot moment (only showing a tiny 32 px header entrance), and hero/export clicks feel like smooth slides instead of physical **clacks**.
- Overlapping systems compete on the same elements (`north-continuity.js` tab underlines vs `at-detent-plate`; noisy `ai-glow.css` uplights/shimmers layered on top of `atmospheric.css` and `contact-trace.css`; paint/layout-heavy `box-shadow` and `height` animations).
- Many everyday interactions (project switches, breadcrumbs, tray multi-select, Mods drawer, Command Palette cascade, copy/capture confirmations, guided stepper progression, 3D model arrival, Audio/VFX play/pause & stops, notice banners, empty states, changelog, undo/redo) have little or no motion.

**Why this overhaul:** Thiago wants **all** animations in Atelier — plus targeted visual polish so the UI looks sharper at rest — to feel **noticeable, tactile, and genuinely fun like the opening animation when you switch on a Google Pixel**: bold geometric shapes that drop, split, orbit, morph, bounce, stretch, cock wide to opposite sides, and slam shut with an unmistakable physical **click**.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
1. **True Pixel boot & B1 Twin-Jaw Side Clamp hero choreography:** Every `Full`-mode launch opens with a non-blocking, click/key-dismissible ~2.2 s **B1 Twin-Jaw Side Clamp** centre-stage boot show while the Library loads underneath; header replay, assembly glyph states (`busy`, `success`, `warning`, `error`, `info`), per-asset loaders (`mesh`, `texture`, `material`), Settings motion preview, and the live Export Review relay/finale all share the same expressive B1 physics (drop → split & orbit/morph → wide lateral twin-jaw cock → anticipation hold → accelerating inward **side-clamp snap** → 24 ms hitstop → recoil + Contact Light comic halftone + geometric confetti sparks).
2. **Playful Window-Shrink-to-Mod-Tray & Piece Flights everywhere:** Upgrade `gui/motion/asset-handoff.js` to a 4-phase elastic contour morph-shrink → seal-pop & cock → high parabolic Pixel arc with velocity squash-and-stretch → bouncy tray catch with sparks — and extend verified piece flights to **every** saving editor and workflow (supporting both rendered-pixel previews and pixel-optional solid piece contours, multi-flight cascades for batches, and in-dialog/Workspace-dock targets when an overlay covers `#sidebar`).
3. **Cohesive Pixel-spring physics across EVERY UI surface in `Full` mode:** One shared analytical spring engine (`gui/motion/springs.js`) + CSS `linear()` spring tokens (`gui/tokens.css`) driving every dialog, editor, drawer, popover, menu, toast, stretchy detent tab, button, jelly switch, checkbox, slider, card, all 17 folder emblems, Mod tray seating/folding/composition strip, rolling counters, elastic rolling progress discs, view/folder transitions, first-run setup blocks, and 3D Model Studio framing/Worklight/Material Ball.
4. **16 brand-new animated moments + targeted visual polish:** Bring static studio moments to life while unifying segmented tracks, modernising Mod-tray rows and the 6 px composition strip, softening radii & upgrading jelly switches, decluttering noisy `ai-glow.css` glints, adding overshoot breathing room, and migrating paint/layout-heavy animations to GPU-composited transforms/opacity.
5. **Honest states & strict accessibility:** `Calm` stays quiet and damped (retaining `planner.js` clear routes); `Off`, built-in High Contrast (`data-palette="contrast"`), `prefers-reduced-motion: reduce`, and `forced-colors: active` stay completely still and flat.

### Non-Goals
- No changes to Python backend routes, asset processing, IoStore/pak/Blender pipelines, project/sidecar formats, security guards, or texture/material/3D rendering accuracy.
- No external JS animation libraries or build steps (pure vanilla JS + CSS, zero new dependencies).
- No changes to canonical brand colours (`#4F80CC`, `#45AB91`, `#EB9A72`), Inter/Fragment Mono typography, British English copy, or underlying app workflows (no new Library multi-select workflow, no layout restructuring).

### Anti-Goals
- **Input-blocking spectacle:** Never delay clicks, typing, saves, focus transfer, Escape dismissal, or export receipts waiting on an animation. Every launch boot overlay or flight cancels synchronously on any click, key press, wheel, or resize.
- **Mushy “slide into place” clicks:** Completion and seating impacts must accelerate into contact and recoil sharply — never softly decelerate into a flat stop.
- **Fake success or resurrected windows:** Never form the status `A`, turn green, or burst confetti on timers, cancelled jobs, skipped/warning exports, failures, or reopened past receipts. Never revive a retired editor window or launch flights on failed/no-op saves.
- **Idle frame leaks or accessibility regressions:** Zero `requestAnimationFrame` loops at rest; full contrast compliance across all 7 built-in palettes (light & dark) and 1024×768 / 900×600 compact layouts.

---

## 3. Approaches Considered

1. **Approach 1 — Expressive Spring Overhaul inside Motion v2:** Upgrade to bouncy spring physics everywhere while keeping all 10 [SPEC.md §1](../../motion-v2/SPEC.md) constraints unchanged (no intermediate geometric morphs, strict 14u Working clearance, no confetti sparks, no card hover lift). *Rejected: caps Pixel-boot playfulness below Thiago’s target.*
2. **Approach 2 — Full Theatrical Playground (Selected by Thiago):** Everything in Approach 1, plus explicitly relaxing selected SPEC §1 visual constraints in **`Full` mode only** so Atelier’s pieces can drop, split, orbit, morph through playful geometric shapes, cross cleanly in fixed layer order, burst colourful geometric sparks on earned hero wins, shrink/arc every saving editor joyfully into the Mod tray, lift cards on hover, animate 16 previously static moments, and polish supporting UI styling.
3. **Approach 3 — Hero Choreography Only:** Upgrade only startup, logo, glyph, and export while leaving everyday chrome and editor handoffs quiet. *Rejected: leaves everyday interaction stiff.*

Within Approach 2, Thiago reviewed live interactive browser prototypes comparing three physics flavours (**A: Elastic Boot**, **B: Full Pixel Morph Show**, **C: Kinetic Toybox**) and two click refinements (**B1: Twin-Jaw Side Clamp** vs **B2: Seat-Then-Bolt**), choosing **Approach 2 + B1 — Twin-Jaw Side Clamp**, **1A (True Pixel boot on every launch)**, **2A (Playful window-shrink & piece flights across all saving editors)**, and the full **Visual & Styling Polish** pass.

---

## 4. Constraints and Motion v3 Amendments

### Hard Invariants Preserved (Non-Negotiable)
- **Fixed layer order:** `blue` (tile) back → `teal` (mesh) middle → `disc` (material) front, always.
- **Canonical resting mark & palette:** Master A / Small A geometry (`scripts/brand_mark.py`) and `#4F80CC` / `#45AB91` / `#EB9A72` remain exact at rest.
- **The `A` is earned:** Only confirmed `succeeded` with zero skipped items forms the status `A`. Launch boot and header replay remain explicit non-status brand moments (category colours only, never green).
- **Shape first, then colour:** Terminal status colour arrives only after the shape clamps/forms.
- **Working never looks like `A`, `!`, or `X`.**
- **Only `busy` (and Stage `warning` standing wobble) loops:** Every terminal state, boot overlay, spark burst, flight, and UI transition settles to **zero** active rAF callbacks.
- **Immediate state, focus, and truthfulness:** Controls, status text, focus traps, and `inert` flags update synchronously; `docs/north-star/reference/atelier_brand_identity_sheet.html` stays byte-identical (SHA-256 unchanged, retained as the archived historical reference).
- **Strict policy gate (`Full` / `Calm` / `Off` / High Contrast / OS overrides):** All Approach 2 theatrical relaxations, springs, sparks, blur, and flights run **only when `effectiveMode === 'full'` and `data-palette !== 'contrast'`**. `Calm` keeps restrained damped transitions; `Off`, `data-palette="contrast"`, `prefers-reduced-motion: reduce`, and `forced-colors: active` stay flat, still, and instant.

### Explicit `Full`-Mode Amendments to `docs/motion-v2/SPEC.md` §1
Documented in a new Motion v3 / Expressive Playground section of `docs/motion-v2/SPEC.md`:
1. **Geometric primitive morphing (amends §1.1 & §3.4):** In `Full` mode, pieces may morph smoothly between canonical Atelier outlines and opaque geometric primitives (circle, squircle, rounded pill, 4-point star) during Boot, Working, Loaders, and Complete transitions.
2. **Playful orbits, arcs & crossings (amends §1.4):** In `Full` mode, pieces may orbit, leap on arcs, and cross cleanly in front of one another (preserving fixed layer order + surface-colour halo) rather than enforcing 14u no-crossing paths during Working/Boot. Resting poses (`info`, `A`, `!`, `X`) preserve exact resting clearances.
3. **Geometric confetti sparks & Contact Light (extends §1.1 / D21):** On `Full`-mode Stage confirmed `success`, Launch Boot, Header Replay, 100% counted progress, first-run block lock-in, and verified tray-flight landings, crisp opaque geometric sparks (dots, pills, diamonds) may burst cleanly alongside Contact Light and settle completely to zero frames.
4. **Expressive chrome, card hover & pixel-optional window-to-tray flights (amends D17 / quiet hover & 1.2.27 strict-pixel flight rule):** In `Full` mode, cards, folder emblems, interactive controls, and all saving editors use tactile spring lift, press-squash, parabolic flights (using real rendered pixels where present and clean solid canonical piece contours/tokens where an editor has no canvas/image), and bouncy micro-performances while keeping reading plates opaque and artwork un-tinted.

---

## 5. Complete System Architecture & Surface-by-Surface Specification

### 5.1 Shared Spring Physics, Sparks & Policy Gate *(new `gui/motion/springs.js` + `gui/tokens.css`)*
- **`gui/motion/springs.js`** (loaded in `gui/index.html` right after `gui/motion/timing.js`, attaching `window.AtelierMotion.springs`, `window.AtelierMotion.sparks`, and `window.AtelierMotion.animate`):
  - **Central policy helper `AtelierMotion.isExpressive()`:** Returns `true` iff `!document.hidden`, `AtelierMotionPolicy.mode() === 'full'`, `document.documentElement.dataset.palette !== 'contrast'`, and neither `prefers-reduced-motion: reduce` nor `forced-colors: active` matches. (Mirrored in CSS via `:root[data-motion-mode="full"]:not([data-palette="contrast"])`.)
  - **Analytical damped spring solver:** `solve(t, zeta, omega)` normalised to `[0, 1]` plus `frames(builder, opts)` for Web Animations API.
  - **Interruption-safe runner:** `AtelierMotion.animate(el, frames, opts, slot)` cancels any prior animation on `(el, slot)`, retargets from live computed state where applicable, and auto-cancels/settles on `atelier:preferences`, `visibilitychange`, `prefers-reduced-motion`, `forced-colors`, palette change to `contrast`, and `pagehide`.
  - **Shared geometric burst helper:** `AtelierMotion.sparks.burst({x, y, count, radius, colours, host})` spawns `count` (4–16) crisp GPU-composited geometric shapes (circle, rounded pill, diamond) on a top-layer-safe container (`host || topOpenDialog || document.body`, `position: fixed; pointer-events: none; z-index: var(--studio-layer-top)`), animating strictly via `transform` + `opacity` with guaranteed cleanup on finish, cancel, visibility hide, or policy cut. Zero idle DOM nodes or rAF loops.
  - **CSS `linear(...)` spring tokens in `gui/tokens.css`** (with overshoot `cubic-bezier` fallbacks where `linear()` is unsupported):
    - `--spring-pop` (`ζ = 0.48, ω = 15`, 340 ms) — dialogs, popovers, menus, toasts, cards appearing, breadcrumb pills, banners.
    - `--spring-snappy` (`ζ = 0.62, ω = 17`, 260 ms) — buttons, chips, checkboxes, chevrons, tab settles, quick confirmations.
    - `--spring-bouncy` (`ζ = 0.42, ω = 14`, 420 ms) — folder emblems, tray seating/catch, badges, progress pop, empty-state hop, project chip.
    - `--spring-clamp` (`cubic-bezier(0.75, 0, 1, 0.35)` accelerating snap + spring rebound) — twin-jaw contact, latches, tray catch.
    - `--spring-jelly` (`ζ = 0.38, ω = 16`, 400 ms) — toggle switches, rolling disc squash recovery, swatch/pin arcs.
  - **Our call:** Existing `--studio-motion-*` and `AtelierMotion.ease` tokens stay intact for `Calm` mode and backwards compatibility; expressive overrides apply exclusively under `:root[data-motion-mode="full"]:not([data-palette="contrast"])`.

---

### 5.2 Boot Experience, Header Replay, Assembly Glyph & Live Export Relay

#### A. True Pixel Boot on Every Launch (`gui/motion/surface-adapters.js`, `gui/motion/logo-entrance-ui.js`, `gui/motion/north-star.js`) *(Decided: 1A)*
- **Every `Full`-mode launch** (warm cached open or cold container indexing, excluding High Contrast / Calm / Off / hidden tabs / first-run setup overlay) plays a non-blocking, centre-stage **~2.2 s B1 Twin-Jaw Side Clamp** boot overlay (`#atelier-boot-stage`, `position: fixed; inset: 0; pointer-events: auto` over a subtle themed scrim) while the Library loads underneath:
  1. `0–430 ms`: Copper disc drops from above and squashes wide (`1.36 × 0.70`) at centre.
  2. `430–1180 ms`: Disc splits into 3 colourful geometric shapes (blue squircle, teal pill, copper disc) orbiting playfully and morphing smoothly into the canonical Atelier tile, mesh, and disc.
  3. `1180–1500 ms`: Copper disc seats cleanly at centre while **both** blue tile (`−108u`, `−5.5°`) and teal mesh (`+108u`, `+5.5°`) draw wide to opposite sides.
  4. `1500–1575 ms`: Crisp **75 ms anticipation cock** (`±10u` extra pull-back).
  5. `1575–1670 ms`: **Hard accelerating inward twin-jaw side clamp** (`easeIn`, 95 ms) overshooting `+6u / −6u` to pinch the copper disc tall (`0.76 × 1.28`).
  6. `1670–2200 ms`: **24 ms impact hitstop**, whole-mark punch (`1.10`), outward recoil (`−3.5u`) & lock home, Contact Light 26° comic halftone wave + ripple + 16 geometric confetti sparks — in category colours (never green) — followed by a brisk 180 ms spring-dissolve reveal into the already-loaded Library.
- **Zero friction & smart handoff:**
  - Any `pointerdown`, `keydown`, `wheel`, `visibilitychange` (hidden), or motion-mode cut **immediately dismisses** the boot overlay and reveals the interactive Library on the very same frame (never delays `init()`, API calls, or input).
  - When the 2.2 s boot stage plays on launch, `logo-entrance-ui.js` skips its duplicate 1.1 s miniature header replay so two B1 shows never play back-to-back. (If the boot stage wasn’t shown — e.g. Preview in Settings — `logo-entrance-ui.js` / `glyph.entrance()` plays the crisp ~1.1 s miniature B1 Twin-Jaw Clamp inside the 32 px mark box.)
  - If cold container indexing (`data.total > 0` in `#startup-splash`) is still running after the boot flourish completes, the boot overlay hands off cleanly to `#startup-splash`, where the Stage glyph runs the playful Pixel orbit/morph Working loop beside the rolling progress disc until indexing completes.

#### B. Assembly Glyph Engine (`gui/motion/assembly/pieces.js`, `engine.js`, `glyph.js`, `planner.js`)
- **84-point aligned geometric morph library (`pieces.js`):** Precompute normalised 84-point outlines for circle, squircle, rounded pill, 4-point star, and `X` bar aligned clockwise from top-centre to `BRAND.tile` / `BRAND.mesh` so `ringOf()` morphs smoothly with zero twisting.
- **Engine architecture (`Calm` vs `Full`) *(Our call)*:**
  - **`Calm` mode** keeps the existing `planner.js` + `Head`/`Bench`/`Ramp` quiet Motion v2 engine untouched (preserving `assembly_planner_checks.py` and calm predictability).
  - **`Full` mode** uses the new Pixel choreography directly and **retargets mid-orbit immediately** on any new state (`success` / `warning` / `error` / `info` / `Off` cut): instead of locking `await this.moving` for an entire 2.4 s orbit, `Engine.run()` snapshots the live painted pose + morph factor and arcs smoothly into the target within **≤ 640 ms** (never cutting with a visual pop, always honouring immediate status text and responsiveness).
- **States in `Full` mode:**
  - *Working (`busy`, Stage & Inline ≥ 48 px):* Playful ~2.4 s Pixel orbit & geometric morph loop (squircle / pill / 4-point star ↔ tile / mesh / disc) with velocity squash-and-stretch. Never aligns into `A`, `!`, or `X`.
  - *Working (`busy`, Compact 32–47 px & Micro < 32 px):* Bouncy sequential Pixel-dot hop wave (each piece arcs upward 2.5–3.5 px with tiny landing squash in a rhythmic wave).
  - *Per-Asset Loaders (`Full`, ≥ 32 px):*
    - *Mesh:* Teal block hops 26u, tilts ±6° with spring overshoot, snaps clean halo-width fracture cuts with recoil, clamps shut with a bounce.
    - *Texture:* Blue tile hops up, splits into 5 colour-plate bands (`PLATES`) that fan out with elastic stretch, then cascade back top-to-bottom with bouncy overshoot snapping each back to `#4F80CC`.
    - *Material:* Copper disc rolls 46u along baseline with 28% velocity stretch, bright clipped specular sweep, and elastic bounce off end stops.
  - *Complete (`success`):* From Working/Loader (~1.05 s to impact), pieces arc cleanly from their live pose into the **B1 cocked side stance** (`±100u`, `±5.5°`, disc centred) → **65 ms anticipation hold** → **90 ms accelerating twin-jaw side clamp** pinching the disc → **24 ms hitstop** → recoil + lock + staggered Complete green wash (returning to category colours after celebration; Micro holds green) + Stage Contact Light + ripple + 16 geometric sparks inside `<svg>`.
  - *Warning (`warning` → `!`):* Pieces hop into the vertical stack with expressive rubbery teeter-totter swing (`±8°` decaying on a damped spring into the standing Stage wobble; one crisp swing at Inline), turning amber once stacked.
  - *Error (`error` → `X`):* Tile and mesh morph into bars, draw wide to opposite sides, **clamp shut into ±42°** with a sharp horizontal mechanical rattle (±9u decaying over 320 ms) while the disc pops onto the crossing and turns rose.
  - *At rest (`info`):* Quick bouncy hop settle into `mesh · tile · disc` row, then zero rAF frames.

#### C. Header Replay, Settings Inspect & Live Export Relay (`gui/motion/north-star.js`, `gui/export-review.js`, `gui/motion/export-feedback-ui.js`)
- **Header Click/Enter/Space Replay (`north-star.js` `mount()`):** Upgraded to the full ~2.2 s **B1 Twin-Jaw Side Clamp** + Contact Light + geometric sparks (Escape cancels cleanly, zero layout shift on `#topbar .studio-brand`, `Calm` subtle chroma pulse, `Off`/High Contrast still mark).
- **Settings “Inspect logo assembly” (`#assembly-preview`, `north-star.js` `drawPreview()`) *(Our call)*:** Update the scrubber and keyframe jump buttons (`gui/index.html` `data-time`) to inspect B1’s exact `2200 ms` timeline (`1670 ms` Impact / `1810 ms` Halftone / `2200 ms` end), while keeping `docs/north-star/reference/atelier_brand_identity_sheet.html` untouched as the archived historical sheet and noting the B1 update in `docs/north-star/README.md`.
- **Live Export Relay (`export-review.js`):**
  - Relayed asset pieces fly from the review table rows on higher buoyant parabolic arcs with velocity squash-and-stretch (`1.20 × 0.84`), punchier `seatLanding`, and livelier `makeRoom` spring jostle.
  - **Relay docking pose *(Our call)*:** `stageFitPiece` docks relayed pieces into a crisp **pre-cocked triad** (`±65u`, disc centred) that visibly **pulls wide to `±108u` and slams shut** with B1’s Twin-Jaw Side Clamp once the export confirms `succeeded` (~1.05 s finale). When no prior relay occurred, `playStage` runs the full ~2.2 s B1 show.
  - **Export Finale colour *(Our call)*:** `playStage` stays in **category colours + full jewel/halftone Contact Light + geometric confetti sparks** with a Complete green ripple ring (keeping the status sentence green and rich piece colours vibrant; inline/micro `engine.js` `success` keeps the brief green wash). Receipt text, paths, and **Show exported files** stay live from frame 0; reopened receipts, skips, failures, and cancellations stay still.
- **Build Button (`export-feedback-ui.js`):** Pops with a spring pulse on result; when the glyph clears after 1.8 s, the button icon springs cleanly back in.

---

### 5.3 Retiring-Window-to-Mod-Tray Shrink Flights & Asset Handoffs (`gui/motion/asset-handoff.js`, `gui/motion/material-save-ui.js`, `gui/motion/enhancements.js`, and EVERY saving editor) *(Decided: 2A)*

#### A. New `audio` Piece Shape & 4-Phase Choreography in `gui/motion/asset-handoff.js`
- Add a canonical `audio` piece shape (`#AA98E8` violet capsule with crisp flat opaque waveform bars) to `AtelierMotion.microPiece()` in `gui/motion/enhancements.js` (keeping `audio` distinct from `other` in flights and badges without breaking existing Mod composition strip counts for non-audio mods).
- Upgrade `asset-handoff.js` to support **both** rendered-pixel previews AND **pixel-optional solid canonical piece contours** (for retiring editors without a `<canvas>`/`<img>`), a **concurrent multi-flight pool** (up to 3 staggered pieces for batches instead of hard-cancelling a sibling piece in the same cascade), and **top-layer `<dialog>` hosting** (so flights inside `showModal()` dialogs like Audio Studio render inside the active dialog’s top layer instead of hiding behind it!).
- Every verified safety invariant remains intact: only fires on confirmed real saves/actions in expressive `Full` mode (never on errors, cancels, no-op saves, or High Contrast / Calm / Off), never resurrects a retired window, never blocks input, cancels synchronously on `pointerdown`/`keydown`/`wheel`/resize/scroll/mode-change.
- **4-Phase Pixel Shrink & Flight Choreography (~680–740 ms):**
  1. **Phase 1 — Elastic Morph-Shrink (0% → 44%):**
     - *Retiring editors (`contourShell`):* Crisp 35 ms anticipation breath (`scale 1.015`), then the 96-point modal contour morphs elastically from the rounded editor window into the **canonical piece silhouette** (42–46 px) with an opaque piece-coloured perimeter ring rolling smoothly inward over either the real captured preview pixels (Material Ball, Mesh Fit, VFX Motionboard canvas) or a clean piece-tinted drafting plate (Curve, TexOpt, Add Asset).
     - *Library cards (`packageFaces`):* Bouncy 3D origami fold along the crease into the blue texture tile.
     - *Persistent/open editors:* Crisp piece capsule pops directly off the saved preview/swatch/button with a quick spring swell.
  2. **Phase 2 — Seal Pop & Launch Cock (44% → 58%):**
     - At seal, the canonical piece **pops (`scale 1.24 → 0.92`) with a playful squash** and **tilts slightly opposite the launch vector** (cocking like a spring-loaded token).
  3. **Phase 3 — High Parabolic Pixel Arc (58% → 92%):**
     - Launches along a **multi-keyframe parabolic Bezier arc** (`36–78 px` arc lift scaled by travel distance) toward the exact visible target (Mod tray `.sb-thumb`, Workspace dock `.workspace-slot-visual`, or local in-dialog saved badge when the tray is covered).
     - Banks into its travel tangent (`±14°`) with elastic velocity stretch (`1.26 × 0.78` near peak speed) before scaling cleanly to thumbnail size.
  4. **Phase 4 — Tray Catch, Squash & Spark Pop (92% → 100%):**
     - On landing, the piece squashes into the thumbnail well (`0.76 × 1.28`), fires a crisp **coloured contact ring + 5 tiny geometric sparks** (`AtelierMotion.sparks.burst`), and triggers a coordinated **tray-row catch bounce** (`translateX(4px) scale(1.03, 0.97)` spring recoil) on the receiving `.sb-item` / `.workspace-slot` — owning that arrival cleanly in place of `.north-trace` so two animations never fight on the same row *(Our call)*. If no flight runs (e.g., row scrolled off-screen or background import), `.sb-item` uses upgraded `AtelierPolish.seat()`.

#### B. Complete Coverage Across EVERY Saving Editor & Workflow
| Surface / Editor | Trigger | Piece & Colour | Flight Behaviour |
| --- | --- | --- | --- |
| **Material Editor (`#material-overlay`)** | Confirmed save closing editor | Copper disc (`#EB9A72`) | Retiring window contour-morphs around live Material Ball sphere (or solid copper plate if fallback) → parabolic arc → Mod tray catch + sparks |
| **Mesh Fit Preview (`#mesh-edit-overlay`)** | Confirmed “Use replacement” | Teal mesh (`#45AB91`) | Retiring fit modal contour-morphs around WebGL fit snapshot (or solid teal plate) → parabolic arc → Mod tray catch + sparks |
| **Library Texture Replace / Drop** | Confirmed texture replace | Blue tile (`#4F80CC`) | Card pixels perform bouncy 3D origami fold → parabolic arc → Mod tray catch + sparks |
| **Curve Editor (`#curve-overlay`)** *(NEW)* | Confirmed save closing editor | VFX 4-point star (`#D98BCB`) | Retiring editor contour-morphs smoothly around curve preview into magenta 4-point star → parabolic arc → Mod tray catch + sparks |
| **VFX Motionboard (`#vfx-overlay`)** *(NEW)* | Confirmed save closing editor | VFX 4-point star (`#D98BCB`) | Retiring editor contour-morphs around Motionboard canvas (or solid magenta plate in MPC mode) → parabolic arc → Mod tray catch + sparks |
| **Texture Export Options (`#texopt-overlay`)** *(NEW)* | Confirmed save closing options | Blue tile (`#4F80CC`) | Retiring options modal contour-morphs into blue texture tile → parabolic arc → Mod tray catch + sparks |
| **Model Studio Recolour Save (`viewport-recolour.js`)** *(NEW)* | Confirmed texture recolour save | Blue tile (`#4F80CC`) | Pops blue tile from active recolour preview/Save control → parabolic arc to Workspace dock slot (or local Saved status badge when `#viewport-overlay` covers `#sidebar`) + sparks |
| **Model Studio Inline Material Save (`viewport.js`)** *(NEW)* | Confirmed inline material save | Copper disc (`#EB9A72`) | Pops copper disc from active material swatch/ball → parabolic arc to Workspace dock slot (or local Saved status badge when tray is covered) + sparks |
| **Audio Studio Clip Save (`audio-studio.js`)** *(NEW)* | Confirmed audio edit save | Audio capsule (`#AA98E8`) | Hosted inside the top-layer `<dialog>`: pops audio piece from waveform card → parabolic arc to the dialog’s Saved/Mod bank indicator + sparks |
| **Add Custom Asset (`add-asset.js`)** *(NEW)* | Confirmed custom asset added | Matching piece | Retiring dialog contour-morphs into matching piece (tile/mesh/disc) → parabolic arc → Mod tray catch + sparks |
| **Bulk Material Edit (`bulk-edit.js`) & S-Maps (`s-maps.js`)** *(NEW)* | Confirmed batch apply / S-Map pair | 1–3 staggered pieces (60 ms apart) | Launches crisp 1–3 piece cascade from the confirm action/button into the Mod tray (or local result badge when modal covers tray) + composition strip bounce |

---

### 5.4 Counted Progress Bars & Activity Ring (`gui/motion/progress-disc.js`)
- Elastic velocity stretch up to **34%** along the bar during rolls (`1 + 0.34·slope/peak`), juicy squash (`0.78 × 1.26`) with `--spring-jelly` rebound on every arrival.
- **100% live completion pop:** Reaching `1.0` live pops the copper disc `1.30×` with 4 tiny geometric sparks (never on already-100% initial mount or reset).
- Activity ring disc chases count updates with subtle elastic overshoot.
- `Calm` rolls cleanly without stretch/sparks; `Off` / High Contrast / reduced-motion steps immediately.

---

### 5.5 Everyday UI Chrome — Every Existing Surface Upgraded (`Full` mode)
1. **All 18 `.overlay` Modals & Every Native `<dialog>` (`continuity.css`, `continuity.js`, `north-continuity.js`, `dialog.js`, `command-palette.css`, `mods-drawer.css`):**
   - Replace the 120 ms / 6 px slide in `Full` mode with `--spring-pop` entrance (`scale(0.86) translateY(18px)` → bouncy overshoot → `1`, 340 ms) and snappy fold-out exit (`scale(0.92) translateY(10px)` + opacity, 160 ms). Backdrop dims smoothly over 160 ms.
   - Card-opened editors (`fromCard`) expand smoothly from the clicked card with spring settle over 280 ms.
   - Inline confirmation prompts (`.north-question`) pop in cleanly (`translateY(10px) scale(0.94)` → `--spring-pop`).
2. **Menus, Popovers, Search Dropdown & Tooltips (`timing.js`, `tooltips.js`, `search.js`, `viewport.css`):**
   - Anchor-aware spring-pop (`transform-origin` locked to trigger edge: top or bottom) combining `scale(0.88)` + `translateY(±10px)` + `--spring-pop` (280 ms in, 140 ms out). Dismissed menus/search results remain immediately inert.
3. **Toasts & Rolling Counters (`polish.js`, `polish.css`, `toast-glyph.js`, `material-save-ui.js`, `export-feedback-ui.js`):**
   - Toasts spring-bounce upward from bottom (`translateY(22px) scale(0.9)` → `--spring-pop`, 340 ms) with bouncy glyph pop and snappy downward fold-away exit.
   - Rolling digit counters (`AtelierPolish.count`) upgrade to `--spring-snappy` overshoot digit rolls.
4. **Stretchy Pixel Detent Tabs & Overlap Cleanup (`enhancements.js`, `enhancements.css`, `north-continuity.js`):**
   - **Remove duplicate tab animation:** Disable `north-continuity.js`’s `trackSelection()` underline flash on groups owned by `at-detent-plate` (`#app-pages`, `#viewport-inspect-tools .vp-segment`, `#settings-tabs`).
   - **Stretchy capsule pill:** `at-detent-plate` elongates horizontally mid-flight (`scaleY(0.86)` spanning up to 1.45× width across the gap) and bounces into the destination tab (~340 ms) across `#app-pages`, `#settings-tabs`, `#viewport-inspect-tools .vp-segment`, `.assembly-sidebar-tabs`, `#mb-channel-pills`, and `.mb-compare`.
5. **Tactile Controls — Buttons, Chips, Switches, Checkboxes & Sliders (`style.css`, `mods-drawer.css`, `creative-controls.css`, `enhancements.css`):**
   - Enabled buttons & chips: crisp hover lift (`translateY(-1.5px) scale(1.02)`), press squash (`scale(0.92, 0.90)` over 70 ms), and `--spring-snappy` release. Disabled buttons stay still.
   - Toggle switches (`.switch`): Material 3 Expressive jelly-stretch thumb (widens into a capsule while pressed, springs across with `--spring-jelly` overshoot on release).
   - Checkboxes: bouncy check pop (`scale(0.75) → 1.12 → 1`) on toggle.
   - Range sliders: thumb pops gently (`scale(1.18)`) on grab and springs back to `1.0` on release.
6. **Cards & All 17 Folder Emblems (`enhancements.css`, `style.css`, `workspace.css`):**
   - Cards (`.card`, `.workspace-hero`, `.workspace-costume`): spring hover lift (`translateY(-4px) scale(1.025)`) + press squash (`scale(0.96)`) gated to `@media (hover: hover)` and expressive `Full` mode (`Calm` stays flat).
   - All 17 folder emblems + plain folder flap upgraded to unmistakable 3–5 px multi-part geometric spring performances (`--spring-bouncy`) on hover/focus without modifying generated SVG markup (`scripts/folder_emblems.py` / `tests/category_icon_checks.py` stay intact).
7. **Library Navigation, View Switches, Hero Banner & Image Swaps (`continuity.js`, `continuity.css`, `workspace.js`, `catalogue-art.js`, `polish.js`):**
   - Directional folder navigation (`AtelierContinuity.library`): lively `±22 px` + `scale(0.985) → 1` spring glide (260 ms, retargetable on rapid Back/Forward spam), plus capped staggered wave pop-in on newly entered folders (first 18 visible cards, 16 ms stagger, ≤ 260 ms total; skipped on live search typing and initial hydration).
   - `Library ↔ Recolour costume` switch: coordinated spring entrance on incoming workspace header, steps, and picker cards (≤ 280 ms total).
   - Hero banner art & bottom colour rule: crisp spring-eased reveal; `swapImage()` keeps zero-blend top-down wipe + livelier 4-corner `registerFlash` bounce.
8. **Mod Tray Seating, Folding & Composition Strip (`polish.js`, `workspace-dock.js`, `enhancements.js`):**
   - `seat()` upgraded with bolder anticipation, +5 px slam overshoot, `--spring-bouncy` recoil, jelly thumb squash (`0.80 × 1.24`), and crisp text wipe.
   - `#tray-composition` segments use spring-overshoot FLIP transitions when counts change.
   - `elasticSwatch()` & `pinArc()` get higher parabolic flight, mid-air stretch (`1.28 × 0.78`), and landing bounce + micro-sparks.
9. **First-Run Setup Wizard (`setup-wizard.js`, `identity.css`):**
   - Stage blocks (tile / mesh / disc) Condense materialisation gets spring pop + 4 mini sparks when each real check passes, culminating in a playful B1 header lock-in when all 3 pass.
10. **3D Model Studio, Material Ball, Assembly Worklight & GPU Cleanup (`viewport-inspection.js`, `viewport-effects.js`, `viewport-review-motion.js`, `material-ball-ui.js`, `assembly-worklight.js`, `ai-glow.css`, `north-continuity.js`):**
    - 3D camera `frame()` / double-click focus / view presets use a lightly-damped spring curve (~360 ms, ~2% crisp settle feel).
    - Assembly Worklight dot-train accelerates crisply along its routed path and pops the destination material/texture card swatch on arrival.
    - Material Ball undo snapback & lighting inspection sweeps use snappy spring easing.
    - Replace paint-heavy `box-shadow` keyframes in `ai-glow.css` (`ai-saved-emerald-pop`, `ai-clean-breathe`, `ai-scroll-shadow`) with GPU-composited pseudo-element `transform` + `opacity`; replace layout-thrashing `height` animation in `north-continuity.js` `resize()` with `clip-path`/`transform`.

---

### 5.6 16 Brand-New Animation Moments Across Atelier (`Full` mode)

1. **All remaining editor-to-tray shrink/arc flights** (Curve, VFX Motionboard, Texture Export Options, Recolour Costume, Inline Material, Audio Studio, Add Custom Asset, S-Maps, Bulk Edit — §5.3B).
2. **Project Switch Celebration (`app.js`):** Switching projects pops `#project-chip` with `--spring-bouncy` and cascades the newly loaded Mod tray rows in (first 10 visible rows, 18 ms stagger, ≤ 200 ms total).
3. **Pin / Unpin Folder Choreography (`library-pins.js`):** Pinning fires a vibrant bouncy `pinArc` from the folder’s emblem to `#home-pins` + pops the new pin chip in with tiny sparks; unpinning squashes and pops the chip cleanly away.
4. **Breadcrumb Pill Pop (`app.js`):** Navigating into a folder springs the newly appended breadcrumb crumb in from the right (`translateX(14px) scale(0.88)` → `--spring-pop`); navigating up bounces the active parent crumb.
5. **Mod Tray Multi-Select & Bulk Bar Entrance (`app.js`, `bulk-edit.js`):** Ctrl/Shift-marking edits in `#sidebar-list` (`.sb-item.marked`) pops the row’s selection edge & springs the `.sb-bulk` action bar + rolling selection count cleanly into view; toggling checkboxes inside `#bulk-overlay` pops each check badge crisply.
6. **Mods Drawer & Clean-Test Sandbox Switches (`mods-drawer.js`, `mods-drawer.css`):** Opening `#mods-drawer-panel` spring-drops from `#mods-drawer-btn`; toggling Clean-Test Mode bounces the amber sandbox banner & topbar dot; toggling installed mod switches uses the jelly switch + subtle row settle confirmation.
7. **Command Palette (`Ctrl+K`) Cascade & Preview Pop (`command-palette.js`):** Spring-pops `.cmd-modal`, cascades top visible results on open (first 8 items, 14 ms stagger), glides `.cmd-rail` with spring overshoot on arrow keys, and pops `.cmd-preview` content on selection change.
8. **Inline Action Micro-Confirmations (Copy path, Capture Poster/Spec Sheet, Send to Blender, Apply Look Preset):** Confirmed actions pop the button icon briefly into a bouncy green check + tiny sparks (450 ms) before flipping cleanly back (never firing on errors or cancellation).
9. **Recolour Guided Stepper Progression (`workspace.js`):** Completing Step 1 → Step 2 → Step 3 pops the finished step circle into a bouncy check badge, wipes the connector bar forward, and springs the newly active step indicator.
10. **Empty States Entrance Hop (`empty-glyph.js`):** When an empty state first mounts in expressive `Full` mode, the 3-piece glyph performs one playful rhythmic mini-hop (`mesh → tile → disc`, 45 ms stagger) before settling still at zero frames.
11. **"What’s New" Changelog Hero Reveal (`changelog.js`):** Opening `#changelog-overlay` pops the version badge with a spring shimmer and cascades highlight bullets in (≤ 260 ms total).
12. **Undo / Redo Directional Reverse-Bounce (`edit-history.js`, `polish.js`):** Triggering Undo or Redo gives the restored tray row, material control, or swatch a crisp opposite-direction spring nudge.
13. **3D Model Arrival Spring (`viewport.js`, `viewport-inspection.js`):** When a freshly decoded 3D mesh first reveals after loading, `modelRoot` performs a brief tactile `0.95 → 1.0` damped spring scale-settle (~320 ms, initial load only — never on orbit, pose swaps, camera presets, or captures).
14. **Play ↔ Pause Icon Bounce & Stop/Seek Pops (`audio-studio.js`, `vfx-motionboard.js`):** Crisp bouncy icon scale-pop on Play ↔ Pause toggles and tactile spring pop when selecting/adding VFX curve stops or clicking audio seek points.
15. **Top Notice Banner Slide-Down & Fold-Up (`style.css`, `patch-radar.js`, `app.js`):** `#patch-radar-banner`, `#usmap-update-banner`, and `#setup-issues` enter with a spring slide-down reveal and dismiss with a snappy fold-up instead of raw `hidden` cuts.
16. **Accordion / Disclosure & Chevron Flips (`style.css`, `mods-drawer.css`, `workbench.css`, `viewport.css`):** `<details>` disclosures and chevron buttons (`#mods-drawer-btn`, `#tray-controls-toggle`, inspector `<summary>` arrows) use `--spring-snappy` rotations and crisp content reveals.

---

### 5.7 Synthesized Motion Sounds (`gui/motion/foley.js`) *(Our call)*
- Remains **opt-in and off by default** (`atelier.foley`), expressive `Full` mode only, zero audio before a user gesture.
- Upgrade Web Audio voices to match the Pixel-spring overhaul:
  - `click()`: Crisper twin-jaw mechanical clack (dual transient + tight resonant thump + bright playful two-note marimba/bell chime) synced to the 24 ms hitstop.
  - `whoosh()` / `catch()`: Subtle soft air-flick + tactile latch thud for editor-shrink-to-tray flights and tray catches.
  - `pop()` / `toggle(on)` / `tab()` / `complete100()`: Cooldown-gated, low-volume marimba/bubble micro-tones for dialog pops, jelly switches, stretchy tabs, and 100% progress completion.

---

### 5.8 Visual & Styling Polish (Approved by Thiago)

Targeted styling upgrades that prevent spring clipping/clashes and elevate Atelier’s resting look while preserving all 7 built-in palettes (light & dark), contrast ratios (`4.5:1` text, `3:1` controls), High Contrast / forced-colours flat modes, and compact 1024×768 / 900×600 layouts:

1. **Unified segmented controls & tab tracks (`library-shell.css`, `settings-tabs.css`, `enhancements.css`, `viewport.css`):** One cohesive recessed rounded/pill track across `#app-pages`, `#settings-tabs`, `#viewport-inspect-tools .vp-segment`, `.assembly-sidebar-tabs`, `#mb-channel-pills`, and `.mb-compare` so the stretchy Pixel detent pill sits naturally at rest and in flight.
2. **Modernised Mod-tray rows & Composition Strip (`workbench.css`, `library-shell.css`, `enhancements.css`):** Upgrade `#sidebar-list .sb-item` from flat `border-radius: 0` divider rows to crisp rounded hover/selection plates (`border-radius: 10px`, subtle vertical gap and inner padding, keeping `content-visibility: auto` fast); lift `#tray-composition .mod-comp-bar` to a crisp `6 px` full-opacity pill bar with 2 px halo gaps.
3. **Friendlier Pixel / Material 3 Expressive proportions & depth (`tokens.css`, `style.css`, `continuity.css`, `mods-drawer.css`, `command-palette.css`):** Soften container radii slightly while preserving shape-by-purpose distinctions (`14 px` cards via `--studio-shape-large`, `20 px` dialogs/drawers via `--studio-shape-dialog`), upgrade `.switch` tracks to ~24 px tall jelly-thumb pill proportions, add `--studio-elevation-card-hover` for grounded hover lift, and add subtle modal scrim blur (`backdrop-filter: blur(4px)`, disabled under High Contrast, forced-colours, and `Off`/reduced-motion).
4. **Declutter competing ambient glow noise (`ai-glow.css`):** Prune noisy ambient uplights, modal top-bar white glints (`:is(.mesh-edit-modal, .mat-modal, #hero-theme-dialog)::after`), and hover glints (`.mat-restore:hover::after`) that fight `atmospheric.css`, `contact-trace.css`, and the new opaque Pixel geometry — keeping purposeful active-work/recording/wipe cues.
5. **Overflow & overshoot breathing room (`style.css`, `workbench.css`, `export-review.css`, `motion/progress-disc.css`, `motion/enhancements.css`):** Add 6–8 px inner padding inside `#grid-area`, `#sidebar-list`, `#workspace-heroes`, `#breadcrumbs`, and `#home-pins`; enable `overflow: visible` on emblem-only `.card-thumb`s (keeping `overflow: hidden` for image/portrait thumbnails), `.export-review-stage`, `#topbar .studio-brand`, and progress wrappers so hopping emblems, B1’s wide lateral jaw-cock, sparks, and stretched discs never clip.
6. **Settings “Preview motion” & Motion dial copy (`motion-preview.js`, `preferences.js`, `index.html`):** Expand Settings **Preview motion** with live triggers for **B1 Boot / Clamp** and **Window-to-Tray Flight** alongside the five glyph states and three asset loaders, update **Inspect logo assembly** (`#assembly-preview`) to B1’s `1670 / 1810 / 2200 ms` timeline, and keep British English helper copy accurate.

---

## 6. Calls Made by Us (For Thiago’s Quick Check)

1. **`Calm` stays quiet & retains `planner.js`; `Full` retargets mid-orbit immediately:** `Calm` keeps the existing quiet Motion v2 engine (zero regressions for calm users), while `Full` captures the live orbit/morph pose and arcs smoothly into the new state within ≤ 640 ms.
2. **High Contrast (`data-palette="contrast"`) stays completely flat & motion-free:** Aligns `springs.js` and `tokens.css` with existing 1.2.27 High Contrast policy (`north-star.js`, `tray_motion_checks.py`) so High Contrast suppresses expressive springs, sparks, blur, and tray flights just like `Off` / forced-colours.
3. **Export Stage Finale colours & Relay docking pose:** `playStage` stays in rich category colours + full jewel/halftone Contact Light + geometric sparks with a green ripple ring (keeping the status sentence green), and relayed pieces dock into a pre-cocked triad (`±65u`) that visibly pulls wide to `±108u` and slams shut on confirm.
4. **Settings `#assembly-preview` updated to B1 while archiving `atelier_brand_identity_sheet.html`:** Keeps the original identity sheet byte-identical on disk while making Settings’ scrubber inspect the actual new B1 timeline (`1670 / 1810 / 2200 ms`).
5. **Mod tray landing ownership:** When a flying window/piece lands on a `#sidebar-list` row, its catch bounce replaces `.north-trace` on that arrival so two effects never collide; saves without a visible flight use upgraded `AtelierPolish.seat()`.
6. **Motion sounds upgraded but kept opt-in (off by default):** Matches the new Pixel physics when toggled on in Settings without surprising users who want silence.
7. **Full docs, skills & test alignment:** Update `docs/motion-v2/SPEC.md`, `docs/north-star/README.md`, `gui/motion/README.md`, `docs/DESIGN_SYSTEM.md`, `.agents/skills/atelier-design-system/references/design.md`, and the 1.2.27 test suites whose `Full`-mode assertions lock the old restrained/still/straight-line behaviour (`tests/assembly_clearance_checks.py`, `tests/assembly_state_checks.py`, `tests/asset_package_flight_checks.py`, `tests/north_star_browser_checks.py`, `tests/polish_checks.py`, `tests/motion_placements_checks.py`, `tests/interface_roles_checks.py`, `tests/retired_surfaces_checks.py`, `tests/tray_motion_checks.py`, `tests/glyph_surfaces_checks.py`, `tests/empty_assets_motion_checks.py`, `tests/surfaces_checks.py`, `tests/logo_motion_checks.py`, `tests/material_save_motion_checks.py`, `tests/test_approved_motion.py`, `tests/test_atelier_view_cues.py`, `tests/desktop_smoke.py`) — keeping all functional, accessibility, `Calm`/`Off`/High-Contrast/reduced-motion, zero-idle-frame, and truthfulness tests strict.

---

## 7. What’s Left to the Builder

- Exact tuning of `ω` / `ζ` coefficients per control family and spark count/radius per glyph tier (`16 px` / `48 px` / `128 px`) so Micro/Inline stay crisp and unclipped.
- Exact CSS specificity and script load-order wiring in `gui/index.html` across all 7 built-in palettes (light & dark), Compact density, and 1024×768 / 900×600 viewports.
- Staging clean milestone commits on `atelier_animation_overhaul` (keeping Atelier runnable at every commit) and running full Playwright Chromium verification across all motion & UI smoke flags plus `tests/atelier_agent_skills.py` and Node syntax checks.
