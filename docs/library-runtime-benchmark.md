# Library input and rendering benchmark

This is a source-UI diagnostic, not a packaged-app or game benchmark. Use the
same Windows machine, installed Playwright Chromium and Atelier development
environment for both runs. Leave other work and power settings unchanged.
Use separate checkouts and new output filenames. Run sequentially:

```powershell
python -B scripts/benchmark_library_runtime.py --source ../atelier-before --out "$env:TEMP/library-before.json"
python -B scripts/benchmark_library_runtime.py --source ../atelier-after --out "$env:TEMP/library-after.json"
python -B tests/browser_smoke.py --navigation-only --report-dir "$env:TEMP/library-nav-proof"
```

The runner starts a loopback server and a disposable project, not an existing
installation. It uses the production page and interactions with synthetic
browse responses. Defaults: 30 samples per size; `--trials 2` is a smoke check,
not a timing result. Use `--probe routes` or `--probe refinements` to isolate a
path. Inspect the JSON, including `appearance`, on both sides.

## What the clocks mean

- **Routes:** warm two folders, seed 0, 50 or 394 selected edits, then alternate
  Back and Forward (15 of each). `handler` spans click capture to document
  bubble, including work before that listener. `busy` and `ready` are mutation
  observations of the grid's busy state and usable DOM. They are not pixels.
  These intervals overlap; don't add them. Count removed tray/dock children and
  project-edit signals separately.
- **Refinements:** seed 250 texture records, select This folder and type
  `T_X_`. Alternate Z and Backspace, 30 of each. `handler` measures the
  synchronous **input** work, not just a keydown listener. CDP `work` values
  are cumulative differences across that interaction and its 340 ms observation
  window, including any other page work. They are not the cost of one function.
- **Presentation:** use the click or keydown Event Timing duration to the next
  paint as a feedback proxy. Chromium rounds these durations and does not
  report events below its 16 ms floor. Missing entries are not zero. Use the
  nearest-rank p95 across all 30, with unreported events below the floor when
  supported; if that rank is unobserved, report no estimate. Frame callbacks
  are scheduling landmarks, not proof that the user saw a particular frame.
- **Decode:** `initialDecode` measures grid construction through the last
  initially mounted image's decode promise. A one-pixel data fixture checks
  ordering only. Measure extraction, real asset decoding and time until a 3D
  model responds to orbit separately with representative assets.

## Recorded sample, 14 December 2026

Windows, Chromium 156.0.8078.4, 1280 × 800, Full motion, comfortable density,
light Atmospheric. Runtime branch `fc4e6ab` versus `01e50c3`, before integration
with the other design changes. Each cell is **median / p95**, in milliseconds.

| Edits | Click handler, before → after | Click to next paint, before → after | Usable grid DOM, before → after |
| ---: | --- | --- | --- |
| 0 | 8.1 / 13.1 → 0.7 / 0.9 | 32 / 48 → 16 / 24 | 48.5 / 64.3 → 16.1 / 18.9 |
| 50 | 29 / 36.5 → 0.6 / 0.9 | 56 / 72 → 24 / 32 | 118.5 / 142.9 → 19 / 23.5 |
| 394 | 195.1 / 247.7 → 0.5 / 0.7 | 264 / 336 → 24 / 32 | 637 / 805.3 → 25.7 / 34.9 |

At 394, the busy marker appeared in the DOM at 85.6 / 115.8 → 0.5 / 0.6 ms.
A separate 30-click run recorded 32 / 48 ms to the next paint and 36.6 / 51.7 ms
to usable DOM after the change. Treat these as samples, not constants. Both
met the internal targets of ≤50 ms typical and ≤100 ms p95 for feedback,
≤150 ms p95 for warm usable DOM, and no ≥50 ms handler. There were no reported
long tasks in the candidate's route or refinement observation windows.

| Results | Mounted | Warm reveals | Input p95 (ms) | Key to next paint p95 (ms) | Style / layout p95 (ms) |
| ---: | --- | --- | --- | --- | --- |
| 120 | 120 → 25 | 120 → 0 | 119.4 → 2.3 | 168 → 16 | 136.7 / 19 → 5.3 / 1.1 |
| 121 | 25 → 25 | 25 → 0 | 44.5 → 1.9 | 72 → 16 | 44.4 / 6.2 → 4.4 / 1.2 |

At each candidate size only 2/30 keydown events were reported, both at 16 ms.
Initial decode, one observation per build, was 39.1 → 35.5 ms for 25 images;
this is not evidence of a faster decoder.

## Ownership checks and limits

- Zero tray or dock removals on all 90 candidate clicks. With 394 edits the
  old route removed 394 rows from each. A separate **hidden** Windows source
  WebView2 host (158.0.4370.61) confirmed zero removals on 4 navigations per
  size. Its frame callbacks were throttled; no native timing inference.
- In a separate 394-edit baseline diagnostic, bypass only the sidebar render
  after seeding. Alternate document snapshots, scoped explorer snapshots and
  the local fallback (30 trials each). Median DOM commits were 336.5, 265.3 and
  114.5 ms. All 30 scoped snapshots failed their prepaint check, so the scoped
  number is not a successful animation measurement.
- With route direction already local, trace two navigations with Chromium's
  invalidation tracking enabled. Narrowing the empty-glyph and roster fallback
  selectors reduced related-style invalidations from 7,206 to 3 for SVG and
  2,517 to 6 for spans. Do not use traced timings as normal interaction results.
- The browser checks exercise focus, selection and export payload equality,
  pending search, HTTP errors, interruption, and warm scroll/sort/filter/
  Workspace return. The project race fixture holds a visible A read, switches
  projects and requires B to be next, with no duplicate swatch requests.
  A hidden A(50) → B(1) probe went from 51 reads to none. This measures
  client scheduling, not backend processing speed.
