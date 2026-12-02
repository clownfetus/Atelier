# Recolour your first costume

Give Spider-Man’s default suit a **solar-orange and emerald-green** recolour while keeping his black webbing and white goggles untouched — using only Atelier’s built-in **Recolour texture → Colour regions** tool.

> **Time:** ~5 minutes · **Tools needed:** Atelier only · **Output:** 1 ready-to-install `.pak` / `.utoc` / `.ucas` mod

<p align="center"><img src="../../images/readme/first-recolour-before-after.png" alt="Original red-and-blue Spider-Man on the left and Solar Orange (#FF6A00) and Emerald Green (#18D858) Spider-Man on the right, isolated with no background" width="100%"></p>

Install Atelier and finish [first-run setup](../USER_GUIDE.md#first-run-setup) before you start. If the Library is still indexing the game files, wait for it to finish.

---

## 1. Open Spider-Man’s default costume

1. Open the project switcher beside the Atelier logo. Choose **New project**, enter `First recolour`, then click **Create**.
2. In the **Library**, search for `Spider-Man` with the scope set to **Everywhere**, then open **Spider-Man** under **Heroes**.
3. Hover over the first costume card (**Spider-Man**) and click the magnifying glass (**Preview 001 — Spider-Man**). This opens the suit in **Model Studio**.

![Spider-Man’s costume cards in the Library with the preview magnifying glass highlighted on the default Spider-Man card](../../images/readme/first-recolour-costume.png)

---

## 2. Recolour each suit colour with Colour regions

Spider-Man’s suit has two colour panels (red and blue) alongside jet-black webbing and white goggles, spread across four surfaces: **`Body`** (torso and arms), **`Head`** (mask), **`Equip`** (legs and boots), and **`Equip 02`** (suit details).

1. Wait for **Materials ready**. Because Spider-Man’s default lobby idle hangs upside down, pick **`Rest pose`** from the **Animation** bar at the bottom so he stands upright, then click **Fit view**.
   - *(See the white glove on his right arm? That’s **`Punches`**, his melee ability mesh — it only appears during attacks in game. You can select any part in **Geometry** and click the **eye icon** at the bottom-left to hide it, though note that the eye icon saves the part as hidden in your exported mod too — handy for removing capes, scarves or accessories without Blender, or click it again to keep **`Punches`** visible before exporting.)*
2. In the **Geometry** panel on the left, select **`Body`**.
3. Scroll to **Recolour texture** in the right-hand inspector and switch from **Whole texture** to **`Colour regions`**:
   - Click **`Detect colours`** to automatically isolate the suit’s red and blue panels — or click **`Pick from model`** and click directly on any coloured area of the 3D suit (or the **Diffuse** card below) to add a region by hand.
   - Change the red region’s target hex to **`#FF6A00`** (solar orange) and the blue region’s target hex to **`#18D858`** (emerald green), leaving **Blend** on **`Hue`** and **Tolerance** at **`35%`**.
   - *(**Colour regions** automatically protects neutral blacks, charcoal seams, and white goggles — so only the coloured suit panels change. Drag **Tolerance** higher if edges still show traces of the original hue, or lower to tighten a mask.)*
4. Click **Apply recolour**. Wait until Atelier confirms **This recolour is in your mod** — the `Diffuse` card in the bottom texture strip now reads **`In project`**.
5. Repeat steps 3–4 for **`Head`** (swap red → `#FF6A00`), **`Equip`** (red → `#FF6A00`, blue → `#18D858`), and **`Equip 02`** (red → `#FF6A00`, blue → `#18D858`) so the entire suit matches from mask to boots.
6. Click **Compare** at the top of the viewport and drag the divider across Spider-Man to check the classic red-and-blue original against your solar-orange and emerald-green recolour.

![Assembly View on Spider-Man with the Compare divider splitting the original red-and-blue suit on the left from the Colour regions solar-orange (#FF6A00) and emerald-green (#18D858) suit with black webbing and white goggles on the right](../../images/readme/first-recolour-compare.png)

7. Close Model Studio (**×**) to return to the Library.

> **When to use built-in Recolour vs. an image editor:** Built-in **Recolour texture** (**Whole texture** or **Colour regions**) is fast, reversible, and ideal for full-body suits, multi-tone armour, weapons, and hair. For hand-painted patterns, custom logos, or decals, right-click the texture in the Library (or texture strip) → **Edit this asset** → open it in your image editor and use [**Replace with Image**](../USER_GUIDE.md#replace-a-texture-with-your-own-image).

---

## 3. Export your mod

1. In the **Mod tray** on the right, make sure your edited textures are ticked (or click **Include all**), then enter `SpiderMan_Solar_Emerald` in **Mod filename**.
   - *(Optional polish: click **Process S maps** in the Mod tray before reviewing to also generate matching `_S` specular maps so metallic and glossy highlights match your new colours in game.)*
2. Click **Review mod** and confirm your edits are listed.
   - Choose **Export only** to save the mod to Atelier’s export folder, or choose **Export and install** (once your mods folder is set in **Menu → Settings**) to copy it straight into the game.
   - Click **Export mod**.

![Review mod dialog showing SpiderMan_Solar_Emerald with Destination set to Export only, 4 edited textures (plus 1 hidden section if Punches was left hidden), and the Export mod button](../../images/readme/first-recolour-review.png)

3. When **Mod exported** appears, click **Show exported files** to open the output folder. Keep all three files (`.pak`, `.utoc`, and `.ucas`) together.

---

## 4. Test it in Marvel Rivals

- If you chose **Export only**, copy the `.pak`, `.utoc`, and `.ucas` files into your game’s `~mods` folder (`…\MarvelRivals\MarvelGame\Marvel\Content\Paks\~mods`).
- Launch Marvel Rivals and select Spider-Man’s default costume to see your mod in game.

> **Not showing up in game?** Marvel Rivals requires a UTOC bypass / mod loader (such as Project Galacta) to load custom `.pak`/`.utoc` mods — Atelier warns you in the header if bypass files are missing from your game folder. To test your mod in isolation without other mods interfering, open **Mods** beside the search bar and use **Clean Test**.

---

## Where to go next

| Goal | Guide |
| --- | --- |
| Paint custom details or patterns in Photoshop / GIMP / Krita | [Replace a texture with your own image](replace-a-texture.md) |
| Tune glow colours, dye regions or swap a material shader | [Material parameters](../USER_GUIDE.md#material-parameters) · [Replace a material](../USER_GUIDE.md#replace-a-material) |
| Remove parts (like a cape or scarf) or sculpt geometry in Blender | [Edit a mesh in Blender](edit-a-mesh-in-blender.md) · [Blender setup](../BLENDER.md#send-to-blender-or-export-a-portable-scene) |
| Replace voice lines or sound effects with matched loudness | [Audio & Voice Studio](../USER_GUIDE.md#game-audio) |
| Recolour ability effects on a timeline | [Change an effect’s colour](change-an-effects-colour.md) · [VFX Motionboard & batch edits](../USER_GUIDE.md#batch-edits-and-effects) |

[Back to all guides](../../README.md#learn-to-mod)
