# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Pure-Python reader for UE5 IoStore containers (.utoc/.ucas).

Two pieces of this are native and therefore platform-specific: Oodle decompression and AES-256-ECB
decryption. Both are loaded IN-PROCESS via ctypes, so unlike the .exe tools in Tools/ they cannot
be run under Wine — a Linux Python process cannot load a Windows DLL. Each therefore has a backend
per platform, chosen once at first use:

  Oodle   Windows: Tools/AtelierNative/oo2core_9_win64.dll.
          Linux:   a real liboo2corelinux64.so if one is present (ATELIER_OODLE or Tools/),
                   else Tools/libooz.so — powzix/ooz, an open-source decoder for the
                   Kraken/Mermaid/Selkie/Leviathan codecs UE5 containers use. Decode-only,
                   which is all this module needs.
                   Build it with scripts/toolchain.py build --only libooz.
  AES     Windows: CNG (bcrypt).
          Linux:   the `cryptography` package.

Both loads are lazy so that a missing codec surfaces as a decode error rather than an import
failure that takes the whole app down — the asset index only needs AES, so browsing still works.
"""
from collections.abc import Sequence
import struct, ctypes, os, sys

IS_WINDOWS = os.name == "nt"

_TOOLS = os.environ.get("MR_TOOLS") or os.path.join(os.path.dirname(__file__), "Tools")
AES_KEY = b""
if os.path.exists(AES_PATH := os.path.join(_TOOLS, "AES_KEY.txt")):
    with open(AES_PATH) as AES_FILE: AES_KEY = bytes.fromhex(AES_FILE.read().strip())

# --- Oodle ---------------------------------------------------------------------------------
_oodle_fn = None

def _load_oodle():
    """Returns f(comp: bytes, raw_len: int) -> bytes."""
    if IS_WINDOWS:
        # AtelierNative/ is where the installer ships oo2core_9_win64.dll. Older layouts
        # (shaders/, AtelierMesh/, retoc-rivals-cli/) stay as fallbacks for older installs.
        cands = [os.path.join(_TOOLS, *rel, "oo2core_9_win64.dll")
                 for rel in (("AtelierNative",), (), ("shaders",), ("AtelierMesh",), ("retoc-rivals-cli",))]
        dll = next((c for c in cands if os.path.exists(c)), None)
        if not dll:
            raise RuntimeError("No Oodle DLL (oo2core_9_win64.dll) in " + os.path.join(_TOOLS, "AtelierNative")
                               + " -- reinstall Atelier to restore the bundled tools.")
        oo = ctypes.WinDLL(os.path.abspath(dll))
        oo.OodleLZ_Decompress.restype = ctypes.c_int64
        def _decomp(comp, raw_len):
            out = ctypes.create_string_buffer(raw_len)
            n = oo.OodleLZ_Decompress(comp, ctypes.c_int64(len(comp)), out, ctypes.c_int64(raw_len),
                                      1, 0, 0, None, 0, None, None, None, 0, 0)
            if n != raw_len: raise RuntimeError(f"oodle decompress {n} != {raw_len}")
            return out.raw
        return _decomp

    # A real Oodle build, if the user supplied one, keeps us bit-identical to Windows.
    for cand in (os.environ.get("ATELIER_OODLE"),
                 os.path.join(_TOOLS, "liboo2corelinux64.so.9"),
                 os.path.join(_TOOLS, "liboo2corelinux64.so")):
        if cand and os.path.exists(cand):
            oo = ctypes.CDLL(os.path.abspath(cand))
            oo.OodleLZ_Decompress.restype = ctypes.c_int64
            def _decomp(comp, raw_len):
                out = ctypes.create_string_buffer(raw_len)
                n = oo.OodleLZ_Decompress(comp, ctypes.c_int64(len(comp)), out, ctypes.c_int64(raw_len),
                                          1, 0, 0, None, 0, None, None, None, 0, 0)
                if n != raw_len: raise RuntimeError(f"oodle decompress {n} != {raw_len}")
                return out.raw
            return _decomp

    ooz_path = os.path.join(_TOOLS, "libooz.so")
    if not os.path.exists(ooz_path):
        raise RuntimeError(
            f"No Oodle decoder for Linux at {ooz_path}. Build it with scripts/toolchain.py build --only libooz, or "
            f"point ATELIER_OODLE at a liboo2corelinux64.so.")
    ooz = ctypes.CDLL(ooz_path)
    ooz.OozDecompress.restype  = ctypes.c_int64
    ooz.OozDecompress.argtypes = [ctypes.c_char_p, ctypes.c_int64, ctypes.c_char_p, ctypes.c_int64]
    def _decomp(comp, raw_len):
        out = ctypes.create_string_buffer(raw_len)
        n = ooz.OozDecompress(comp, len(comp), out, raw_len)
        if n != raw_len: raise RuntimeError(f"oodle decompress {n} != {raw_len}")
        return out.raw
    return _decomp

def oodle_decompress(comp, raw_len):
    global _oodle_fn
    if _oodle_fn is None:
        _oodle_fn = _load_oodle()
    return _oodle_fn(comp, raw_len)

# --- AES-256-ECB ---------------------------------------------------------------------------
# Reads the module-level AES_KEY on every call, never caching a cipher: routes.py rewrites
# AES_KEY in place when the user sets or clears the key in Setup.
_aes_fn = None

def _load_aes():
    """Returns f(data: bytes, key: bytes | None) -> bytes (decrypt; key defaults to AES_KEY)."""
    if IS_WINDOWS:
        import threading
        import weakref

        _bcrypt = ctypes.windll.bcrypt
        _tls = threading.local()

        def close_handles(provider, key_handle):
            try:
                _bcrypt.BCryptDestroyKey(key_handle)
            finally:
                _bcrypt.BCryptCloseAlgorithmProvider(provider, 0)

        class CachedKey:
            def __init__(self, key, provider, handle):
                self.key = key
                self.handle = handle
                # The thread's local storage owns the key. Close it on thread exit
                # or explicitly when the thread starts using different key bytes.
                self.close = weakref.finalize(self, close_handles, provider, handle)
                # A daemon may still be decrypting during interpreter shutdown.
                self.close.atexit = False

        def _get_handle(key):
            cached = getattr(_tls, "cng", None)
            if cached is not None and cached.key == key:
                return cached.handle
            if cached is not None:
                cached.close()
                _tls.cng = None
            hAlg = ctypes.c_void_p()
            st = _bcrypt.BCryptOpenAlgorithmProvider(ctypes.byref(hAlg), ctypes.c_wchar_p("AES"), None, 0)
            if st != 0: raise RuntimeError(f"BCryptOpenAlgorithmProvider status {st:#x}")
            chain = ctypes.create_unicode_buffer("ChainingModeECB")
            st = _bcrypt.BCryptSetProperty(hAlg, ctypes.c_wchar_p("ChainingMode"),
                                           ctypes.cast(chain, ctypes.c_void_p), (len(chain.value)+1)*2, 0)
            if st != 0:
                _bcrypt.BCryptCloseAlgorithmProvider(hAlg, 0)
                raise RuntimeError(f"BCryptSetProperty status {st:#x}")
            hKey = ctypes.c_void_p()
            st = _bcrypt.BCryptGenerateSymmetricKey(hAlg, ctypes.byref(hKey), None, 0, key, len(key), 0)
            if st != 0:
                _bcrypt.BCryptCloseAlgorithmProvider(hAlg, 0)
                raise RuntimeError(f"BCryptGenerateSymmetricKey status {st:#x}")
            _tls.cng = CachedKey(key, hAlg, hKey)
            return hKey

        def _aes_ecb(data, decrypt, key=None):
            key = key or AES_KEY
            if not key:
                raise RuntimeError("AES key not configured")
            hKey = _get_handle(key)
            out = ctypes.create_string_buffer(len(data))
            cb = ctypes.c_ulong(0)
            fn = _bcrypt.BCryptDecrypt if decrypt else _bcrypt.BCryptEncrypt
            st = fn(hKey, data, len(data), None, None, 0, out, len(data), ctypes.byref(cb), 0)
            if st != 0: raise RuntimeError(f"BCrypt status {st:#x}")
            return out.raw[:cb.value]
        return lambda data, key=None: _aes_ecb(data, True, key)

    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError:
        raise RuntimeError("the `cryptography` package is required to read paks on Linux "
                           "(pip install cryptography)")
    def _decrypt(data, key=None):
        key = key or AES_KEY
        if not key:
            raise RuntimeError("AES key not configured")
        d = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
        return d.update(data) + d.finalize()
    return _decrypt

def aes_decrypt(data, key=None):
    global _aes_fn
    if _aes_fn is None:
        _aes_fn = _load_aes()
    return _aes_fn(data, key)

FLAGBITS = {1:"Compressed",2:"Encrypted",4:"Signed",8:"Indexed",16:"OnDemand"}

# Allow multi-million-block game containers, but bound both packed tables and
# their expanded representation (many paths can share a long parent name).
MAX_TOC_BYTES = 256 << 20
MAX_DIRECTORY_BYTES = 64 << 20
MAX_ENTRIES = 1_000_000
MAX_BLOCKS = 6_000_000
MAX_BLOCK_BYTES = 1 << 20
# Shipped map packages contain individual chunks of up to 429 MiB.
MAX_CHUNK_BYTES = 512 << 20
MAX_NAME_BYTES = 8192
MAX_DIRECTORY_DEPTH = 128
MAX_PATH_CHARS = 4096
MAX_TOTAL_PATH_CHARS = 128 << 20

class _TocRows(Sequence):
    """Fixed-width rows. Keep one byte string until a caller needs a record.

    A game container can have millions of blocks. Listing its directory does
    not need any of their offsets and a mesh normally reads only a few.
    """
    def __init__(self, buf, start, count, size, decode=None):
        self._rows = buf[start:start + count * size]
        self._count = count
        self._size = size
        self._decode = decode

    def __len__(self):
        return self._count

    def __getitem__(self, key):
        if isinstance(key, slice):
            return [self[i] for i in range(*key.indices(self._count))]
        if key < 0:
            key += self._count
        if not 0 <= key < self._count:
            raise IndexError('IoStore table index out of range')
        start = key * self._size
        row = self._rows[start:start + self._size]
        return self._decode(row) if self._decode else row


def _offset_length(row):
    return int.from_bytes(row[:5], 'big'), int.from_bytes(row[5:10], 'big')


def _block(row):
    return [int.from_bytes(row[:5], 'little'), int.from_bytes(row[5:8], 'little'),
            int.from_bytes(row[8:11], 'little'), row[11]]


class Toc:
    pass


def parse_toc(path):
    with open(path, "rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        if not 144 <= size <= MAX_TOC_BYTES:
            raise ValueError("Invalid IoStore table size.")
        buf = stream.read(size)
        if len(buf) != size:
            raise ValueError("The IoStore table is truncated.")
    if len(buf) < 144 or buf[:16] != b"-==--==--==--==-":
        raise ValueError("Invalid IoStore table header.")
    t = Toc(); t.buf = buf; t.path = path
    t.version = buf[16]
    g = lambda o: struct.unpack_from("<I", buf, o)[0]
    g64 = lambda o: struct.unpack_from("<Q", buf, o)[0]
    b = 20
    t.hdr_size = g(b); t.entry_count = g(b+4); t.cblk_count = g(b+8); t.cblk_entry_size = g(b+12)
    t.cm_name_count = g(b+16); t.cm_name_len = g(b+20); t.cblk_size = g(b+24)
    t.dir_index_size = g(b+28); t.partition_count = g(b+32); t.container_id = g64(b+36)
    t.enc_guid = buf[b+44:b+60]; t.flags = buf[b+60]
    t.phash_seed_count = g(b+64); t.partition_size = g64(b+68); t.chunks_wo_phash = g(b+76)
    t.encrypted = bool(t.flags & 2); t.signed = bool(t.flags & 4); t.indexed = bool(t.flags & 8)
    if (t.hdr_size != 144 or t.cblk_entry_size != 12 or not 0 < t.cblk_size <= MAX_BLOCK_BYTES
            or t.entry_count > MAX_ENTRIES or t.cblk_count > MAX_BLOCKS
            or t.phash_seed_count > MAX_ENTRIES or t.chunks_wo_phash > MAX_ENTRIES
            or t.cm_name_count > 255 or t.cm_name_len > 256 or t.partition_count > 256
            or t.dir_index_size > MAX_DIRECTORY_BYTES):
        raise ValueError("Unsupported IoStore table dimensions.")
    # Bound header-controlled counts before allocating their tables. Installed mod indexes
    # can be damaged or protected, while the game containers were previously the main caller.
    tables_end = (144 + 22*t.entry_count + 4*(t.phash_seed_count + t.chunks_wo_phash)
                  + 12*t.cblk_count + t.cm_name_count*t.cm_name_len)
    if t.signed:
        if tables_end + 4 > len(buf):
            raise ValueError("The IoStore signature header is truncated.")
        signature_size = struct.unpack_from("<I", buf, tables_end)[0]
        tables_end += 4 + 2 * signature_size + 20 * t.cblk_count
    meta_size = 24 if t.version >= 8 else 33
    if (tables_end + t.dir_index_size + meta_size*t.entry_count > len(buf)
            or (t.cm_name_count and not t.cm_name_len)):
        raise ValueError("The IoStore table is truncated.")
    p = 144
    t.off_chunkids = p
    t.chunk_ids = _TocRows(buf, p, t.entry_count, 12)
    p += 12*t.entry_count
    t.off_offlen = p
    t.offlen = _TocRows(buf, p, t.entry_count, 10, _offset_length)
    p += 10*t.entry_count
    if t.phash_seed_count: p += 4*t.phash_seed_count
    if t.chunks_wo_phash: p += 4*t.chunks_wo_phash
    t.off_blocks = p
    t.blocks = _TocRows(buf, p, t.cblk_count, 12, _block)
    p += 12*t.cblk_count
    t.off_methods = p
    t.methods = [buf[p+i*t.cm_name_len:p+i*t.cm_name_len+t.cm_name_len].split(b"\x00")[0].decode("latin1")
                 for i in range(t.cm_name_count)]
    t.off_dirindex = tables_end
    p = tables_end + t.dir_index_size
    t.off_meta = p
    t.meta = _TocRows(buf, p, t.entry_count, meta_size)
    t.flagstr = ",".join(v for bit,v in FLAGBITS.items() if t.flags & bit) or "None"
    return t

def _partition_ucas_path(ucas_path, part):
    if not part:
        return ucas_path
    stem, ext = os.path.splitext(ucas_path)
    return f"{stem}_s{part}{ext}"


def read_chunk(t, ucas_path, idx):
    """Decode chunk idx -> raw uncompressed bytes (handles partitions, AES, oodle)."""
    return _read_chunk(t, ucas_path, idx, None)


def read_chunk_tail(t, ucas_path, idx, tail_bytes):
    """Decode only blocks containing the requested trailing mip."""
    return _read_chunk(t, ucas_path, idx, tail_bytes)


def _read_chunk(t, ucas_path, idx, tail_bytes):
    if not 0 <= idx < len(t.offlen):
        raise ValueError("Invalid IoStore chunk index.")
    off, length = t.offlen[idx]
    if length > MAX_CHUNK_BYTES or off % t.cblk_size:
        raise ValueError("Unsupported IoStore chunk extent.")
    want = length if tail_bytes is None else min(length, tail_bytes)
    if want <= 0:
        return b""
    first, skip = divmod(off + length - want, t.cblk_size)
    end = (off + length + t.cblk_size - 1) // t.cblk_size
    if end > len(t.blocks) or end - first > 65536:
        raise ValueError("Invalid IoStore chunk block range.")
    out = bytearray()
    handles = {}
    try:
        for bi in range(first, end):
            bo, cs, us, mi = t.blocks[bi]
            needed = min(t.cblk_size, off + length - bi * t.cblk_size)
            if (not needed <= us <= t.cblk_size or not 0 < cs <= t.cblk_size
                    or mi > len(t.methods) or (not mi and cs != us)):
                raise ValueError("Invalid IoStore compression block.")
            part, local = divmod(bo, t.partition_size) if t.partition_size else (0, bo)
            if part >= max(1, t.partition_count):
                raise ValueError("Invalid IoStore partition.")
            if part not in handles:
                handles[part] = open(_partition_ucas_path(ucas_path, part), "rb")
            f = handles[part]
            f.seek(local)
            aligned = (cs + 15) & ~15 if t.encrypted else cs
            data = f.read(aligned)
            if len(data) != aligned:
                raise ValueError("The IoStore block is truncated.")
            if t.encrypted:
                data = aes_decrypt(data)[:cs]
            if mi:
                if t.methods[mi-1].lower() != "oodle":
                    raise ValueError("Unsupported IoStore compression method.")
                data = oodle_decompress(data, us)
            out.extend(data[skip:needed])
            skip = 0
    finally:
        for f in handles.values():
            f.close()
    return bytes(out)


def parse_dir_index(t):
    """Decode the TOC directory index -> list of (path, toc_entry_index).

    dir_index_size 0 means the container carries no directory index — the Indexed flag is unset.
    global.utoc is the normal case: it holds the shader library and the global name map, not
    assets, and it ships with every install. Returning [] is the truthful answer (it contributes
    no paths). Raising on the zero-length blob made every real install report "global.utoc could
    not be read ... usually a wrong or stale AES key" at launch, and, because a build with
    warnings is deliberately never cached, kept the 546k-asset index from EVER being cached: a
    19-second re-index on every launch instead of a 1-second load.

    Keyed on the size, not the flag: the size is what makes the blob unparseable, and an
    encrypted container read with the WRONG key still reports its flags from the plaintext
    header — so genuine key failures keep surfacing as failures.
    """
    if t.dir_index_size == 0:
        return []
    blob = t.buf[t.off_dirindex:t.off_dirindex + t.dir_index_size]
    if t.encrypted:
        blob = aes_decrypt(blob[:(len(blob) // 16) * 16])
    pos = 0

    def number(fmt="<I"):
        nonlocal pos
        if pos + 4 > len(blob):
            raise ValueError("The IoStore directory index is truncated.")
        value = struct.unpack_from(fmt, blob, pos)[0]
        pos += 4
        return value

    def fstr():
        nonlocal pos
        n = number("<i")
        if n == 0:
            return ""
        unit = 1 if n > 0 else 2
        size = abs(n) * unit
        if size > MAX_NAME_BYTES or pos + size > len(blob):
            raise ValueError("Invalid IoStore directory name length.")
        start = pos
        pos += size
        if blob[pos-unit:pos] != bytes(unit):
            raise ValueError("Unterminated IoStore directory name.")
        return blob[start:pos-unit].decode("latin1" if n > 0 else "utf-16-le")

    def count(width, maximum):
        total = number()
        if total > maximum or total * width > len(blob) - pos:
            raise ValueError("Invalid IoStore directory table size.")
        return total

    # Keep directory and file rows packed. A malicious count must not reserve
    # millions of Python tuples before we even know that the links are valid.
    mount = fstr().rstrip("/")
    ndirs = count(16, MAX_ENTRIES)
    dirs = pos
    pos += 16 * ndirs
    nfiles = count(12, MAX_ENTRIES)
    files = pos
    pos += 12 * nfiles
    strings = [fstr() for _ in range(count(4, 2 * MAX_ENTRIES))]
    inv = 0xFFFFFFFF
    out = []
    seen_dirs, seen_files = bytearray(ndirs), bytearray(nfiles)
    total_chars = 0

    def child_path(prefix, index):
        nonlocal total_chars
        if index >= len(strings):
            raise ValueError("Invalid IoStore name index.")
        path = prefix + "/" + strings[index]
        total_chars += len(path)
        if len(path) > MAX_PATH_CHARS or total_chars > MAX_TOTAL_PATH_CHARS:
            raise ValueError("The IoStore directory paths are too long.")
        return path

    def walk(di, prefix, depth):
        if depth > MAX_DIRECTORY_DEPTH or di >= ndirs or seen_dirs[di]:
            raise ValueError("Invalid or repeated IoStore directory link.")
        seen_dirs[di] = 1
        name, child, sibling, file = struct.unpack_from("<4I", blob, dirs + 16 * di)
        path = prefix if name == inv else child_path(prefix, name)
        while file != inv:
            if file >= nfiles or seen_files[file]:
                raise ValueError("Invalid or repeated IoStore file link.")
            seen_files[file] = 1
            fn, file, entry = struct.unpack_from("<3I", blob, files + 12 * file)
            if entry >= t.entry_count:
                raise ValueError("Invalid IoStore directory entry index.")
            out.append((child_path(path, fn), entry))
        while child != inv:
            child = walk(child, path, depth + 1)
        return sibling

    try:
        if ndirs and walk(0, mount, 0) != inv:
            raise ValueError("Invalid IoStore root directory.")
        return out
    finally:
        # The recursive closure otherwise retains the whole TOC, directory
        # and paths until cyclic collection, even after a failed review.
        del walk
