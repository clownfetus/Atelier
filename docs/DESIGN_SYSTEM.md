# Atelier interface guide

[DESIGN.md](../DESIGN.md) defines the commitments. This guide records **recipe
revision 2.1** at this checkout. A recipe is replaceable. A saved project, a
legible warning and a reliable way back are not. Keep Atelier’s three separate
pieces and the result glyph’s [ten invariants](motion-v2/SPEC.md). Neither
borrowed styling nor a particular animation is the identity.

## Component matrix

This is the capture list and review contract, **not a table of passed tests**.
Each row uses the application, not an isolated component page. Start with the
quality under review and name the task owner. Exercise one complete row,
including its return. Use a fresh fixture, not an installed mod, for writes.

| Task and surface | Current action | Preserve or restore | Off: what still tells the truth | Live exercise |
| --- | --- | --- | --- | --- |
| Find a costume · Library canvas | Set scope, type, open the exact result | Project, scope, query, list position and surviving focused item | Name and folder path, one visible active row; on no match, the query and a way to clear it | [Search](../tests/find_checks.py), [Library](../tests/library_workflow_checks.py) |
| Reveal a hidden edit · Mod tray | Read one filtered summary; show included edits, then return to the filter | Both searches, included set and exact Review target | Include and visibility counts share one status; no competing empty state | [Whole task](../tests/applied_design_story.py), [large selection](../tests/benchmark_journey_checks.py) |
| Inspect a selection · Model Studio workspace | Open the model; orbit when geometry is available | Costume and form, source and return target; discard stale loads | Named loading target, then usable geometry; empty and failed loads retain context and an exit or retry | [Loading, errors and cancellation](../tests/viewport_loading_checks.py) |
| Edit a material · supporting pane | Pick a section, preview, then save explicitly | Exact project and target, confirmed saved value; keep a retryable edit on failure | Selection and binding labelled, preview distinct from saved, next step visible | [Assembly](../tests/assembly_browser_checks.py), [Recolour costume](../tests/workspace_checks.py) |
| Compare a clip · Audio Studio workspace | Select Original or Edited, then Save edit | Bank, clip, playhead and selected source during comparison | Pressed state and underline, saved or failed result; empty bank has instructions | [Audio](../tests/audio_studio_checks.py) |
| Change the interface · Settings pane | Choose a palette, density or motion; close | Appearance persists independently of path edits; return to invoking control | Selected option and effective motion note; a distinct tooltip hint only once | [Appearance](../tests/appearance_checks.py), [role checks](../tests/interface_roles_checks.py) |
| Check a folder · Repatch decision | **Check folder** is primary first. Inspect checked candidates before **Save copies**. Keep replacement separate. | Checked folder, eligible choices including hidden selections, real progress and result | Copy or replacement mode named, warnings legible, actionable reason if blocked | [Repair and Activity](../tests/startup_update_checks.py), [role pairs](../tests/interface_roles_checks.py) |
| Return to a running repair · Activity | Reopen Repatch and return to the same worker | Job ID, phase, current package and measured count | One status; Skip addresses this package only, Cancel the job | [Worker and Activity](../tests/test_repair_activity.py) |
| Read a release · What’s new | Scan changed workflows, open the details or dismiss | Version, full notes where supplied, focus on return | At 540×600 the full changelog link and dismissal stay reachable | [Change notes](../tests/changelog_checks.py) |
| Confirm a risky write · blocking decision | Read target and effect. Cancel is the safe secondary action, Close is quiet, replacement is danger. | Cancel and Escape make no change and restore focus; no implied consent on resize | Named dialog, immediate focus, distinct border and explicit verb | [Cancel, Tab and Escape](../tests/interface_roles_checks.py) with a no-write confirmation |
| Review output · Review mod and Activity | Inspect included edits and destination; resolve blockers before export | Scope, destination and real outcome; retry only the intended work | Confirmed, partial, skipped and failed states use text; an export receipt does not imply installation | [Review](../tests/export_review_checks.py), [retry](../tests/review_followup_checks.py) |

### Evidence to collect

Before adding a role or effect, capture what fails on the owning screen and
why an existing role cannot solve it. Change the recipe and its regression
together. Record base and candidate commit, runner, fixture, window and scale,
theme, density and motion. Mark the **result** of each applicable check as
passed, failed or not verified. Do not promote an idea, screenshot or previous
release to a current pass.

For the visual pass, compare the first usable screen and a scrolled task
state at the same sizes. Check that the selected asset, action and status still
read in that order after rows load, text wraps or optional art disappears.
Keep List, Library and inspector scrolling native; an animation must not
delay a wheel, touch or keyboard scroll.

1. Follow [development setup](DEVELOPMENT.md). Run
   `python tests/browser_smoke.py --interface-roles-only --report-dir <fresh-dir>`.
   Compare `interface-pairs.json`, `interface-custom.json`, `interface-art-*.png`,
   `interface-repatch-*.png` and
   `interface-keyboard-forced.png`. Use `--appearance-only` for defaults,
   palette persistence and native-select fallback. Run the linked task’s
   focused flag from `--help` in a separate directory, then the full browser
   suite for shared changes. Use `--a11y-only` as a supplement, not sign-off.
2. At 1440×900, 900×600 and 1024×768 (100% and 125%), walk the task with
   keyboard and pointer. Check real focus inside every clipping ancestor,
   scroll reach, long paths, missing imagery and compact controls. A browser
   viewport of 819×614 approximates the available CSS pixels at 125%; it
   cannot prove native scaling or system picker behaviour.
3. Compare light and dark, High contrast, a difficult Custom palette and
   forced colours. Test rest, hover, pressed, selected, unavailable and
   focus against the actual surfaces. Compare a busy portrait and a missing
   one. In greyscale, can someone point out the current selection, the
   commit and the blocking choice? Hide the wordmark and ask someone who
   has not seen the change to identify the application. Record their answer,
   not a prediction based on the mark’s geometry.
4. Exercise Full, Calm, Off, OS reduced motion and forced colours. Interrupt
   the changed transition in both directions. Check idle work, not just the
   final frame. A flat-vs-glass performance comparison needs matched traces
   over the same busy scene in the target host; removing a filter alone is
   not evidence of fewer paints.
5. Repeat the task in [desktop WebView2](../tests/desktop_smoke.py). For
   assisted use, run Narrator or NVDA in a **visible** Windows window:
   search → editor → save or cancel → Repatch check → Review → return.
   Record the announced target, one overlay title, meaningful status changes,
   result and next action. Flag duplicate labels, unannounced changes and
   lost focus. A hidden WebView, accessibility tree or axe report cannot
   establish what a person heard.

### Whole-task check

A row passes only if the next screen and the return preserve what matters.
Use matching screenshots for layout, an **uncut** recording for continuity
and a repeatable trace for speed. A missing exit, lost edit, changed target
or false success fails the journey. Do not average it away with good stills.

For a local artwork pass, use a populated catalogue cache from a trusted
installation. Run [the story](../tests/applied_design_story.py) from source:

```text
python tests/applied_design_story.py --art-cache "<data-dir>/_cache" --report-dir "<new-evidence-dir>" --replay
```

Keep the evidence outside the repository and cache. The runner reads local
WebPs and uses an isolated project, simulated catalogue responses and one
included material. It makes no mod, game or catalogue writes. If a required
image is unavailable, record the missing comparison; do not pass a placeholder
off as real art. Do not commit or distribute the artwork or recordings.

1. Open **Snow Symbiote** from Library. While the model read is pending,
   check the exact costume, loading status and exit at 1024×768, 536×281
   and 429×225. Restore, close and release the late response. It must not
   reopen Studio or change the next selection.
