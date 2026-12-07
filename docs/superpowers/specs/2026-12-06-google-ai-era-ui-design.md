# Design: Google AI-Era UI & Stage Contact Light for Atelier

> Superseded appearance decision: Atmospheric is now the first-run palette and the default independent workspace finish. Saved palettes stay selected, and High contrast or forced colours use flat surfaces. See [the design system](../../DESIGN_SYSTEM.md) for current behaviour.

**Date:** 2026-12-06
**Branch:** `google_ai_era_ui_atelier`
**Status:** Approved

## Intent & Approach

Bring Google's AI-era visual language—translucent frosted floating chrome, unified soft contours, transient prismatic invocation glows, ambient uplighting, Gemini Frontend Design restraint, and the **Chroma / Contact Light** completion flourish—into Atelier where it genuinely serves a desktop modding studio, without compromising artwork colour accuracy, performance, or existing presets.

- **Chosen approach:** **Approach 2 (Shared Layered Glass, Energy Chrome & `DESIGN.md` + opt-in `Atmospheric` preset)** paired with a formal **Motion v2 SPEC §1 / §4.3 amendment (D21)** allowing Stage-tier Contact Light.
- **Why this approach:** Keeps default **Atelier** Charcoal & Paper rock-solid and colour-accurate for everyday modding, gives every preset the softer contours, frosted floating layers, cleaner tonal hierarchy, and earned glows, and unlocks the deeper midnight-obsidian / frosted-pane glass experience via an opt-in **Atmospheric** preset.

## Goals, Non-Goals & Anti-Goals

- **Goals:**
  - Upgrade shared chrome across all themes with unified softer contours (`999px` pills for search/switchers/chips/primary CTAs, `12px` panes/cards, `18px` dialogs), frosted floating layers (`backdrop-filter: blur(20px)`), earned glows, and flatter tonal hierarchy.
  - Add an opt-in **Atmospheric** appearance preset (Light & Dark) inspired by `atmospheric-glass/DESIGN.md` and the Chroma / Contact Light prototype.
  - Integrate **Contact Light** (seam-ignited 26° comic halftone masked inside the 3 exact piece clips + jewel gradient bed + subtle luminous rim + soft stage aura) into real Stage-tier (`>= 96 px`) `succeeded` completions in `Full` motion.
  - Author a Google Labs `design.md`-compliant root `DESIGN.md` as the living design contract.
- **Non-Goals:** Changing asset pipelines, Python routes, project formats, Three.js shading/lighting, or card grid geometry (`156 px` cards / `130 px` thumbs stay exact).
- **Anti-Goals:**
  - Glows or glass tinting behind colour swatches, texture previews, dye pickers, or the 3D viewport canvas.
  - Permanent/idle rainbow borders at rest (all prismatic halos stay `opacity: 0` outside the entry pulse, even if hover or focus remains).
  - Ongoing `requestAnimationFrame` loops after completion (Contact Light settles cleanly back to flat so settled glyphs cost zero frames).
  - Any animation, glow, or backdrop blur breaking `Calm`, `Off`, `prefers-reduced-motion`, or `forced-colors`.

## Architecture & Workstreams

1. **Spec & Living Design Contract**
   - Root `DESIGN.md` conforming to Google Labs' `design.md` specification (YAML tokens + prose + Do's and Don'ts, British English).
   - `docs/motion-v2/SPEC.md` amendment (**D21 — Contact Light**): Invariant 1 preserves flat opaque pieces everywhere except Stage-tier (`>= 96 px`) `Full` motion `succeeded` completions, which ignite Contact Light and settle back to flat category colours.
   - `docs/DESIGN_SYSTEM.md` updated to record the contour scale, frosted floating chrome, earned glows, and `Atmospheric` preset.

2. **Shared Contours, Frosted Floating Chrome & Decluttering (`gui/`)**
   - Unified pill contours (`999px`) on `#searchbar`, `#app-pages`, `.project-chip`, filter pills, primary CTAs, and header action buttons.
   - Frosted `backdrop-filter: blur(20px) saturate(135%)` + `1px` specular borders strictly on floating layers: Command Palette, `#search-results`, `#ctx-menu`, `.vp-popover`, Model Studio floating stage HUD, Mods drawer, modals, `#prog-box`, and `.studio-tooltip`.
   - Tonal flattening of nested bordered boxes (`.roster-strip`, `.roster-filters`, `.workspace-steps`, `#workspace-choice`) and sentence-case hierarchy in place of decorative tracked ALL-CAPS kickers.

3. **Earned Google Glow Primitives (`gui/ai-glow.css`)**
   - One 640 ms prismatic opacity pulse over a static spectrum on interaction entry on focused `#searchbar`, `.cmd-search-bar:focus-within`, and enabled hovered/focused primary commit CTAs (`#install-btn`, `#workspace-review`, `#import-all-btn`, `#viewport-mat-save`, `#export-review-confirm`).
   - Ambient radial uplight + `1.5px` luminous bottom rim on `#sidebar-footer`, `.at-import-stage`, `#startup-splash`, `#library-hero`, and `#continue-ribbon`.
   - Hue-shifted active computation shimmer on running progress bars and Activity rings, silenced cleanly in `Calm`/`Off`/`prefers-reduced-motion`/`forced-colors`.

4. **`Atmospheric` Appearance Preset (`gui/theme.js`, `gui/index.html`, `gui/atmospheric.css`)**
   - 7th preset button (`data-theme-preset="atmospheric"`) with Light (`#F6F8FC` / `#E7EEFC` / `#111318` / `#2B7FFF`) and Dark (`#03060E` / `#141A2B` / `#F5F7FB` / `#69C9FF`) palettes.
   - Translucent frosted `#topbar`, `#explorer`, `#sidebar`, and `.toast` over an ambient-uplit canvas, with opaque neutral plates isolating `.card-thumb`, `.sb-thumb`, `.mat-color-well`, `.library-preview-stage`, and `#viewport-canvas`.

5. **Pure-SVG Stage Contact Light (`gui/motion/assembly/engine.js`, `gui/motion/assembly/glyph.js`)**
   - Pure-SVG implementation (zero `<canvas>` inside glyphs, zero CSS/WAAPI animations inside glyph SVGs) driven by `fx.chroma` (`140 ms` rise, impact hold, `540 ms` settle back to `0`).
   - Renders ambient radial piece auras behind the pieces and per-piece `<clipPath>` overlays (deep jewel gradient bed + seam-ignited 26° comic halftone dots + double-stroke luminous rim) strictly preserving tile → mesh → disc layer order.

## Verification Plan
- Update `tests/surfaces_checks.py` (`#explorer` radius `'12px'`), `tests/appearance_checks.py`, `tests/inks_dial_checks.py`, `tests/assembly_browser_checks.py` (7 presets including `atmospheric`), and `tests/assembly_state_checks.py` (Stage Contact Light lifecycle & settlement).
- Run Playwright suites (`--appearance-only`, `--surfaces-only`, `--glyph-only`, `--glyph-surfaces-only`, `--inks-dial-only`, `--library-only`, `--find-only`, `--working-panels-only`) and Python unit checks, and visually inspect Light/Dark screenshots of `Atelier` and `Atmospheric`.
