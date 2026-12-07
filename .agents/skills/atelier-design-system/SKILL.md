---
name: atelier-design-system
description: Apply Atelier's brand and interface system to UI, accessibility, copy, artwork, icons, or motion. Use for new surfaces and for reviewing changes against the current Atelier revision.
---

# Atelier design system

Read this Markdown and its references in any agent that can access them. Client-specific metadata is optional; choose a runner by what the host can actually do. With reference-only access, review the supplied design or screenshots. Do not claim browser, desktop, or accessibility checks you could not run.

1. Confirm the target checkout, source revision and working tree. Find the task and its runner in the [shared workflow map](../../../docs/ATELIER_AGENT_WORKFLOW.md).
2. Read the [design reference](references/design.md) and the linked canon for the affected surface. Reuse the owning components and semantic tokens, follow the Material 3 Expressive dual motion scheme and modern WebView2 CSS primitives, and enforce the static token and contrast guardrails. Trace the interaction from entry to its final state.
3. Preserve the current project and exact asset identity through preview, save, failure and retry. Use visible state text and keyboard focus independently of motion. Identify exploratory motion by the specific revision and interaction.
4. Deliver the requested design, change or review findings. For a source interface change, run focused browser checks with Playwright Chromium, and use the relevant native host for desktop-specific behaviour. Report the revision, runtime, theme, motion setting, observed result and any check blocked by a missing prerequisite.

When preparing or verifying a candidate that changes source, skills or documentation, review affected skill guidance through the [candidate checklist](../../../docs/ATELIER_AGENT_WORKFLOW.md#patch-checklist).
