# Recolour Texture: Colour Regions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add one-click 3D/diffuse colour-region masking with per-region Tolerance sliders and a `Detect colours` shortcut to Atelier’s `Recolour texture` tool, then update the Spider-Man first-recolour tutorial and screenshots to showcase it.

**Architecture:** Extend `atelier/handlers/texture_recolour.py` backwards-compatibly to validate and bake an optional `regions` list using soft feathered HSV masks with automatic neutral protection, plus `sample_uv` (5×5 median patch) and `detect_colours` (36-bin hue-histogram peak finder). Expose `/api/texture_recolour/sample` and `/api/texture_recolour/detect` in `atelier/web/routes_viewport.py`, and add a `Whole texture | Colour regions` toggle with 3D raycast UV picking (`hit.uv`) and Diffuse-card click sampling in `gui/viewport-recolour.js`, `gui/viewport.js`, `gui/viewport-inspection.js`, `gui/assembly.js`, and `gui/viewport.css`.

**Tech Stack:** Python 3.15, NumPy, Pillow, Bottle (`routes_viewport.py`), vanilla ES modules + Three.js r185 (`gui/`), `unittest`, Playwright (Microsoft Edge).

**Spec:** [docs/superpowers/specs/2026-12-02-recolour-colour-regions-design.md](../specs/2026-12-02-recolour-colour-regions-design.md)

## Global Constraints

- Use British English in all UI copy (`Colour regions`, `Detect colours`, `Recolour`).
- Cross-platform picking: do not depend on `window.EyeDropper`; sample via UV coordinates on the unlit original PNG so Windows WebView2 and Linux WebKitGTK behave identically.
- Non-destructive baking: every preview and save starts from the untouched game original PNG; existing `project.json` whole-texture recipes remain 100% compatible.
- Preserve existing `.vp-recolour-status`, `.vp-recolour-apply`, and `.vp-recolour-feedback` DOM structure and `createViewportRecolour` contract so `tests/motion_placements_checks.py` stays green.
- Never touch `docs/motion-v2/` invariants or mutate `D:\Atelier`.

## Review Focus

- **Neutral blacks & white goggles protection:** On a chromatic target (e.g. `#C72429` red), pure black `(0,0,0)`, dark charcoal `(28,26,24)`, and off-white goggles `(238,236,232)` must remain untouched (0–1 LSB) regardless of Tolerance or Blend mode.
- **Wrapped / out-of-range UVs in `sample_uv`:** Models with tiled UVs (`u = 1.25`, `v = -0.1`) or edge UVs (`u = 0.0`, `v = 1.0`) must wrap/clamp cleanly without `IndexError` or `ValueError`.
- **Overlapping multi-region masks:** When two regions have wide Tolerance and overlap at a pixel (`sum(a_i) > 1`), weights must normalize cleanly without channel overflow or NaN.
- **Deliberately picking a neutral/grey colour (`S_src < 0.15`):** Must fall back to RGB-distance masking so picking grey/white still matches similar neutrals instead of producing an all-zero mask.
- **Monochrome / near-black textures in `detect_colours`:** A texture with no chromatic pixels must return `[]` cleanly rather than dividing by zero or raising.

---

### Task 1: Backend Colour-Region Masking, `sample_uv`, and `detect_colours`

**Files:**
- Modify: `atelier/handlers/texture_recolour.py:1-210`
- Test: `tests/test_texture_recolour.py`

**Interfaces:**
- Produces in `atelier/handlers/texture_recolour.py`:
  - `MAX_REGIONS = 6`
  - `recipe(colour=None, mode=None, strength=None, curve=None, regions=None) -> dict`
    - Legacy call `recipe("#3F6FD8", "color", 1, curve)` returns `{"colour": "#3F6FD8", "mode": "color", "strength": 1.0}` (+ optional `"curve"`).
    - Region call `recipe(regions=[{"source": "#C72429", "colour": "#FF6A00", "mode": "hue", "strength": 1.0, "tolerance": 0.35}], curve=None)` validates 1..6 items (`source`/`colour` `#RRGGBB`, `mode` in `MODES`, `strength` `0..1`, `tolerance` `0.05..1.0`) and returns `{"regions": [...normalized...]}` (+ optional `"curve"`).
  - `bake(image: PIL.Image.Image, spec: dict) -> PIL.Image.Image` — supports both whole-texture and `regions` specs; preserves alpha channel.
  - `sample_uv(image_or_path, u: float, v: float) -> str` — wraps `u % 1.0`, `v % 1.0` (`flipY=False`: `v=0` top, `v=1` bottom), takes a 5×5 patch median in RGB, returns uppercase `"#RRGGBB"`.
  - `detect_colours(image_or_path, limit: int = 4) -> list[str]` — downsamples to 128×128, ignores `S < 0.20` or `V < 0.12`, finds up to `limit` peak hues separated by ≥45° (each ≥2% of chromatic weight), returns uppercase `"#RRGGBB"` list (or `[]` if none).

