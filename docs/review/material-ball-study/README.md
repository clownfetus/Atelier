# Atelier material-ball study

**Experiment only.** This is a browser fixture, not shipped UI, a new route or a
rendering claim about Marvel Rivals. No game files or credentials were accessed.
All texture samples are generated in [study.js](study.js).

## What this tests

The two opaque examples start with identical parameter stripes. Both use
authored test textures for base colour, tangent-space normal and packed
roughness/metalness, under the same camera and studio lights. One is a dark
matte weave; the other is a glossy enamel pattern. A generic sphere shows texture
and response to light, which the same saved-colour stripes cannot convey.
The sphere has generic UVs and is not an in-game match.

The prototype opens on stripes or the appropriate icon with no Three.js request
or graphics context. Opening a supported material lazily loads the existing
vendored engine and makes a still sphere. Its in-session icon then uses the
same cached image. No per-card WebGL, idle animation, game writes or network
calls outside the loopback fixture. Translucent glass deliberately keeps its icon
and points to model-based inspection instead of inventing a convincing result.

## Run it

From an Atelier checkout containing this study at
`docs/review/material-ball-study`, serve the checkout on loopback:

```sh
python -m http.server 8784 --bind 127.0.0.1
```

Open `http://127.0.0.1:8784/docs/review/material-ball-study/`, then open Woven
copper and Enamel scales. The two previews appear side by side. Select one again
for a cached result, or select glass for the explicit fallback. Use the existing
Atelier Playwright environment and Chromium for the automated checks:

```sh
python docs/review/material-ball-study/verify.py --output /tmp/atelier-material-ball-evidence
```

For standalone review, use `verify.py --repo <atelier checkout> --output <scratch>`.
The verifier launches a temporary loopback server that only exposes the study's
HTML/JS and Atelier's existing vendored Three.js, then saves a screenshot,
two PNGs and machine-readable evidence. Nothing is written to the checkout.

### Observed in headless Chromium with SwiftShader

- No vendor requests or graphics context before opening a material.
- 29,143 of 29,795 jointly opaque pixels differed by a summed RGB threshold
  greater than 24 despite identical swatches. Both fixtures own their own
  albedo, normal and packed material maps; this is not a single-map ablation.
- Two renders used one graphics context. Reopening the first added no render.
  Opening A then B before A settled could not paint A over B.
- Forced WebGL failure preserved the stripes. Unsupported translucency never
  tried to render. No external resource requests were made.
- One software-rendered run took about 2.95 s cold and 0.31 s warm to generate
  maps, render and encode a 224×224 PNG, after module imports; the two PNGs
  were about 71 and 65 kB. These are fixture observations, not an app/browser
  latency budget, native WebView2 timing or evidence of stock rendering speed.
  Cold work is large enough not to put it on the Library's critical path.

## How this maps to real Atelier

- The current [Library item and Mod tray thumbnail path](../../../gui/app.js)
  calls `materialThumbnail` using `/api/assembly_thumbnail` with Colour ID and
  palette options. Saved bands are a fallback, not the entire current preview
  experience. The [materials design rules](../../DESIGN_SYSTEM.md#material-and-export-workflows)
  require exact mask ownership and consistent card and Mod tray imagery.
- The [existing material editor](../../../atelier/web/routes_editors.py) reads
  parameters and custom assignments for the exact material path. The
  [Model Studio resolver](../../../atelier/web/routes_viewport.py) binds role,
  authoritative slot and source version, including inheritance and project
  custom textures; [its shader helpers](../../../gui/viewport-materials.js)
  handle packed normals, colour-space and geometry-/effect-specific cases.
  A production prototype should reuse their read-only binding, not guess roles
  from filenames or treat a Colour ID mask as base colour.
- The repository's [MCP fixture](../../../tests/fixtures/mcp/README.md) is also
  synthetic and its parameter material does not constitute a known matched stock
  texture-backed surface. Success here is feasibility. An authorised stock
  validation should start with one known, simple opaque material at an exact
  mounted path/form, with verified original and saved texture-slot provenance;
  compare against the same material on its actual mesh in Model Studio and
  label any difference. In-game parity needs separate evidence.

## Recommendation

1. **Try open-first on a few supported opaque materials.** Keep the editor's
   names, values and actions visible and usable while an optional static image
   arrives. Verify that decode/render work does not block input in packaged
   Windows WebView2. Measure time to editable controls separately from time to
   ball. If a preview takes too long or fails, keep the truthful fallback and
   let the user retry deliberately.
2. **Only show a cached raster on individual material file cards**, not on the
   parent **Materials** folder. A folder may contain several unrelated
   surfaces; its emblem identifies what it contains without suggesting one
   material represents the group. Keep Colour ID as the truthful diagnostic
   view, and keep the current equivalent preview on the matching Mod tray item.
   Do not scan or render all cards on folder open or while scrolling.
3. **Treat cache identity as correctness.** Key it by game/index version, exact
   material path and form, original/project/saved revision, resolved inherited
   and custom map revisions and blend/shader profile, and preview rig/version
   and sizes. Batch only known cache hits for visible cards, cap memory/locally
   stored bytes, and do not share project-edited results across projects.
   Cancel or ignore older work on selection, navigation, source revision and
   project changes. Any production renderer needs explicit context and resource
   disposal. Preserve a fixed-size plate, focus and layout; no spin by default.
4. **Gate by material capability before attempting a render.** Opaque mapped
   surfaces can use the generic sphere; a shader using a mesh UV atlas,
   coordinates in world space or tied to the mesh may be better shown on the
   original model. Simple proven unlit surfaces must remain unlit, not
   glossy PBR. Masked surfaces need a proven coverage texture/channel and clip
   threshold; otherwise keep the existing mask preview. For translucency,
   layered refraction, special effects, animated flipbooks and unknown or
   missing role mappings, use the existing icon, stripes or Colour ID and
   any available mesh-based preview. Do not imply that a guessed shader is the
   material. Only the opaque and translucent-fallback fixture paths were
   exercised here.
