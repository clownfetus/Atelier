# Paint hair colour and shine on a separate UV

## Swap hair from another costume

1. Open the costume in Model Studio and choose **Gameplay** or **Lobby**.
   Click the hair on the model, then choose **Swap hair** in the selected part’s
   controls. You can also open **Replace model → Swap hair from another costume**.
2. Wait for Atelier to check the costumes for this body and form. The list
   only includes styles that fit at every detail level. Gameplay and Lobby
   can have different lists. Pick a costume and choose **Preview hair**.
   When several styles fit, **Find a fit for me** can try up to three previews.
3. **Main hair only** means the cut fits without the fine strands or outline.
   If those details are joined to the donor’s face or costume, Atelier leaves
   them out of the preview controls and the export. Check the layers beside
   the costume name. **Main hair + Fine strands** can keep coloured streaks
   even when the outline fails the fit check. Under **Take from this style**,
   untick **Main hair** to try just the details with the original cut.
   If those strands do not fit alone, tick the matching cut too. With the
   cut ticked, leaving out fine strands or the outline removes those old
   lines from the new cut. Lines painted into a
   hair texture travel with it. Choose **Update preview** after a change.
   If one part fails the fit check, try unticking it.
4. Turn both views together and zoom in on the hairline, collar and shoulders.
   Scrub the pose if an idle is available. Teal marks unchanged parts.
   Blue shows shape only where the colour cannot be previewed. Where
   loose strands share a section with brows or lashes, Atelier separates the
   strands into their own slot and keeps the original brow material. Check the fine lines along
   the fringe and the little pieces near the ears. The preview approximates shading.
5. Choose **Try another style** to discard the preview. To keep the style, tick
   the fit check and choose **Use hair swap**. This saves the current model to
   the mod tray.
6. To change both forms, tick **Preview Lobby after saving Gameplay** before
   saving the first model. If you start in Lobby, the option offers Gameplay.
   This option appears when the same selection fits the other form too.
   Check the second preview and choose **Use hair swap** again. Cancelling
   the second preview keeps the first save. Select both models in the mod tray
   for export. **Restore original** removes the swap from the chosen form.

### Check the strand colour

Select **Hair strands** in Model Studio after saving. Zoom in and turn the
model. Compare the fringe with **Showcase** side by side. **Original** and
the **Compare** wipe compare textures on the same fitted cut.

The new slot still uses the donor’s material. A tint edit can reach the
original costume, its eyebrows and any other swaps using that material.
Changing an image can also reach other materials. To keep the donor colours,
include the swapped model and leave the donor material and image edits
unticked. **Review mod** lists shared edits and omissions it can identify.
If a colour link is unknown, check the paths in the Mod tray before exporting.

To change just the strand tint, select **Hair strands** and check the
material path before saving. If the cut and strands share a material, the
tint changes both. If they only share the same image, a separate material
tint can leave the cut alone. Check the result in each form.

In the full material editor, assigning an image or changing the dye setting
saves immediately. A donor warning appears before these changes. With
**Paint the texture directly** on, Model Studio shows the undyed texture.
The neutral ColorID mask can also affect other materials using that mask.
Turn the switch off to see the region colours again.

Some Lobby costumes put the main hair and facial features in one material.
Atelier checks the triangles, seams and bone weights before measuring the
hair and fine strands separately. The face keeps its own material and weights.
Only tiny pieces attached to the head alone can follow a shared cut, and
only when every vertex sits close to the hair and clear of protected features.
If hair and face still share a connected piece, that piece cannot move.

A costume can supply its separate main cut even when the strands around
the eyes cannot move. The same costume can be unavailable as a receiver
because Atelier would need to remove those strands to fit another cut.
When you preview the other form, **Main hair only** keeps that selection.

Thin lines can live in the hairstyle’s textures, in separate geometry, or
alongside the eyebrows. For fine lines that move with the head alone, Atelier
compares each piece with the original scalp and face. Uncertain lines and
separate accessories such as hats stay with the original. Check the hairline,
brows and shoulders from several angles before saving.

