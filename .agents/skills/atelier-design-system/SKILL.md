---
name: atelier-design-system
description: Apply Atelier's brand and interface system to UI, accessibility, copy, artwork, icons, or motion. Use for new surfaces and for reviewing changes against the current Atelier revision.
---

# Atelier design system

1. Confirm the target checkout, source revision and working tree. Find the task and its runner in the [shared workflow map](../../../docs/ATELIER_AGENT_WORKFLOW.md).
2. Read the [design reference](references/design.md) and the linked canon for the affected surface. Reuse the owning components and semantic tokens. Trace the interaction from entry to its final state.
3. Preserve the current project and exact asset identity through preview, save, failure and retry. Use visible state text and keyboard focus independently of motion. Identify exploratory motion by the specific revision and interaction.
4. Run the focused browser checks with a source environment and Playwright Chromium. Use the relevant native host for desktop-specific behaviour. If a fixture, render path or platform is missing, record which check is blocked. Report the revision, runtime, theme, motion setting and observed result. Pass the [skill maintenance gate](../atelier-release-verification/references/release-gates.md#agent-skill-maintenance).
