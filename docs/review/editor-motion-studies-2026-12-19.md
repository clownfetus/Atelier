# Editor motion studies

These studies refine existing surfaces. They do not add paint brushes, UV island selection, collision checks, arbitrary mesh comparisons or new export phases. The North Star geometry, click and export relay are unchanged.

| Study | What triggers it in Atelier | Acceptance |
| --- | --- | --- |
| 01 UV Echo | Click a mapped UV point | One acknowledgement on the exact sheet and model points, no camera move or island claim. |
| 02 Material Snapback | Undo a changed roughness value | History and inputs restore immediately; only the owned sphere can interpolate, and a newer edit wins. |
| 03 Mesh Fit Check | Toggle the existing original ghost in Mesh QA | Same pose and existing original; no universal swap fit or compatibility claim. |
| 05 UV Peek | Move into or out of the mapped UV surface | The marker can soften without trailing, changing a selection or painting. |
| 06 Channel Peel | Choose RGB, R, G, B or A in Quick Preview | Confirm decoded pixels before dissolving, preserving zoom, crop and any wipe. |
| 10 Silhouette Wipe | Release the existing Model Studio compare divider | Direct input with one release cue, no delayed divider or mesh morph. |
| 13 Linked-slot Echo | Inspect a verified Assembly material or texture | Cue only visible exact related rows, not private images or guessed bindings. |
| 14 Mask Reveal | Switch Dyed / Region map with a verified dye mask | Use the real loaded image and existing square crop; preserve keyboard focus and no fake mask. |
| 16 Variant Carry | Confirm a Gameplay/Lobby switch in Model Studio | Keep the owning controls stable; only a decoded requested form settles. No new Library control or stale geometry. |
| 17 Focus Return | Close an editor with a visible originating Library card | Keep existing focus return; cue only that actual destination without scrolling. |
| 18 Remove to Undo | Confirm removal, then use current Undo | Existing exit remains; only the matching restored row settles once after successful reconciliation. |
| 20 Diff Loupe | Release the existing Quick Preview split | Refine the existing divider only; no extra loupe or generated diff data. |
| 22 Route to the Fix | Use Find the fix in a linked-texture warning | Focus the existing available inclusion button, without including or writing anything. Unavailable targets get text alone. |
| 23 Pose Match | Successfully restore the saved pose | Brief stationary framing cue only after verified pose restore; camera-only fallback stays quiet. |

Review fixtures must keep the same project and asset identity, at desktop and compact widths, with Full, Calm and Off plus OS reduced motion and forced colours. Keyboard and status must work without animation. Windows Chromium fixture results do not establish native WebView2 or in-game behaviour.

## Baseline comparison

Two broad smoke failures were reproduced on the untouched draft base 5686060: an adjacent project palette chip moves after applying a colour, and a Quick Preview placement test assumes the first observed animation has clip-path keyframes. Neither assertion was weakened. The isolated editor mask checks and focused Quick Preview interaction checks still ran.
