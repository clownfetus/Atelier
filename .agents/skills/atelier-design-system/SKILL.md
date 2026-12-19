---
name: atelier-design-system
description: Use when designing, editing, or reviewing Atelier UI surfaces, CSS tokens, British English copy, accessibility, keyboard focus, brand marks, icons, Contact Trace, Worklight, or motion-v2 glyph behaviour.
---

# Atelier design system

Read this Markdown and its references in any agent that can access them. Client-specific metadata is optional; choose a runner by what the host can actually do. With reference-only access, review the supplied design or screenshots and label anything you could not run.

**Pillar boundary:** Use this skill for UI, brand, copy, accessibility, icons, Contact Trace, Worklight, and motion-v2 glyph work. Hand off asset editing, previews, or mod export to `atelier-mod-workflows`, and release, installer, or updater checks to `atelier-release-verification`.

## Check whether the skill is current

- The repository's three pillar skills are authoritative. Installed copies are snapshots, not separate policy. If a host cannot open a repo-relative reference, resolve its repository path at the exact source commit and open the corresponding [official Atelier repository](https://github.com/clownfetus/Atelier/) file. Do not use a different revision as evidence or assume a link opened.

- For work that depends on current Atelier behaviour, identify this copy's source commit in `source-manifest.json` (ZIP) or Git `HEAD` (checkout). Resolve the [official upstream main commit](https://github.com/clownfetus/Atelier/commits/main/) using read-only Git or GitHub access. Compare the relevant skill, references and owning source, not just the commit numbers. For a named release or candidate, use that exact source instead of latest `main`.
- If a difference changes the task, say which guidance is stale and use the relevant verified source. Propose a replacement pack or maintainer correction; never silently overwrite the installed copy. A check does not install skills, push changes, merge, or publish a patch.
- If you cannot reach upstream or identify either revision, say that freshness is unverified. Use the supplied copy as a reference only; do not present it as current.

## Workflow

1. Confirm the target checkout, source revision, and working tree. Choose your runner in the [shared workflow map](../../../docs/ATELIER_AGENT_WORKFLOW.md).
2. Read the [design reference](references/design.md) and the owning canon for the affected surface (`gui/tokens.css`, `docs/DESIGN_SYSTEM.md`, `docs/motion-v2/SPEC.md`). Reuse existing components and semantic tokens; trace the interaction from entry to final state.
3. Preserve the current project and exact asset identity through preview, save, failure, and retry. Keep visible state text and keyboard focus usable independently of motion, and write sentence-case British English.
4. For source UI changes, run focused Playwright Chromium checks (`python tests/browser_smoke.py`) and use the relevant native host for WebView2 or GTK/WebKit behaviour.

5. For changed UI, apply the [combined interface, motion and accessibility review](references/design.md#combined-review) before treating the design as ready. Test the same task on base and candidate where possible: source review establishes intent, runtime checks establish behaviour, and neither substitutes for the other. Send release-gate evidence to Release Verification.

6. For brand or state motion, compare against the [executable North Star and its acceptance criteria](../../../docs/north-star/README.md). Run `python tests/browser_smoke.py --north-star-only --report-dir <folder>`. Check the header replay and Settings frame controls separately. Keep camera movement in Settings. A fresh, visible, clean export can play once in Full at Stage height (96 px or more). Check a mid-play downgrade, reopening, failure and reduced motion for a still result. Keep linked and saved row cues local and preserve export inclusion. Existing dock geometry and safe recovery actions outrank decoration. The original interactive sheet governs Atelier's art and choreography. Use other design systems only for usability or comparison; they must not override Atelier's identity or redesign an existing workflow. Use the tagged or candidate app as the behaviour baseline; compare a fresh success, warning/skips and failure, with functional text and focus intact in Full, Calm and Off.

## Hard rules

- Never treat a single desktop-width or dark-only screenshot as proof of 1024×768 layout, light+dark themes, Calm/Off modes, or OS reduced-motion compliance.
- Never use American English in UI copy (use `colour`, `behaviour`, `customise`, `cancelled`).
- Never reorder glyph layers (`tile → mesh → disc`), form the `A` on a timer or partial/skipped job, or couple artwork/viewport colours to UI status roles.
- Never claim browser, native desktop, or accessibility checks that were not actually executed.

## Required report fields

Include: source revision SHA, runner/runtime (`reference-only`, browser Chromium, Windows WebView2, or Linux GTK/WebKit), theme and motion mode tested, exact checks run with observed results, and any blocked or unverified checks.

When preparing or verifying a candidate that changes source, skills, or documentation, review affected guidance through the [candidate checklist](../../../docs/ATELIER_AGENT_WORKFLOW.md#patch-checklist).
