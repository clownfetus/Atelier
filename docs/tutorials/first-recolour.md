# Recolour your first costume

Turn the red panels on Spider-Man’s default suit solar orange and the blue panels emerald green. The black webbing and white goggles stay visible. You can do the whole edit in Atelier in about five minutes once [first-run setup](../USER_GUIDE.md#first-run-setup) and Library indexing have finished.

<p align="center"><img src="../../images/readme/first-recolour-before-after.png" alt="Spider-Man’s original red-and-blue suit on the left and the orange-and-green recolour on the right" width="100%"></p>

## 1. Open Spider-Man’s default costume

You can follow these written steps on their own. To keep a checklist, open
your project and choose **Menu → First recolour checklist**. In Model Studio
you can reopen it from **Model**. Choose **Continue with Body** to start or
choose a surface in the table to revisit it. Atelier opens the exact diffuse
slot in the guided inspector.

**Saved** means the current file matches a recolour you applied. **Included**
means that edit is ticked in the Mod tray. **Exported** means a successful
build included the current saved version. Previewing a colour leaves all three
unchanged. **Stop tracking** removes the checklist history and keeps the edits.

1. Open the project switcher beside the Atelier logo. Choose **New project**, name it `First recolour`, then click **Create**.
2. In the **Library**, set search to **Everywhere**. Search for `Spider-Man` and choose **Spider-Man** under **Heroes**.
3. Hover over the first costume card and click its magnifying glass, **Preview 001 — Spider-Man**. Wait for **Materials ready** in Model Studio.
4. If he’s hanging upside down, choose **Rest pose** in the **Animation** bar, then click **Fit view**.

![The magnifying glass on Spider-Man’s default costume card in the Library](../../images/readme/first-recolour-costume.png)

The white glove on his right arm is **Punches**, the mesh used for his melee attack. You can leave it alone. If you hide it using the eye in **Geometry**, click the eye again before exporting to keep it in the mod.

## 2. Recolour the suit

1. Select **Body** in **Geometry**, or click the torso. **Colour regions** is the starting point in the right-hand inspector. Wait for Atelier to detect the main colours.
2. Keep the red and blue rows and remove any you do not need. If detection misses one, click **Pick from model** and select that colour on the suit or the **Diffuse** card. Use **Detect colours** to scan again.
3. Set the red row’s target to `#FF6A00` (solar orange) and the blue row’s target to `#18D858` (emerald green). Use **Hue** and start with **Tolerance** at **35%**. Raise it if red or blue still shows at the edges. Lower it if the colour spreads too far.
4. Click **Apply recolour**. Wait for **Applied to project**, then check the texture is ticked in the **Mod tray**. A saved texture can still be left out of a build.
5. Repeat the edit on the remaining surfaces. Click **Apply recolour** on each one before selecting the next.

| Surface | Colours to change |
| --- | --- |
| **Head** (mask) | Red to orange |
| **Equip** (legs and boots) | Red to orange, blue to green |
| **Equip 02** (suit details) | Red to orange, blue to green |

You do not need shader controls for this edit. In the guided **Recolour costume** workspace, those stay under **Advanced**.

Click **Compare** and drag the divider across the suit. Check the mask, webbing and boots, then close Model Studio with **×**.

![The Compare divider across Spider-Man’s suit, with the original colours on the left and the recolour on the right](../../images/readme/first-recolour-compare.png)

## 3. Export your mod

1. In the **Mod tray**, tick all four edited textures (**Body**, **Head**, **Equip** and **Equip 02**). Enter `SpiderMan_Solar_Emerald` in **Mod filename**. If you want matching specular maps for the highlights, use **Process S maps** before opening the review.
   If **Mod filename** is hidden, select **Expand tray controls**.
2. Click **Review mod** and check the filename and included edits. Choose your **Destination**.
   - **Export only** saves the files in Atelier’s export folder. Click **Export mod** and wait for **Mod exported**.
   - **Export and install** also copies the files to the mods folder you set in **Menu → Settings**. Click **Export and install** and wait for **Mod installed**.
3. Click **Show exported files** to see the `.pak`, `.utoc` and `.ucas`. Keep all three together.

If an installed mod also changes one of the four textures, choose **Compare
texture** in the install warning. Check **Outgoing** against **Installed**.
Choose **Keep export only** if you want to resolve the conflict before
installing. Disable the other suit recolour before testing this one.

![Review mod showing the SpiderMan_Solar_Emerald filename, included edits and Export only destination](../../images/readme/first-recolour-review.png)

## 4. Test it in Marvel Rivals

If you chose **Export only**, copy all three files together into the mods folder your mod loader uses. Launch Marvel Rivals and select Spider-Man’s default costume.

If you still see the original suit, close the game. Open **Mods**, refresh
the list and look for `SpiderMan_Solar_Emerald`. Check that it’s enabled in
the folder your loader uses. A missing-loader warning appears briefly at
startup. Check the loader installation if you missed it.

- If **Test this mod on its own** names your export and another mod is enabled,
  choose **Pause other mods**. Test the suit, close the game, then select
  **Restore setup** in the same panel.
- If you see **Pause mods**, Atelier hasn’t matched your current mod. This
  pauses the entire enabled set, including your test mod if it’s in the list.
  Use it only for a clean comparison, then close the game and **Restore setup**.
- If there’s nothing else to pause, the panel can be hidden.

## Where to go next

If you’re editing a material, open the skin’s **Materials** folder and use
the thumbnail colours to find the part. For a verified **BaseTint** edit,
check the Lobby filename beside **Also save to Lobby**. Leave the box ticked
to copy the changed colour components when you save. If the file is shared,
every part using it may change. [Check both materials before exporting](../USER_GUIDE.md#material-parameters).

To keep matching colours together, open **Mod tray actions (…) → Linked
colours** and name a swatch. Tick two saved regions, choose **Review changes**
and check the paths before saving. [Change or unlink the swatch](../USER_GUIDE.md#linked-colours).

| What you want to change | Guide |
| --- | --- |
| Paint a pattern or add a logo in an image editor | [Replace a texture with your own image](replace-a-texture.md) |
| Change material colours or swap a shader | [Material parameters](../USER_GUIDE.md#material-parameters) · [Replace a material](../USER_GUIDE.md#replace-a-material) |
| Change a mesh in Blender | [Edit a mesh in Blender](edit-a-mesh-in-blender.md) · [Blender setup](../BLENDER.md#send-to-blender-or-export-a-portable-scene) |
| Replace a voice line or sound effect | [Audio & Voice Studio](../USER_GUIDE.md#game-audio) |
| Recolour an ability effect | [Change an effect’s colour](change-an-effects-colour.md) |

[Back to all guides](../../README.md#learn-to-mod)
