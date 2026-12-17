# Edit a mesh in Blender

Move Magik’s Soulsword a little higher in her hand. You’ll make one small edit in Blender and export the weapon from Atelier.

Finish [first-run setup](../USER_GUIDE.md#first-run-setup) before you start.
In **Menu → Settings → Paths & keys**, select your Blender executable. In
**Behaviour & motion**, turn off **Add model textures to the project when
opening in Blender** for this exercise. The images stay in the `.blend` file. The **Mod tray** should have just the weapon mesh.

## Open the weapon in Blender

1. Open the project switcher and create a project named `First Blender mesh edit`.
2. In the **Library**, search for `Magik` and choose her entry under **Heroes**.
   Hover over the first **Magik** costume and click **Preview 001 — Magik**.
3. Wait for **Materials ready**. If you started in **Recolour costume**, choose **Assembly** first. In **Assembly View**, select **Magik Weapon**
   under **Held weapon**.
4. In the **Geometry** panel, expand **Model actions** and click
   **Edit in Blender**. Atelier prepares the editable mesh and opens the
   project’s `.blend` file.

![Assembly View with Magik Weapon selected and Edit in Blender visible under Model actions](../../images/tutorials/blender/edit-in-blender.png)

## Move the sword mesh

1. In Blender, select the weapon mesh and keep the pointer over the **3D Viewport** so the shortcuts below go to the right editor.
2. Press **Tab** for **Edit Mode**, then **A** to select all vertices.
3. Set **Transform Orientation** to **Global** in the viewport header.
   Press **G**, then **Z**, type `0.05`, and press **Enter**. This moves the
   selected vertices 0.05 Blender units along the global Z axis.
4. Press **Tab** to return to **Object Mode**. Press **Ctrl+S** to save
   the project file Atelier opened. Atelier reads that `.blend` when you export the mod.

## Build the mesh mod

1. Return to Atelier and close the model preview. In the **Mod tray**, include
   `SK_WP_1029001_Weapon` and enter `Magik_Offset_Soulsword` in
   **Mod filename**.
   If **Mod filename** is hidden, select **Expand tray controls**.
2. Click **Review mod** and check that the mesh is included. Keep **Mod format**
   on **Standard mod**, set **Destination** to **Export only**, then click
   **Export mod**.
3. Wait for **Mod exported** and choose **Show exported files**. Keep the
   `.pak`, `.utoc` and `.ucas` together.

![Review mod showing SK_WP_1029001_Weapon as the only included mesh](../../images/tutorials/blender/review-export.png)

Next, [change an effect’s colour](change-an-effects-colour.md) or read more
about [Atelier’s Blender workflows](../BLENDER.md#send-to-blender-or-export-a-portable-scene).

[Back to all guides](../../README.md#learn-to-mod)
