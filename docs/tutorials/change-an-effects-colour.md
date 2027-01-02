# Change an effect’s colour

Change one blue track in Luna Snow’s buff effect to amber. VFX Motionboard lets you compare the two colours before you export.

Finish [first-run setup](../USER_GUIDE.md#first-run-setup) before you start.

## Open Luna Snow’s effect

1. Open the project switcher and create a project named `First effect colour`.
2. In the **Library**, set search to **Everywhere** and enter
   `NS_103101_Buff_01`. Under **Assets**, choose the result whose path starts
   with `VFX/Particles`. Hover over a result to see its full path.
3. Open that asset in the folder that appears. Atelier opens **VFX Motionboard**
   with the effect’s editable tracks.

![Luna Snow’s NS_103101_Buff_01 effect in the Library](../../images/tutorials/effects/find-effect.png)

## Change the colour track

1. Open **Tracks** and enter `ColorFromCurve002` in **Find a track or export**. Select
   **Ui_Sprite_Down · ColorFromCurve002 · ColorCurve**. This track has one
   colour point, so changing it sets the colour for the whole track.
2. Leave **Stop** at `1`. Under **Component**, select **R** and set
   **Value** to `10`. Repeat for **G** with `3` and **B** with `1`.
   Leave **A** at its original value of `1`.
3. Click **Preview selected track** to use that track for the particle preview.
   If that button is hidden, open **View → Preview inputs** and choose the selected
   track under **Colour**.
4. Open **View → Compare** and move the playhead to see the original blue and the
   edited amber together. Try **Sprite → Energy spark**, then **Smoke wisp**.
   The shape only changes the preview.
5. Click **Save** to add the colour edit to the **Mod tray**.

![VFX Motionboard comparing the original blue and edited amber particle colours with the edited track selected](../../images/tutorials/effects/compare-colour.png)

## Export the effect

1. In the **Mod tray**, include `NS_103101_Buff_01` and enter
   `Luna_Amber_Buff` in **Mod filename**.
   If **Mod filename** is hidden, select **Expand tray controls**.
2. Click **Review mod** and check that it includes one VFX asset. Set
   **Destination** to **Export only**, then click **Export mod**.
3. When **Mod exported** appears, click **Show exported files**. Keep the
   `.pak`, `.utoc` and `.ucas` together.

![Review mod with the edited Luna Snow VFX asset selected for export](../../images/tutorials/effects/review-export.png)

The particles in Motionboard show how the track colour changes. Install the mod and trigger Luna’s buff in game to see it on the actual effect.

Next, [edit effects or materials in batches](../USER_GUIDE.md#batch-edits-and-effects).

[Back to all guides](../../README.md#learn-to-mod)
