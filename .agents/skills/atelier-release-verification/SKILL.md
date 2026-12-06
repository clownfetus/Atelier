---
name: atelier-release-verification
description: Use when asked to check Atelier release readiness, follow a Release Atelier workflow, or verify a draft, a published version, or its signed update downloads.
---

# Atelier release verification

Read this Markdown and its references in any agent that can access them. Client-specific metadata is optional; choose a runner by what the host can actually do. With reference-only access, review supplied receipts and state which gates are unverified. Do not dispatch jobs or treat a plan as evidence.

1. Confirm the repository, candidate version, source SHA, Actions run and attempt, and requested outcome. Choose the runner in the [shared workflow map](../../../docs/ATELIER_AGENT_WORKFLOW.md).
2. Read the [release gates](references/release-gates.md) and the linked workflow from the candidate ref. For automatic runs, resolve the prepared source from `release-inputs/context.json` or the final `VERIFICATION.json`. Inspect existing evidence before dispatching an authorised run.
3. Complete the [Agent skill maintenance gate](references/release-gates.md#agent-skill-maintenance) at the exact candidate SHA. Record each pillar as updated with checked evidence, no impact with a reason, or blocked. Compare any skill copies being shipped with that SHA. A known mismatch blocks a readiness verdict until corrected and verified at the new candidate.
4. Bind the packaged checks and updater receipts to the signed artifacts. Report the real gate outcomes and separate SDK fixture, Codex client, native desktop, packaged and live-game evidence. Include the version, SHA, run attempt, artifact or release link and any blocked checks. Successful Checks on upstream `main` can queue an automatic patch release.
