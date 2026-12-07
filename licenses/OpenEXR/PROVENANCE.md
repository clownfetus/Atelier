# OpenEXR Python runtime

Atelier pins the official [OpenEXR 3.5.5 distribution](https://pypi.org/project/OpenEXR/3.5.5/).
[Source tag v3.5.5](https://github.com/AcademySoftwareFoundation/openexr/tree/486e238dd28ba6fed22528005b05f9f15bef0cc0)
supplies the BSD-3-Clause binding and statically compiled companion libraries (see
`pyproject.toml` and `cmake/OpenEXRSetup.cmake`). The notices here accompany the wheel:
Imath is from its [v3.2.3 source](https://github.com/AcademySoftwareFoundation/Imath/tree/5f27ba266d3ea1565e912570c30b5eafc89959f1);
libdeflate, zstd and OpenJPH are the copies under the OpenEXR tag's `external` folder.

Verified CPython 3.15 x86_64 wheel SHA-256:

- Windows (`win_amd64`): `5360134f8cda13ba00361efc1a5f7e76c006384ca05522e01695a425a5c6f920`
- Linux (`manylinux_2_28_x86_64`): `92d11b062f79bad6fa458e8e2d7fa9ba697795881cce505442b0516ff5824ceb`

The Python binding also uses [pybind11 3.1.0](https://github.com/pybind/pybind11/tree/v3.1.0) headers; its BSD-3-Clause notice is included.
