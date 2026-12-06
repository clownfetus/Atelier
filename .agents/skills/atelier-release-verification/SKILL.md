---
name: atelier-release-verification
description: Use when checking Atelier release readiness, following Release Atelier Actions runs, running the Agent skill maintenance gate, or verifying a draft, published release, installer, AppImage, VERIFICATION.json, or signed Atelier-Update.json downloads.
---

# Atelier release verification

Read this Markdown and its references in any agent that can access them. Client-specific metadata is optional; choose a runner by what the host can actually do. With reference-only access, review supplied receipts and state which gates are unverified; do not dispatch jobs or treat a plan as evidence.

## Workflow

1. Confirm the repository, candidate version, source SHA, Actions run and attempt, and requested outcome (`verify-only`, `draft`, or `published`). Choose the runner in the [shared workflow map](../../../docs/ATELIER_AGENT_WORKFLOW.md).
2. Read [release gates](references/release-gates.md) and the candidate's `.github/workflows/release.yml`. Resolve the built source SHA from `release-inputs/context.json`, `VERIFICATION.json`, `Atelier-Update.json`, or the peeled release tag — never rely on `headSha` alone. Inspect existing evidence before dispatching an authorised run.
3. Complete the [Agent skill maintenance gate](references/release-gates.md#agent-skill-maintenance) at the exact candidate SHA. Record an explicit verdict (`Updated`, `No impact`, or `Blocked`) for **Design System**, **Mod Workflows**, and **Release Verification**, and verify any shipped skill archives against that SHA.
4. Bind packaged checks and updater handoff receipts to the signed artifacts, verify public delivery and `sync-changelog` where published, and report separated evidence tiers. Note: successful `Checks` on upstream `main` can queue an automatic patch release.

## Hard rules

- Status and verification requests are strictly read-only — never dispatch `release.yml`, publish a draft, or mutate releases unless explicitly authorised.
- Never equate `gh run view`'s `headSha` or a post-release `sync-changelog` commit with the built source SHA.
- Never treat a green workflow as a published release without checking `verify_only`, `isDraft`, and superseded/no-op prepare outputs.
- Never treat the synthetic-baseline native updater handoff as proof of a real previous-version Windows upgrade (require delta or installer lifecycle matrix evidence).
- Never skip the Agent skill maintenance gate — any known mismatch across the three pillars blocks readiness until fixed and re-verified at the new candidate SHA.

## Required report fields

Include: version, built source SHA, Actions run ID + attempt + URL, release URL or bundle artifact, per-platform gate outcomes, Windows update path (delta vs full-only + cause), 3-pillar skill maintenance verdicts, changelog sync status (for published releases), and separated evidence tiers / blocked checks.
