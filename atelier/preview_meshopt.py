# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Lossless, optional buffer-view compression for Model Studio's HTTP previews."""
from functools import lru_cache
from pathlib import Path
from threading import BoundedSemaphore
import hashlib
import json
import struct

_WASM = Path(__file__).with_name("vendor") / "meshoptimizer" / "encoder.wasm"
_SHA256 = "84305b280972b8f497331d61194fda16de0f9b95b1d2b13a557034f91e973a6c"
_EXTENSION = "EXT_meshopt_compression"
# The scratch implementation doesn't retain copies in memory or on disk.
_MAX_GLB = 32 * 1024 * 1024
_MIN_VIEW = 1024
_ENCODING_SLOTS = BoundedSemaphore(2)


@lru_cache(maxsize=1)
def _encoder():
    import wasmtime
    wasm = _WASM.read_bytes()
    if hashlib.sha256(wasm).hexdigest() != _SHA256:
        raise ValueError("Unrecognised meshoptimizer encoder")
    config = wasmtime.Config()
    config.consume_fuel = True
    config.wasm_gc = False
    config.wasm_exceptions = False
    config.wasm_threads = False
    config.wasm_memory64 = False
    config.wasm_multi_memory = False
    engine = wasmtime.Engine(config)
    module = wasmtime.Module(engine, wasm)
    if module.imports:
        raise ValueError("Preview encoder must not have host imports")
    return engine, module


def _split(source):
    magic, version, total, length, kind = struct.unpack_from("<4sIIII", source)
    start = 20 + length
    if (magic, version, total, kind) != (b"glTF", 2, len(source), 0x4E4F534A) or length % 4:
        raise ValueError("Unsupported GLB header")
    binary_length, binary_kind = struct.unpack_from("<II", source, start)
    if binary_kind != 0x004E4942 or binary_length % 4 or start + 8 + binary_length != total:
        raise ValueError("Not a single-binary-chunk GLB")
    return json.loads(source[20:start]), memoryview(source)[start + 8:]


def _append(dest, data):
    dest.extend(b"\0" * (-len(dest) % 4))
    offset = len(dest)
    dest.extend(data)
    return offset


def _encode_views(source, encode):
    doc, binary = _split(source)
    buffers = doc["buffers"]
    if (len(buffers) != 1 or set(buffers[0]) - {"name", "byteLength"}
            or not 0 <= len(binary) - buffers[0]["byteLength"] <= 3
            or doc.get("extensionsUsed") or doc.get("extensionsRequired") or doc.get("extensions")):
        return None
    views = doc["bufferViews"]
    if not 0 < len(views) <= 2048:
        return None
    # Attributes may be tightly packed or interleaved. Copy everything else
    # verbatim, especially embedded images, indices and their storage layout.
    candidates = set()
    indices = set()
    accessors = doc.get("accessors", [])

    def add_accessor(index, output):
        view = accessors[index].get("bufferView")
        if view is not None:
            output.add(view)

    for mesh in doc.get("meshes", []):
        for primitive in mesh["primitives"]:
            for index in primitive["attributes"].values():
                add_accessor(index, candidates)
            for target in primitive.get("targets", []):
                for index in target.values():
                    add_accessor(index, candidates)
            if "indices" in primitive:
                add_accessor(primitive["indices"], indices)
    for clip in doc.get("animations", []):
        for sampler in clip["samplers"]:
            add_accessor(sampler["input"], candidates)
            add_accessor(sampler["output"], candidates)
    for skin in doc.get("skins", []):
        if "inverseBindMatrices" in skin:
            add_accessor(skin["inverseBindMatrices"], candidates)
    images = {image.get("bufferView") for image in doc.get("images", [])}
    candidates -= indices | images

    payload = bytearray()
    fallback_size = 0
    for number, view in enumerate(views):
        start, size = view.get("byteOffset", 0), view["byteLength"]
        stride = view.get("byteStride", 4)
        if (view["buffer"] != 0 or view.get("extensions")
                or not 0 <= start < start + size <= buffers[0]["byteLength"]
                or len(payload) + size > _MAX_GLB):
            return None
        data = binary[start:start + size]
        eligible = (view.get("target") != 34963 and (view.get("target") == 34962 or number in candidates)
                    and number not in indices and number not in images
                    and _MIN_VIEW <= size and 4 <= stride <= 256 and stride % 4 == size % stride == 0)
        compressed = encode(data, stride) if eligible else None
        if compressed and len(compressed) + 128 < size:
            offset = _append(payload, compressed)
            view.update(buffer=1, byteOffset=start)
            fallback_size = max(fallback_size, start + size)
            view["extensions"] = {_EXTENSION: {"buffer": 0, "byteOffset": offset,
                "byteLength": len(compressed), "byteStride": stride, "count": size // stride,
                "mode": "ATTRIBUTES", "filter": "NONE"}}
        else:
            view["byteOffset"] = _append(payload, data)

    if not fallback_size:
        return None
    doc["buffers"] = [{"byteLength": len(payload)},
                      {"byteLength": fallback_size, "extensions": {_EXTENSION: {"fallback": True}}}]
    doc["extensionsUsed"] = doc["extensionsRequired"] = [_EXTENSION]
    description = json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    description += b" " * (-len(description) % 4)
    payload.extend(b"\0" * (-len(payload) % 4))
    total = 28 + len(description) + len(payload)
    if total >= len(source):
        return None
    return (struct.pack("<4sIIII", b"glTF", 2, total, len(description), 0x4E4F534A) + description
            + struct.pack("<II", len(payload), 0x004E4942) + payload)


def compressed_preview(path):
    """Return a smaller byte-identical view encoding, or signal plain fallback."""
    if not _ENCODING_SLOTS.acquire(blocking=False):
        return None
    try:
        with open(path, "rb") as file:
            source = file.read(_MAX_GLB + 1)
        if len(source) > _MAX_GLB:
            return None
        return _compress(source)
    except Exception:
        # Experimental optimization never replaces the existing preview/error path.
        return None
    finally:
        _ENCODING_SLOTS.release()


def _compress(source):
    import wasmtime
    engine, module = _encoder()
    with wasmtime.Store(engine) as store:
        store.set_limits(memory_size=160 * 1024 * 1024, instances=1, memories=1)
        store.set_fuel(min(2_500_000_000, max(50_000_000, len(source) * 400)))
        exports = wasmtime.Instance(store, module, []).exports(store)
        exports["__wasm_call_ctors"](store)
        allocate = exports["sbrk"]
        heap = exports["memory"]

        def encode(data, stride):
            count = len(data) // stride
            bound = exports["meshopt_encodeVertexBufferBound"](store, count, stride)
            base = allocate(store, bound)
            if base < 0:
                raise ValueError("Preview encoding memory limit")
            try:
                handle = allocate(store, len(data))
                if handle < 0:
                    raise ValueError("Preview encoding memory limit")
                heap.write(store, bytes(data), handle)
                # EXT uses the v0 vertex bitstream. Level 2 mirrors upstream's
                # encodeGltfBuffer; no filters, reordering or quantisation.
                size = exports["meshopt_encodeVertexBufferLevel"](store, base, bound, handle,
                                                                   count, stride, 2, 0)
                return heap.read(store, base, base + size) if 0 < size <= bound else None
            finally:
                allocate(store, base - allocate(store, 0))

        return _encode_views(source, encode)
