# Atelier North Star

[Replay the original interactive identity sheet](reference/atelier_brand_identity_sheet.html) in a browser. This file is the authoritative visual reference and is preserved byte-for-byte. SHA-256: `a5b5bbe5324a032971234af3dd72c6f75bc7ad4532117c0c3800bbe44fbacd59`.

## Same surface, new state

Atelier is a creative instrument, not a collection of overlays. Keep the tool, selected asset or job visibly anchored while its state changes. Existing navigation, layouts, tools, save behaviour and platform pickers stay where people know them. No persistent 3D, new theme, workflow rewrite or new window is required. Reserve chroma and the 26° comic screen for actual contact, a real load, or a deliberate logo replay.

The comparison prototype illustrated an offline, simulated v1.2.23. It is a reference, not bundled app code. The repair policy, shader inputs, job data and security decisions still belong to the production controllers.

| Surface | Acceptance |
| --- | --- |
| Header | Click, Enter or Space replays the original three shapes, spring and 570 ms contact. The compact mark uses a resampled screen to avoid subpixel noise. Escape cancels; no steady-state frames or layout shifts. |
| Review and export | Review, checking, overwrite decision, build and receipt keep the same review surface. The original pulse plays once when a visible build reaches clean success in Full on a Stage glyph (height at least 96 px). A smaller tier immediately restores the still glyph. Enlarging it again never restarts playback. Receipt text, paths and actions are immediate. Copy failure, skips, cancellation and reopened results do not replay. |
| Export relay | A real asset's SVG piece joins the pre-contact fitting pose, one piece at a time. Seated pieces yield briefly and return to that pose. On confirmed success, finish any active move and continue through the original fitting, contact and recovery without restarting the approach. Never form the mark while working or fabricate unobserved arrivals. |
| Settings → Behaviour & motion → Preview motion | Open **Inspect logo assembly** to see a still. In Full, replay, pause, seek or compare **Contact close-up** at the same instant. Escape settles the mark and leaves focus in Settings. |
| Linked colours | On **Review changes**, one 320 ms bracket groups the linked rows. Unlink rows, swatches and values stay still. Back, Save and close clear it. |
| Mod tray | One new visible path gets one 520 ms line. A confirmed update can mark a row edge for 200 ms, even when unticked. Batches and hidden arrivals use one summary cue. Preserve the live selection. |
| Review mod | After **Include linked textures** and revalidation, label each confirmed row. The first path gets a 320 ms return line alongside the stitch. A remaining blocker takes priority. Refresh and history stay quiet. |
| Library and material editor | The existing card supplies the reveal origin and gets focus back on close. A discard question changes the owning editor or inspector and preserves the uncommitted draft on Cancel. Keep unrelated safety prompts unchanged. |
| Texture load | Apply a bounded, model-surface-only sweep over the current load. No cooked textures, maps, or saved colours change; pointer/keyboard interaction and completed or superseded loads win immediately. |
| Repatch | Preserve the existing check/save actions and reviewed package context. Never duplicate interactive controls. Show the current archive and completed/total counts when known. While checking again, label the last report as previous and keep its write actions unavailable; only a fresh completed check enables repair. Keep recoverable errors visible and reserve a small contact accent for confirmed clean repair. |
| Background results | If a user moves from asset A to B while A is loading, A cannot change B’s status, selection, camera or save target when it finishes. A Library thumbnail may update its image, not move focus from the active control. |
| Asset handoffs | The blue tile follows its exact Library texture; the teal piece follows a verified visible Geometry selection; the copper disc acknowledges a confirmed save at the matching tray item. The main Material editor centres the live sphere for the exact draft. Model Studio and Library stills stay saved-only; do not use a folder-wide sphere or displace Colour ID. [Review the handoff and sphere criteria](../review/asset-handoffs.md). |
| Specialist tools | Keep the viewport, UV canvas and waveform specialised, but make Escape, focus return and errors predictable. Dismiss the most local active interaction first; retain a readable status and a working recovery action when motion is Off. |
| Preferences | Full gets one-shot expressive moments; Calm keeps still success and small acknowledgements; Off, OS reduced motion and forced colours keep functional states without these effects. No new ambient or idle animation. |

## Checking the implementation

Keep the identity sheet intact. Its artwork and timeline also drive the [production renderer](../../gui/motion/north-star.js). The optional camera centres on the disc from 140 to 550 ms, holds through contact at 570 ms and the halftone at 710 ms, then pulls back from 960 to 1,580 ms. The mark finishes flat at 1,800 ms. Only Settings moves the camera.

Use `python tests/browser_smoke.py --north-star-only --report-dir <folder>` for keyboard replay, inspection, the 95/96 px boundary, mid-play tier changes and quiet outcomes. Use `--working-panels-only` for linked texture review, `--retired-only` for repeat saves and `--polish-only` for tray filters and batches. Run `python tests/run_checks.py --suite test_linked_colours.py` for linked edits. These checks use controlled fixtures. A preview or retry cannot declare success. Only the current operation's real result can.

The app maintains the neutral surfaces, sentence-case labels, keyboard focus, theme semantics and layouts defined in the [design system](../DESIGN_SYSTEM.md). Check light and dark, Full/Calm/Off, OS reduced motion, forced colours, rapidly reversed state changes and a compact window before changing those rules.

External flow references: [Photoroom Studio Shot](https://inspicado.com/journey/dc962dd8-e6a0-4553-9939-ac906e1fd84b/4ad06fac-2a24-40ec-9dea-fd55573c4a7f) keeps the asset visible through editing and save; [Notion export](https://inspicado.com/journey/d0969dd1-620a-4e6c-a196-6ef989c7b86b/0ad8a7dc-c9cf-40c2-a20d-00d36cc576e6) makes the next action clear but leaves the original surface. The captures show sequence, not production timing. The original Atelier sheet governs art and choreography.

### Activity stage visibility

With Activity closed, a running job in the current project shows its real stage
and, if recorded, its count. Expanding a standard export’s **Stage timings**
keeps the same job and recovery action in view; it never shows stages that were
not entered or estimates a duration for interrupted work. Disclosure is
optional and separate from the export assembly and its final contact. Motion
Off must convey the same stages, outcomes and timings with no reveal animation.