- [ ] **Step 1: Write failing tests in `tests/test_texture_recolour.py`**

Add `ColourRegions`, `SampleUV`, and `DetectColours` test cases covering:
- `test_regions_recipe_normalises_and_rejects_invalid`: accepts 1..6 valid region dicts, rejects 0 regions, 7 regions, invalid `source`/`colour`, out-of-range `tolerance` (`0.01`, `1.5`, `True`), and mixing missing `regions` + missing `colour`.
- `test_two_colour_regions_swap_red_and_blue_while_preserving_blacks_and_whites`: builds a synthetic RGBA strip with Red `(200, 36, 41)`, Blue `(31, 87, 173)`, Black `(0, 0, 0)`, Charcoal `(26, 24, 24)`, and White goggles `(240, 238, 234)` with `alpha=180`; bakes `Red -> #FF7A00 (hue)` + `Blue -> #18D858 (hue)` at `tolerance=0.35`; asserts Red shifted to warm orange (`r > g > b`), Blue shifted to green (`g > r` and `g > b`), Black/Charcoal/White changed by ≤1 per channel, and `alpha == 180` everywhere.
- `test_overlapping_regions_normalise_without_clipping_or_nan`: two close-hue regions with `tolerance=1.0`, `strength=1.0` bake cleanly with finite uint8 pixels and no overflow.
- `test_neutral_source_uses_rgb_fallback`: picking `#808080` (`S < 0.15`) and targeting `#20CBB3` (`color` mode) changes grey `(128, 128, 128)` while leaving saturated red `(220, 30, 30)` unchanged.
- `test_sample_uv_wraps_coordinates_and_uses_median_patch`: 32×32 red image with a single black noise pixel at `(8, 8)` sampled at `u=0.25, v=0.25`, `u=1.25, v=-0.75`, and corners `(0.0, 0.0)`, `(1.0, 1.0)` returns `"#C82020"` without error.
- `test_detect_colours_finds_two_peaks_and_handles_monochrome`: red+blue+black+white texture returns 2 colours (one red-ish, one blue-ish, neither black nor white); pure greyscale texture returns `[]`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `& "$env:USERPROFILE\OneDrive\Documents(1)\GitHub\Atelier\.venv\Scripts\python.exe" -m unittest tests.test_texture_recolour -v`
Expected: FAIL (`AttributeError` / `TypeError` for `regions`, `sample_uv`, `detect_colours`).

- [ ] **Step 3: Implement `regions` recipe/baking, `sample_uv`, and `detect_colours` in `atelier/handlers/texture_recolour.py`**

Key details from spec:
- Pure NumPy vectorized RGB→HSV helper `_rgb_to_hsv(rgb)`.
- Region mask `_region_mask(rgb, source_rgb, tolerance)`:
  - If `s_src >= 0.15`: circular hue distance `dh = min(|h - h_src|, 1 - |h - h_src|)`, `max_dh = 0.03 + tolerance * 0.22`, feathered outer 35% via smoothstep; multiply by neutral guards `smoothstep(0.08, 0.22, s) * smoothstep(0.05, 0.14, v)`.
  - Else (`s_src < 0.15`): Euclidean RGB distance `d = ||rgb - source_rgb|| / sqrt(3)` with `max_d = 0.04 + tolerance * 0.36`, feathered outer 35%.