2. Compare **Blue Blitz** and **Lavender Limbo** at card size. Open the
   second and go Back to that card, not its lookalike. A third card,
   **Blue Breaker**, has no picture. Open it, fail its child preview,
   retry the same path and check that focus moves to Close before Retry
   disappears. Tab stays on Close if it is the only control. A delayed
   texture response must respect a later focus move. Escape and Back
   restore visible focus.
3. Filter to **Blitz**, open and return. The included Venom edit is hidden,
   not excluded. Reveal it and return to the filter. Open **Review mod**:
   the target is **Snow Symbiote**, not the visible Magik card. Escape
   returns to Review with the same query, focus and selection. No export.
4. Compare the ordered steps in `story.json` and the local captures for
   Full, Calm and Off. The poster reveal belongs to Full only. Sampled
   alpha overlap checks the fixture silhouettes, not human recognition.
   The artificial wait and the recording are not performance evidence.

This exercises Chromium against source. It does not render a live mesh,
test a packaged Windows or Linux build, establish what Narrator or NVDA
announced, prove presentation at 144 Hz on a physical display or stand in
for a blind recognition trial. Record those results separately, with the
host, participant or measurement and the task they actually observed.

### Optional overlay paint comparison

In a fresh shell set `ATELIER_TRACE_INTERFACE=1` only for the
`--interface-roles-only` invocation above. The [CDP probe](../tests/interface_surface_probe.py)
runs after the role checks, on a fresh page in the fixture browser. It keeps
the same synthetic portrait grid, dark Atmospheric palette, reduced motion
and keyboard sequence (ten arrows down, ten up). At both 900×600 and 819×614
it compares the previous glass CSS against the opaque panel, in
glass/flat/flat/glass order. No product preference changes to glass.

Review `roles-*-flat.png` and `roles-*-glass.png` beside
`interface-surfaces.json`. Compare `Paint` counts and median animation-frame
intervals in matched pairs. A flat sample should not add paints. Treat noisy
counts as a reason to inspect the timeline and repeat, not a performance
budget from a single machine. The computed solid-background ink checks
apply to the opaque panel; they cannot predict the filtered pixels under
glass. The intervals are **not** physical display or input latency.

## Implementation map

| File | Responsibility |
| --- | --- |
| `gui/tokens.css` | Semantic colour pairs, local font, type, spacing, shape and motion tokens |
| `gui/theme.js` | System/light/dark preference, palettes, custom colour roles, OS changes and safe localStorage persistence |
| `gui/colour-fit.js` | Moves a colour's lightness until it reads on the surfaces given, holding its hue and saturation |
| `gui/tooltips.js` | Delegated theme-aware title tooltips, including dynamically generated controls |
| `gui/style.css` | Layout and component styling, including existing editors |
| `gui/interface-roles.css` | Shared action states, title roles, focus, density and forced-colour distinctions; scoped Library rules in `gui/library-shell.css` follow it |
| `gui/preferences.js` | Effective motion, system overrides, density and preference changes across windows |
| `gui/icons.js` | Local Material Symbols SVG adapter; compatibility with existing icon calls |
| `gui/folder-icons.js` | Shared folder categories and symbols for cards and home shortcuts |
| `gui/library-tools.js` / `.css` | Folder-local filtering, view preferences, keyboard movement and read-only previews |
| `gui/viewport-inspection.js` / `viewport.css` | Model inspection, camera framing, texture comparison, picking and capture |
| `gui/viewport-animation.js` | Real standing-idle playback, pause and rest pose |
| `gui/assembly.js` / `assembly.css` / `assembly-data.js` | Connected Assembly workspace, exact section selection and reference relationships |
| `gui/library-pins.js` / `.css` | Persistent home shortcuts and contextual nested-folder labels |
| `gui/export-review.js` / `.css` | Proposed output, blockers and outcome receipt; `app.js` owns requests |
| `gui/motion/` | The assembly glyph, the surfaces that use it, the measured charge colour and shared timing |
| `gui/vendor/material-symbols/` | Vendored glyph paths, source URLs/hashes and Apache 2.0 license |
| `gui/brand/atelier-mark.svg` / `-small.svg` / `.png` | The three-piece mark, generated by `scripts/brand_mark.py`; it keeps its colours everywhere |
| `gui/brand/atelier-wordmark.svg` / `-ink.svg` | The outlined wordmark, Paper and Ink; the page carries the same outlines inline so the letters take the text colour |
| `atelier/catalogue.py` | Optional character/skin metadata refresh and image cache |
| `gui/catalogue.js` | Non-blocking launch check and Settings status |

## Shared roles

### Accessibility and state

Make the still screen usable before adding emphasis. One visible control
owns keyboard focus. Use the host outline or its composite owner, not both.
The focus rail separates the indicator from image content. At fractional
device scales allow for rounding down; a nominal 2px can become 1.6 CSS px.
Never replace focus with an animated glow. A selection is a persistent state,
not a second focus ring.

- Use semantic controls, contextual accessible names and a labelled dialog.
  Keep the name when an icon fails. A tooltip may explain a shortcut or show
  the rest of a path; do not append the same name again as a description.
  Announce a new operation, a meaningful change and the outcome, not every
  progress tick. Preserve the old description when an additional hint closes.
- Escape dismisses the innermost active owner, then restores visible focus
  to its invoker or the nearest surviving logical control. A menu or dialog
  must not leave a hidden input live, or swallow the next unrelated Escape.
- For an enabled commit pair `--action-rest`, `--action-hover` and
  `--action-pressed` with the corresponding `--on-action-*` ink. Keep the
  label legible while disabling via `--action-disabled` /
  `--on-action-disabled`, rather than reducing opacity. Pair
  `--selection-bg` / `--selection-ink` for reversible choices. Use
  `--focus-ink` against the adjacent surface, with `--focus-rail` over art.
  Change text and fill together. A colour transition can fail even when both
  endpoints pass.
- Normal text target: 4.5:1. Essential boundaries, focus and symbols: 3:1.
  Use `--status-complete`, `--status-warning` and `--status-error` for marks,
  and their `-text` partners for sentences. Keep outline ink for boundaries.
  Do not imply danger with a red user accent. Forced colours use system ink
  and visible edges, underlines, explicit labels and state attributes.

### Reading order and density

Inter is bundled under the SIL Open Font License. Fragment Mono is for paths
and identifiers, not a louder heading. The `--studio-text-micro` floor is 11px, not the body or supporting size.
Font shorthand tokens:

| Role | Current recipe | Job |
| --- | --- | --- |
| `--type-display` | 600, 36px / 1.1 | Identity or a single introductory heading |
| `--type-pane` | 600, 20px / 28px | Settings, Activity, Repatch, Audio Studio and Review mod titles |
| `--type-group` | 600, 13px / 18px | Label a related set of choices |
| `--type-body` | 400, 14px / 21px | Explain a decision or consequence |
| `--type-secondary` | 400, 12px / 18px | Context and supporting text |
| `--type-path` | 400, 12px / 18px mono | Identify the exact file without outranking its name |
| `--type-metric` | 600, 13px / 18px | Count or progress value with tabular numbers |

Comfortable uses 36px controls, 28px inline targets and 8px gaps. Compact
uses 32px, 26px and 6px. These are shared targets, not permission to shrink
drag handles, the canvas or an essential hit area to fit a single line.
Use `--control-height`, `--control-inline` and `--control-gap`. An action
can grow for a wrapped label. Check the measured hit area and focus outline.

Check four things **before opening any overflow**: target identity, current
task and status, safe exit, next action. A technically focusable control
outside the clipped view fails. Reduce inset and empty space before moving
secondary tools into one named group. The active body can scroll; the footer
must not be trapped. Resize must never change the chosen data or put a
destructive action where the routine action was.

