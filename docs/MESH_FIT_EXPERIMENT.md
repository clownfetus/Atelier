# Mesh replacement weight-fit experiment

The normal importer is unchanged. This draft tests a narrow weight-transfer
fallback for **unweighted vertices with an unambiguous stock material slot**.
If the global nearest triangle is on a different part, try the matching part
only when its triangle is also close and its normal agrees. Leave existing
weights, slot assignment, retained parts, UVs, colours and morph projection
alone. The private Blender argument enables the experiment only in the fixture;
there is no setting or release dependency.

## Results

Real Blender 5.1.2, synthetic two-part donor through the replacement script:
all four imported vertices were incorrectly attached to the neighbouring hip
with the old path. All four follow the sleeve bone with the candidate. A Blender
armature pose verifies displacement, not just group names. Authored weights,
unknown slot, distant geometry and retained original parts behave as before.

The following hold-outs use sections of locally extracted stock GLBs. For each
sample the original weights were withheld and the geometry was lifted along its
normals by up to 45 mm. Values are p95 pose-position error against those known
weights, using deterministic artificial bone movements, not a Rivals animation.
The known slot is supplied to the guarded method because this test asks whether
that evidence is useful, not whether arbitrary donor slots can be identified.

| Hold-out | Global nearest | Reference inpaint | Guarded same-section |
| --- | ---: | ---: | ---: |
| Psylocke equip | 128.1 mm | 101.8 mm | 28.5 mm |
| Doctor Strange equip | 23.5 mm | 53.5 mm | 22.1 mm |
| Magik hair | 130.6 mm | 127.6 mm | 123.9 mm |

An independent basic harmonic solve also worsened the Doctor Strange example
(71.5 mm); an unanchored synthetic island stayed flagged. These are not approval
to turn inpainting on generally. The guarded result is promising but does not
establish a success rate for real donor imports or in-game cooked replacements,
and does not diagnose the Emma report.

## Reproduce

Run the Blender fixture from the checkout (no game files needed):

    blender -b --factory-startup -t 2 --python-exit-code 1 --python tests/blender_section_fit.py

For the numerical benchmark, use NumPy, SciPy and the MIT [weightxfer reference
checkout](https://github.com/memgrafter/weightxfer/tree/f04113550b45727fffe06922cf07e449e757cd48)
on PYTHONPATH. The reference checkout supplies the exact closest-triangle
queries. The benchmark otherwise uses an independent mesh harmonic solve.
For the optional exact upstream inpainting comparison, install robust-laplacian
in an isolated compatible Python environment (verified on Windows Python 3.12;
no compatible Windows Python 3.15 wheel was found). These tools are not bundled.

    python scripts/benchmark_mesh_fit.py
    python scripts/benchmark_mesh_fit.py --glb <stock.glb> <material-fragment> --reference-inpaint --output <report.json>

The documented slots are Psylocke 1048001 Lobby Equip_03, Doctor Strange
1018001 Equip_02, and Magik 1029100 Hair_03. Only local source GLBs are read;
the script writes aggregate metrics and hashes, not game data.