- Multi-region bake: compute `a_i = mask_i * strength_i`, `sum_a = sum(a_i)`; normalize `w_i = np.where(sum_a > 1, a_i / sum_a, a_i)` and blend `mixed = rgb * (1 - np.clip(sum_a, 0, 1)) + sum(w_i * np.clip(blend(rgb, colour_i, mode_i), 0, 1))`; apply `curve_lut` if `spec.get("curve")`.
- Preview cache key in `preview()` uses `json.dumps(spec, sort_keys=True)` so nested `regions` dicts hash deterministically.

- [ ] **Step 4: Run tests to verify all pass**

Run: `& "$env:USERPROFILE\OneDrive\Documents(1)\GitHub\Atelier\.venv\Scripts\python.exe" -m unittest tests.test_texture_recolour -v`
Expected: PASS (all existing + new tests green).

- [ ] **Step 5: Commit**

```bash
git -C "d:\AtelierDev\readme-tutorial-audit" add atelier/handlers/texture_recolour.py tests/test_texture_recolour.py
git -C "d:\AtelierDev\readme-tutorial-audit" commit -m "feat: support colour-region masking, UV sampling and colour detection in texture_recolour"
```

---

### Task 2: Viewport API Endpoints & `project.json` Recipe Compatibility

**Files:**
- Modify: `atelier/web/routes_viewport.py:581-660, 890-901`
- Test: `tests/test_texture_recolour.py`

**Interfaces:**
- Consumes: `texture_recolour.recipe`, `texture_recolour.sample_uv`, `texture_recolour.detect_colours` from Task 1.
- Produces in `atelier/web/routes_viewport.py`:
  - `_recolour_state(gr)` returns `recipe` containing `regions` when present (alongside `colour`/`mode`/`strength`/`curve` for legacy recipes).
  - `_recolour_request()` passes `regions=body.get("regions")` into `texture_recolour.recipe(...)`.
  - `POST /api/texture_recolour/sample` — body `{game_rel, u, v}` → `{"ok": True, "colour": "#RRGGBB"}` (400 JSON on invalid path/coords or missing texture).
  - `POST /api/texture_recolour/detect` — body `{game_rel}` → `{"ok": True, "colours": ["#...", ...]}` (400 JSON on invalid path or missing texture).

- [ ] **Step 1: Write failing tests in `tests/test_texture_recolour.py`**

Add `RecipePersistenceAndRoutes` tests verifying:
- `project_meta.set_recolour` / `get_recolour` round-trips a `regions` recipe with `stamp` intact.
- `api_texture_recolour_sample` returns `{"ok": True, "colour": ...}` for valid UV and rejects non-numeric `u`/`v` with HTTP 400.
- `api_texture_recolour_detect` returns `{"ok": True, "colours": [...]}` for a multi-colour PNG.
- `api_texture_recolour_preview` and `api_texture_recolour_save` accept a `regions` payload and return a PNG / persist `regions` into `project.json`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `& "$env:USERPROFILE\OneDrive\Documents(1)\GitHub\Atelier\.venv\Scripts\python.exe" -m unittest tests.test_texture_recolour -v`
Expected: FAIL on missing sample/detect route handlers or missing `regions` in `_recolour_state`.

- [ ] **Step 3: Update `atelier/web/routes_viewport.py`**

- Include `"regions"` in `_recolour_state(gr)`’s allowed recipe keys.
- Pass `regions=body.get("regions")` to `texture_recolour.recipe(...)` in `_recolour_request()`.
- Add `@app.post("/api/texture_recolour/sample")` (`api_texture_recolour_sample`) validating `game_rel`, finite float `u`/`v`, and calling `texture_recolour.sample_uv(source, u, v)`.
- Add `@app.post("/api/texture_recolour/detect")` (`api_texture_recolour_detect`) validating `game_rel` and calling `texture_recolour.detect_colours(source)`.
- Export both in the returned dict at the bottom of `register_viewport_routes`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `& "$env:USERPROFILE\OneDrive\Documents(1)\GitHub\Atelier\.venv\Scripts\python.exe" -m unittest tests.test_texture_recolour -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git -C "d:\AtelierDev\readme-tutorial-audit" add atelier/web/routes_viewport.py tests/test_texture_recolour.py
git -C "d:\AtelierDev\readme-tutorial-audit" commit -m "feat: add sample, detect and colour-region recipe endpoints to viewport routes"
```

---

### Task 3: Colour Regions UI, 3D Raycast Picking & Diffuse-Card Picking