For example, standalone Model Studio at up to 660px wide, or up to 960px
wide and 480px high, temporarily collapses its inspectors. Keep the costume
and Close visible, **Show panels** available and **Save changes** in place.
Move playback and the Assembly switch to **View & tools**. During a pending
load, reserve the unavailable tool row for the pose and keep a separate
progress line below it. A visible canvas with clipped status fails. Enlarging
the window restores the previous panel choice. Do not apply this dialog
layout to the mounted editor.

Open a working screen on its task, not a splash or decorative introduction.
Lead sections with plain sentence-case headings. Prefer the existing group,
body and secondary sizes for ordinary copy; paths, live counts and the
workspace title retain their dedicated roles. Put explanatory paragraphs and
lists at the same reading size. Keep compact technical labels when they
improve scanning without obscuring the action.

### Shape and surface

| Role | Token and current recipe | Meaning |
| --- | --- | --- |
| Destination | `--shape-destination`, 10px | Current location, including the main switcher and `#sidebar-list .sb-item` Mod-tray rows |
| Filter | `--shape-filter`, pill | Reversible scope, not a file write |
| Utility | `--shape-utility`, 8px | Search, project selection, secondary and quiet controls |
| Commit | `--shape-commit`, 12px | Filled, currently eligible primary action |
| Large surface | `--studio-shape-large`, 14px | Grouped panels and larger containers |
| Dialog | `--studio-shape-dialog`, 20px | Modal dialogs, popovers and standalone shells |
| Danger | `--shape-danger`, 4px | Explicit destructive confirmation, separated from the safe return |

In addition to those corner roles:

- **Mod tray rows and filters** use a flat list with a 54 px minimum row height, 36 px
  thumbnails and a 1 px divider. A checked box marks inclusion. Keep search, the
  filename, the included count and **Review mod** visible in a populated tray.
  **Filter** opens file type and hero choices beside the list. The composition
  strip lives inside this panel. The header **…** menu holds batch and file tools.
  `#tray-composition .mod-comp-bar` renders at `6 px` height, `2 px` gaps, full-pill corners
  (`--studio-shape-full`), and full opacity (`opacity: 1`), including the `audio`
  (`#AA98E8` dark / `#755CB4` light) segment alongside `texture`, `mesh`, `material`, `vfx` and `other`.
- **Switches & segmented tracks:** Toggle switches (`.switch`) are `44 × 24 px` tracks whose thumb
  uses `--spring-jelly` (`360 ms`) and `--spring-snappy` (`240 ms`) under expressive `Full`.
  Segmented controls share unified tracks with spring-gliding detent plates.
- **Rolling counts:** Changed numeric digits (`.rolling-change`) roll inside their own clip at
  `320 ms` in expressive `Full` (`200 ms` in `Calm`, still in `Off`/reduced motion).
- **Scrim blur gate:** Floating modal overlays (`.overlay.active:not(.mounted):not(#viewport-overlay)`)
  apply `backdrop-filter: blur(4px)` and a `260 ms` `@starting-style` unfold (`translate 0 12px`,
  `scale 0.95 0.92`) **only** under expressive `Full` non-contrast motion (`prefers-reduced-motion:
  no-preference` and `forced-colors: none`). `#viewport-overlay` (the full-screen 3D workspace) is
  exempt so WebGL renders at crisp 1:1 scale without full-viewport blur readback.

`--surface-canvas` is the background. `--surface-workspace` supports the
subject. `--surface-pane` groups related tools and information.
`--surface-decision` supports a blocking choice above a quiet scrim.
Use spacing before more outlines on a reading pane; keep control edges and
warning boundaries. Search, commands, menus, tooltips, dialogs, drawers and
readable HUD controls need opaque plates over busy content. No mandatory
blur; the expressive `Full` modal scrim blur above is strictly optional and
off in `Calm`, `Off`, High contrast, reduced motion and forced colours. Keep
`--studio-layer-*` bands for stacking; visual elevation does not change
keyboard ownership.

A chip needs a job: a choice you can operate, or a status that changes what
you can do. Use unframed text for passive metadata; do not add a status
badge, numbered heading or extra outline for decoration. Compare the compact
screen with and without any new container before keeping it.

Texture blue `#4F80CC`, mesh teal `#45AB91` and material copper `#EB9A72`
belong to the brand. Legacy `--bg`, `--bg2`, `--bg3`, `--text` and `--acc`
remain aliases for older components, not a second default theme. A studio
may identify its category on the frame. It does not choose the ink of body
copy, controls, warnings or selection. The glyph host’s `--glyph-halo` is
a matched backing, not a glow.

### Cards and captions

Resting asset cards enclose the preview and label in a low-container surface with
a visible border, quiet hover fill and distinct imported-state outline.
Left-aligned names occupy two lines so long explanatory
folder labels do not stretch an entire row; full names remain in the card title
and accessible name, and search still uses the complete text. Keep artwork apart
from the asset type and name, which form a single caption. Library tiles and
Everywhere results share a type glyph, type and Edited marker. Long filenames
can use both tile lines, with the map or variant on the second line. Keyboard
focus exposes the mounted path without needing a tooltip. In one-line asset and
mod lists, shorten filenames in the middle so map suffixes, variants and file
extensions stay visible. Keep the exact text available for hover and assistive
tech; do not shorten IDs or alter search and export data. A visible label for a
checkbox or switch activates that control, not a different row action. Setup
can confirm a valid entry while typing, but waits for blur or Enter before
showing an error for an edited field.

Keep the name on a solid plate outside a Library portrait. A sampled accent
may sit below the caption, not across a strip of the picture. Reserve
decorative cues for actual work. A current, confirmed Audio Studio save can
briefly light Save edit in Full. A stale save cannot. VFX Motionboard may
link the selected track and inspector with a static edge. Neither treatment
changes the waveform, curve or particle preview.

### Empty views and installation

Audio Studio, Projects, Mods and Project trash use decorative spot illustrations
from `gui/brand/spots`. Apply `data-empty-art` only once the empty state is known.
Keep the action and instructions in live text. The illustration gives way to
the compact presentation at 780 px wide or 620 px high and in forced colours.
The audio source selector uses the same selection plate as VFX comparison.
The selected button retains its underline and pressed state in every motion mode.

Windows Setup keeps the static master mark. The accent below it distinguishes
a new installation, a version change and a same-version reinstall. Compare
the three release numbers, ignoring the fourth component used for runtime slots.

## Theme and motion

### Fresh profile and ownership

| Decision | Owner and current default | Why |
| --- | --- | --- |
| Window colour mode | `gui/theme.js`, `atelier.theme`: System | Follow the desktop until the person chooses Light or Dark |
| Palette | `gui/theme.js`, `atelier.appearance`: Atmospheric | Start with the existing tonal family, not a migration of a previous choice |
| Workspace finish | `gui/theme.js`, `atelier.workspaceFinish`: Atmospheric | Independent switch to Flat without changing any swatches. High contrast and forced colours use a flat presentation |
| Spacing | `gui/preferences.js`, `atelier.density`: Comfortable | Leave room for persistent labels; Compact is opt-in |
| Interface motion | `gui/preferences.js`, `atelier.motion`: Full | Honour the saved dial but always apply system cuts. Never make timing part of success |
| Header | `gui/index.html`: Library and Recolour costume | Name the task. `page-workspace` is an implementation ID, not the second tab’s label |

Menu → Settings → Appearance is the owner of palette, colour mode and
finish. `gui/index.html` presents seven built-ins: **Atelier** (the neutral
Charcoal/Paper palette, stored as `studio`), **Darcula**, **Repak X**,
**High contrast**, **Blueprint**, **Comic ink** and **Atmospheric**, plus
**Custom**. Each has light and dark variants. The coloured mark, current-ink
wordmark and copper disc are independent of those choices. The monochrome
Library hero signature is separate game artwork.

