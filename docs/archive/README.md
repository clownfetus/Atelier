# Atelier archive

[Back to current documentation](../README.md)

Archived material records an older plan, review or test environment. Use its
original commit, game data and platform when interpreting the results. A
stored report is not evidence for the current PR or of in-game compatibility.
JSON receipts are kept unchanged beside their reports; recorded output paths
inside the receipts describe the original runs.

## Planning and design history

- [Historical backlog](planning/TODO.md), [engineering triage](planning/TRIAGE.md) and [October goal list](planning/goal-list-2026-10-16.md).
- [Original workspace plan](planning/WORKSPACE_PLAN.md) and [November shell checkpoint](design-studies/workspace-shell-checkpoint-2026-11-02.md).
- [Dye regions spike](design-studies/dye-regions-spike-2026-11-01.md), [parts naming spike](design-studies/parts-naming-spike-2026-11-01.md) and [dye latency spike](../dye-latency-spike-2026-10-29.md). The last retains its path because the reader implementation refers to it.
- [Contact Trace study](design-studies/contact-trace-study.md) and [Model Studio design QA](design-studies/design-qa.md). For present-day criteria see the [North Star](../north-star/README.md) and [design system](../DESIGN_SYSTEM.md).

## Verification by date

### 2026-10-15

- [Installer verification](verification/2026-10-15/installer-verification-2026-10-15.md)
- [Triage catalogue](verification/2026-10-15/triage-catalogue-2026-10-15.md)
- [Triage code audit](verification/2026-10-15/triage-code-audit-2026-10-15.md)

### 2026-10-20

- [Repository integrations](verification/2026-10-20/repository-integrations-2026-10-20.md) ([JSON receipt](verification/2026-10-20/repository-integrations-2026-10-20-verification.json))

### 2026-10-21

- [Blade preview verification](verification/2026-10-21/blade-preview-verification-2026-10-21.md) ([JSON receipt](verification/2026-10-21/blade-preview-verification-2026-10-21.json))
- [Capwolf verification](verification/2026-10-21/capwolf-verification-2026-10-21.md) ([JSON receipt](verification/2026-10-21/capwolf-verification-2026-10-21.json))
- [Character preview verification](verification/2026-10-21/character-preview-verification-2026-10-21.md) ([JSON receipt](verification/2026-10-21/character-preview-verification-2026-10-21.json))
- [Feature verification](verification/2026-10-21/feature-verification-2026-10-21.md) ([JSON receipt](verification/2026-10-21/feature-verification-2026-10-21.json))
- [Model loading verification](verification/2026-10-21/model-loading-verification-2026-10-21.md) ([JSON receipt](verification/2026-10-21/model-loading-verification-2026-10-21.json))
- [Native tool inputs verification](verification/2026-10-21/native-tool-inputs-verification-2026-10-21.md) ([JSON receipt](verification/2026-10-21/native-tool-inputs-verification-2026-10-21.json))
- [Persistent import verification](verification/2026-10-21/persistent-import-verification-2026-10-21.md) ([JSON receipt](verification/2026-10-21/persistent-import-verification-2026-10-21.json))
- [Shader rebuild verification](verification/2026-10-21/shader-rebuild-verification-2026-10-21.md) ([JSON receipt](verification/2026-10-21/shader-rebuild-verification-2026-10-21.json))
- [Texture import verification](verification/2026-10-21/texture-import-verification-2026-10-21.md)

### 2026-10-22

- [Assembly verification](verification/2026-10-22/assembly-verification-2026-10-22.md) ([JSON receipt](verification/2026-10-22/assembly-verification-2026-10-22.json))
- [Identity hdr blender verification](verification/2026-10-22/identity-hdr-blender-verification-2026-10-22.md) ([JSON receipt](verification/2026-10-22/identity-hdr-blender-verification-2026-10-22.json))
- [Uv xray verification](verification/2026-10-22/uv-xray-verification-2026-10-22.md) ([JSON receipt](verification/2026-10-22/uv-xray-verification-2026-10-22.json))

## Release preparation and announcements

Older draft preparation/consolidation notes and their receipts are grouped by
version below. The final release notes and Discord templates remain at their
existing paths: the [legacy candidate bundler](../../scripts/release_bundle.py)
still resolves the versioned filenames directly. See the [announcements
index](../announcements/README.md) and [current release workflow](../automatic-releases.md).

- **1.0.0:** [consolidation](release-preparation/1.0.0/release-1.0.0-consolidation.md)
- **1.1.0:** [consolidation](release-preparation/1.1.0/release-1.1.0-consolidation.md), [native verification](release-preparation/1.1.0/release-1.1.0-native-verification.json)
- **1.1.1:** [blender verification](release-preparation/1.1.1/release-1.1.1-blender-verification.json), [consolidation](release-preparation/1.1.1/release-1.1.1-consolidation.md)
- **1.1.2:** [preparation](release-preparation/1.1.2/release-1.1.2-preparation.md)
- **1.1.3:** [preparation](release-preparation/1.1.3/release-1.1.3-preparation.md)