**Files:**
- Modify: `gui/viewport-recolour.js`
- Modify: `gui/viewport.js:50-65, 1640-1700`
- Modify: `gui/viewport-inspection.js:710-735`
- Modify: `gui/assembly.js` (allow Diffuse card click to sample UV when pick mode is active)
- Modify: `gui/viewport.css:244-295`

**Interfaces:**
- Consumes: `POST /api/texture_recolour/sample`, `POST /api/texture_recolour/detect`, and `regions` payload on `/api/texture_recolour/preview` & `/api/texture_recolour` from Task 2.
- Produces in `gui/viewport-recolour.js`:
  - `createViewportRecolour(api)` returns `{section, discard, eligible, previewing, picking, handlePick, cancelPick}` (existing 4 methods unchanged; `picking() -> boolean`, `handlePick({materialName, u, v}) -> Promise<void>`, `cancelPick() -> void`).
- Produces in `gui/viewport-inspection.js`:
  - When `api.pickingColour?.()` is true: cursor becomes crosshair on `#viewport-canvas`, hover hint displays `"${api.label(hovered)} · Click to pick colour · Esc to cancel"`, and `pointerup` calls `api.pickColour?.(hit)` instead of switching selected material.
- Produces in `gui/assembly.js`:
  - When `api.pickingColour?.()` is true and the user clicks the Diffuse texture card image, computes `(u, v)` from click offset within the thumbnail and calls `api.pickDiffuseUV?.(u, v)`.

- [ ] **Step 1: Implement `Whole texture | Colour regions` UI and pick state in `gui/viewport-recolour.js`**

- Add segmented mode toggle (`Whole texture` | `Colour regions`) inside `.vp-recolour`.
- Auto-select `Colour regions` when a loaded/draft recipe contains `regions`.
- In `Colour regions`:
  - Toolbar with **`Pick from model`** (toggles active pick mode; pressing `Escape` cancels; adds `.vp-recolour-picking` class on `#viewport-stage`) and **`Detect colours`** (calls `/api/texture_recolour/detect`, populates up to 4 rows with `source = c`, `colour = c`, `mode = 'hue'`, `strength = 1`, `tolerance = 0.35`, skipping duplicates).
  - Compact region rows (up to `MAX_REGIONS = 6`): `[source swatch]` `→` `[target <input type=color> + hex]` `[Blend <select>]` `[Remove ×]`, followed by compact `Tolerance` range (`5`–`100`, default `35`, readout `35%`).
  - `handlePick({materialName, u, v})`: if `materialName` differs from the active surface, show a brief note (`"Click on the selected surface to pick its colour."`) and stay in pick mode; otherwise call `/api/texture_recolour/sample`, exit pick mode, append a new region row (up to 6) with `mode: 'hue'`, `tolerance: 0.35`, and trigger rebuild + preview.
  - Preserve `.vp-recolour-status`, `.vp-recolour-apply`, `.vp-recolour-feedback`, `Tone curve`, `Cancel preview`, and `Restore original texture` exactly so `tests/motion_placements_checks.py` passes unchanged.

- [ ] **Step 2: Wire 3D raycast picking & Diffuse card fallback in `gui/viewport.js`, `gui/viewport-inspection.js`, `gui/assembly.js`, and style in `gui/viewport.css`**

- Pass `pickingColour: () => recolour.picking()` and `pickColour: hit => recolour.handlePick({materialName: hit.name, u: hit.uv?.x, v: hit.uv?.y})` to `inspection`.
- Pass `pickingColour: () => recolour.picking()` and `pickDiffuseUV: (u, v) => recolour.handlePick({materialName: selectedMaterial, u, v})` to `assembly`.
- Bind `Escape` keydown listener while pick mode is active to call `recolour.cancelPick()`.
- Style `.vp-recolour-tabs`, `.vp-recolour-region`, `.vp-recolour-source`, `.vp-recolour-tol`, `.vp-recolour-region-actions`, and `#viewport-stage.is-picking-colour canvas { cursor: crosshair; }` cleanly in `gui/viewport.css` so nothing overflows the right-hand inspector.

- [ ] **Step 3: Run JS syntax & existing motion/unit checks**

