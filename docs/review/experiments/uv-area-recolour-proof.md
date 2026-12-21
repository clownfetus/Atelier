# Area recolour preview proof

This trial is available on a source preview with `?uv-area-preview=1`.
Open Model Studio, select a surface with a resolved diffuse texture, then choose
**Pick area on model** below Colour regions. Click the mesh, accept **Preview
linked areas** when offered, and set the swatch. Pick another area to compare two
edits on the same image. Clear or Escape restores the texture. The ordinary
recolour tools are unavailable while the temporary preview is active.

## Scope

The existing viewport picking returns the current posed triangle. Area preview
finds connected UV edges in the matching material section and checks the other
loaded sections sampling that diffuse. Identical footprints at preview
resolution are offered as one linked group, with an explicit opt-in. Partially
shared pixels retain the source colour. The proof uses a capped canvas and
preserves alpha; it does not write, save, export, or change any game file.
Transformed maps, UVs outside one tile and unknown material bindings are not
supported. It does not certify that untouched regions cannot be affected at
game mip boundaries or by a different mesh or LOD.

## Reproduced on Golden Age

Windows: isolated Model Studio backend reading installed S11.0 assets, Edge
Chromium, 1440×1000, light theme, reduced motion. Mesh
`Characters/1022/1022503/Meshes/SK_1022_1022503`, Equip section,
`Characters/1022/1022503/Textures/T_1022503_Equip_D`.

Clicking the boot leather offered two linked UV islands. Accepting recoloured
both boots brown. Clicking the side belt pouch offered a separate linked pair
and accepted a near-black swatch. The red gloves and blue leggings had no
changed pixels in the sampled screenshot patches; the leather and pouch patches
did. The red cuffs and belt buckle are distinct from the two picks. Clear
discarded the previews. No project recolour or game export was made.

- `node --test tests/test_viewport_area_mask.mjs`: topology, independent
  writes, alpha, deliberate linking, partially stacked areas and bounds.
- `python tests/test_area_recolour_browser.py`: independent previews,
  linked-area confirmation, focus, and restoring the original texture.
- Existing Colour regions and UV X-Ray focused browser suites also pass.
- Not a packaged WebView2, WebKit, cross-skin, full-resolution or in-game test.

Next: Shift-click islands into one scoping selection for a single swatch, then
validate full-resolution masks, seams, versioned recipes and restart/export
parity before adding a save action.

## Cross-costume check (8 December)

Same Windows Edge / isolated S11.0 setup and preview-only build. Each pair was
picked by clicking its posed surface in Model Studio. Pixel values were checked
directly against the preview source at the same sampled resolution.

| Costume | Resolved diffuse | Result |
| --- | --- | --- |
| Magik, Amethyst Abyss (1029002) | `Characters/1029/1029002/Texture/10290/T_1029002_10290_Equip_04_D` | Two skirt islands independently previewed; 84,463 and 83,669 pixels changed. Hair 01 separately hit the experimental UV layout safety cap. |
| Storm, Sapphire Storm (1015002) | `Characters/1015/1015002/Textures/T_1015002_Equip_01_D` | The boot pair required linked opt-in. The waist panel stayed separate; 108,251 and 80,925 pixels changed. |
| Gorr, default (1067001) | `Characters/1067/1067001/Texture/T_1067001_Body_02_D` | Left and right legs took independent colours, despite looking alike in the original; 266,420 and 265,600 pixels changed. |

All three produced zero changed preview pixels outside the masks, zero changed
shared pixels and zero alpha changes. Clear preview removed both controls in
each run; no recolour, import or install write was sent. This does not establish
full-resolution seams, hair support, production save/reopen, or in-game results.
