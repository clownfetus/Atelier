# North Star audit adoption implementation plan

> **For agentic workers:** Use the Atelier design-system pillar and execute each numbered item as a focused, independently verifiable slice. The audit decisions are the scope, not authorisation to merge or release.

**Goal:** Improve the existing Atelier experience without changing its identity, navigation or studio workflows.

**Approach:** Use existing controls, semantic roles and targeted Chromium fixtures. Keep experiments and the standalone identity sheet separate from application code.

**Stack:** Bottle, vanilla JavaScript and CSS, Python Playwright.

**Base:** PR #192 at bd18008fd584be6e5921b074b872fd7fc35a7cbf. Keep the working PR's domain features. The original executable North Star in docs/north-star/ remains the acceptance reference.

## Slice A: focused defects

- [x] 01: In gui/index.html and gui/app.js use the shared semantic danger action for Reset everything, with Cancel initially focused, Escape/Cancel restoring focus, and an isolated test with the reset route intercepted. Never POST from test.
- [x] 15: In gui/export-review.css repair logical connector origin and readable semantic success ink while retaining the success edge; tests/test_job_routes.py checks both logical directions and reduced motion, tests/viewer_followup_checks.py checks light/dark receipt colour.
- [ ] 02: Use the 1024x768 Recolour/Assembly/Review browser fixtures to identify and correct remaining actual clipping or contrast before changing layout.
- [x] 14 and 16: In gui/material-ball-ui.js reuse pointer teardown on replacement/close; tests/test_material_ball_browser.py exercises invalidation during a pointer drag. In gui/material-workflow.css use a functional ink for Peek's light outline, retaining copper as an accent. Set en-GB on gui/index.html; verify without altering locale data or saved preferences.

## Slice B: usability and ownership

- [ ] 03: Trace hero/artwork colour inputs through gui/theme.js, gui/tokens.css and owning feature styles. Separate any asset-fed control inks from theme control roles; regression-test two opposing assets, theme light/dark and persistent artwork identity. Do not recolour the asset.
- [ ] 11: Keep genuine user-controlled motion settings in Settings; prefer the existing developer fixture for a diagnostic assembly inspector unless a normal user task requires it. Record the ownership decision and verify replay, keyboard and reduced motion.
- [ ] 12: Improve labels, next action and error status in existing first-run checks; no changes to project creation, setup requirements or asset glyph semantics. Test waiting/missing/usable and retries.
- [ ] 17: Inventory #192's material sphere/orbit/Peek, isolate, Skim, channel peel, UV, mesh search, Find the fix, cache/job behaviours. Test affected paths only and refer to existing fixtures for unchanged ones; do not substitute design mock-ups for regression evidence.
- [ ] 22: Review the default independently from retiring themes. Preserve saved settings and existing theme options; document any proposed change to the default as a decision, not a theme migration.
- [ ] 24: Inline dependency warning and explicit Include is prototype-only until chosen. Keep actual validation/inclusion behaviour unchanged.
- [ ] 26: Locate the existing tool entry points that are buried. Improve discoverability within current panels/menus, preserving each tool's destination, state and focus. Do not change navigation structure.

## Separate reference work and exclusions

- [ ] 19: Fix reported standalone brand-reference HTML defects in a separate deliverable; compare the original animation before and after. Do not roll reference code into the product or change North Star choreography.
- [ ] Keep the complete experimental treatments out of runtime. Prototype separately with a fixed North Star baseline.
- [ ] Defer Windows native verification, matched comparisons and profiling until the next confirmed usage reset. #29 is cut. No full release checks, Actions dispatch, merge or release as part of this work.

## Review

Check Chromium fixtures and exact changed test paths on PR head before updating the draft. Do not use the owner's PC Codex. Record theme, viewport and what the test does not prove. Check that no original mark/geometry, theme defaults, tool workflows, install/export routes or desktop packaging changed in the first defect slice.

First slice proof: 22 Chromium job-route tests, two Chromium material-browser tests, and the viewer-followups Chromium smoke passed. The default light/dark receipt fixture measured 6.59:1 and 10.75:1 for heading and idle Copy diagnostics respectively. Native WebView2 and broader palette, compact UI and accessibility follow-ups remain unverified.
