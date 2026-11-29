# KTX2 loader sources

These files are unmodified copies of the [Three.js r185 KTX2 loader and its
imports](https://github.com/mrdoob/three.js/tree/r185/examples/jsm), using the
same Three.js release as Atelier's renderer.

| Source in `examples/jsm` | SHA-256 of the upstream file |
| --- | --- |
| `loaders/KTX2Loader.js` | `3a3233ce3409443076d3414b78832e1405fcfac5ecb34d367365fd0781127d6c` |
| `libs/ktx-parse.module.js` | `f40c491f6c44dde511268121f778a0050e73b1a15fd844c1ae2c78c73213eafc` |
| `libs/zstddec.module.js` | `5cbf818e842628a4464e748594a6deae18ceddda3c2f541e7b3a0ff5fc7611e2` |
| `math/ColorSpaces.js` | `cc35c01c793cd17ccded7bc8142abffd3ce0d60dd6de8d5d216983bd05aee262` |
| `utils/WorkerPool.js` | `5ac7095fd566bc9ae48376055fd66edf27cb9ebbf9e1269dc206bfd4933ae9eb` |

[Three.js MIT](../../LICENSE), [ktx-parse 1.1 MIT](ktx-parse.LICENSE) and
[zstddec MIT and Zstandard BSD 3-Clause](zstddec.LICENSE) accompany the code.
The parser entered the Three.js build in
[c06699e](https://github.com/mrdoob/three.js/commit/c06699ee2549ba0bc73f9007f985f8ac742cecc9).
The Zstandard port is the snapshot shipped in Three.js and includes its
embedded decompressor. The license text is from its
[August 2022 source](https://github.com/donmccurdy/zstddec-wasm/blob/9b7a12f5540b8e68cb2522e5b0ff1071c5904861/LICENSE).

Showcase supplies KTX2 containers holding unchanged BC blocks, so the loader's
Basis-transcoding and Zstandard paths are unused for this preview.
