---
version: "alpha"
name: "Atelier"
description: "Desktop modding studio for Marvel Rivals combining neutral Material 3 charcoal-and-paper surfaces, frosted floating layers, and earned Google AI-era energy cues."
---

# Atelier Design System

## Overview

Atelier is a precision desktop creative studio for inspecting and editing Marvel Rivals assets (textures, meshes, materials, VFX, and audio). The interface balances technical clarity with Google's AI-era visual language: calm, neutral reading and editing surfaces paired with luminous frosted floating chrome, unified soft contours, and chromatic energy cues that appear strictly when software is listening, computing, or celebrating a verified build.

The brand personality is crafted, tactile, and restrained. Colour belongs to three semantic domains—the three-piece Atelier mark (`#4F80CC` texture blue, `#45AB91` mesh teal, `#EB9A72` material copper), genuine status outcomes, and earned interaction/computation moments—never competing with the user's game artwork or material swatches.

## Colors

Atelier uses paired foreground/container Material 3 roles. Default **Charcoal & Paper** (`studio`) keeps neutral surfaces so game textures and material colours remain true; **Atmospheric** (`atmospheric`) adds an opt-in translucent midnight/alabaster canvas with cobalt uplighting.

- **Texture Blue (`#4F80CC`):** Texture tile piece, texture export studio accent, and texture category identity.
- **Mesh Teal (`#45AB91`):** Mesh block piece, Model Studio accent, and mesh category identity.
- **Material Copper (`#EB9A72`):** Material disc piece, material editor accent, and material category identity.
- **Charcoal Ink (`#0D151F`) & Studio Paper (`#F4F6F8`):** Primary light/dark canvas and high-contrast ink pair.
- **Energy Cobalt (`#2B7FFF`) & Electric Sky (`#69C9FF`):** Active computation uplight, rim light, and focus accent in Atmospheric and glow primitives.
- **Complete Mint (`#B6EBA8` dark / `#337136` light), Warning Amber (`#E6C35C` dark / `#7A6013` light), Error Rose (`#EC6A86` dark / `#C5193E` light):** Verified outcome states.

```yaml
colors:
  brand-texture: "#4F80CC"
  brand-mesh: "#45AB91"
  brand-material: "#EB9A72"
  energy-cobalt: "#2B7FFF"
  energy-sky: "#69C9FF"
  energy-emerald: "#00C868"
  energy-aqua: "#38E2E8"
  energy-amber: "#FFD014"
  energy-rose: "#FF5D8F"
  energy-violet: "#D85BFF"
  light:
    primary: "#0D151F"
    on-primary: "#F4F6F8"
    primary-container: "#DDE3EA"
    on-primary-container: "#0D151F"
    secondary-container: "#E6EAEF"
    on-secondary-container: "#0D151F"
    surface: "#F4F6F8"
    surface-container-lowest: "#FFFFFF"
    surface-container-low: "#FFFFFF"
    surface-container: "#EEF1F4"
    surface-container-high: "#E6EAEF"
    surface-container-highest: "#DDE3EA"
    on-surface: "#0D151F"
    on-surface-variant: "#4E5F73"
    outline: "#6A7C90"
    outline-variant: "#DDE3EA"
    error: "#C5193E"
    error-container: "#F8E3E7"
    on-error-container: "#7E1330"
  dark:
    primary: "#F4F6F8"
    on-primary: "#0D151F"
    primary-container: "#2A3847"
    on-primary-container: "#F4F6F8"
    secondary-container: "#212E3B"
    on-secondary-container: "#F4F6F8"
    surface: "#0D151F"
    surface-container-lowest: "#0A1018"
    surface-container-low: "#172331"
    surface-container: "#1C2936"
    surface-container-high: "#212E3B"
    surface-container-highest: "#2A3847"
    on-surface: "#F4F6F8"
    on-surface-variant: "#B4C0CE"
    outline: "#778BA3"
    outline-variant: "#24323F"
    error: "#EC6A86"
    error-container: "#4A2530"
    on-error-container: "#FBE3E8"
  atmospheric-light:
    surface: "#F6F8FC"
    surface-container: "#E7EEFC"
    on-surface: "#111318"
    primary: "#2B7FFF"
  atmospheric-dark:
    surface: "#03060E"
    surface-container: "#141A2B"
    on-surface: "#F5F7FB"
    primary: "#69C9FF"
```

