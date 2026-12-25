# Atelier usability and material previews

24 December 2026 · [Review index](README.md) · [Surface inventory](atelier-usability.csv)

The review followed a costume from the Library through editing, comparison, the Mod tray and a local export. It also followed interrupted tasks back to the same project, asset and draft. The baseline was `7b48fb39`. The last application revision checked on Windows was `cf048160`.

| Area | Fixed | Already good | Deferred | Blocked |
| --- | ---: | ---: | ---: | ---: |
| App, projects and export | 34 | 68 | 3 | 0 |
| Library, textures and effects | 32 | 28 | 1 | 1 |
| Material Editor and sphere | 14 | 12 | 0 | 0 |
| Model Studio and Assembly | 38 | 68 | 0 | 1 |
| **All entries** | **118** | **176** | **4** | **2** |

The inventory counts surfaces, controls, transitions and states. One fix can cover several entries. “Already good” means the review found no reason to change that interaction. Each row gives the review method and related capture numbers. A capture can show the surrounding workflow while an assertion covers a delayed response or a blocked write. Source locations refer to the code during the review. Frontend filenames without a directory start in `gui/`. Recordings, game assets and local paths stay outside the repository.

## What changed in use

| Task | Observation | Result |
| --- | --- | --- |
| Find a costume or shared asset | A failed refresh could announce success. A late response offered an Equip 01 private copy under an Equip 03 heading. | Retry keeps the folder or query. The usage dialog and suggested copy name follow the current request. |
| Recolour a part | Switching tabs lost the whole-texture tint and reported that all changes were saved. | The draft pauses. Returning restores its colour and undo history. Leaving asks about the pending draft. |
| Work with looks, effects and batches | Removal could happen on selection. Failure feedback could hide behind the dialog. Changing batch source lost exclusions. | Separate the remove action, show the result inside the dialog and keep choices per source. Keep skipped assets available for review. |
| Inspect and replace a model | The Model menu covered Show all objects. A weapon could receive body controls. A hidden invalid transform stopped an import. | Place the menu clear of the action, respect the chosen part and reveal invalid fields. Distinguish a failed hairstyle search from an empty list. |
| Review an export | Deletion marks followed matching asset paths into a second project. Reopened receipts and spec sheets could misstate package contents. | Scope marks to the project and current filter. Keep export inclusion separate. Preserve exclusions and distinguish a project sheet from a selection. |

## Material preview failure

The old preview accepted a narrow opaque shader and slot layout. Real common character materials could report a masked surface, inherit their shader through another material, or include auxiliary slots. The server returned an unsupported result before the renderer had anything to draw. A verified standard surface could also be rejected because an extra packed mask had no known channel layout.

The reader now verifies the exact indexed master, parent and map sources for the supported families. The common character path needs a base colour, normal and ORM map. The standard path can omit the unknown mask and explicitly says what it left out. Colour ID keeps its separate mask preview. Layered or ambiguous cases still direct the artist to the model. The sphere is a base-surface approximation.

There were separate lifecycle failures. Closing during shader linking could leave pending textures alive. Late imports, comparisons or old saved images could survive a change of target. The editor now retires obsolete work, handles WebGL loss and restoration, and invalidates saved previews on the relevant project writes. Only the full editor previews unsaved material parameters. Studio and Library use saved values.

| Evidence | Result |
| --- | --- |
| Same 97 material paths across 10 costumes | Supported responses increased from 0 to 43. The other 54 retained a specific limitation. |
| Seven matched Windows opens on build 4265000 | Six common surfaces rendered. The layered Cosmic Warlock body still required its model. |
| Focused failures before the fixes | The character and standard recipes rejected valid input. Closing during linking timed out waiting for disposal. A delayed Library import displaced the newer material. The corrected cases passed. |
| Keyboard, Peek and save | The live tint responded, Peek temporarily showed saved values and release restored the draft. The recorded copper disc travelled to the tray after a successful save. |
| Disposable project | Changing Luna Snow’s Equip 01 to `#39bc86` persisted in Gameplay and Lobby. The source project stayed white. Cancelling reset preserved the tint. Resetting Gameplay left Lobby green. |
| Local export | The receipt reported two applied and seven excluded. The unpacked container held both selected material paths and the submitted RGBA in each payload. Nothing was installed. |

