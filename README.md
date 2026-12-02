<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="gui/brand/atelier-wordmark.svg">
    <img src="gui/brand/atelier-wordmark-ink.svg" width="210" alt="Atelier">
  </picture>
</h1>

<p align="center">
  <strong>Make your own Marvel Rivals mods.</strong><br>
  Recolour a costume, replace a mesh, or edit a sound or effect.<br>
  Preview your changes in Atelier and export them as a mod.
</p>

<p align="center">
  <strong><a href="https://github.com/clownfetus/Atelier/releases/latest">Download Atelier</a></strong><br>
  <a href="#build-your-first-mod">Build your first mod</a>
  &nbsp;·&nbsp; <a href="#learn-to-mod">Browse the guides</a>
</p>

![Original and Arcana versions of Mr. Malignance, followed by original and Arcana versions of Malice](images/readme-hero-showcase.png)

*Mr. Malignance and Malice, before and after. The Arcana recolours combine Atelier and manual texture edits.*

<a name="quick-start"></a>
<a name="installation"></a>
<a name="usage"></a>
<a name="basic-workflow"></a>

## Build your first mod

Turn Magik’s Soulsword from gold to teal. You’ll recolour one texture in Model
Studio, compare it with the original, then export the edit from the Mod tray.

1. **Install Atelier.** On Windows, open the [latest release](https://github.com/clownfetus/Atelier/releases/latest),
   expand **Assets**, then download and run `AtelierSetup.exe`. On Linux, follow the
   [AppImage setup guide](docs/LINUX.md#install-and-update).
2. <a name="get-marvelrivals-path"></a>**Set up your game folder.** Open Atelier
   and follow the setup wizard. In Steam, right-click **Marvel Rivals** and
   choose **Manage → Browse local files** to find your installation.
   <a name="help"></a>The [first-run guide](docs/USER_GUIDE.md#first-run-setup)
   covers AES keys and USMAP mapping files.
3. **Make and export the recolour.** [Follow the illustrated tutorial](docs/tutorials/first-recolour.md).

<a name="tutorials"></a>
<a name="guides-and-support"></a>

## Learn to mod

- **Textures and materials.** [Import your own texture](docs/USER_GUIDE.md#replace-a-texture-with-your-own-image),
  [adjust material colours and dye regions](docs/USER_GUIDE.md#material-parameters), or
  <a name="replace-a-material"></a>[replace a material](docs/USER_GUIDE.md#replace-a-material).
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

Browse costumes in the **Library**, or press `Ctrl+F` to search for an asset by
name or game path. `Ctrl+K` opens the command palette for Atelier tools.
[Open the Library and Mod tray screenshot](images/readme-library.png)

<a name="model-studio-and-showcase"></a>

### Check the edit in 3D

Select a costume part in **Assembly View** to find its mesh, material and
textures. Use **Compare** to check a recolour against the original, or open
**Showcase** to make a poster or turntable. [Model Studio and Showcase guide](docs/USER_GUIDE.md#model-studio-and-showcase)

[![Assembly View with Mr. Malignance in 3D, a costume part selected and its texture and colour controls visible](images/readme-model-studio.png)](images/readme-model-studio.png)

Spider-Oni has a Majora’s Mask recolour, and Worthy Spider-Man has a Lemon
recolour with the scarf mesh removed. [See both Spider-Man edits](images/readme-showcase-spiderman.png).

### Work on sounds and effects

- **Audio & Voice Studio.** Find a clip by hero, event or subtitle. Listen to
  it, then trim, fade or match the loudness of your replacement to the original
  clip. [See the audio controls](images/readme-audio-studio.png).
- **VFX Motionboard.** Adjust colour curves for supported Niagara effects and
  check the timing in a 2D particle preview.
  [See the timeline and preview](images/readme-vfx-motionboard.png).

### Review and export

Tick the edits you want in the **Mod tray** and check the files in **Review mod**.
Choose **Export only** to save the package, or **Export and install** to also
copy it to your configured mods folder.
[Build and find your mod](docs/tutorials/first-recolour.md#build-and-find-your-mod)

## Support

- <a name="updates"></a>[Update Atelier](docs/USER_GUIDE.md#updates) ·
  [Latest release notes](https://github.com/clownfetus/Atelier/releases/latest) ·
  [Changelog](CHANGELOG.md)
- [Report an issue](https://github.com/clownfetus/Atelier/issues) with your
  Atelier version, operating system and steps to reproduce the problem.

## Development

[Run from source](docs/DEVELOPMENT.md#run-from-source) ·
[0.4 development handoff](docs/CONTRIBUTION_NOTES.md) ·
[Packaging](docs/PACKAGING.md) · [Release workflow](docs/automatic-releases.md)

## Credits

Noobmaster, Clownfetus and collaborator [Tendo](https://github.com/tendo625).
Atelier is licensed under the [GNU General Public License v3](LICENSE).
Marvel Rivals artwork belongs to its respective owners.

[Project notices](NOTICE.md) · [Contributors](CONTRIBUTORS.md) ·
[Contributing](CONTRIBUTING.md) · [Brand usage guidance](TRADEMARKS.md) ·
[Licensing and compliance](docs/LICENSING.md)

- Xzant · [UAssetToolRivals](https://github.com/X-zant/UAssetToolRivals)
- Natimerry · [repak-rivals retoc](https://github.com/natimerry/repak-rivals/)
- Saturn · [Repak-X](https://github.com/X-zant/Repak-X) and [SpaceHost](https://spacedepot.github.io/SpaceHost/)
- [Psylocke.gg](https://psylocke.gg/) and the [Starsong Game Data API](https://starsong.dev/docs/game-data-api) for hero and skin data and catalogue artwork
- [RivalSkins](https://rivalskins.com/heroes/) for fallback catalogue artwork
- donutman07 · [Character IDs](https://github.com/donutman07/MarvelRivalsCharacterIDs/) for the offline reference