## Typography

Atelier bundles **Inter** (variable optical sizing covering both text and display cuts) and **Fragment Mono** (for asset names, game paths, hex values, and keyboard shortcuts), loaded locally with zero CDN calls.

- **Sentence case** is used across UI labels, headings, group headers, and buttons. Uppercase tracking (`0.09em`) is strictly reserved for small technical kickers using `var(--studio-label-tracking)`.
- Numeric counts, timers, and byte totals use `font-variant-numeric: tabular-nums`.

```yaml
typography:
  display:
    fontFamily: "Inter"
    fontSize: "64px"
    fontWeight: 600
    lineHeight: 1.05
  headline:
    fontFamily: "Inter"
    fontSize: "36px"
    fontWeight: 600
    lineHeight: 1.05
  title:
    fontFamily: "Inter"
    fontSize: "20px"
    fontWeight: 600
    lineHeight: 1.4
  body:
    fontFamily: "Inter"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.5
  label:
    fontFamily: "Inter"
    fontSize: "13px"
    fontWeight: 500
    lineHeight: 1.4
  detail:
    fontFamily: "Inter"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.5
  micro:
    fontFamily: "Inter"
    fontSize: "11px"
    fontWeight: 500
    lineHeight: 1.4
  mono:
    fontFamily: "Fragment Mono"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.5
```

## Layout

The desktop shell opens directly into live content—no marketing hero banner—anchored by a single-line `56 px` `#topbar`, a `12 px` workspace gutter, the flexible `#explorer` asset library (`156 px` cards with `130 px` preview plates), and a resizable `240–520 px` `#sidebar` Mod tray. Tested viewports span `1024×768` to `1920×1080`.

```yaml
spacing:
  unit: "4px"
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "24px"
  gutter: "12px"
  toolbar-height: "56px"
  control-height: "36px"
```

## Elevation & Depth

Hierarchy relies on tonal surface steps, `1 px` hairline separators, and restrained frosted translucency on floating layers rather than heavy drop shadows:

- **Resting panes (`#explorer`, `#sidebar`, `.card`):** Solid tonal surfaces with `1 px` `--border` in default presets; translucent frosted glass (`blur(20px)`) over an ambient-uplit canvas in the `Atmospheric` preset.
- **Floating chrome (Command Palette, `#search-results`, `#ctx-menu`, `.vp-popover`, Model Studio HUD, Mods drawer, modals):** Frosted translucent glass (`backdrop-filter: blur(20px) saturate(135%)`) with a `1 px` specular hairline border and subtle top-edge light catch.
- **Anchored ambient uplights:** `#sidebar-footer`, `.at-import-stage`, `#startup-splash`, `#library-hero`, and `#continue-ribbon` use radial bottom uplighting and a `1.5 px` luminous bottom rim light instead of heavy elevation shadows.

## Shapes

A unified contour scale links hardware-inspired pills with soft-cornered studio containers:

- **Pills (`999px`):** `#searchbar`, `#app-pages` switcher, `.project-chip`, filter pills, and primary commit CTAs (`Review mod`, `Save changes`, `Edit all`).
- **Workspace containers (`12px`):** `#explorer`, `#sidebar`, resting `.card` tiles, and `#continue-ribbon` (`8px` for inner controls, fields, and preview plates).
- **Floating dialogs & popovers (`18px`):** Modals, Command Palette, `#prog-box`, and `#viewport-box`.

