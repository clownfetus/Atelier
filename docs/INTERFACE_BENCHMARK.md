# Interface benchmark implementation

This ledger tracks all 66 items from the follow-up design benchmark across 11
areas. It complements the design system; it does not replace it. Items list
what must be true in the app, not only where code changed.

- **In progress**: implementation or evidence pending.
- **Partial**: the implemented behaviour or test environment covers only part
  of the gate; the remaining proof is named explicitly.
- **Verified**: the changed behaviour passed the linked reproducible check.
- **Blocked**: the limitation and next check are named; not complete.

Fixture-based Chromium, native WebView2, packaged Windows, actual game assets,
and human usability or screen-reader trials are distinct levels of evidence.
Use current measurements rather than claiming the provisional timing budgets
are already met. Keep any deliberately deferred or failed item visible here.

See [the design system](DESIGN_SYSTEM.md) and [development checks](DEVELOPMENT.md).

## Style guide: foundations under review

| ID | Priority | Change | Acceptance | Status |
| --- | --- | --- | --- | --- |
| F01 | P0 | Make the guide about outcomes, not visual recipes | Every example in the guide names the task, its active action, what persists on return, and its Off fallback. | Verified: the owner, active action, return state and motion Off fallback are defined by outcome throughout the new style guide and live matrix. |
| F02 | P1 | Keep the mark, give the chrome a different job | Blind test: recognisably Atelier with the wordmark hidden; no asset pixels changed by the UI theme. | Partial: mark and success cue retained, real screenshot pixels match source art in native-style finishes; blind recognition with users remains untested. |
| F03 | P1 | Replace radius-by-widget rules with role-based shape | On the same screen, identify which pill is selection and which button commits even in greyscale; callbacks and shortcuts stay the same. | Verified: semantic destination, filter, utility, commit and danger controls have separate roles; live Check, safe Cancel and forced-colours tests preserve meaning. |
| F04 | P1 | Retire mandatory blur on every floating layer | Compare flat vs glass on busy hero art and compact windows. Contrast holds at every sampled surface and the flat route has no extra paints. | Verified: paired flat versus blurred headless captures both painted 40 times; median frame interval was 16.7 versus 33.3–33.4 ms. Flat inks passed at 900 and 819px. |
| F05 | P1 | Unify type by role, not stylesheet | The same level in Settings, Activity, Repatch, Audio and Export reads consistently at 100%/125%, without making long asset paths dominant. | Verified: Activity, Settings, Audio, Review and Repatch use consistent pane titles in Chromium and native WebView2 at 100 and 125 percent. |
| F06 | P0 | Fit colour in actual interaction states | Rendered resting and interactive normal-text pairs meet 4.5:1 where required; keyboard focus and warning distinctions survive forced colours. | Verified: 16 palette/mode combinations tested at rest and during hover/press in Chromium and native WebView2 at 125 percent; focused outline also checked. |
| F13 | P1 | Rewrite contradictions, not just components | A fresh profile and the guide agree on default finish, palette, lettering, option count, and the Recolour costume destination. Captures and docs share one component matrix. | Verified: guide and first-profile defaults agree on independent finish, palette options, coloured mark and Recolour costume destination. |

## Style guide: rules for space and motion

| ID | Priority | Change | Acceptance | Status |
| --- | --- | --- | --- | --- |
| F07 | P1 | Make normal and compact density an explicit system | Check all core actions at 900×600, 1024×768 at 125%, and 1440×900. No nested scroll trap, wrongly clipped label or offscreen active control. | Verified: comfortable and compact role sizes, wrapping and reachable keyboard controls checked at 1440/1024/900/819 CSS pixels and native 100/125 percent. |
| F08 | P1 | Use a four-level surface map | A greyscale glance test differentiates the work surface, a selected asset and a blocking choice; forced colours retain separation. | Verified: four role-based surfaces replace the blanket style recipe, with opaque pane and decision contrast checked in rendered fixtures. |
| F09 | P1 | Rewrite “nothing that pops up fades” as a visibility contract | Rapid keyboard menu/search toggles track intent; no flash or double owner. Off presents the same information without travel, blur or time gate. | Verified: controlled keyboard toggles retarget Search, context menu and tooltips; logical close and Off are immediate. |
| F10 | P0 | Make interruption a first-class motion rule | Interrupt each common transition at 25%, 50%, 75%; no snap back to the start or stale cleanup after reopen; focus/hit-testing are correct immediately. | Verified: combined Chromium test interrupts Search and transient menus at 25/50/75 percent and validates current-pose retarget and immediate input ownership. |
| F11 | P1 | Retire the poster-flight requirement | A source thumbnail/name remains recognisable under all network gates; no hold for an image, and no cue lingers over usable geometry. | Verified: guide documents optional poster enrichment and geometry-first handling; six warm/slow/missing/late variants retained identity without poster travel. |
| F12 | P1 | Require a screen audit before adding a new token or effect | A new component passes the component matrix and one real flow; defaults are recorded with a reason. If a patch changes a rule, update the guide and the test together. | Verified: task and component matrix, style-guide compatibility checks and real entry-point acceptance are maintained beside code. |
| F14 | P1 | Keep focus visible but stop treating it as celebration | Tab through the shell in Full and Off: one clear focus mark, no competing pulses. A deliberate successful operation may still earn one cue. | Verified: keyboard focus without decorative halo and explicit outline passed the roles fixture, including Ctrl-F, Ctrl-K and Escape in native WebView2. |

