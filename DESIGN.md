---
version: "2.1"
name: "Atelier"
description: "A desktop studio for inspecting game assets, editing a project and reviewing exactly what a mod will change."
---

# Atelier design system

## Identity

The costume is the subject. The tools should make it obvious which part you
picked, which edits you saved and what will leave the project.

Keep the [three-piece mark](gui/brand/atelier-mark.svg): blue texture tile,
teal mesh and copper material disc, with air between them. Keep the wordmark
outlines in the surrounding text colour, with their copper dot. Do not use the
whole mark to signal progress. In the working glyph only confirmed success
with **zero skipped items** earns the assembled A. A static logo is not a job
result. The [motion specification](docs/motion-v2/SPEC.md) governs the pieces.

Keep artwork, swatches and model lighting independent of theme, accent and
status. A sampled costume colour can identify the edge of its own plate. It
cannot choose the text, focus, selection or warning colour. Try two costumes
with the same silhouette and a third with no picture. Keep the exact name,
path, focus and action when the image disappears. Do not substitute another
costume or add an effect to fill the space.

## Who owns the next action?

Name the project, target and current action before adding controls. **Library**
is where people browse and return. **Recolour costume** is the guided editing
destination. The current editor owns the preview and the save. Review owns
the proposed output; Activity reports the operation. Settings changes the
application, not the open asset.

One action gets priority at a time, and sometimes none should. Opening a
filter is not a commitment. Keep a destructive choice separate from the
ordinary next step and make Cancel the safe way back. Show the consequence
and destination before a write, not only in the receipt.

## State and return

Selection is not an edit. A preview is not a save. A saved edit is not
necessarily included. Exporting a file is not installing it. Use these words
literally and count edits separately from generated files.

- Give each selection one summary. **Included** says what will leave the
  project. **Visible** says what the filter currently shows. Clearing a
  search or revealing the included edits must not change the selection.
- Give each job one status. Carry the same identity, phase, current item and
  measured count between views. Never infer progress from time. A local
  **Skip this mod** and a job-wide **Cancel** have different consequences.
- Distinguish empty, unavailable, failed, cancelled, skipped, partial and
  complete. Put the cause and next useful action beside the affected item.
- Restore the prior task, query, selection and focus where still valid. Do not
  silently apply an old result to a new target. Say what survived if recovery
  is incomplete. A return shortcut is not draft storage.

## Accessibility is part of the task

Design the still state first. A keyboard user must reach the same action,
see focus inside the visible scroll area, dismiss the topmost owner and
recognise where they landed. Give icon controls contextual names. Keep real
instructions visible. Do not speak the tooltip as a second copy of the label.

Fit foreground and background **together**, including hover, press, selection
and unavailable states. Aim for 4.5:1 for ordinary text and 3:1 for essential
indicators against the adjacent surface. Pair colour with words, shape or a
mark. Test actual rendered controls, not just a swatch sheet.

Focus and selection change immediately. Keep the frame still and give the
changed content one focal point. Full can acknowledge newly confirmed work
once, not replay a past result. Calm reduces emphasis. Off, system reduced
motion and forced colours must leave the same information without travel,
delay or sound. Intent changes immediately, even mid-transition. See the
[visibility contract](docs/DESIGN_SYSTEM.md#visibility-and-interruption)
for the glyph exception and interruption tests.

## Reading order and density

Use the [shared roles](gui/tokens.css): display for identity, pane title for
the task, group label for its parts, body for decisions, secondary for
context, path for exact filenames, metric for changing counts. Use Inter
and reserve Fragment Mono for data that benefits from alignment.

**Density is a priority decision.** In the smallest working view, can I
identify the target, see the active task and its status, leave safely, and
take the next action? Keep those four in view before allocating room to
secondary tools. Collapse empty space, move related tools into one named
menu, then let the supporting content scroll. Do not shrink the work itself
to a sliver. Comfortable and Compact change spacing, not capability, data,
selection or inclusion.

## Treatments follow the job

Use canvas, workspace, supporting pane and blocking decision in that order.
Give dense tools an opaque reading surface. Separate groups with spacing;
keep edges for boundaries, selection and warnings. Use a quiet scrim for a
decision. Round a reversible filter differently from a destination, neutral
utility, commit or destructive confirmation. Do not make every control a pill.

Colour, contour and timing recipes can change without changing these
commitments. The [implementation guide](docs/DESIGN_SYSTEM.md) records
runtime defaults, component owners and the **[single component
matrix](docs/DESIGN_SYSTEM.md#component-matrix)** used for capture and review.
Before adding a token or effect, run the relevant row on the actual screen,
walk through [one whole task](docs/DESIGN_SYSTEM.md#whole-task-check)
including interruption, retry and return. Losing the target, a chosen edit
or the safe way back fails the journey even if each screen looks right.
Change the guide and its check together.