```yaml
rounded:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "12px"
  dialog: "18px"
  full: "999px"
```

## Motion & Micro-interaction

Purposeful choreography follows `docs/motion-v2/SPEC.md`. Pop-ups unfold out of the edge they belong to (`280 ms` unfold, `190 ms` fold) without fading; the three-piece assembly glyph communicates real job state (`busy`, `success`, `warning`, `error`).

- **Prismatic invocation halo:** A single 640 ms opacity pulse over a static spectrum stays at zero opacity before and after activation. It fires on entry into `:focus-within` of `#searchbar`/Command Palette or `:hover`/`:focus-visible` of enabled primary commit CTAs.
- **Stage Contact Light (D21):** At `Stage` tier (`>= 96 px`) in `Full` motion, a confirmed `succeeded` click ignites a pure-SVG jewel fill, seam-originating 26° comic halftone, luminous rim, and ambient stage aura that settles cleanly back to flat opaque category colours.
- **Audio save feedback:** One short pulse on Save edit after the current clip's save is confirmed, in Full only. Keep the saved text and leave the waveform neutral.
- **VFX track link:** Repeat the selected track's quiet edge in the inspector heading. Nothing moves or tints the plot or particle preview.
- **Motion policy:** `Full`, `Calm` (no flourish/spin/Contact Light), and `Off` / `prefers-reduced-motion: reduce` (instant static states).

```yaml
motion:
  state-change:
    duration: "120ms"
    delay: "0ms"
    timingFunction: "cubic-bezier(0.2, 0, 0, 1)"
  surface-enter:
    duration: "280ms"
    delay: "0ms"
    timingFunction: "cubic-bezier(0.16, 1, 0.3, 1)"
  surface-exit:
    duration: "190ms"
    delay: "0ms"
    timingFunction: "cubic-bezier(0.3, 0, 1, 1)"
  contact-light:
    duration: "1280ms"
    delay: "0ms"
    timingFunction: "linear"
```

## Voice & Content Strategy

- **Language:** British English across all copy (`colour`, `customise`, `recolour`, `initialising`).
- **Tone:** Direct, calm, and studio-practical—lead with user outcomes (`Review mod`, `Save changes`, `Continue editing`), never filler marketing prose or synthetic telemetry (`LIVE` dots, fake spinners).
- **Empty & error states:** Plain sentences naming what happened and the next concrete action (`Try again`, `Open settings`, `Clear filters`).

## Components

```yaml
components:
  searchbar:
    backgroundColor: "{colors.light.surface}"
    rounded: "{rounded.full}"
    height: "{spacing.control-height}"
  button-primary:
    backgroundColor: "{colors.light.primary}"
    textColor: "{colors.light.on-primary}"
    rounded: "{rounded.full}"
    height: "{spacing.control-height}"
  card-tile:
    backgroundColor: "{colors.light.surface-container-low}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
  floating-popover:
    rounded: "{rounded.dialog}"
    padding: "{spacing.xl}"
```

## Do's and Don'ts

- **Do** isolate all texture thumbnails (`.card-thumb`, `.sb-thumb`), colour swatches (`.mat-color-well`), and the 3D `#viewport-canvas` on solid opaque neutral plates so artwork colours stay 100% accurate.
- **Do** keep prismatic halos hidden at rest (`opacity: 0`) and disabled on disabled controls, `Calm`/`Off` motion modes, `prefers-reduced-motion`, and `forced-colors`.
- **Don't** apply raw negative or custom `letter-spacing` values in CSS—only `0` or `var(--studio-label-tracking)` are allowed by `tests/design_checks.py`.
- **Don't** insert `<canvas>` elements or CSS/WAAPI animations inside `.atelier-glyph` SVGs; drive all glyph motion and Contact Light strictly via the pure-SVG engine.
- **Don't** place glows, blurs, or hover transforms on scrolling asset grid `.card` items.