## Library, navigation and projects

| ID | Priority | Change | Acceptance | Status |
| --- | --- | --- | --- | --- |
| N01 | P0 | Separate route events from edit events | For unchanged edit data, Back/Forward detaches zero tray/dock rows in Chromium and source WebView2. Selection and export payload match before and after. | Verified: route-only browser fixture leaves tray and dock nodes attached and selections intact at 0, 50 and 394 edits. |
| N02 | P0 | Store the whole trail in Library history | Back → Forward → Back reproduces the same 26-item results, filter text and visible item 077. Expired results and project changes have explicit fallbacks. | Verified: Library fixture restores 26 filtered results, scope, sort and exact focused asset across Back and Forward, with stale-project coverage. |
| N03 | P0 | Restore visible focus in small and virtual grids | Test 119/120/121, resize and one removed item. On return, the focus ring is visible and previous focus/scroll is restored or sensibly resolved. | Verified: 119/120/121 focused return, resize and removed target plus 600-card history with both mouse side buttons passed in combined Library suite. |
| N04 | P1 | One shell with fewer visual fences | On Library Home, users find current view, global search and Continue without mistaking filters for navigation. No change to shortcuts or explicit scopes. | Verified: Library uses a quieter selected destination, distinct grouped filters, a contained search field and quieter support tools without losing the tray or Continue. |
| N05 | P1 | Make Continue a portable session, not a home-only promo | Close and reopen test session, load its exact previously selected asset, then switch project with no leakage. No draft writing before explicit confirmation. | Verified: exact saved edit or Studio section resumes after reload and from a folder; stale projects and missing meshes fall back without a write. Camera deliberately opens fresh. |
| N06 | P1 | Use one library substrate and recover space for assets | At 1400 and 1024, labels, search and the current view are easier to locate; section/art space grows and useful focus rings are retained. | Verified: same-fixture 1024px and 1400px comparisons show the first artwork 108px higher, with more category art visible and the controls still reachable. |

## Search, results and asset discovery

| ID | Priority | Change | Acceptance | Status |
| --- | --- | --- | --- | --- |
| S01 | P0 | Label pending and unlink stale keyboard targets immediately | Rapid typing, Escape, arrows, Enter and scope changes never point at the wrong query. Latest-only results; SR announces “searching” and result count without chatter. | Verified: stale results immediately lose keyboard and pointer authority; delayed newest results and clear live status pass combined Chromium. |
| S02 | P1 | Hold the result footprint while the next query arrives | At delayed 100/400/1000ms responses, focus and pointer targets outside search stay put; no false loading animation when a cache hit resolves immediately. | Verified: combined Chromium held the old footprint at 100/400/1000 ms and suppresses the provisional cue on cache-fast results. |
| S03 | P0 | Remove the 120-result virtualisation cliff | 121→120→121 mounts a bounded working set and starts no fleet of warm thumbnail animations; keydown p95 recorded with event/paint split. | Verified: combined runtime and History fixtures preserve keyed cards, bounded work and focus through exact 121/120/121 refinement. |
| S04 | P1 | Give a tile one hover surface and one dismissal | At 700ms and after focus return, one popup only. Escape dismisses without moving focus. Tooltip is not the only source of asset metadata. | Verified: Chromium pointer and keyboard fixture shows one costume popup and restores focus after Escape. |
| S05 | P1 | Unify search language without removing task context | Search results make scope and match type visible; shortcuts do not jump into an unexpected search. A parked folder query is not cleared by scope changes elsewhere. | Verified: Library, costume and Mod tray searches expose their scopes while preserving independent parked queries; compact keyboard routing and exact-match labels passed. |

## Model Studio and the costume handoff

