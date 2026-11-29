<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="gui/brand/atelier-wordmark.svg">
    <img src="gui/brand/atelier-wordmark-ink.svg" width="210" alt="Atelier">
  </picture>
</h1>

<p align="center">
  <strong>Make your own Marvel Rivals mods.</strong><br>
  Recolour a costume, edit a mesh, or change a sound or effect.<br>
  See the edit in Atelier, then package it for the game.
</p>

<p align="center">
  <strong><a href="https://github.com/clownfetus/Atelier/releases/latest">Download Atelier</a></strong><br>
  <a href="#build-your-first-mod">Build your first mod</a>
  &nbsp;·&nbsp; <a href="#learn-to-mod">Browse the guides</a>
</p>

![Magik in black armour holding a teal Soulsword](images/readme/showcase-hero.png)

*The finished recolour in Atelier’s Showcase.*

<a name="quick-start"></a>
<a name="installation"></a>
<a name="basic-workflow"></a>

## Build your first mod

Turn Magik’s Soulsword from gold to teal. You’ll change one texture in Model
Studio, compare it with the original, then export it from the Mod tray.

1. **Install Atelier.** Get `AtelierSetup.exe` under [release assets](https://github.com/clownfetus/Atelier/releases/latest) for Windows, or follow the
   [Linux AppImage setup guide](docs/LINUX.md#install-and-update).
2. <a name="get-marvelrivals-path"></a>**Set up your game folder.** Open Atelier and follow the setup wizard. In
   Steam, right-click **Marvel Rivals → Manage → Browse local files** to find
   your installation. <a name="help"></a>
   The [first-run guide](docs/USER_GUIDE.md#first-run-setup) covers unlock keys
   and mapping files.
3. **Make and export the recolour.**
   [Follow the illustrated tutorial](docs/tutorials/first-recolour.md).

<a name="tutorials"></a>
<a name="guides-and-support"></a>

## Learn to mod

- **Textures and materials.** [Replace a texture with your own image](docs/USER_GUIDE.md#replace-a-texture-with-your-own-image)
  or <a name="replace-a-material"></a>[replace a material](docs/USER_GUIDE.md#replace-a-material).
- **Models.** [Send a costume to Blender](docs/BLENDER.md#send-to-blender-or-export-a-portable-scene)
  or [edit a mesh for a mod](docs/BLENDER.md#edit-a-mesh-for-a-mod).
- **Effects and audio.** [Change an effect’s colour](docs/USER_GUIDE.md#batch-edits-and-effects)
  or [find and replace a sound](docs/USER_GUIDE.md#game-audio).
- **Project Galacta.** <a name="skin-swapper-mods"></a>[Export for Skin Swapper](docs/USER_GUIDE.md#skin-swapper-mods)
  or [attach an effect to a costume](docs/USER_GUIDE.md#skin-vfx-attachments).

The [full user guide](docs/USER_GUIDE.md) also covers
<a name="add-an-asset-at-a-custom-path"></a>[adding assets at custom paths](docs/USER_GUIDE.md#add-an-asset-at-a-custom-path),
<a name="hdr-cubemaps"></a>[importing HDR cubemaps](docs/USER_GUIDE.md#hdr-cubemaps) and
<a name="process-s-maps"></a>[processing S maps](docs/USER_GUIDE.md#process-s-maps).

<a name="features"></a>
<a name="what-you-can-do"></a>

## See Atelier at work

### Find the asset you want to change

Browse heroes and costumes in the **Library** or search by name or game path.
Open a costume preview to find the surface, material and textures behind a part
of the model.

![Atelier’s Library showing Magik’s costume cards and the preview button on her default costume](images/readme/first-recolour-costume.png)

<a name="model-studio-and-showcase"></a>

### Check the edit in 3D

Select a surface to recolour its texture or adjust its material. Use **Compare**
to see the change on the model. Send the visible costume and weapons to Blender,
save a portable `.blend` with packed textures, or capture a poster or turntable
in **Showcase**. [Model Studio and Showcase](docs/USER_GUIDE.md#model-studio-and-showcase)

![The Compare divider across Magik’s Soulsword with the original gold on the left and edited teal on the right](images/readme/first-recolour-compare.png)

### Work on sounds and effects

Find a clip by hero, event or subtitle in **Audio & Voice Studio**. Listen to
the original, then trim, fade or match the loudness of a replacement.
**VFX Motionboard** lets you see how the colours of supported Niagara effects
change over time and edit those tracks on a timeline.

![Audio & Voice Studio showing a Magik sound clip, its waveform and the replacement controls](images/readme/audio-studio.png)

### Review and export

Choose the edits you want in the **Mod tray**, check the included assets in
**Review mod**, and export to a folder or copy the package to your configured
mods folder. [Build and find your mod](docs/tutorials/first-recolour.md#build-and-find-your-mod)

## Support

- <a name="updates"></a>[Update Atelier](docs/USER_GUIDE.md#updates) ·
  [Latest release notes](https://github.com/clownfetus/Atelier/releases/latest) ·
  [Changelog](CHANGELOG.md)
- [Report an issue](https://github.com/clownfetus/Atelier/issues) with your
  Atelier version, operating system and steps to reproduce the problem.

## Development

[Run from source](docs/DEVELOPMENT.md#run-from-source) ·
[0.4 development handoff](docs/CONTRIBUTION_NOTES.md) ·
[Packaging](docs/PACKAGING.md) ·
[Release workflow](docs/automatic-releases.md)

## Credits

Noobmaster, Clownfetus and collaborator [Tendo](https://github.com/tendo625).
Atelier is licensed under the [GNU General Public License v3](LICENSE).

[Project notices](NOTICE.md) · [Contributors](CONTRIBUTORS.md) ·
[Contributing](CONTRIBUTING.md) · [Brand usage guidance](TRADEMARKS.md) ·
[Licensing and compliance](docs/LICENSING.md)

- Xzant · [UAssetToolRivals](https://github.com/X-zant/UAssetToolRivals)
- Natimerry · [repak-rivals retoc](https://github.com/natimerry/repak-rivals/)
- Saturn · [Repak-X](https://github.com/X-zant/Repak-X) and [SpaceHost](https://spacedepot.github.io/SpaceHost/)
- [Psylocke.gg](https://psylocke.gg/) and the [Starsong Game Data API](https://starsong.dev/docs/game-data-api) for hero and skin data and catalogue artwork
- [RivalSkins](https://rivalskins.com/heroes/) for fallback catalogue artwork
- donutman07 · [Character IDs](https://github.com/donutman07/MarvelRivalsCharacterIDs/) for the offline reference
