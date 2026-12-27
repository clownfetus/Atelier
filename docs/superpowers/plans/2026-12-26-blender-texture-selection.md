# Blender texture selection implementation plan

## Goal

Keep automatically copied Blender images available for painting without exporting them by default.

## Architecture

Use the existing project and profile deselection lists. Publish new images and their initial selection together. Leave the packer and explicit texture imports alone.

## Scope

The reported Viridian Vogue model uses the shared `Environment/MaterialLibrary/Textures/Matcap/T_Matcap_002` input. Verify the export inventory in an isolated project. The cause of the game's login message is outside the evidence this check provides.

## Implementation and review

- [x] In `tests/test_model_studio_blender.py`, reproduce the tray selection with cached PNGs and an HDR pair. Check saved profiles, existing artwork, a repeated extraction, explicit selection and a failed publication.
- [x] In `atelier/handlers/meshmat.py` and `atelier/project_meta.py`, add new project textures to the exclusions in the same recoverable write as the files. Preserve the project folder spelling on Windows. Keep packed scenes and existing files independent of this change.
- [x] In `gui/app.js` and the project routes, preserve new exclusions when a delayed selection save arrives from an older view. Verify the Blender guidance and tray selection with `tests/texture_workflow_checks.py`.
- [x] In `gui/review-tables.js` and `gui/export-review.js`, show exact shared texture paths for the current selection and saved profiles. Check the notice, keyboard access, compact layout and stale profile handling in `tests/test_review_workflows.py`.
- [x] Update the Blender and mod workflow instructions. Run `python tests/atelier_agent_skills.py` and inspect real exported containers before and after the change.

## Native check

On Windows with Blender 5.3, open `Characters/1054/1054504/Meshes/SK_1054_1054504` in a fresh project with texture copies enabled. The Gameplay material `Characters/1054/1054504/Materials/MI_1054504_Equip_05` uses the reported texture in its `Matcap - Tex` slot. All 53 images remained available in both projects. The test used the stock mesh without a sculpt.

| Export | Applied | Skipped | IoStore directory read-back |
| --- | --- | --- | --- |
| Original default selection at `06b9dfea` | 53 | 1 | Mesh and 52 textures including `T_Matcap_002`. The builder skipped `T_Common_CubeCity`. |
| New default selection | 1 | 0 | Mesh only |
| Painted and ticked `Characters/1054/1054504/Textures/T_1054504_Body_D` | 2 | 0 | Mesh and that texture only |

No installed mods or game files changed. The reported archive and an in-game login were outside this test.

## Guidance review

- **Design System** has no guidance changes. The existing review warning, disclosure, checkbox and focus patterns cover the notice. Chromium exercised the standard and compact layouts.
- **Mod Workflows** updated in `.agents/skills/atelier-mod-workflows/references/surfaces.md`, `docs/BLENDER.md` and `docs/USER_GUIDE.md`. The native check covers the new default and explicit selection.
- **Release Verification** has no impact. The changes leave the checks, release inputs, installer and updater process in `references/release-gates.md` unchanged.