| ID | Priority | Change | Acceptance | Status |
| --- | --- | --- | --- | --- |
| T01 | P1 | Carry one identity through loading and ready | Warm, slow, missing and late art never block geometry/orbit. Rapid A→B keeps B identity. Escape still returns to the exact roster tile in all six repro paths. | Verified: controlled art and geometry gates retain the selected title and thumbnail; rapid A to B keeps B and Escape returns to the exact tile. |
| T02 | P1 | Reserve title/icon space at compact width | 1024 and 900 widths: title origin ≤1px drift on late art; near-identical skins remain distinguishable and full name is accessible. | Verified: Chromium fixture measured zero title movement at 900 and 1024 pixels; six costume suffixes remained accessible. |
| T03 | P1 | Constrain tall artwork to the actual canvas | 2:3, 9:16, 16:9, transparent and missing art preserve stage bounds, centre point and fallback name in both themes. | Verified: six gated art variants remained in the Studio bounds, including transparent, missing, tall and late art. |
| T04 | P1 | Make simple and expert editors two views of one session | Switch between guided/Assembly twice: same exact component and unsaved draft; no rebuild solely due to mode, camera/zoom/focus stays coherent. | Verified: guided and Assembly round trips retain exact scene, camera, section, 67 percent draft, Undo and one decode; no project writes or wrong-project restore. |
| T05 | P2 | Give the model an inspector role instead of a permanent UI crowd | At 900×600, users can orbit, select, compare and reach save without chasing two stacked drawers; current wide expert capability is preserved. | Verified: compact single inspector at 900px retains orbit, camera, section, comparisons and edits during actual guided/Assembly round trips. |

## Recolour, texture work and creative tools

| ID | Priority | Change | Acceptance | Status |
| --- | --- | --- | --- | --- |
| W01 | P1 | One next action in a predictable rail | Compare preview → committed → ready to review in greyscale and keyboard. Each state communicates the next action in one location. | Verified: real Apply, Save and Review advance in one task slot, and Ctrl+S respects the same priority. |
| W02 | P1 | Make preview, save and undo speak one language | In a timed five-step task, a person can say what is saved and undo one local step without touching the export artefact. | Verified: an eight-move gesture undoes in one step, with only the explicit project write and a separate inclusion state. |
| W03 | P2 | Hide implementation paths by default, not from experts | At 1024, duplicate filenames remain distinct by section/short route and exact path is one keyboard reachable action away. | Verified: beginner path is disclosed on keyboard and copy remains exact while visible title and section disambiguate the asset. |
| W04 | P2 | Make Compare a shared pattern | Switch mode and return; compare restores its allowed split and selection. Keystroke makes change immediately; no synthetic contrast/filter on assets. | Verified: Library, Studio and UV share local compare/reset commands and preserve split and untouched package content; audio parity tracked in W05. |
| W05 | P2 | Align Audio and Motionboard's secondary tooling | Find clip, audition old/new, save; then scrub and edit a VFX track on a small window. Familiar actions are in predictable places without blocking playback. | Verified: integrated Audio and Motionboard fixtures exercise original/edited, save, exact gesture Undo/Redo and long-failure recovery without clipping the 375px Play control. |
| W06 | P1 | Call the same edits the same thing everywhere | Edit, exclude, switch routes, reopen review: count and labels agree without asking the person to select the same item again. | Verified: both Studio and Library retain Mod tray as the same identity and N-of-M inclusions remain truthful across edits/exclusion. |
| W07 | P2 | Make Recolour region-first when its data supports it | A new user can identify what surface changes before touching a slider; advanced editors remain one accessible action away. | Verified: initiating Recolour puts selected region and swatches first; Whole texture and keyboard-accessible technical details remain available. |

## Jobs, installed mods and Repatch

