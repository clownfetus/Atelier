---
name: atelier-design-system
description: Use when designing, editing, or reviewing Atelier UI surfaces, CSS tokens, British English copy, accessibility, keyboard focus, brand marks, icons, Contact Trace, Worklight, or motion-v2 glyph behaviour.
---

# Atelier design system

Read this Markdown and its references in any agent that can access them. Client-specific metadata is optional; choose a runner by what the host can actually do. With reference-only access, review the supplied design or screenshots and label anything you could not run.

**Pillar boundary:** Use this skill for UI, brand, copy, accessibility, icons, Contact Trace, Worklight, and motion-v2 glyph work. Hand off asset editing, previews, or mod export to `atelier-mod-workflows`, and release, installer, or updater checks to `atelier-release-verification`.

## Workflow

1. Confirm the target checkout, source revision, and working tree. Choose your runner in the [shared workflow map](../../../docs/ATELIER_AGENT_WORKFLOW.md).
2. Read the [design reference](references/design.md) and the owning canon for the affected surface (`gui/tokens.css`, `docs/DESIGN_SYSTEM.md`, `docs/motion-v2/SPEC.md`). Reuse existing components and semantic tokens; trace the interaction from entry to final state.
3. Preserve the current project and exact asset identity through preview, save, failure, and retry. Keep visible state text and keyboard focus usable independently of motion, and write sentence-case British English.
4. For source UI changes, run focused Playwright Chromium checks (`python tests/browser_smoke.py`) and use the relevant native host for WebView2 or GTK/WebKit behaviour.

## Hard rules

- Never treat a single desktop-width or dark-only screenshot as proof of 1024×768 layout, light+dark themes, Calm/Off modes, or OS reduced-motion compliance.
- Never use American English in UI copy (use `colour`, `behaviour`, `customise`, `cancelled`).
- Never reorder glyph layers (`tile → mesh → disc`), form the `A` on a timer or partial/skipped job, or couple artwork/viewport colours to UI status roles.
- Never claim browser, native desktop, or accessibility checks that were not actually executed.

## Required report fields

Include: source revision SHA, runner/runtime (`reference-only`, browser Chromium, Windows WebView2, or Linux GTK/WebKit), theme and motion mode tested, exact checks run with observed results, and any blocked or unverified checks.

When preparing or verifying a candidate that changes source, skills, or documentation, review affected guidance through the [candidate checklist](../../../docs/ATELIER_AGENT_WORKFLOW.md#patch-checklist).
