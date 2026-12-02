# Recolour Texture: Colour Regions Design

**Date:** 2026-12-02  
**Scope:** Small-to-medium feature in `atelier/handlers/texture_recolour.py`, `atelier/web/routes_viewport.py`, `gui/viewport-recolour.js`, `gui/viewport-inspection.js` / `gui/viewport.js`, `gui/assembly.css`, plus unit tests and an updated Spider-Man tutorial (`docs/tutorials/first-recolour.md`).

---

## Intent & Why

Modders want to recolour individual coloured areas of a costume (such as turning Spider-Man’s red and blue panels into solar orange and emerald green) directly inside Atelier without opening an external image editor — while leaving black webbing, dark charcoal trim, skin, and neutral details like white goggles untouched.

Today, `Recolour texture` blends a single colour over the entire diffuse texture:
- `Hue` protects neutral blacks and whites, but flattens the whole texture to one hue.
- `Overlay` and `Soft light` can split red and blue into two colours, but tint off-white goggles and lift dark charcoal seams.

Many Marvel Rivals costumes (including default Spider-Man `1036001`) have no material Dye Regions, so `Recolour texture` is the only built-in way to recolour them.

---

## Goals, Non-Goals & Anti-Goals

### Goals
- Let users isolate one or more colour regions on a diffuse texture with a **one-click colour picker** on the 3D model (or diffuse preview) **or** a **Detect colours** shortcut.
- Hold multiple colour-region swaps **together** in one non-destructive recipe (e.g. Red → Solar Orange and Blue → Emerald Green on the same texture), always baking fresh from the untouched game original.
- Provide a simple **Tolerance** slider per region to tighten or widen the colour match.
- Protect neutral blacks, dark charcoal trim, and whites/greys automatically so only coloured suit areas change.
- Keep existing `Whole texture` recolouring and saved `project.json` recipes 100% backwards-compatible.
- Follow up by updating [first-recolour.md](../../../docs/tutorials/first-recolour.md) and its screenshots to showcase this workflow on Spider-Man.

### Non-Goals
- No freehand mask painting brushes, polygon lassos, or UV paint tools.
- No separate mask-overlay render pass or channel-editing workbench.
- No changes to the game export format (output remains an ordinary edited PNG in the project, compatible with **Compare**, **Process S maps**, and **Review mod**).

### Anti-Goals
- **UI bloat:** Turning the compact `Recolour texture` drawer into a Photoshop layer stack.
- **Lighting-polluted colour picks:** Sampling shaded 3D screen pixels instead of the unlit source diffuse texture (which causes shadowed red to pick as brown and breaks matching).
- **Hard jagged mask edges:** Binary thresholding that creates stair-stepped fringes around webbing and seams.

---

## Constraints

- **British English** in all UI copy (`Colour regions`, `Detect colours`, `Recolour`).
- **Cross-platform:** 3D click picking must work identically on Windows WebView2 and Linux WebKitGTK (cannot rely on `window.EyeDropper`).
- **Non-destructive baking:** Every preview and save in `texture_recolour.py` must continue baking from the untouched game original PNG so recipes remain editable and reversible.
- **Performance:** Preview bakes run on 1024px thumbnails in pure NumPy and must stay snappy (~50–150 ms) with up to 6 regions.
- **No motion invariant violations:** Keep changes outside the motion system (`docs/motion-v2/SPEC.md`).

---

## Approaches Considered

1. **Approach 1 — Click-to-pick colour regions only:** Clean minimal UI with `Whole texture | Colour regions` toggle, 3D click picker, and per-region Tolerance slider. Simple, works on every costume, requires clicking each colour manually.
2. **Approach 2 — Auto-detected swatches only:** Automatic colour clustering on the diffuse texture with no manual picker. Fast on flat 2-colour skins, unreliable on busy/gradient costumes.
3. **Approach 3 — Hybrid: 3D click-to-pick + `Detect colours` shortcut *(Chosen)*:** Same compact colour-region list as Approach 1, plus a small **Detect colours** button that pre-fills the texture’s dominant non-neutral colours so users can start immediately on clean skins *or* click exact spots on complex ones.

---

## Design

### 1. Recipe Format (`atelier/handlers/texture_recolour.py`)

Extend the existing recipe schema backwards-compatibly:
- **Whole-texture recipe (unchanged):**
  ```json
  {"colour": "#3F6FD8", "mode": "color", "strength": 1.0, "curve": [[0,0],[1,1]]}
  ```
- **Colour-regions recipe:**
  ```json
  {
    "regions": [
      {"source": "#C72429", "colour": "#FF6A00", "mode": "hue", "strength": 1.0, "tolerance": 0.35},
      {"source": "#1F57AD", "colour": "#18D858", "mode": "hue", "strength": 1.0, "tolerance": 0.35}
    ],
    "curve": [[0,0],[1,1]]
  }
  ```
- Validation rules (`recipe()`):
  - Accepts either the legacy whole-texture shape OR a `regions` list of 1–6 items (`source` `#RRGGBB`, `colour` `#RRGGBB`, `mode` in `MODES`, `strength` `0..1`, `tolerance` `0.05..1.0`).
  - Optional top-level `curve` applies after all regions are composited.

### 2. Soft Colour-Region Mask & Neutral Protection (`texture_recolour.py`)

