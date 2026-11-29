# Recolour your first costume

Give Magik’s Soulsword a teal blade and build your first Marvel Rivals mod.
You’ll change one texture using Atelier’s built-in colour controls.

Install Atelier and finish [first-run setup](../USER_GUIDE.md#first-run-setup)
before you start. If the Library is still indexing the game files, let it finish.

## Open Magik’s default costume

1. Open the project switcher beside the Atelier logo. Choose **New project**,
   enter `First recolour`, then click **Create**.
2. In the **Library**, search for `Magik` with the scope set to **Everywhere**.
   Choose **Magik** under **Heroes**.
3. On the first costume card, also named **Magik**, hover over the artwork and
   click the magnifying glass. Its tooltip reads **Preview 001 — Magik**.
   This opens Magik’s default costume in Model Studio.

![Magik’s costume cards in the Library, with the preview button visible on the first Magik card](../../images/readme/first-recolour-costume.png)

## Recolour the Soulsword

1. Wait for **Materials ready**. In **Assembly View**, find **Magik Weapon**
   under **Held weapon** in the **Geometry** panel and select it. The material
   inspector on the right shows the settings for that surface.
2. Scroll past **Main colour** and **Glow colour** to **Recolour texture**.
   Enter `#20CBB3` in the hex field and press **Tab**. Leave **Blend** on
   **Colour** and **Strength** at **100%**. The blade takes on the new colour
   while keeping its light and dark detail.
3. Click **Compare** and drag the divider across the blade. The original gold
   is on the left and your teal edit is on the right.
4. Click **Compare** again to return to the edited view, then click
   **Apply recolour** in the material inspector. When Atelier shows
   **This recolour is in your mod**, close the preview to return to the Library.

![Assembly View split along Magik’s Soulsword, with gold on the original side and teal on the edited side](../../images/readme/first-recolour-compare.png)

## Build and find your mod

1. In the **Mod tray**, tick the saved texture if it isn’t already included.
   It’s called `T_1029001_10290_Weapons_01_D`. Enter `Magik_Teal_Soulsword`
   in **Mod filename**.
2. Click **Review mod** and check that it lists one texture. Choose
   **Export only** under **Destination**, then click **Export mod**.
3. When **Mod exported** appears, click **Show exported files** to open the
   export folder. Keep the `.pak`, `.utoc` and `.ucas` files together.

![Review mod showing one selected texture, the Export only destination, and the Export mod button](../../images/readme/first-recolour-review.png)

If you’ve set a mods folder in **Menu → Settings**, you can choose
**Export and install** under **Destination** to copy the mod there from Atelier.
Select Magik’s default costume in game to check the result.

Next, [replace a texture with your own image](../USER_GUIDE.md#replace-a-texture-with-your-own-image)
or [see what else you can edit in Model Studio](../USER_GUIDE.md#model-studio-and-showcase).

[Back to all guides](../../README.md#learn-to-mod)