If the list is empty, check whether the target hair is hidden. Atelier
excludes styles when it cannot separate the hair from the face, preserve
cloth, match the rig and detail levels or keep hair close enough to the
supporting bones. Preview still checks the rebuilt mesh. A body already edited
in Blender needs a separate project for this shortcut. Export checks the
original meshes, rebuilt detail levels and donor material dependencies again.

Swaps can work in one direction. A Lobby model with one detail level can
take the full-resolution hair from a costume with more levels. The reverse
would leave the distant views without hair. A model with four UV channels
can take hair with three, while a three-channel model cannot take all four.
The new cut must also stay close enough to its supporting bones.

Re-export an older saved swap to include the corrected material links.
Test clipping, accessories and physics in the game before sharing.

## Paint the colour and shine maps

[Addicted’s Marvel Rivals hair tutorial](https://www.youtube.com/watch?v=wJC80kfEbkc) shows why a hairstyle can look right until you combine cards from two skins: the base textures still line up, but cards can overlap in the second UV used to paint colour and place highlights. The tutorial authors those maps in Blender and Substance Painter. Atelier can identify and export the matching UV layout and preview the maps once replaced. You do not need the tutorial’s third-party Blender rig to use Atelier’s inspection step.

If you started in **Recolour costume**, choose **Assembly** first. Open **Model Studio** from a costume’s preview in the Library if you are starting from scratch.

1. **Find the two maps.** In Model Studio open **UV X-Ray** and click the exact hair section. On a supported material, **ShadowColor(UV1)** is the colour/shadow input; **AnisotropyBrightness** controls where the strand highlight appears. Select each exact texture slot to inspect its UV1 layout and export a transparent PNG at the source resolution. Keep the base UV, ID and opacity textures untouched unless you intend to change them. Not every costume supplies both maps. If the hair section has no usable UV1, do not reuse UV0 as a painting template.

   Compare the same **Hair 01** section below. On the left, the UV0 cards
   overlap in two narrow groups. On the right, UV1 spreads them across the
   colour map. Check **UV channel** as well as the slot name. If you see
   **Inspection only**, switch to **UV1** before choosing **Export UV layout PNG**.

   | UV0 · Inspection only | UV1 · Export the colour layout |
   | --- | --- |
   | ![UV0 overlaps in two groups and the layout export button is disabled](../../images/tutorials/hair-uv0.png) | ![UV1 covers the hair colour map with separate cards and enables layout export](../../images/tutorials/hair-uv1.png) |

2. **Prepare a bake copy if you change the geometry.** In Blender keep a working version of the hairstyle for the mod. When combined cards overlap, repack the intended hair-paint UV on that version, not the base UV. Duplicate just the selected hair surfaces onto a temporary bake copy, use the newly packed coordinates as its active UV, and export the copy to your painting tool with automatic unwrapping off. Do not import this temporary export over the actual game mesh; its extra UVs, material slots and rig may differ.
3. **Paint colour and shine separately.** Build the overall colour, a tip or root gradient and targeted streaks on the colour map. Put shine placement on a separate greyscale map; bake world-space normals if using the tutorial’s directional mask, then paint any exceptions. Check the material from different angles. Avoid assuming the colour map and highlight map are interchangeable.
4. **Put the edits back.** Apply the intended repacked mesh and paint maps to the exact costume in the same scratch project. If using a shared original texture, check its usage before replacing it, or assign your custom copy to the chosen material slot rather than overwriting the donor. Read the exact paths in **Assembly View** and select the changed mesh, textures and any changed material in **Review mod**. Studio’s preview is not an in-game result.

Atelier does not unwrap, bake world-space normals or run a proprietary painter for this workflow. A PNG layout is a reference, not a texture preset. Keep notes of the selected costume, mesh, section, material slots and which assets were exported.
