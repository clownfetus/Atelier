<p align="center">
  <img src="gui/brand/atelier-mark.svg" alt="" width="108" height="71">
</p>

<h1 align="center">Atelier</h1>

<p align="center">
  <strong>Make your own Marvel Rivals mods.</strong><br>
  Recolour a costume, replace a texture, edit a mesh in Blender, or change a
  sound or effect. Preview your changes in Atelier and build a mod you can install.
</p>

<p align="center">
  <strong><a href="https://github.com/clownfetus/Atelier/releases/latest">Download for Windows or Linux</a></strong>
  · <a href="#build-your-first-mod">Build your first mod</a>
  · <a href="#learn-to-mod">Browse the guides</a>
</p>

![Magik in Assembly View with her Soulsword selected and its material and texture slots visible](images/readme-model-studio.png)

<a name="installation"></a>

## Quick start

<a name="get-marvelrivals-path"></a>

1. Under **Assets** on the [latest release](https://github.com/clownfetus/Atelier/releases/latest),
   download `AtelierSetup.exe` for Windows or the x86-64 AppImage for Linux.
   Run the installer or follow the [Linux setup guide](docs/LINUX.md#install-and-update).
2. Open Atelier and follow the setup wizard. In Steam, right-click **Marvel
   Rivals → Manage → Browse local files** to find your game folder.
3. Follow [Build your first mod](#build-your-first-mod) to make an edit and export it.

<a name="help"></a>

If setup asks for the game’s unlock key or mapping file, follow the
[first-run setup guide](docs/USER_GUIDE.md#first-run-setup).

<a name="basic-workflow"></a>

## Build your first mod

Start with one colour change. Open a costume in Model Studio, select a surface
and use **Recolour texture**. Check your edit with **Compare**, save it, then
open **Review mod** from the **Mod tray** to build it.

[**Follow the illustrated recolour tutorial**](docs/tutorials/first-recolour.md)

![Model Studio comparison showing the original texture and the recolour side by side](images/readme/first-recolour-compare.png)

<a name="tutorials"></a>
<a name="guides-and-support"></a>

## Learn to mod

| If you want to… | Follow this guide |
| --- | --- |
| Make your first mod | [Recolour a costume and build a mod](docs/tutorials/first-recolour.md) |
| Use your own artwork | [Replace a texture with your own image](docs/USER_GUIDE.md#replace-a-texture-with-your-own-image) |
| Change the shape of a costume or weapon | [Edit a mesh in Blender](docs/BLENDER.md#edit-a-mesh-for-a-mod) |
| Change the colour of a supported effect | [Edit effects with VFX Motionboard](docs/USER_GUIDE.md#batch-edits-and-effects) |
| Replace a sound or voice line | [Find and edit game audio](docs/USER_GUIDE.md#game-audio) |
| Build for Project Galacta | <a name="skin-swapper-mods"></a>[Export for Skin Swapper](docs/USER_GUIDE.md#skin-swapper-mods) or [attach a Skin VFX effect](docs/USER_GUIDE.md#skin-vfx-attachments) |

<a name="add-an-asset-at-a-custom-path"></a>
<a name="replace-a-material"></a>
<a name="hdr-cubemaps"></a>
<a name="process-s-maps"></a>

The [user guide](docs/USER_GUIDE.md) also covers
[adding custom assets](docs/USER_GUIDE.md#add-an-asset-at-a-custom-path),
[replacing materials](docs/USER_GUIDE.md#replace-a-material),
[importing HDR cubemaps](docs/USER_GUIDE.md#hdr-cubemaps) and
[processing S maps](docs/USER_GUIDE.md#process-s-maps).

<a name="features"></a>

## What you can do

- **Find the right asset.** Browse heroes and costumes in the **Library**, search
  by name or path, and narrow the results to the current folder.
- **Inspect and recolour in 3D.** Select a part to see which material and
  textures it uses. Compare your edit with the original, then use **Showcase**
  to save a poster or turntable. <a name="model-studio-and-showcase"></a>[Model Studio and Showcase](docs/USER_GUIDE.md#model-studio-and-showcase)
- **Work in Blender.** Send a costume and its visible weapons to an open
  Blender scene, save a portable `.blend` with packed textures, or edit a mesh
  and bring it back into your mod. [Blender setup](docs/BLENDER.md#send-to-blender-or-export-a-portable-scene)
- **Edit effects on a timeline.** Preview colour tracks for supported Niagara
  effects or review a colour change across a batch of assets. [Batch edits and effects](docs/USER_GUIDE.md#batch-edits-and-effects)
- **Replace game audio.** Find a clip by hero, event or subtitle, listen to the
  original, and trim, fade or match the loudness of your replacement. [Audio & Voice Studio](docs/USER_GUIDE.md#game-audio)
- **Choose what goes into your mod.** Include the edits you want in the
  **Mod tray**, review the output and choose whether to copy it to your game’s
  mods folder. [Build and export](docs/tutorials/first-recolour.md#build-and-find-your-mod)

![Audio & Voice Studio with a selected clip, its waveform and replacement controls](images/readme/audio-studio.png)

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