| ID | Priority | Change | Acceptance | Status |
| --- | --- | --- | --- | --- |
| J01 | P0 | Move primary emphasis from Check to Fix | Mouse and keyboard cases: focus, visual priority and next click agree after success; no promotion while checking, archived-only or no safe fix exists. | Verified: real Repatch controls promote Save copies only for eligible checked results and preserve explicit replacement opt-in. |
| J02 | P1 | Attach warning tint to the specific affected result | Find safe repairable rows and one problematic row without relying on hue; counts, selection and actual repair mode remain unchanged. | Verified: affected rows alone display warning text and icon in the restricted repair fixture; controls and selection stay available. |
| J03 | P1 | Make folder check and individual mod one choice, not two stacked forms | 44%, verifying, receipt and 394 installed test rows at 125%: controls and eligible counts remain reachable, no page jump or duplicate Run. | Verified: Chromium fixture retains 394 checked rows in bounded Installed mods mode and moves safely to One package and back. |
| J04 | P1 | Carry job identity between stages and receipts | Start, leave, resume, cancel or finish two projects/jobs. Always distinguish same ID, current phase, completed history, and safe focused action. | Verified: combined explicit Preview and three Capture receipts stay distinct and project-keyed; Import, Repatch and Export each keep their own live ID. |
| J05 | P2 | Give warnings a useful recovery next step | From each synthetic outcome, user chooses the next safe action without rereading logs. No false success glyph or reinstall action. | Verified: controlled copy failure, interrupted, cancelled, no-safe-fix and limited results retain recovery and exact diagnostics. |
| J06 | P1 | Return to the exact Activity job | Back to Activity restores the prior job and its visible controls. Pruned results use the heading fallback, not Cancel or another project. | Verified: Activity return restores the exact prior job and scroll; late result fetch cannot steal focus and a pruned job uses the heading. |

## Export, dialogs and settings

| ID | Priority | Change | Acceptance | Status |
| --- | --- | --- | --- | --- |
| E01 | P1 | Make ordinary review keep the edit in context | One costume remains recognisable from Edit to Review; Esc returns to exact trigger; no new mutation on preview. At smaller widths use a stable sheet. | Verified: Review uses a nonblocking support pane and narrow sheet while preserving opener, selected project and existing overwrite/install confirmation. |
| E02 | P2 | Make the export receipt one state of the same surface | Build/cancel/warning/copy failure/reopen update same task identity; no triple cue and small-window controls stay reachable. | Verified: Review, progress and receipt share one task surface; an earlier receipt does not replay success or write to disk. |
| E03 | P2 | Use action-specific menu groups across dialogs | Tab starts at a safe context on confirmation, hidden buttons are not in focus order, Escape closes one layer only, and focus returns to the right opener. | Verified: grouped recovery, diagnostics, cancel and primary actions retain their ordering and focus, and close only the current layer in the focused tests. |
| E04 | P2 | Give Settings the same control grammar and return semantics | At 100%/125%, keyboard visit a deep setting, switch tabs, return, cancel a draft and confirm another; selected tab/scroll and exact setting state behave predictably. | Verified: integrated 1280px and 819px exercises keyboard settings/drafts, per-tab scroll, project export defaults, cancellation, and failed or stale optional discovery. |
| E05 | P2 | Make empty and offline states small useful decision points | Choose a starting task or recover from source failure on first visit in one choice, not a tour. Source outage cannot hide saved projects. | Verified: combined keyboard Find from an empty tray creates no edit; unavailable catalogue leaves projects visible and Retry keeps focus. |
| E06 | P1 | Give each export its own reviewable receipt | Export A, edit, export B, reopen A. No new write, no replay, and no substitution of B if A was removed. | Verified: browser fixture reopens export A after export B by exact project and job, with no new write, replay or substituted result. |

## Runtime, motion and measurement

| ID | Priority | Change | Acceptance | Status |
| --- | --- | --- | --- | --- |
| P01 | P0 | Stop hidden background requests from owning new work | After one in-flight A request, switch B: no more A work launches, B is next; correct swatches, no new duplicate requests, no claimed server speedup without measurement. | Verified: combined mocked project switch sees one outstanding A swatch then B next; hidden dock queues nothing; no wrong project or duplicate writes. |
| P02 | P0 | Use local animation for routine navigation | Compare six-sample results with 30+ repeated warm trials before choosing. No navigation-during-animation lockout; no change to keyboard semantics. | Verified: 30 warm Chromium trials per fixture size and native route ownership confirm local movement, no lockout and no unrelated tray remounts. |
| P03 | P1 | Stop warm thumbnail arrival replay | Repeated scroll, sort, filter and tab changes replay zero warm wipes; real newly decoded assets still have a distinct bounded cue or static state. | Verified: combined Chromium fixture observes no warm thumbnail replay across scroll, sort, filters and resize. |
| P04 | P1 | Budget feedback separately from work completion | Target ≤50ms typical, ≤100ms p95 first feedback where practical, warm folder usable ≤150ms p95 after investigation, no ≥50ms handler. These are internal goals, not Google claims. | Partial: 30 warm Chromium clicks with 394 edits, first paint 264/336 ms to 24/32 ms median/p95; repeat candidate 32/48 ms. [Protocol and limits](library-runtime-benchmark.md). Native ownership passed; hardware latency unmeasured. |
| P05 | P2 | Retune all transport and drag controls with motion Off first | 30+ drags per surface at 60 and 144Hz where hardware allows; no queueing, action state visible while scrubbing, intervals recorded rather than guessed. | Partial: Motion Off, 32 gestures per control at 60Hz-class Chromium cadence. Integrated UV, Audio waveform/gain and three Motionboard gestures settled exactly, with median 16.7 ms and no animated easing. Studio remains covered by fixture. Physical 144 Hz unverified. |
| P06 | P1 | Keep Direction styling local to the moving grid | A scoped trace shows no unrelated inherited-property restyle when changing direction; both Back/Forward still point the right way and fall back cleanly in Off. | Verified: candidate route observer records no changes to root direction or unrelated edit nodes in Chromium. |