Run:
```powershell
& "$env:USERPROFILE\OneDrive\Documents(1)\GitHub\Atelier\.venv\Scripts\python.exe" -m unittest tests.test_texture_recolour -v
node --check d:\AtelierDev\readme-tutorial-audit\gui\viewport-recolour.js
node --check d:\AtelierDev\readme-tutorial-audit\gui\viewport.js
node --check d:\AtelierDev\readme-tutorial-audit\gui\viewport-inspection.js
node --check d:\AtelierDev\readme-tutorial-audit\gui\assembly.js
```
Expected: All unit tests PASS and `node --check` exits 0 on all 4 JS modules.

- [ ] **Step 4: Commit**

```bash
git -C "d:\AtelierDev\readme-tutorial-audit" add gui/viewport-recolour.js gui/viewport.js gui/viewport-inspection.js gui/assembly.js gui/viewport.css
git -C "d:\AtelierDev\readme-tutorial-audit" commit -m "feat: add Colour regions UI, 3D click colour picker and Detect colours to Model Studio"
```

---

### Task 4: Live Spider-Man Verification, Tutorial Update & Fresh Screenshots

**Files:**
- Modify: `docs/tutorials/first-recolour.md`
- Modify: `README.md` (1-line tutorial link description if needed)
- Replace: `images/readme/first-recolour-compare.png`, `images/readme/first-recolour-review.png`
- Save project folder for user’s transparent renders: `D:\AtelierDev\SpiderMan_Solar_Emerald`

**Interfaces:**
- Consumes: Complete Colour Regions backend + frontend from Tasks 1–3.

- [ ] **Step 1: Verify end-to-end in headless Edge against isolated 1.2.13 server on Spider-Man (`1036001`)**

- Launch `d:\AtelierDev\readme-tutorial-audit\server.py` in a temporary isolated `ATELIER_DATA_DIR` (leaving `D:\Atelier` untouched).
- Open Spider-Man (`1036001`), switch to `Rest pose`, enable PBR, select `Body`, switch `Recolour texture` to **`Colour regions`**, click **`Detect colours`** (verify it detects Red & Blue cleanly!), set Red → **`#FF6A00`** (Solar Orange, `Hue`) and Blue → **`#18D858`** (Emerald Green, `Hue`), click **Apply recolour**, repeat on `Head` and `Equip`.
- Also verify **Pick from model** on the 3D canvas samples an unlit colour cleanly and cancels on `Escape`.
- Visually inspect captured `first-recolour-compare.png` (confirming Solar Orange + Emerald Green suit, **pure jet-black webbing/trim**, **pure white goggles**, Compare split cleanly down the middle, and `Colour regions` controls visible in the right panel!) and `first-recolour-review.png` (`Export only`, zero personal paths).

- [ ] **Step 2: Update `docs/tutorials/first-recolour.md`, install fresh screenshots, and save `D:\AtelierDev\SpiderMan_Solar_Emerald`**

- Update `docs/tutorials/first-recolour.md` to walk through **Colour regions** (`Detect colours` or **Pick from model**, setting Solar Orange `#FF6A00` + Emerald `#18D858` in `Hue` mode, adjusting **Tolerance** if needed, keeping black webbing and white goggles untouched).
- Copy the isolated `First recolour` project to `D:\AtelierDev\SpiderMan_Solar_Emerald` (replacing `D:\AtelierDev\SpiderMan_Emerald_Gold`), stop the temp server, and clean up the temporary capture directory.

- [ ] **Step 3: Run full doc link/anchor verification and unit tests**

Run:
- Python link/anchor/image validator across `README.md`, `docs/USER_GUIDE.md`, and `docs/tutorials/first-recolour.md` (expected: 0 errors).
- `& "$env:USERPROFILE\OneDrive\Documents(1)\GitHub\Atelier\.venv\Scripts\python.exe" -m unittest tests.test_texture_recolour -v` (expected: PASS).

- [ ] **Step 4: Commit**

```bash
git -C "d:\AtelierDev\readme-tutorial-audit" add docs/tutorials/first-recolour.md README.md images/readme/first-recolour-compare.png images/readme/first-recolour-review.png
git -C "d:\AtelierDev\readme-tutorial-audit" commit -m "docs: showcase Colour regions on Spider-Man in first-recolour tutorial"
```
