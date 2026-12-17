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
                   Build it with packaging/linux/build_ooz.sh.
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
            f"No Oodle decoder for Linux at {ooz_path}. Build it with linux/build_ooz.sh, or "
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
        buf = stream.read()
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
    # Bound header-controlled counts before allocating their tables. Installed mod indexes
    # can be damaged or protected, while the game containers were previously the main caller.
    tables_end = (144 + 22*t.entry_count + 4*(t.phash_seed_count + t.chunks_wo_phash)
                  + 12*t.cblk_count + t.cm_name_count*t.cm_name_len)
    if tables_end + t.dir_index_size > len(buf) or (t.cm_name_count and not t.cm_name_len):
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
    p += t.cm_name_count*t.cm_name_len
    if t.signed:
        if p + 4 > len(buf):
            raise ValueError("The IoStore signature header is truncated.")
        hs = struct.unpack_from("<I", buf, p)[0]; p += 4
        p += hs  # toc signature
        p += hs  # block signature
        p += 20*t.cblk_count  # per-block sha1
    if p + t.dir_index_size > len(buf):
        raise ValueError("The IoStore directory index is truncated.")
    t.off_dirindex = p; p += t.dir_index_size
    t.off_meta = p
    t.meta = _TocRows(buf, p, t.entry_count, 33)
    t.flagstr = ",".join(v for bit,v in FLAGBITS.items() if t.flags & bit) or "None"
    return t

def _partition_ucas_path(ucas_path, part):
    if not part:
        return ucas_path
    stem, ext = os.path.splitext(ucas_path)
    return f"{stem}_s{part}{ext}"


def read_chunk(t, ucas_path, idx):
    """Decode chunk idx -> raw uncompressed bytes (handles partitions, AES, oodle)."""
    off, length = t.offlen[idx]
    first = off // t.cblk_size
    nblk = (length + t.cblk_size - 1) // t.cblk_size
    out = bytearray()
    handles = {}
    try:
        for bi in range(first, first+nblk):
            bo, cs, us, mi = t.blocks[bi]
            part = bo // t.partition_size if t.partition_size and t.partition_size != 0xFFFFFFFFFFFFFFFF else 0
            local = bo % t.partition_size if part else bo
            f = handles.get(part)
            if f is None:
                f = handles[part] = open(_partition_ucas_path(ucas_path, part), "rb")
            f.seek(local)
            aligned = (cs + 15) & ~15 if t.encrypted else cs
            data = f.read(aligned)
            if t.encrypted: data = aes_decrypt(data)[:cs]
            method = t.methods[mi-1] if mi > 0 else "None"
            if method == "None":
                out += data[:us]
            else:
                out += oodle_decompress(data, us)
    finally:
        for f in handles.values():
            try: f.close()
            except OSError: pass
    return bytes(out[:length])


def read_chunk_tail(t, ucas_path, idx, tail_bytes):
    """Decode only the trailing `tail_bytes` of chunk idx (avoids decrypting/decompressing
    multi-megabyte .ubulk bodies when only the smallest trailing mip is needed)."""
    off, length = t.offlen[idx]
    if tail_bytes <= 0 or length <= 0:
        return b""
    start_in_chunk = max(0, length - tail_bytes)
    first_blk = (off + start_in_chunk) // t.cblk_size
    last_blk = (off + length - 1) // t.cblk_size
    skip = (off + start_in_chunk) - first_blk * t.cblk_size
    want = length - start_in_chunk
    out = bytearray()
    handles = {}
    try:
        for bi in range(first_blk, last_blk + 1):
            bo, cs, us, mi = t.blocks[bi]
            part = bo // t.partition_size if t.partition_size and t.partition_size != 0xFFFFFFFFFFFFFFFF else 0
            local = bo % t.partition_size if part else bo
            f = handles.get(part)
            if f is None:
                f = handles[part] = open(_partition_ucas_path(ucas_path, part), "rb")
            f.seek(local)
            aligned = (cs + 15) & ~15 if t.encrypted else cs
            data = f.read(aligned)
            if t.encrypted: data = aes_decrypt(data)[:cs]
            method = t.methods[mi-1] if mi > 0 else "None"
            if method == "None":
                out += data[:us]
            else:
                out += oodle_decompress(data, us)
    finally:
        for f in handles.values():
            try: f.close()
            except OSError: pass
    return bytes(out[skip:skip + want])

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
    o = [0]
    def u32():
        v = struct.unpack_from("<I", blob, o[0])[0]; o[0] += 4; return v
    def i32():
        v = struct.unpack_from("<i", blob, o[0])[0]; o[0] += 4; return v
    def fstr():
        n = i32()
        if n == 0: return ""
        size = n if n > 0 else -n * 2
        if o[0] + size > len(blob):
            raise ValueError("The IoStore directory index has a truncated name.")
        if n > 0:
            s = blob[o[0]:o[0] + n - 1].decode("latin1"); o[0] += n; return s
        n = -n; s = blob[o[0]:o[0] + (n - 1) * 2].decode("utf-16-le"); o[0] += n * 2; return s
    mount = fstr()
    dirs = [(u32(), u32(), u32(), u32()) for _ in range(u32())]
    files = [(u32(), u32(), u32()) for _ in range(u32())]
    strings = [fstr() for _ in range(u32())]
    INV = 0xFFFFFFFF
    out = []
    seen_dirs, seen_files = set(), set()
    def walk(di, prefix):
        if di in seen_dirs:
            raise ValueError("The IoStore directory index repeats a directory link.")
        seen_dirs.add(di)
        name, firstchild, _ns, firstfile = dirs[di]
        p = prefix if name == INV else prefix + "/" + strings[name]
        f = firstfile
        while f != INV:
            if f in seen_files:
                raise ValueError("The IoStore directory index repeats a file link.")
            seen_files.add(f)
            fn, nxt, ud = files[f]
            out.append((p + "/" + strings[fn], ud)); f = nxt
        c = firstchild
        while c != INV:
            walk(c, p); c = dirs[c][2]
    if dirs:
        walk(0, mount.rstrip("/"))
    return out