For each region `{source, colour, mode, strength, tolerance}`:
1. Convert original texture RGB and `source` RGB to HSV (pure vectorized NumPy, no extra dependencies).
2. **Hue distance** `dh` (circular distance in `0..0.5`):
   - `max_dh = 0.03 + tolerance * 0.22` (at default `0.35` → ~±39° hue window; smooth feather over the outer 35% of the window via `smoothstep`).
3. **Neutral protection** (automatically excludes blacks, charcoal seams, and white/grey goggles):
   - Compute pixel chroma/saturation `S` and brightness `V`.
   - When `source` itself is chromatic (`S_src >= 0.15`, the normal suit case): smoothly gate mask weight by pixel saturation (`smoothstep(0.08, 0.22, S)`) and deep-black luminance (`smoothstep(0.05, 0.14, V)`). Pure blacks, dark webbing, and white/grey lenses receive `weight = 0`.
   - *(Edge case: if a user deliberately picks a near-neutral colour `S_src < 0.15`, fall back to Euclidean RGB distance so picking grey/white still works predictably.)*
4. **Multi-region compositing:**
   - Compute each region’s effective alpha `a_i = mask_i * strength_i` and blended RGB `c_i = blend(orig, colour_i, mode_i)`.
   - If overlapping masks sum above `1.0` at a pixel, normalize weights by `sum(a_i)` so boundaries blend smoothly without clipping:
     `out = orig * (1 - clamp(sum_a, 0, 1)) + sum(w_i * c_i)`.
   - Apply optional `curve` LUT at the end.

### 3. Sampling & Auto-Detection Helpers (`texture_recolour.py` & `routes_viewport.py`)

Add two lightweight endpoints on the existing `/api/texture_recolour` surface:
- **`POST /api/texture_recolour/sample`** (`{game_rel, u, v}`) → samples a small 5×5 median patch around `(u, v)` on the untouched original diffuse PNG (robust against single-pixel compression noise or hairline webs) and returns `{ok: true, colour: "#RRGGBB"}`.
- **`POST /api/texture_recolour/detect`** (`{game_rel}`) → downsamples the original diffuse PNG to 128×128, filters out neutral pixels (`S < 0.20` or `V < 0.12`), bins remaining pixels into a 36-bin hue histogram weighted by `S * V`, picks up to **3–4 well-separated peak hues** (at least ~45° apart, each covering ≥2% of chromatic pixels), computes each peak’s representative `#RRGGBB`, and returns `{ok: true, colours: ["#C72429", "#1F57AD"]}`.

### 4. UI & 3D Picking (`gui/viewport-recolour.js`, `gui/viewport.js`, `gui/viewport-inspection.js`)

- Add a compact segmented toggle at the top of **Recolour texture**: **`Whole texture` | `Colour regions`**.
- In **`Colour regions`** mode:
  - Action row: **`Pick from model`** (primary toggle button; crosshair cursor on 3D viewport + status hint *"Click a colour on the model, or press Esc to cancel"*) and **`Detect colours`** (secondary button).
  - Clicking on the 3D model while pick mode is active intercepts the raycast hit (`hit.uv` on the selected material’s mesh), calls `/api/texture_recolour/sample`, exits pick mode, and appends a new row (`source = picked`, `colour = picked`, `mode = 'hue'`, `strength = 1`, `tolerance = 0.35`).
  - Clicking the **Diffuse** texture card in the bottom Assembly strip while pick mode is active also samples `(u, v)` from click position on the card thumbnail as a fallback.
  - Each row stays compact:
    - `[Source swatch]` `→` `[Target colour picker + hex]` `[Blend ▾]` `[Remove ×]`
    - `Tolerance` compact range slider (`5%–100%`, default `35%`) + live readout
  - Dragging Tolerance or changing target colour/blend updates the live 3D preview via the existing debounced `/api/texture_recolour/preview` flow.
  - Existing **`Tone curve`**, **`Apply recolour`**, **`Cancel preview`**, and **`Restore original texture`** controls work identically for both modes.

---

## Calls Made (Confirm or Override)

- **Default blend mode per picked region:** `Hue` (preserves natural shading & crisp edges; all 6 modes remain selectable per row).
- **Tolerance preview feedback:** Live 3D recolour updates as you drag (no separate neon mask-flash overlay, keeping the panel simple).
- **Max colour regions per texture:** 6 rows.
- **`Detect colours` initial target colour:** Pre-fills each detected region with its own source colour (so nothing shifts until you pick a new target colour), and populates up to 4 well-separated chromatic peaks.
- **Target worktree:** Implement on `d:\AtelierDev\readme-tutorial-audit` (the 1.2.13 branch), then update `docs/tutorials/first-recolour.md` and its Spider-Man screenshots once the feature is verified.

---

## What’s Left to the Builder

- Exact CSS spacing/alignment in `gui/assembly.css` so colour-region rows fit cleanly in the narrow right-hand inspector without horizontal overflow.
- Unit test coverage in `tests/` for mask math, neutral protection (pure black, charcoal, white goggles), multi-region overlap normalization, `detect_colours` peak separation, `sample_uv`, and legacy recipe backwards compatibility.
- End-to-end Playwright verification on Spider-Man (`1036001`) confirming Red → Solar Orange and Blue → Emerald Green keep black webbing and white goggles untouched.