Custom restores a draft or starts from the current palette. The four native
pickers store background, surface, foreground and accent. Save up to 24 named
palettes without overwriting one just by editing. Names render as text.
Preserve requested swatches. Fit conflicting text, surface and action colours
for display and explain the adjustment. Check intermediate mixes too: two
readable endpoint swatches can produce an unreadable pane. Treat the
computed states, not the saved hex codes, as the contrast evidence.

Palette selection, custom drafts and named palettes use version 2 of `atelier.appearance` browser/WebView storage. The reader accepts version 1 and validates stored colors, names and IDs. Appearance applies immediately, independently of the Settings path Save/Cancel buttons. It never writes Python configuration or project metadata. The preference is applied before CSS to avoid an opposite-theme flash, follows OS changes in System and synchronizes other windows through storage events. Malformed or unavailable storage falls back safely. Browser mode and the desktop profile have separate preferences.

Global select/option/optgroup roles theme filters and editors as well as Settings. Supporting engines progressively opt into [customizable native selects](https://developer.mozilla.org/en-US/docs/Learn_web_development/Extensions/Forms/Customizable_select) using `appearance: base-select` and `::picker(select)`: popup surfaces, checkmarks, selected, hover and keyboard focus states use semantic roles while retaining real HTML select behavior. Older WebView2 falls back to its OS picker, with explicit text/background roles and `color-scheme`; OS-owned hover/highlight and native color-picker chrome cannot be fully styled with page CSS. App context menus, dialogs and delegated title tooltips use the same roles. Tooltips retain accessible descriptions/names, restore title fallbacks on dismissal and support Escape without consuming keyboard navigation.

### Visibility and interruption

The contract applies to a screen change, not to a particular duration. It is
a review requirement for each owner, not a claim that every legacy animation
has passed an interruption test.

Use the [executable North Star and its interaction acceptance criteria](north-star/README.md) for every UI change. Keep the owning surface in place and make the existing state readable without motion.

1. Update input, selection, accessible state and hit-testing immediately.
   On close remove the old owner from interaction and restore focus now, not
   on `animationend`. A closing visual cannot intercept the next click,
   keystroke, announcement or request.
2. Use an immediate change for repeated input. A small, non-brand hint can
   appear instantly or use restrained opacity if that reduces a jump.
   Larger linked surfaces can reveal from their origin when this helps
   orientation. Shared timings in `tokens.css` and `AtelierMotion` are
   recipes, not a minimum dwell. Do not blend different asset previews.
3. Reversal starts from the **currently displayed pose** of the same owner,
   not a fully open or fully closed keyframe. Supersede the old animation,
   callback and timeout together. Exactly one terminal state belongs to the
   latest intent. Closing then reopening may not let stale cleanup hide or
   defocus the reopened element.
4. Full permits one deliberate cue for meaningful work. Calm limits emphasis.
   Off, OS reduced motion and forced colours settle the latest state without
   travel, backdrop animation, foley or a timing gate. Keep the stored dial.
   The assembly glyph has its own accessibility exception below. A person’s
   requested audio playback, orbit, scrubbing and turntable are not UI foley
   or decoration.
5. Test a quick toggle and reversal at **25%, 50% and 75%** in both directions,
   including a settings change in flight. Check rendered pose, next-frame
   continuity, active element, accessible owner, hit target and final cleanup
   after the previous timer’s deadline. Repeat without View Transitions.
   Do not require a transition where the direct path already works.

`gui/motion/timing.js` and `gui/continuity.js` own shared presentation.
`AtelierMotionPolicy` owns the effective mode, including live system changes.
Editors own data and request cancellation. A hidden window must not keep a
decorative loop alive. Stop on settle rather than painting an invisible layer.

### One status per job

Repatch and Activity are views of the same operation, not two progress
reports. Keep worker, short job ID, phase, current package and measured
progress consistent on both. Announce the phase once as an atomic polite
status. Keep item names, worker detail and changing counts available outside
it; a nested asset scan must not displace the package a user can skip.
**Skip this mod** is local to that package and requires a current token.
Do not offer it during a pending request, verification or publication.
**Cancel** in Activity acts on the whole job. Returning from Repatch restores
the exact active row, not the newest one.

At a fixed window size, the Repatch heading, folder picker and action strip
stay put through Check, review and result. Compare their bounds before,
during and after the update (within 2 CSS px). Selection and focus update
immediately. Only the changed list may fold; a fresh result can acknowledge
the outcome locally, never replay on return. The same controls and status
must work without the effect. **Save copies** is the default. If replacement
is explicitly chosen, name the consequence and full eligible count:
**Back up and replace 1 mod** or **Back up and replace 2 mods**, including
selected rows hidden by filters. Disable a stale or empty selection.

### Persistent context

A filter changes what is visible, not what is included. When Library hides
every row, show one summary such as **394 included · 0 visible with this
search**, not competing totals and an empty state. **Show included edits**
reveals those edits without clearing either search. **Return to filtered
tray** restores the previous view. Keep the summary visible when Filter closes
and available to Review as a description.

In the Mod tray, keep the included totals immediate. In Full, transform the existing
composition segments only on a changed mix. A single new visible path gets a
520 ms line along its row. A repeat save can mark the edge for 200 ms without
changing inclusion. For batches or hidden destinations highlight one segment,
or the review edge when the strip is unavailable. Hydration, filtering, sorting
and receipts stay quiet. Counted progress resets,
uncounted steps and motion cuts must discard old disc travel, not just hide it.

The home roster reads existing catalogue metadata; it never scans containers,
imports an asset or refreshes the remote catalogue. Selecting a hero reveals its
costumes, with separate buttons to open the hero or a costume. Missing catalogue
art leaves folder browsing available. Skin banners use a uniquely matched
same-hero nameplate, with the hero's story art as fallback; category emblems and
asset glyphs use their category roles. Edited
cards and sidebar rows share a clipped-corner marker. Sidebar material mosaics
and curve sparklines read existing saved JSON only, with generic symbols on error.

Both roster rows use side arrows, disabled at their scroll limits, with keyboard
activation and reduced-motion support. Hero artwork backgrounds, costume icon
rings, banner washes and the Continue edge sample the strongest saturated hue
weighted by its coverage, falling back to a common colour for neutral artwork.
Names and counts keep theme text on a plain panel. Missing artwork retains the
normal surface. The Hood uses the
published 0011 avatar because its default 0010 asset is a blank silhouette.

Density and motion are local to the browser profile and synchronise across
its windows. Hero and skin colours never control buttons, selection, focus or
status. Legacy `atelier.adaptiveAccent` values no longer recolour theme roles.

Native launch colors are mirrored into `_webview/window-theme.json`, independently
of project/config data. The cache validates colors and resolves System against
the current OS at launch. The desktop bridge updates Windows dark title bars;
caption and caption-text colors additionally use Windows 11 DWM attributes where
supported. Other hosts retain their native chrome.

The viewport uses ACES filmic output and one offline, prefiltered Three.js r185
RoomEnvironment. A 420ms clipping plane sweeps from wireframe to shaded materials.
Display colour and dye-texture changes blend for 150ms in linear space; exact
project values stay unchanged. Fit and double-click framing ease for 260ms and
yield immediately to camera input. Hover uses a thin silhouette outline; click
selects a material and reveals its contextual inspector. Advanced parameters
contain the full material editor. The grid fades with distance and has a soft
grounding shadow; small camera axes orient the stage. Optional emissive bloom defaults off, caps three temporary
render targets at 512px per side, and releases them on disable or close. Flat
albedo and dye-region modes bypass bloom. Transparent captures retain alpha.
Reduced motion settles reveal, camera and colours immediately. Lighting,
comparison and capture never persist these display choices.

Custom material textures retain content-addressed project images under
`.atelier/custom_textures/`. Package location edits change only the material's
slot metadata: a `T_` name and folder in `/Game/Marvel/`, previewed in full before
saving. The default remains `Atelier/Custom/<material-slot-hash>/T_<name>`.
Explicit folders accept letters, numbers and underscores, up to 160 characters
total and 64 per segment. Traversal, drive/UNC paths, encoded separators,
Windows device names, Plugins and Marvel_LQ roots are refused. Names allow up to
60 characters after `T_`. Save and export reject case-insensitive collisions with
indexed game packages, existing project assets and every other custom slot.
Changing an image retains its chosen location; changing a location retains the
image. Failed validation keeps the previous assignment and editor input. Replies
are bound to their originating project and material editor.

Model Studio has its own blue/slate surface tokens, labelled header, broad stage
and right-hand tools. Its main action is Save changes. Use Parts for geometry,
Colours for the selected surface, Textures for images and Model for form and
workspace choices. View holds camera, comparison, lighting and surface settings.
Pose holds the playback controls. Escape closes the current tool first.
Related materials share a readable group and expose a part picker only when needed.
No material is selected on open. Colour and hex inputs, Saved/Current swatches and
per-material restore appear after selection; exact shader parameters stay collapsed.
Progress, save results and warnings stay in the studio status bar. Opening a skin
shows one mesh; explicit choices can switch forms or combine mesh parts. Rig IDs
remain distinct when matching recolour material sets, and switching meshes resets
idle discovery/playback for the selected rig. Colour inputs invert the preview's
ACES curve so the chosen hex survives selection and save; untouched HDR values
and per-parameter saved restores keep their exact source floats.

Assembly is an optional, remembered workspace beside Inspect and Showcase. Its
geometry rail, central stage, texture shelf and material inspector form one
resizable layout. It inherits the application’s semantic palette roles. Preview
sections retain primitive and geometry-group identity; material and texture
relationships use complete package paths. Name-based or recolour counterparts
remain explicitly unverified. Derived eye shader defaults are identified and
excluded from connected texture slots. Material colours and full editors keep
their established save paths. Editor handoffs retain the scene, camera and
selected surface; model replacements refresh changed meshes and restore the
verified cooked material slot when available. Finite dotted links and selected
surface outlines reinforce relationships; reduced motion suppresses the links.
Texture cards lazily request 160px previews with two readers and a 48-image cache.
VFX inspection is explicit and limited to outgoing package references; no reverse
dependency discovery or filename-based effect association is claimed.

Follow the active operation rather than inventing a separate celebration
per surface. Import segments and Activity rings reflect server outcomes and
counts. Ordinary repeated notices may coalesce. No first-export burst, replay
from history or decorative timer can declare a job successful. The elected
owner keeps readable status through rerenders.

In Full, group the linked rows in **Review changes** with one 320 ms bracket.
Keep the unlink rows and swatches clear. In **Review mod**, point back to the
first revalidated texture for 320 ms only when no linked blocker remains.
Always preserve the path labels, focus and recovery actions.

### Motion: the assembly glyph

Job feedback, loading, empty places and the logo use one glyph made of three opaque pieces: the
texture tile (blue), the mesh block (teal) and the material disc (copper), one for each kind of
asset a modder edits. While work runs they come apart and try to fit. A real success clicks them
into the A, a warning balances them into a `!` and a failure crosses them into an X. The text
beside the glyph always says what happened. The rules and their ten invariants are in the
[motion spec](motion-v2/SPEC.md); the code is described in the
[motion README](../gui/motion/README.md).

- The tier comes from the host's height: Stage from 96 px, Inline from 32 px, Micro below.
- Pieces stack tile, mesh, disc. They stay opaque during physical motion.
  The glyph alone follows [SPEC, Motion dial](motion-v2/SPEC.md) for the accessibility
  cross-fade between whole still poses (150 ms out and 150 ms in).
- A true `succeeded` result with **nothing skipped** earns the A. A timer,
  partial result, stale response or cancelled task cannot. Text and controls
  update immediately while an in-flight piece finishes landing (640 ms
  maximum). Only busy loops. A result plays once and holds. Contact Light
  belongs only to confirmed success in Full at Stage size. Stop receipt playback
  on a tier downgrade and leave the final glyph in place on resize.
- The header replay and Settings **Inspect logo assembly** run the B1 Twin-Jaw Side Clamp
  (`2200 ms` total, `1670 ms` impact, `1810 ms` halftone screen, `STAGE_FIT = 1180 ms` for relayed
  exports). Expressive `Full` launches show the non-blocking `#atelier-boot-stage` 1A boot overlay
  once and skip any duplicate 32 px entrance. Only Settings has the close-up. Neither reports a
  job result.
- **Expressive `Full` motion (`gui/motion/springs.js`):** `AtelierMotion.isExpressive()` gates all
  analytical springs (`pop` `ζ=0.66, ω=14, 340 ms`; `snappy` `ζ=0.74, ω=16, 260 ms`; `bouncy`
  `ζ=0.56, ω=13, 420 ms`; `jelly` `ζ=0.54, ω=14, 400 ms`), `AtelierMotion.animate(el, frames, opts, slot)`,
  top-layer-safe GPU geometric sparks (`AtelierMotion.sparks.{burst, clear}`), 4-phase parabolic
  pixel-optional flights (`flyCascade`, max 3 concurrent, `#AA98E8` dark / `#755CB4` light `audio` piece), the `34%`
  progress disc stretch and `1.30×` live `100%` pop, and the `320 ms` 3D arrival spring to `Full`
  with `data-palette !== 'contrast'`, `!document.hidden`, `prefers-reduced-motion: no-preference`,
  and `forced-colors: none`. `Calm` retains quiet `planner.js` routes and damped transitions;
  `Off`, High contrast, OS reduced motion and forced colours remain completely flat and still.

- Keep edited artwork trustworthy: the glyph never covers a colour swatch, a dye preview or the
  material-inspection viewport.
- Toolbar, menu and form controls use Material Sharp by default. The Mod tray,
  Audio & Voice Studio, and audio and animation assets use Atelier symbols.

The Windows installer uses native scalable controls and follows the system's light
or dark appearance. Welcome pairs the Atelier lockup with Registration, Installing
places Fold below the header mark, and Finish pairs the lockup with Proof strip after
the new runtime activates. Other inner pages carry the mark alone. The native image
slots supply plain artwork if the accents cannot load. `scripts/installer_art.py --check`
verifies the generated artwork in Paper and Charcoal.

### Identity roles

`.at-identity` surfaces use the same pane, body, control and action recipes
as the main shell. `gui/identity.css` maps local drop spacing and status
roles for Edit All, project dialogs, mod-open and first-run setup. Its 2px
separation is a construction gap, not a focus or hover effect.

With an active project, Atelier opens in Library. **Recolour costume** is
the separate guided editor. Home lists browsable folders and retains
project-added folders. The project chip or menu opens Projects
(`#project-overlay`), with search, grid/list views and project actions.
Creating or selecting a project opens Library; selecting Recolour costume
restores that project’s saved costume where available. A person with no
active project must first create or choose one.

The Edit All import dialog (`#prog-box`) keeps its IDs, job wiring and Activity
behaviour, and holds its result until Done. See the motion README's **Import ink** section.

The launch check and first-run setup (`#setup-overlay` with `data-setup-page`) show
the lockup from bible p.12 at cap height 24: the mark at 64.8px and the wordmark, 31.2px
apart. Their check channel is drawn on the header rule.

A configured launch continues into Library or the project picker. The setup page
opens when configuration is incomplete. A failed check offers a retry. On first run,
three rows (Unlock key `AES`, Mapping file `USMAP`, Game folder) say what the check
found. Found rows show the path or file in Fragment Mono and a quiet Change. Missing
rows open a field with Browse or Paste, use the caution colour and explain
what to provide. Each row names its item on the left and gives the result on the right, with
one block in the centred column between them and no rules. "Open Atelier" is the primary action
under the column. A failed check
shows the real error in a mono box with Try again, Open settings and Get help.
Appearance and motion moved to Settings, which keeps its existing dialog, IDs,
validators and save payloads. See the motion README's **Setup check** section.

### Working surfaces and visual hierarchy

Atmospheric and the neutral Atelier palette share separators around
navigation, working headers and action decks. Keep Contact Trace on chrome,
not on the contents it frames.

Match section marks to the surrounding labels; reserve category ink and the
asset plate for thumbnails and reserved art. Use the control's own ink for
actions. Text, pressed state and focus outlines must read independently of hue.

Before creating another shell, reuse the owning dialog, drawer or studio
layout. Keep primary controls fixed through loading, results and errors.
Verify light and dark, Atmospheric and Atelier, a compact window, and keyboard
and reduced-motion behaviour. Do not use blur/shadow animation for these
structural seams, and do not move canvas geometry to make room for status text.

## Symbols and brand assets

[Material Symbols Sharp](https://developers.google.com/fonts/docs/material_symbols) use unfilled geometry for a precise, angular visual language. Compact controls use 24px optical artwork at weight 400; 41 large aliases use 48px optical artwork at weight 300 when requested at 32px or larger. This keeps large previews from becoming heavy, enlarged toolbar symbols. Folder glyph slots occupy 76% of their thumbnail; toolbar glyphs stay compact. The bundle has 103 aliases, preserving all 72 previous aliases, `data-lucide` markers and `lucide.createIcons` calls as a compatibility boundary. The production page loads the local Material adapter, not the old library. Glyph provenance for both sizes is recorded in `gui/vendor/material-symbols/sources.json`, pinned to Google repository commit `49d4db35df873165d6bd6ba09b063c7dafbac2f4`. Keep accessible names on buttons; decorative SVGs are hidden from assistive technology.

The mark is three pieces: a blue texture tile, a teal mesh block and a copper material disc, in that fixed order, which together read as an A. Pieces are solid, with no outlines, gradients or holes, and they keep their colours on every surface and in every theme. Only the canvas and the wordmark's letters change. Keep an accessible name even when the wordmark is hidden. The mark itself is not an essential status indicator.

`scripts/brand_mark.py` draws the mark from lines, tangent arcs and eased corners, with the tile's face leaning until it sits exactly one halo from the mesh, and writes `gui/brand/atelier-mark.svg` (the master, for a mark drawn 32px tall and up), `gui/brand/atelier-mark-small.svg` (a smaller disc and wider gap, for anything smaller), `gui/brand/atelier-mark.png` (a square interface raster), `icon.ico` (16–256px) and `icon.png` (1024px, Linux desktop entry). The desktop icons sit on an Atmospheric obsidian rounded square with a specular glass rim and vivid piece fills (flat at 16–32px, with subtle vertical sheen from 48px) and switch by frame size instead: the small mark in the 16, 24 and 32px frames and the master from 48px, because the mark inside a frame is drawn well under the frame's size. In-app mark assets (`gui/brand/`) stay solid in the canonical colours across every theme. Run the script after any change; `--check` fails when a file is stale, and runs with the logo browser checks. The wordmarks are outlines of Inter Display SemiBold with a crossbarless Λ and a copper disc, so checking them needs no font; `--wordmark` redraws them. See `docs/motion-v2/SPEC.md` section 3.1 for the construction.

The brand bible, `docs/brand/Atelier_Brand_Bible_v1.3.pdf`, is printed from `docs/brand/bible.html` by `scripts/brand_bible.py` (add `--edge` to print with the installed Edge). The page draws its artwork from `gui/brand/` and the glyph engine's poses, so reprint it after the mark, the colours or the poses change. SPEC wins where the two disagree.

The header carries the master mark at 32.4px and the wordmark at cap height 12, 15.6px apart, with the letters in the text colour. At 1100px and under, the name hides and the mark stands alone. The Library hero signature is game art, so it stays monochrome through `--library-signature-filter`.

File icons use four roles, `--studio-icon-texture`, `-mesh`, `-material` and `-neutral`, which pass 4.5:1 on the thumbnail background in every preset. Folder emblems are solid shapes in the mark's language, generated by `scripts/folder_emblems.py` from the mark's construction, and each has a master and a small drawing. Their `--studio-emblem-*` roles are fitted to the surfaces they sit on. The Characters, UI and VFX emblems use cyan, violet and magenta, respectively. See `docs/motion-v2/SPEC.md` section 3.5 for the sixteen rules that assign emblems by folder name.

Folders with coloured emblems appear first in every Library sort. The selected
sort applies within that group and to the rest of the grid. Recommended keeps
its established Home grouping for the remaining folders.

## Library shortcuts and preview feedback

Everywhere and This folder keep separate query drafts. This folder matches
combined names, hero and costume labels, IDs and full paths without case or
accent sensitivity. Type and edit-status filters share the visible texture
set used by Edit All. Clearing a folder filter restores focus while preserving
sort and tile size.

Opening another folder starts a clean listing in the same scope. Back and
Forward restore the entry’s two query drafts, active scope, type, status,
sort and visible grid asset with its local offset. If it vanished, choose
a nearby survivor. Do not reopen an Everywhere popup or replay a toast.
A confirmed project change clears that trail. Sort and size persist under
`atelier.libraryView.v1`; storage failure keeps session behaviour.

The grid supports arrows, Home/End, Enter, Backspace to the parent, and
Shift+F10 for its context menu. Alt+Left/Right traverses history; Alt+Up opens the
parent. Space/P or the small preview action opens texture/character artwork or
the existing 3D viewer without importing an asset. Escape closes image previews
and restores focus. Preview loading failures offer a retry. These shortcuts do
not replace normal edit actions or change export selection.

Every folder has a separate 26px pin button, shown on hover/keyboard focus and
always visible when pinned or using touch. The context menu offers the same
Pin/Unpin action. Home shows compact 32px shortcut chips above the grid; each
has an independent remove button, and its tooltip exposes the full folder path.
Original folder tiles and navigation remain available. Home search filters the
shortcuts as well as the grid; shortcut counts do not inflate the asset count.

Pins use versioned `atelier.homePins.v1` browser/WebView storage, independent of
project data and exports. They persist across reloads, synchronize across windows
in the same browser profile, and work for the current session if storage is blocked.
Browser and desktop profiles have separate pins, just as they have separate themes.
Previously saved generic pins resolve their current category from the final path
segment on load. The v1 storage shape, paths and pin ordering stay intact.
Nested pins use contextual labels such as `Storm · Goddess of Thunder · Textures`.
Resolved labels omit redundant numeric prefixes; full paths remain in tooltips.
Unknown ancestors retain their path segments until display labels are available.

Loading previews sit on a still tonal plate, and the image opens downwards over it. File glyphs (meshes, textures and
other assets) sit on a rounded tonal plate in their family colour, which gives the thin Sharp
outlines the visual weight of the filled folder emblems while still marking them as files.
"Preview unavailable" sits on its own solid chip so it stays legible over the checkerboard.

Texture tiles request cached previews on every grid build, including search.
Missed background completion events recover through status polling. Failed or
timed-out requests show a texture glyph and `Preview unavailable`; the context
menu offers `Retry preview`. Grid replacement cancels polling and ignores late
responses. The preview pipeline does not import assets or select them for export.

## Material and export workflows

Colour ID texture cards open the material that uses that exact mask. When several
materials share it, ask on each visit and show the full paths. Return focus to
the originating card on dismissal. Use the same image on the material card and
its Mod tray entry. Opening either card leaves the project unchanged.

Use the right-hand rail for Model Studio, texture preview, materials, curves,
effects, model replacement and audio. Give each tool an icon and a short label. Open a single column on its left. A second
activation or Escape returns space to the preview and focus to the trigger.
Keep the canvas and draft mounted through panel changes. Collapse optional
controls before shrinking hit targets. At high zoom let the rail scroll
independently and keep the active column reachable.

Use the open panel’s heading and first sentence to explain what to do next.
A pick on the graph or model opens the corresponding field. Keep Save and
required warnings in view. Put secondary commands in Edit. In Library and
Mod tray context menus, keep common actions near the pointer. Copy path and
More actions open in the same space. Back and Escape return to the parent
item without losing the original asset.

Shader Oracle is a disclosure in the verified surface inspector. Keep it closed
until requested. Explain the next pick in plain language, pair the current
colour with its value and put editable dyes first. Keep texture coordinates
and individual test results in Technical details. Only link controls
that have a field on the selected material. Identify inherited values and the
limits of a static or front-view result. Preserve the ordinary display during
comparison, capture and unsupported inspections. Escape returns focus to the
disclosure without clearing a draft.

Material parameters are grouped into surface colours, dye regions and scalars.
**Paint the texture directly** hides region controls and opens **Texture slots**
below the switch. Keep the draft intact and restore the region controls and
previous filter when dyeing resumes.
Per-row markers, the title and a live count distinguish unsaved parameters.
Comparison switches between the last saved project values and read-only original
game values; unavailable original data is reported instead of borrowing the saved
baseline. `Use value` changes only the draft. `Revert unsaved` restores the saved
baseline; resetting to game defaults remains a separate persistence action.
Partial saves and edits made during a save retain the remaining draft. The 3D
editor provides saved-color comparison swatches and an explicit unsaved count.

**Review mod** keeps the project and inclusion count above the file list and
the destination and actions below it. Pair filename and destination when space
allows. Keep blockers ahead of the files. Show included paths immediately and
open exclusions when a selected edit cannot ship. Group release kits, coverage
and help under **Export options**. Keep an enabled release kit visible in the
summary when collapsed. Confirmation, overwrite and retry revalidate the
captured project, selection and settings.
Unsaved material/viewport drafts and in-flight saves return focus to the relevant
editor without discarding changes. The build remains indeterminate because the
existing endpoint reports completion rather than a measured progress percentage.
The live window can be hidden. A build whose copy failed is distinct
from a failed build. A recoverable retry rechecks the original project,
selection and destination; there is no automatic retry.

The tray shortcut refers to this session’s latest applicable result for the
active project. **Activity → View this result** must resolve the exact retained
job and project. A historical receipt is read-only: no retry, install, replay
or other write. If that job is gone, do not open another. A bounded session
cache can enrich a receipt with the reviewed rows and later install decision;
after restart or eviction, show only recorded output. **Review current
selection** begins a separate, live review.

The comparison endpoint is read-only. Existing save/export payloads, project
headers, project sidecars and mod container formats remain compatible.

## Character and skin artwork

The art identifies the costume; the caption disambiguates it. At card size
compare the face, silhouette, name and selected outline of two close variants.
Use at most one sampled accent per costume plate. Reserve richer lighting
for an intentional hero view, away from controls and status. Never tint the
source or imply an original render previews an edit. With art absent, the
same named action, path and return target must work without a replacement
effect. A missing or late image must not change which item is selected.

The live catalogue reads hero and costume IDs, names and artwork from the
[Psylocke.gg](https://psylocke.gg/) Starsong feed. A bundle with one costume
and one unambiguous nameplate supplies its banner and square badge. For costumes
without that artwork, Atelier checks all nameplates in the same revision. The plate's
game ID and sole listed hero must agree. The costume and plate names must match
exactly, ignoring case and surrounding spaces, and each must be unique for
that hero. This keeps shared titles such as *Avengers: Doomsday* separate.
Default hero and Fantastic proficiency plates keep their explicit ID matches.

The offline seed uses [donutman07/MarvelRivalsCharacterIDs](https://github.com/donutman07/MarvelRivalsCharacterIDs)
and [RivalSkins](https://rivalskins.com/heroes/). It stores metadata and links.
Marvel Rivals artwork belongs to its respective owners. Costume pages match by
game ID or, for a missing ID, a unique normalised name within the same hero.
Costume nameplates require unique matching names on the hero page. For the
hero, the seed prefers the plain plate and allows a unique `Immortal <hero name>`
plate if the plain plate is absent. Keep NPCs separate from playable heroes
with the same name. Missing costume art falls back to a labelled hero portrait,
then the folder symbol. A fallback portrait never inherits a costume nameplate.

The Library header prefers the costume's exact nameplate, then the hero's own
nameplate. Model Studio uses the same order above its Materials list.
Story artwork is the final fallback when no plate is available.
The strip fills the container to its sides and the controls below. Artwork
occupies the right side with a modest bleed past its slanted edge. The text
surface fades out before the character, keeping the image's colour and contrast.
The title uses the costume icon, then the matched square nameplate badge, then
the hero avatar. Wide nameplate reads request lazy 4× sharpening at every display
scale. Story reads queue the requested hero instead of sharpening the whole roster
at launch. Originals stay visible while the CPU works; visible banners check for
completion and decode the sharp replacement before swapping it in. Failed
sharpening keeps the original and uses a retry cooldown.

Costume cards give the portrait the full card width and a taller frame, with the
name directly beneath it. Breadcrumbs and history controls occupy their own row;
names stay intact and deep paths scroll horizontally. Tooltips follow actual
pointer movement or keyboard focus, without opening on programmatically focused
first folders. Asset preparation uses the Mod tray's project-scoped progress area.

Home reserves a complete hero row and its controls before sizing the category
pane. The hero grid and categories scroll independently; shorter windows can
also scroll the Home pane so the costume row never overlaps the folders below.

Lord portraits and KO emblems come from RivalSkins' Lord Icons and Kill Icons
pages. Only an explicit default `Hero Deluxe Avatar` or `Hero Deluxe KO Prompt 1`
page label that matches one known playable hero establishes ownership. Numeric
filenames alone, alternate forms, ambiguous labels and partial names are ignored.
Lord portraits decorate breadcrumbs, pinned character folders, included Mod tray
heroes and Continue, falling back to the avatar and then the hero portrait.
Square nameplate badges supply skin fallbacks.

Run `.venv\\Scripts\\python.exe scripts/update_catalogue_seed.py` before a release.
It uses the normal catalogue parser and cached item metadata, writes only the
verified metadata seed, and preserves it on failure. `Atelier.spec` checks parser
version and matched nameplate coverage before either platform is packaged.

At every backend launch, the frontend starts one background catalogue check through `/api/catalogue/status`. Atelier reuses a saved Starsong revision when the cache version matches. A new revision or cache version triggers a metadata refresh. The previous catalogue stays available during the upgrade and offline. Images load lazily when browsing and are cached by source URL under `ATELIER_DATA_DIR/_cache/catalogue`. Changed URLs produce new cache files. Artwork replaced at an identical URL remains cached until that cache entry is removed.

Network requests have time/size limits, an explicit HTTPS source allowlist, redirect validation and at most three concurrent artwork requests. Costume/nameplate images require verified WebP; hero artwork accepts verified PNG/WebP and caches it as WebP. Metadata is published atomically after a successful refresh; offline or changed-source failures retain the last usable catalogue. Fresh installations need a connection to fetch images the first time; cached images remain available offline. Neither update checks nor image failure block editing or export. This is an artwork update check; Atelier's existing application updater is unchanged.

`/api/browse` keeps existing names, paths and type identifiers and adds optional `thumbnail`/`hero_fallback` fields plus display labels. The two new GET endpoints have no project writes. New previews do not enter imported assets, sidecars, built containers or mods folders.

## Loading, outcomes and return

The workspace-first, readable copy and below-the-fold review checks were
cross-checked against [Gemini's frontend design guide](https://github.com/google-gemini/demolab/blob/dbb8bb45b23a2bd19c61223559b1e2ba84c18089/skills/gemini-frontend-design/SKILL.md).
Its marketing hero layouts and fixed web type counts are not Atelier defaults.

For export, show what was requested and what actually happened. Preserve
skipped items, failures and recovery actions. Tie any result glyph to the
real outcome and the current operation. For placement and ownership, see
[motion integration](../gui/motion/README.md).

### Optional model-loading artwork

[Viewport poster](../gui/motion/viewport-poster.js) requests independent,
exact full-body art for a valid seven-digit costume ID. It neither clones
the source thumbnail nor holds the model for an entrance. The source name
and an honest thumbnail or fallback identify the selection. The optional,
decorative poster cannot be the only identity or status.

- **Warm model:** geometry may win. Make the model usable immediately and
  discard late artwork. Do not replay the load to show a poster.
- **Slow model, art first:** show the matching art only inside the live
  loading view. Full may reveal it with a mask centred on the source, or
  from the bottom when the origin is unknown. Calm, Off and a reduced
  system use the still. A policy change settles an in-flight mask.
- **Missing, stale or failed:** no substitute costume and no broken image.
  Keep the label and a truthful state. On geometry, cancellation, empty
  result, error, close or replacement, remove the poster and invalidate its
  callbacks. Continue texture work without blocking orbit or the next action.

After geometry is visible, slow texture batches may show a rotating, hue-cycling
comic-dot backlight behind the transparent canvas. It is Full-motion only and
respects system reduced motion and high contrast. It does not light the mesh,
appear in exports or override a rendered 3D lobby backdrop. The brief entrance
delay is visual only; settlement, cancellation and close remove it immediately.

If a portrait fails, keep a stable folder icon and accessible name. A
filtered-out list is not an empty project. Confirm that the project has no
edits before displaying its empty state. A decoration must neither delay
startup nor repeat merely because a list rerendered.

A confirmed material save may show a result beside the task. A partial
write, missing information or newer draft needs an explicit explanation;
never let an old success erase newer work. See the
[motion README](../gui/motion/README.md) for individual placements and tests.

See `DEVELOPMENT.md` for reproducible commands. Automated coverage includes color contrast, theme persistence, OS preference changes, blocked storage, local fonts/logo, icon coverage, keyboard menus, four desktop sizes, reduced motion and preserving a live material draft while changing themes. Catalogue tests use offline fixtures for parsing, ID boundaries, ambiguity, source validation, failed refreshes and cached images.

These workflow additions retain the existing information architecture and native
pipeline. Full game-version compatibility and end-to-end manual editor coverage
remain release checks; visual/browser tests do not replace them.

Asset deletion is recoverable: a ten-second Undo toast restores one request's
batch from project trash. Its timer pauses on hover. Shift-delete keeps the fast
path with the same Undo. Removed rows use inert snapshots and a 300 ms drain of
loose bubbles; reduced motion removes them immediately. The request and list
refresh never wait for the snapshot.

`AtelierDialog.confirm` owns asset-delete and editor confirmations. It inserts
titles and body text literally, traps focus above editor/update overlays, treats
Escape/backdrop as Cancel, and initially focuses Cancel for destructive actions.
Async leave guards retain drafts until an affirmative answer. Project-management
and export-review dialogs retain their dedicated layouts.

Launch dialogs take turns: an available update waits until first-run setup closes, and What's
new waits for any open dialog, so only one launch dialog is ever on screen. A dismissed update
stays reachable from its reminder in the toolbar row, beside Activity.

First-run setup is one page that lists what the launch check found and asks only
for what is missing (see Identity v1.0). Existing controls are reparented, retaining
their IDs and save contract; Settings restores the complete form. Automatic key and
mapping retrieval runs while the page shows and never replaces manually entered
values. The three blocks split the page's three stages: the tile for the key, the mesh block
for the mapping file and the disc for the game folder, in the mark's order. A row that hasn't
passed holds a dot. When its check passes, specks of the piece gather from nothing and the block
swells out of where they meet, solid throughout (620 ms, once; blocks settling together take
turns). A row that stops being valid loses its block. Calm keeps the swell, and Off and reduced
motion use the 150 ms accessibility fade.
Beside each row's sentence, the glyph gives its status: working while the check runs and the
`!` when something is missing. A passed row has its block and its sentence, and no glyph.

Home leads with a keyboard-accessible roster wall. Portraits have a quiet sampled
accent behind the image; names and counts keep a plain panel surface. Edited
heroes carry a charge corner. Project-local recent history does not imply an
edit. Category folders become compact chips with a More folders control, while
folders deeper in the library retain their full preview slots. Pins stay separate.
Scrolling the categories yourself (wheel, touch, scrolling keys or the scrollbar) more than 24px
folds the wall into one row of 84px avatars with names; the app's own scrolling never folds it.
Filters and counts hide, costume chips stay, and the categories take the freed height. The
layout changes once and the categories slide into place on the snappy spring. Scrolling up at the
top of the categories or keyboard focus returning to a hero unfolds it; pointer clicks on an
avatar only select it. The Heroes toggle keeps its disclosure meaning, and returning to Home
always starts unfolded, without motion.

The header scope distinguishes Everywhere from This folder. Global results
group heroes, costumes, folders and assets and expose one active keyboard
row. Typing must not alter tray inclusion or current-folder selection.
Discard stale results. Continue should prefer a validated project, costume,
form and exact section identity or the last saved editor asset to a recent
file timestamp. Fall back to the latest saved edit when no valid bookmark
survives. A local return target is not a camera snapshot or an unsaved
draft, and is never exported.

Hero artwork never changes controls, selection or ownership markers, or result colours. The old
adaptive-accent setting and its SHIFTED/CLASH display are retired.

The Motion dial is Full, Calm or Off, and OS reduced motion or forced colours select effective Off. Calm keeps each result's
shape and colour without the flourish; Off shows stills. Actions never wait for motion, and the
Build glyph starts only with a dispatched job.

Roster labels keep a solid panel background and artwork stays exact. Captions use the theme's Card
surface and text with a status-coloured left rule, and repeats read as a number such as ×3.

Folder icons (`gui/folder-emblems.js`, generated by `scripts/folder_emblems.py`) are one to four
solid pieces with no holes, inside a 24-unit box. The texture, mesh and material folders take
their piece's shape and colour. Each ink moves only in lightness to read at 3:1 on cards
and thumbnails in every theme.

Showcase is a presentation toggle in Assembly View. Disposable toon materials
reuse source textures but never modify editable materials. Every render restores
the original material object (including material-array identity) in `finally`.
Failed captures restore the camera and controls too. Texture comparison, dye and
colour previews retain their original values. Library mesh and costume previews
open in Assembly View.
Showcase uses a neutral gradient for the live view, posters and turntables.
Controls and text retain solid panel surfaces.

Posters/turntables use the selected presentation mode.

The **Motion sounds** setting defaults to off. A visible window in expressive Full motion
can play short porcelain taps and magnetic catches. Reserve digital tones for
completion. A progress disc reaching 100% gets a brief pulse. Only confirmed
success gets the full rising chime. Keep the result readable with sound off.
The [local sound bank](motion-v2/SPEC.md#6-sound-optional-off-by-default-full-motion-only)
loads after an enabled gesture. Hiding the window, switching sounds off or
leaving expressive Full stops playback.
