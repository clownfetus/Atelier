# Replace a texture with your own image

Give Magik’s Soulsword teal-and-copper stripes. The sample image is ready to use, so you can go straight to checking how it wraps around the blade.

Finish [first-run setup](../USER_GUIDE.md#first-run-setup) and save the
[sample PNG](../../images/tutorials/texture/teal-copper-stripes.png) to your
computer. On GitHub, open the image and choose **Download raw file**. You can
use your own square colour texture once you’ve tried the sample. In Model
Studio, **Inspect UVs** shows which parts of the image land on the blade and hilt.

## Find the sword’s colour texture

1. Open the project switcher beside the Atelier logo. Choose **New project**,
   name it `First texture replacement`, then click **Create**.
2. In the **Library**, set search to **Everywhere** and enter
   `T_1029001_10290_Weapons_01_D`. Choose the texture under **Assets**.
3. Right-click the texture in the folder that opens and choose **Edit this
   asset**. Wait for it to appear in the **Mod tray**.

The `_D` at the end of the name marks the diffuse texture. This is the one that gives the blade its colour.

A replacement is saved as your project’s image, not as a reversible Colour regions recipe. For a colour-only edit on an eligible costume, try [Recolour your first costume](first-recolour.md) instead.

## Place artwork on one part

For a small logo or pattern, you can place a transparent PNG on the model.
Use a texture with a separate UV island, a continuous patch of the image
used by that part. If both sides of a costume use the same pixels, pick a
different area or use the full texture workflow below.

1. In **Model Studio**, select the material and choose **Place artwork…**.
   Click the point on the model where the centre of the image should go.
2. Choose or drop a PNG (up to 8 MB). The lit patch on the UV map shows
   where the artwork can land. Drag on the map or click within the same area
   on the model. Use the arrow keys to move one pixel, or hold Shift for ten.
3. Adjust **Width**, **Angle** and **Opacity**. Turn the model to inspect the
   edges. **Review artwork** checks the original resolution and shows the
   result. **Back** lets you adjust it. **Cancel artwork** discards the draft.
4. **Save artwork** adds the texture to the tray. To move it later, choose
   **Place artwork…** on the same area. **Review removal → Remove layer**
   brings back the previous texture.

Each supported diffuse texture has one editable layer. Use a single 8-bit PNG
up to 4096 × 4096 for both images. The texture's alpha stays intact. Atelier
checks the loaded model for overlapping UVs. Another form or costume can still
use the same texture. Check those separately before exporting. A project ZIP
includes the active artwork and any previous project image needed to edit it.
The game mod only needs the baked texture.

## Replace the image and check it on the model

1. Right-click the same texture card again and choose **Replace with Image**.
   Open `teal-copper-stripes.png`. Check the image and the destination in the
   preview, then choose **Replace** to save it to your project. **Cancel**
   keeps the current edit.
2. Search for `Magik` and choose her entry under **Heroes**. Hover over the
   first **Magik** costume and click **Preview 001 — Magik**.
3. Wait for **Materials ready** in Model Studio. In **Assembly View**, select
   **Magik Weapon** under **Held weapon**. Click **Compare** and drag the
   divider over the blade to see how your image wraps around the model.

![Magik’s diffuse texture selected in the Library with Replace with Image in its menu](../../images/tutorials/texture/replace-image.png)

![The original gold blade and the striped replacement compared in Assembly View](../../images/tutorials/texture/compare-pattern.png)

## Export the replacement

1. Close the preview. In the **Mod tray**, include
   `T_1029001_10290_Weapons_01_D` and enter `Magik_Striped_Soulsword` in
   **Mod filename**.
   If **Mod filename** is hidden, select **Expand tray controls**.
2. Click **Review mod**. Check that the review includes one texture, set
   **Destination** to **Export only**, then click **Export mod**.
3. When **Mod exported** appears, choose **Show exported files**. Keep the
   `.pak`, `.utoc` and `.ucas` together.

![Review mod showing the sword’s diffuse texture as the only included edit](../../images/tutorials/texture/review-export.png)

If another installed mod changes the Soulsword texture, disable it before you try the stripes in game. Both mods use the same texture.

Next, [edit a mesh in Blender](edit-a-mesh-in-blender.md) to change the
weapon’s geometry.

[Back to all guides](../../README.md#learn-to-mod)