Relevant checks include [texture resolution](../../tests/test_custom_textures.py), [renderer lifecycle](../../tests/test_material_ball_browser.py), [editor recovery](../../tests/test_workflow_recovery.py), [Studio recovery](../../tests/test_studio_recovery.py) and [tray recovery](../../tests/test_tray_recovery.py).

## Viewer coverage and limits

The installed game and the mapping both reported build 4265000 after restarting the isolated copies. The set comprises 31 newly mounted costume folders, three additional restored banner identities and 18 more Season 11 costumes. Ten previously missing choices and four missing Lobby previews were recovered. Four repeated placeholder images were excluded as references.

At `64b95a98`, 52 costumes across 24 heroes opened in the Windows GPU-backed Chromium viewer. The review inspected 112 forms from the front and back. Sixteen costumes had full-length comparison art, 30 had partial portraits and six had model data alone. Differences in optional parts, ability props, alternate forms, lighting and materials still require judgement. Storm’s Afterglow waist detail is the clearest remaining visual question. In-game lighting, motion and final appearance were outside the evidence.

## Verification boundaries

- The packaged WebView2 checks passed 58 checks with zero page errors on `cf048160`. All 39 changed GUI files matched the corresponding packaged files. Real game data and disposable project checks ran separately from controlled fixtures.
- The original executable North Star was replayed. Native review covered light and dark, Full, Calm and Off, and an emulated reduced-motion preference. A 1024 × 768 outer window provided a 1008 × 729 client area. The browser accessibility pass found no axe violations across eight views. Separate painted-background checks covered 48 contrast cases.
- Game launch, live installation, Clean Test and Restore, and animated HUD parity remain deferred. Both Galacta rows depend on the same external build and playback step. The local setup and handoff were reviewed. No release, installer upgrade or in-game verification is implied.

| Pillar | Decision |
| --- | --- |
| Design System | No guidance change. The existing North Star, controls, motion dial and [asset handoffs](asset-handoffs.md) still apply. |
| Mod Workflows | Updated the [costume capture procedure](../../.agents/skills/atelier-mod-workflows/references/hero-audit.md), its viewer probe, the [surface guide](../../.agents/skills/atelier-mod-workflows/references/surfaces.md) and [user guide](../USER_GUIDE.md). |
| Release Verification | No guidance change. At the time of this draft review, the existing checks and release hold were in force. |

### Follow-up prototype: authored geometry before a sphere

The 24 December result (43/97 exact approximate UV0 sphere recipes) remains a historical **surface-sample** diagnostic, not proof that the materials are UV-independent. The production preview now defers textured materials to the model; it does not stretch their authored colour, normal, packed, custom or Colour ID textures over an arbitrary sphere. The layered Cosmic Warlock remains a model-only case. Model Studio already interprets its verified XKTex2/base/mask parameters using its own material logic; no new layer or mask packing is inferred by this prototype.

In Assembly, use **Isolate material preview** on a verified material surface. It uses the existing render-only isolation filter, exact cooked component/import binding, mesh path, slot identity and chosen geometry group. A unique visible group may be used; several candidate groups require an explicit surface hit. Shared/unverified slots, stale bindings and hidden/effect-only geometry do not earn a preview shortcut. The existing restore control preserves camera, draft, project data and the existing model-renderer behaviour.

The standalone editor cannot yet safely embed the same isolated model scene because it does not have an authoritative owning mesh/slot context for arbitrary Library materials. Its status tells the truth rather than inventing a model or sphere. Existing verified Library-to-Assembly handoffs remain available. A future dedicated embedded scene needs an exact reverse asset-to-mesh binding proof, isolated skinning and framing, cancellation/resource cleanup, and saved/draft parity. That is a separate architectural step.

The follow-up acceptance fixtures distinguish selecting a shared material from selecting a particular geometry group. Reopening the same costume must discard the previous picked object identity; the material-only selection must not silently reuse it. A synthetic asymmetric 2×2 texture and nontrivial UVs check that render-only geometry isolation preserves the same material, map data and UV attribute during the draw callback. The browser mannequin supplies synthetic shader data, so this is not a pixel-match or seam-fidelity claim about real cooked costume textures.

No texture-independent property-only shader has been established against this audit, so this prototype does **not** claim new sphere coverage. The same 97-path native audit needs to be re-run with separate measures for verified property-only spheres, exact model sections, and genuinely unsupported surfaces; the old 43 is not interchangeable with those new measures. The prototype was reviewed under a release hold; subsequent release approval does not establish the outstanding native or in-game evidence.
