# Atelier review and evidence

[Documentation index](../README.md) · [North Star acceptance criteria](../north-star/README.md)

## Candidate and feature checks

- [Usability and material previews](atelier-usability.md) covers the Windows review, costume checks and [surface inventory](atelier-usability.csv).
- [Combined motion preflight](combined-motion-preflight-2026-12-19.md) records the earlier combined #191/#192 candidate and its verification limits. Rerun the relevant checks against a later head; this report is not a release verdict.
- [Editor motion studies](editor-motion-studies-2026-12-19.md) describe the implemented candidate behaviours, baseline failures and the checks that were run.
- [Asset handoffs](asset-handoffs.md) explains when the texture tile, mesh block and material disc can move, and when selection, static feedback or a confirmed result take precedence.
- [Dependency compatibility review](modding-compatibility-2026-12-18.md) records the exact tool versions and the scope of the checks.

## Diagnostics and experiments

- [Library runtime benchmark](../library-runtime-benchmark.md) explains the repeatable source-UI timing setup and its limits.
- [Mesh-fit experiment](experiments/MESH_FIT_EXPERIMENT.md) and [UV-area recolour proof](experiments/uv-area-recolour-proof.md) are experiments, not the default mesh-editing or recolour workflow.

## Historical reviews

- [Archived verification and design studies](../archive/README.md) indexes older checks with their original receipts and context.

- [Material-ball study](material-ball-study/README.md) was a synthetic browser experiment. It is not the live editor or evidence of in-game material parity.
- [Krackle review](motion-design-review.md) records an earlier motion system on its original review branch. It is not the current design guide.
- [North Star audit adoption plan](../superpowers/plans/2026-12-19-north-star-audit-adoption.md) distinguishes the approved first fixes from planned work, prototype-only ideas and deferred evidence.

## Review screenshots

The [connected ink review](connected-ink/README.md) covers the fluid loading/save
system, configuration discovery, and native light/dark installer appearance.

The [appearance review](appearance/README.md) contains updated interface,
Settings, first-run and dropdown captures from Chromium and actual Windows
WebView2, with the scope and validation report.

These unmodified PNG captures come from the deterministic Chromium checks in
`tests/browser_smoke.py`. They contain synthetic folder/material fixtures, local
interface artwork and a disposable `Smoke A` project name. They contain no
extracted game portraits/textures or private project data.

- `studio-dark.png` and `studio-light.png`: category coverage fixture from
  `tests/category_icon_checks.py`, 1575 x 884.
- `material-editor-light.png`: material workflow fixture from
  `tests/material_workflow_checks.py`, 1400 x 900. The remaining unsaved parameter
  and warning demonstrate preservation of edits made during an in-flight save.
- `bulk-edit-dark.png` and `bulk-edit-light.png`: reviewed two-curve batch from
  `tests/jobs_bulk_browser_checks.py`, 1400 x 900.
- `activity.png`: persisted fixture-job outcomes from the same check, 1400 x 900.

The files are copied without cropping, recoloring or other image edits. Run the
browser suite to regenerate the full evidence set, including both-theme material,
export, motion and compact-window captures.