## Adaptive density and accessibility

| ID | Priority | Change | Acceptance | Status |
| --- | --- | --- | --- | --- |
| A01 | P0 | Treat keyboard focus as a visible result | Keyboard path across Library → Studio → Review → back at both virtualisation thresholds. Focus intersects viewport/clipping region and has discernible style. | Verified: keyboard Library to actual Studio to Review and back exposes the original visible focus and exact offset at nonvirtual and 119/120/121 counts. |
| A02 | P1 | Make reduced motion a design path, not an override after styling | Full / Calm / Off / OS reduced / forced colours. Same outcomes and normal keyboard access, no lingering audio or decorative redraw after settling. | Verified: Full, Calm, Off, system reduced motion and forced-colours policy plus bounded idle work and active-voice cut were checked in scoped fixtures. |
| A03 | P1 | One responsive policy for narrow windows, not hidden controls ad hoc | 900×600 and 1024×768 at 125%: current target, primary action, working status and return always reachable; no accidental destructive action due to reflow. | Verified: source 900 and 1024px and compact native at 125 percent verify visible action/focus; tool-specific small-window checks avoid clipping and unintended writes. |
| A04 | P2 | Audit the important labels and status announcements with assistive tech | Narrator/NVDA trial for search, edit, Repatch and export: brief intelligible status sequence, one overlay title and one next step each. | Partial: AX accessibility tree verifies one name and distinct tooltip detail, with search status and keyboard audits; actual Narrator/NVDA not run. |
| A05 | P2 | Make art, user palettes and status roles independent | Snapshot and rendered contrast matrix with native WebView2 and browser fallback. Chrome reference is guidance, not a claim of cross-platform conformance. | Verified: sampled game-art fixture pixels, missing artwork, custom layer inks and keyboard states pass in Chromium; 16 palette combinations and title sizes also pass hidden WebView2 at 100/125 percent. |

## Specialised tools and app lifecycle

| ID | Priority | Change | Acceptance | Status |
| --- | --- | --- | --- | --- |
| R01 | P1 | Make project setup feel like part of the working app | A new project can reach Library without a second setup flow; failed optional discovery does not hide projects, and urgent setup errors stay visible. | Verified: isolated Chromium and Bottle fixtures pass first-run recovery, optional setup failure handling, and one-project entry to Library without a second wizard. |
| R02 | P2 | Keep update UI out of active editing | During active edit, capture and copy, an update notification doesn’t steal focus. Release notes are readable when intentionally opened, and do not replay old entrance motion. | Partial: quiet Menu and notes passed source tests including exact reload and no forced restart; packaged installer not executed. |
| R03 | P2 | Make archive/import and linked-file workflows share one intake story | Test wrong type, slow decode, missing links, inspection-only and successful import. Preview/cancel keeps project data unchanged and prior focus recoverable. | Verified: controlled slow/wrong model, companion, texture and archive checks fail closed, preserve focus, and only upload original bytes after approval. Backups are inspected, not imported. |
| R04 | P2 | Give technical editors a family resemblance, not fewer capabilities | Test one keyboard operation and one reversible change in each tool after the shell prototype; no capability lost and no accidental auto-commit. | Verified: controlled source Material, UV, VFX, nameplate, Audio and Motionboard checks preserve exact or reversible edits, actionable failures and keyboard return. |
| R05 | P2 | Make Capture, Blender and the game opening feel like handoffs | Test launch failure, unsupported cloth, pending acknowledgement, link to output and return focus, without actually launching the game or modifying installed mods in test fixtures. | Verified: isolated Capture, Blender and Steam fixtures distinguish pending, acknowledged, failed and cancelled, preserve exact costume and project, and avoid real launches. |
| R06 | P2 | Separate day-one discovery from expert permanence | New project, returning draft, no catalogue, 394 edits and a failed import each expose a clear first action at the same nav level. | Verified: 900px keyboard Menu fixture handles no catalogue, reopens the exact edit among 394, and retires an edit removed while Menu is open. |
