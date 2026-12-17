---
name: atelier-release-verification
description: Use when checking Atelier release readiness, following Release Atelier Actions runs, running the Agent skill maintenance gate, or verifying a draft, published release, installer, AppImage, VERIFICATION.json, or signed Atelier-Update.json downloads.
---

# Atelier release verification

Read this Markdown and its references in any agent that can access them. Client-specific metadata is optional; choose a runner by what the host can actually do. With reference-only access, review supplied receipts and state which gates are unverified; do not dispatch jobs or treat a plan as evidence.

## Check whether the skill is current

- The repository's three pillar skills are authoritative. Installed copies are snapshots, not separate policy. If a host cannot open a repo-relative reference, resolve its repository path at the exact source commit and open the corresponding [official Atelier repository](https://github.com/clownfetus/Atelier/) file. Do not use a different revision as evidence or assume a link opened.

- For work that depends on current Atelier behaviour, identify this copy's source commit in `source-manifest.json` (ZIP) or Git `HEAD` (checkout). Resolve the [official upstream main commit](https://github.com/clownfetus/Atelier/commits/main/) using read-only Git or GitHub access. Compare the relevant skill, references and owning source, not just the commit numbers. For a named release or candidate, use that exact source instead of latest `main`.
- If a difference changes the task, say which guidance is stale and use the relevant verified source. Propose a replacement pack or maintainer correction; never silently overwrite the installed copy. A check does not install skills, push changes, merge, or publish a patch.
- If you cannot reach upstream or identify either revision, say that freshness is unverified. Use the supplied copy as a reference only; do not present it as current.

## Workflow

1. Confirm the repository, candidate version, source SHA, Actions run and attempt, and requested outcome (`verify-only`, `draft`, or `published`). Choose the runner in the [shared workflow map](../../../docs/ATELIER_AGENT_WORKFLOW.md).
2. Read [release gates](references/release-gates.md) and the candidate's `.github/workflows/release.yml`. Resolve the built source SHA from `release-inputs/context.json`, `VERIFICATION.json`, `Atelier-Update.json`, or the peeled release tag — never rely on `headSha` alone. Inspect existing evidence before dispatching an authorised run.
3. Complete the [Agent skill maintenance gate](references/release-gates.md#agent-skill-maintenance) at the exact candidate SHA. Record an explicit verdict (`Updated`, `No impact`, or `Blocked`) for **Design System**, **Mod Workflows**, and **Release Verification**, and verify any shipped skill archives against that SHA.
4. Bind packaged checks and updater handoff receipts to the signed artifacts, verify public delivery and `sync-changelog` where published, and report separated evidence tiers. Note: successful `Checks` on upstream `main` can queue an automatic patch release.

For a consolidated dependency and UI patch, classify the changes by risk before selecting checks. Review unique branch and worktree changes without assuming all open drafts are additive. Record a freeze-point SHA, and rerun affected gates if integration, fixes or notes change the resulting candidate. Use comprehensive browser coverage, both packaged operating systems and the actual previous-release upgrade checks for affected installation paths. For MCP changes, verify both supported stdio protocol modes and the selected-only cooked readback separately from packaged-app checks.

## Hard rules

- Status and verification requests are strictly read-only — never dispatch `release.yml`, publish a draft, or mutate releases unless explicitly authorised.
- A skill-only PR is not a patch release. If a maintainer requests a merge without a patch, verify the live release triggers and the exact diff before merging. At present, a successful push Checks run on main can queue Release Atelier. Test the PR head normally; use the documented GitHub Actions skip marker on the final squash commit only if the maintainer has authorised that no-patch merge and repository policy allows it. Verify main, Actions and the latest published tag afterwards. Do not dispatch release workflows, push a version tag or alter branch protection. If the no-patch path is unproven, leave the PR open.
- Never equate `gh run view`'s `headSha` or a post-release `sync-changelog` commit with the built source SHA.
- Never treat a green workflow as a published release without checking `verify_only`, `isDraft`, and superseded/no-op prepare outputs.
- Never treat the synthetic-baseline native updater handoff as proof of a real previous-version Windows upgrade (require delta or installer lifecycle matrix evidence).
- Never skip the Agent skill maintenance gate — any known mismatch across the three pillars blocks readiness until fixed and re-verified at the new candidate SHA.

## Required report fields

Include: version, built source SHA, Actions run ID + attempt + URL, release URL or bundle artifact, per-platform gate outcomes, Windows update path (delta vs full-only + cause), 3-pillar skill maintenance verdicts, changelog sync status (for published releases), and separated evidence tiers / blocked checks.
