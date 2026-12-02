# Replace a texture with your own image

Put a teal-and-copper stripe pattern on Magik’s Soulsword. You’ll replace the
image that supplies the blade’s colour, compare it with the original, then
export the new texture.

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

This is the weapon’s diffuse texture, which supplies its base colour. The
normal map and packed mask control other parts of the surface.

## Replace the image and check it on the model

1. Right-click the same texture card again and choose **Replace with Image**.
   Open `teal-copper-stripes.png`. Atelier saves the replacement in your project.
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
2. Click **Review mod**. Check that the review includes one texture, set
   **Destination** to **Export only**, then click **Export mod**.
3. When **Mod exported** appears, choose **Show exported files**. Keep the
   `.pak`, `.utoc` and `.ucas` together.

![Review mod showing the sword’s diffuse texture as the only included edit](../../images/tutorials/texture/review-export.png)

If you already have another mod installed that replaces Magik’s Soulsword texture, disable it before trying the stripes in game.

Next, [edit a mesh in Blender](edit-a-mesh-in-blender.md) to change the
weapon’s geometry.

[Back to all guides](../../README.md#learn-to-mod)
