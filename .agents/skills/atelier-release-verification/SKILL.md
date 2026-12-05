---
name: atelier-release-verification
description: Use when asked to check Atelier release readiness, follow a Release Atelier workflow, or verify a draft, a published version, or its signed update downloads.
---

# Atelier release verification

1. Confirm the repository, candidate version, source SHA, Actions run and attempt, and requested outcome. Choose the runner in the [shared workflow map](../../../docs/ATELIER_AGENT_WORKFLOW.md).
2. Read the [release gates](references/release-gates.md) and the linked workflow from the candidate ref. For automatic runs, resolve the prepared source from `release-inputs/context.json` or the final `VERIFICATION.json`. Inspect existing evidence before dispatching an authorised run.
3. Bind the packaged checks and updater receipts to the signed artifacts. Quote actual gate outcomes and scope intentional skips to the prepared context. Report fixture, native desktop, packaged and live-game evidence separately.
4. Include the version, SHA, run attempt, artifact or release link, installer/updater outcomes and missing evidence. Complete the shared patch checklist before requesting approval to merge. Successful Checks on upstream `main` can queue an automatic patch release.
