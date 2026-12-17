"""Brand-new textures made from the user's own images, assigned to one material's texture slot.

WHY NOT JUST REPLACE THE GAME TEXTURE. "Replace with Image" overwrites a package that other
materials may sample — a skin's diffuse is often shared by every chroma of that skin — so painting
it changes all of them. A custom texture ships as a NEW package that only the material it was
assigned to references, and the game texture is left exactly as it is.

HOW IT SHIPS. Both halves are built while the material is staged (material.stage_material), so a
custom texture is only ever in a mod together with the material that uses it:

  1. The texture package. The slot's current game texture is the usual template. A slot backed
     by a DXT1 cubemap uses a BC6H template for its new HDR cubemap. For 2D textures, injection
     keeps the slot's pixel format, sRGB, compression settings and texture group. The copy's
     top-level export takes the new asset name and it is staged at the new
     package path. The cooked package name comes from that staging path (create_mod_iostore), as for
     every other staged asset; the export name is what the material's import resolves against.
     The rename is a to_json -> mutate -> from_json pass over the injected asset that keeps the
     injected .ubulk/.uptnl, the same pass texture.set_texture_group uses for the texture group,
     and the result must decode to exactly the pixels the injected package does (_verify_rename).
  2. The material. Two imports are appended — a Package import naming the new package and a
     texture import whose outer is that package, both cloned from the slot's current pair exactly
     as meshgraft does for mesh material slots — and the slot's TextureParameterValue is pointed at
     the new texture import.

WHERE IT LIVES. Images are stored content-addressed in <project>/.atelier/custom_textures/: inside
.atelier so the edit-list walker never mistakes one for a texture edit, and inside the project so
duplicating, renaming and exporting a project carry them along. The slot assignments are the
material's `custom_textures` asset option (project_meta), so deleting or reverting the material
drops them; unreferenced images are pruned the next time an assignment changes.

WHERE THE NEW PACKAGE GOES. Defaults to /Game/Marvel/Atelier/Custom/<key>/<T_name>, where <key>
hashes the material and slot. Users may choose a folder in /Game/Marvel/ and asset name. Explicit
locations are validated against the game, project assets and other slot assignments on save and
export. Each slot has its own texture package.
"""
import hashlib
import base64
import io
import json
import os
import re
import shutil
import struct
import sys
import threading
from pathlib import Path

from atelier import project_meta
from atelier.config import USMAP, get_import_root
from atelier.storage import project_transaction
from atelier.tools import uat
from atelier.unreal_names import is_windows_device_name

GAME_PREFIX = "/Game/Marvel/"
CUSTOM_ROOT = "Atelier/Custom"
_OPT = "custom_textures"
_STORE = os.path.join(".atelier", "custom_textures")
_FILE_RE = re.compile(r"^[0-9a-f]{20}\.png$")
_HDR_FILE_RE = re.compile(r"^[0-9a-f]{20}\.dds$")
_NAME_RE = re.compile(r"[A-Za-z0-9_]{1,62}")
_DXT1_HDR_TEMPLATE = 'Environment/Common/LightingRes/X20_Hdri/T_Lighthdr_004'
MIN_SIDE, MAX_SIDE = 4, 8192
_lock = threading.Lock()


# ── names and paths ──────────────────────────────────────────────────────────────

def texture_name(filename):
    """A UE-safe asset name from the user's file name: 'my paint v3.png' -> 'T_my_paint_v3'.

    The name is what modders see in FModel/UAssetGUI, so it keeps the user's words; anything that is
    not a letter, digit or underscore becomes '_' because it ends up in an FName and a package path.
    """
    stem = os.path.splitext(os.path.basename((filename or "").replace("\\", "/")))[0]
    stem = re.sub(r"[^A-Za-z0-9_]+", "_", stem).strip("_")
    stem = re.sub(r"_+", "_", stem)[:48].strip("_") or "Custom"
    return 'T_' + stem[2:] if stem[:2].upper() == "T_" and len(stem) > 2 else "T_" + stem


def package_game_rel(material_game_rel, slot, name, folder=None):
    """Storage-relative path of the new texture package (see the module docstring)."""
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        raise ValueError('Enter a texture name using letters, numbers and underscores (up to 62 characters).')
    if is_windows_device_name(name):
        raise ValueError('Choose a texture name that can be saved on Windows.')
    key = hashlib.sha1(f"{material_game_rel}|{slot}".encode("utf-8")).hexdigest()[:10]
    if folder is None:
        folder = f"{CUSTOM_ROOT}/{key}"
    else:
        from atelier.added_assets import folder_path
        folder = folder_path(folder)
        if len(folder) > 160 or any(len(part) > 64 for part in folder.split('/')):
            raise ValueError('Choose a shorter game folder (up to 160 characters, 64 per folder name).')
    return f"{folder}/{name}" if folder else name


def _name(value):
    if not isinstance(value, str):
        raise ValueError('Enter a texture name.')
    return value.strip()


def _available(material_game_rel, slot, name, folder, project_dir):
    """Case-insensitive package identity, checked before metadata or staged files change."""
    target = package_game_rel(material_game_rel, slot, name, folder)
    if folder is not None:
        from atelier import config
        from atelier.added_assets import _available as asset_available
        with config.project_context(project_dir):
            asset_available(target)
    # Windows and Unreal treat package identity without case. Do the same on Linux, including
    # ordinary edited assets that have no .asset.json record for added_assets to discover.
    extensions = ('.mesh.json', '.asset.json', '.png', '.dds', '.json', '.blend', '.uasset', '.uexp', '.ubulk', '.uptnl')
    for directory, dirs, files in os.walk(project_dir):
        dirs[:] = [d for d in dirs if d not in ('.atelier', '.atelier-trash')]
        for filename in files:
            relative = os.path.relpath(os.path.join(directory, filename), project_dir).replace('\\', '/')
            for extension in extensions:
                if relative.lower().endswith(extension) and relative[:-len(extension)].casefold() == target.casefold():
                    raise ValueError('An asset already exists in this project at this location. Choose another name or folder.')
    check_slot_collision(target, project_dir, excluding=(material_game_rel, slot))
    return target


def check_slot_collision(target, project_dir, *, excluding=None):
    """Reject a package path already used by a custom material texture slot."""
    for material, opts in project_meta.get_asset_opts(project_dir).items():
        if not isinstance(opts, dict) or not opts.get(_OPT):
            continue
        for slot, rec in assignments(material, project_dir).items():
            if (material, slot) == excluding:
                continue
            other = package_game_rel(material, slot, rec['name'], rec.get('folder'))
            if target.casefold() == other.casefold():
                raise ValueError('Another material texture slot already uses this name and folder. Choose another location.')


def store_dir(project_dir=None):
    return os.path.join(project_dir or get_import_root(), _STORE)


# ── assignments ──────────────────────────────────────────────────────────────────

def assignments(material_game_rel, project_dir=None):
    """{slot: record} stored for one material, with anything malformed dropped.

    The records come from the project's own JSON, but a project can arrive as a zip from someone
    else, so a file name is only ever accepted in the content-addressed form this module writes."""
    raw = project_meta.get_asset_opts(project_dir or get_import_root(), material_game_rel).get(_OPT)
    out = {}
    for slot, rec in (raw or {}).items() if isinstance(raw, dict) else ():
        if (isinstance(slot, str) and slot and isinstance(rec, dict)
                and _FILE_RE.fullmatch(str(rec.get("file", "")))):
            if rec.get('hdr_file') and (not _HDR_FILE_RE.fullmatch(str(rec['hdr_file'])) or rec.get('texture_class') != 'TextureCube'):
                continue
            try:
                package_game_rel(material_game_rel, slot, rec.get('name'), rec.get('folder'))
            except ValueError:
                continue
            out[slot] = dict(rec)
    return out


def public(material_game_rel, project_dir=None):
    """What the editor shows for each custom slot."""
    result = {}
    for slot, rec in assignments(material_game_rel, project_dir).items():
        path = package_game_rel(material_game_rel, slot, rec['name'], rec.get('folder'))
        result[slot] = {"name": rec["name"], "file": rec["file"], "source": rec.get("source") or "",
                        "size": rec.get("size") or [], "template": rec.get("template") or "",
                        "folder": path.rsplit('/', 1)[0] if '/' in path else '', "game_rel": path}
        if rec.get('hdr_file'):
            result[slot].update(texture_class='TextureCube', hdr=True, faces=6)
    return result


def image_path(material_game_rel, slot, project_dir=None):
    rec = assignments(material_game_rel, project_dir).get(slot)
    return os.path.join(store_dir(project_dir), rec["file"]) if rec else None


def _write(project_dir, material_game_rel, slots):
    project_meta.set_asset_opts(project_dir, material_game_rel, {_OPT: slots or None})


def stored_images(options):
    """Names of validated image blobs owned by this collection of asset options."""
    used = set()
    for opts in options:
        slots = opts.get(_OPT) if isinstance(opts, dict) else None
        for rec in slots.values() if isinstance(slots, dict) else ():
            if isinstance(rec, dict):
                for key, pattern in (('file', _FILE_RE), ('hdr_file', _HDR_FILE_RE)):
                    name = rec.get(key)
                    if isinstance(name, str) and pattern.fullmatch(name):
                        used.add(name)
    return used


@project_transaction()
def prune(project_dir=None):
    """Delete images unreferenced by both current and recoverable materials."""
    from atelier import project_trash
    project_dir = project_dir or get_import_root()
    folder = store_dir(project_dir)
    if not os.path.isdir(folder):
        return 0
    used = stored_images(project_meta.get_asset_opts(project_dir).values())
    used.update(stored_images(project_trash.retained_options(project_dir)))
    removed = 0
    for name in os.listdir(folder):
        if (_FILE_RE.fullmatch(name) or _HDR_FILE_RE.fullmatch(name)) and name not in used:
            try:
                os.remove(os.path.join(folder, name))
                removed += 1
            except OSError:
                pass
    return removed


def _normalized_png(data):
    """(png bytes, (w, h)) for an uploaded image, or ValueError saying what is wrong with it.

    Sides must be powers of two: the game streams textures as a mip chain, and the encoder builds
    that chain by halving, so a 1000x1000 image has no valid chain to ship."""
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            img = im.convert("RGBA")
    except Image.DecompressionBombError:
        raise ValueError(f"That image is far too large; each side can be at most {MAX_SIDE} pixels.")
    except (UnidentifiedImageError, OSError) as e:
        raise ValueError(f"That file is not an image Atelier can read ({e.__class__.__name__}).")
    w, h = img.size
    for side in (w, h):
        if side < MIN_SIDE or side > MAX_SIDE or side & (side - 1):
            raise ValueError(f"The image is {w}×{h}. Each side must be a power of two between "
                             f"{MIN_SIDE} and {MAX_SIDE} (for example 1024 or 2048) so the game "
                             f"can build its mip chain.")
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue(), (w, h)


def _hdr_slot_template(base, scratch):
    """Resolve a cooked HDR template for both assignment and export of a material slot."""
    from atelier.handlers import hdr_texture

    doc = hdr_texture.document(base, scratch)
    if (hdr_texture.texture_class(doc) == 'TextureCube' and
            (doc['Exports'][0].get('PlatformData') or {}).get('PixelFormat') == 'PF_DXT1'):
        from atelier.handlers.texture import ensure_work_base

        base = ensure_work_base(_DXT1_HDR_TEMPLATE)
        if not base:
            raise ValueError('The game’s BC6H template for DXT1 cubemap slots could not be extracted.')
        doc = hdr_texture.document(base, scratch / 'bc6h')
    original, _, _ = hdr_texture.read_cooked(doc, base)
    return base, doc, original


def assign(material_game_rel, slot, filename, data, template_game_rel, project_dir=None, *, name=None, folder=None, texture_class=None):
    """Store the user's image and assign it to one slot of one material. Returns public()."""
    project_dir = project_dir or get_import_root()
    hdr_data = None
    is_hdr = Path(filename).suffix.lower() in ('.hdr', '.exr') or (data[:4] == b'DDS ' and len(data) >= 128
                                                       and int.from_bytes(data[112:116], 'little') & 0x200)
    if texture_class == 'TextureCube' and not is_hdr:
        raise ValueError('TextureCube slots need an HDR image: .hdr, .exr panorama or six-face DDS.')
    if is_hdr:
        if texture_class == 'Texture2D':
            raise ValueError('Use a TextureCube slot for a six-face HDR cubemap.')
        from atelier.handlers import hdr_texture
        from atelier.handlers.texture import ensure_work_base
        import tempfile
        base = ensure_work_base(template_game_rel)
        if not base: raise ValueError('The cubemap template could not be extracted.')
        with tempfile.TemporaryDirectory(prefix='hdr-slot-') as scratch:
            _, _, original = _hdr_slot_template(base, Path(scratch)/'template')
            cube = hdr_texture.prepare(data, filename, original.format, len(original.mips), Path(scratch)/'prepare')
            png, size = hdr_texture.preview_png(cube, Path(scratch)/'preview'), (cube.size, cube.size)
            hdr_data = hdr_texture.write_dds(cube)
    else:
        png, size = _normalized_png(data)
    file = hashlib.sha256(png).hexdigest()[:20] + ".png"
    image_folder = store_dir(project_dir)
    target = os.path.join(image_folder, file)
    # Written under the lock: another assignment's prune must never see this file before the
    # record that uses it exists.
    with _lock, project_transaction():
        slots = assignments(material_game_rel, project_dir)
        previous = slots.get(slot, {})
        name = _name(name) if name is not None else previous.get('name', texture_name(filename))
        folder = folder if folder is not None else previous.get('folder')
        target_gr = _available(material_game_rel, slot, name, folder, project_dir)
        if not os.path.isfile(target):
            os.makedirs(image_folder, exist_ok=True)
            tmp = target + ".tmp"
            with open(tmp, "wb") as f:
                f.write(png)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, target)
        hdr_file = hashlib.sha256(hdr_data).hexdigest()[:20]+'.dds' if hdr_data is not None else None
        if hdr_file:
            from atelier.storage import _atomic_bytes
            _atomic_bytes(os.path.join(image_folder, hdr_file), hdr_data)
        slots[slot] = {"name": name, "file": file, "size": list(size),
                       "source": os.path.basename((filename or "").replace("\\", "/"))[:120],
                       "template": template_game_rel,
                       **({'hdr_file': hdr_file, 'texture_class': 'TextureCube'} if hdr_file else {}),
                       **({'folder': target_gr.rsplit('/', 1)[0] if '/' in target_gr else ''} if folder is not None else {})}
        _write(project_dir, material_game_rel, slots)
        prune(project_dir)
    return public(material_game_rel, project_dir)


def set_location(material_game_rel, slot, name, folder, project_dir=None):
    """Change only the package identity, preserving the source image and game texture."""
    project_dir = project_dir or get_import_root()
    name = _name(name)
    if not isinstance(folder, str):
        raise ValueError('Enter a folder within /Game/Marvel/.')
    with _lock:
        slots = assignments(material_game_rel, project_dir)
        if slot not in slots:
            raise ValueError('Assign an image to this slot before choosing its package location.')
        target = _available(material_game_rel, slot, name, folder, project_dir)
        slots[slot].update(name=name, folder=target.rsplit('/', 1)[0] if '/' in target else '')
        _write(project_dir, material_game_rel, slots)
    return public(material_game_rel, project_dir)


def clear(material_game_rel, slot=None, project_dir=None):
    """Put one slot (or, with slot=None, every slot) back on its game texture. Returns public()."""
    project_dir = project_dir or get_import_root()
    with _lock:
        slots = assignments(material_game_rel, project_dir)
        if slot is None:
            slots = {}
        else:
            slots.pop(slot, None)
        _write(project_dir, material_game_rel, slots)
        prune(project_dir)
    return public(material_game_rel, project_dir)


# ── export ───────────────────────────────────────────────────────────────────────

def rename_package(doc, old_name, new_name, new_package):
    """Rename a cooked texture's JSON in place: its one top-level export becomes `new_name`.

    The old names stay in the NameMap: other FNames may still use them, and an unreferenced name
    costs nothing (the Zen conversion rebuilds the name map). A summary FolderName that carries
    the old package path is rewritten too — left alone, a converter that reads it would register
    this package under the template's name and override the game texture for every material."""
    tops = [e for e in doc.get("Exports") or []
            if e.get("ObjectName") == old_name and not e.get("OuterIndex")]
    if len(tops) != 1:
        raise RuntimeError(f"the template texture has {len(tops)} top-level exports named "
                           f"{old_name!r}, so it cannot be renamed safely")
    tops[0]["ObjectName"] = new_name
    from atelier.unreal_names import add_names
    add_names(doc, new_name, new_package)
    folder = doc.get("FolderName")
    if isinstance(folder, str) and folder.startswith("/"):
        doc["FolderName"] = new_package


def _uat_error(result, fallback):
    return (((getattr(result, "stderr", "") or "") + (getattr(result, "stdout", "") or "")).strip()[-300:]
            or fallback)


def _duplicate_none_bytes(doc, injected):
    """Validate UE5's relative format chain before trimming a duplicate None.

    The native JSON reader also reports a legitimate final None as Extras on
    some injected textures. Follow the game's skip offsets rather than removing
    everything the JSON reader did not consume.
    """
    return _format_tail_layout(doc, injected)[0]


def _format_tail_layout(doc, injected, *, payload=None, allow_short_skip=False):
    """Return (duplicate size, optional staged DXT1, DXT5 or BC5 skip-word position)."""
    exports = doc.get('Exports') or []
    from atelier.handlers.hdr_texture import texture_class
    if texture_class(doc) == 'TextureCube':
        return 0, None  # The cube format chain is validated by the HDR path, not the 2D reader's flags.
    if doc.get('ObjectVersionUE5') != 'DATA_RESOURCES' or len(exports) != 1:
        return 0, None
    export = exports[0]
    if 'TextureExport' not in export.get('$type', '') or not export.get('IsTexture2D', True):
        return 0, None
    try:
        names = doc['NameMap']
        none = struct.pack('<II', names.index('None'), 0)
        if payload is None:
            payload = Path(injected[:-7] + '.uexp').read_bytes()
        raw = payload[:-4]
        if payload[-4:] != b'\xc1\x83\x2a\x9e' or export['SerialOffset'] != Path(injected).stat().st_size or export['SerialSize'] != len(raw):
            raise ValueError('Invalid texture export range')
        fmt = str(export.get('PixelFormat', '')).removeprefix('PF_')
        format_index = names.index('PF_' + fmt)
        marker = struct.pack('<II', format_index, 0)
        flags = struct.pack('<II', int(export.get('bCooked', True)), int(export.get('bSerializeMipData', True)))
    except (KeyError, ValueError, OSError) as error:
        raise RuntimeError('The texture export trailer could not be validated') from error

    def end_of_formats(cursor):
        for _ in range(16):
            if not 0 <= cursor <= len(raw) - 8:
                return None
            index, number = struct.unpack_from('<II', raw, cursor)
            cursor += 8
            if not 0 <= index < len(names) or number:
                return None
            if names[index] == 'None':
                return cursor
            if not names[index].startswith('PF_') or cursor > len(raw) - 8:
                return None
            skip = struct.unpack_from('<q', raw, cursor)[0]
            if skip < 0 or cursor + skip > len(raw) - 8:
                return None
            cursor += skip
        return None

    ends = []
    short_skips = []
    cursor = raw.find(marker, 8, min(len(raw), 65536))
    while cursor >= 0:
        if raw[cursor-8:cursor] == flags:
            end = end_of_formats(cursor)
            if end is not None:
                ends.append(end)
            elif (allow_short_skip and fmt in ('DXT1', 'DXT5', 'BC5') and flags == struct.pack('<II', 1, 1)
                  and cursor <= len(raw) - 32):
                # The native re-encoder can leave the two final platform words in
                # place but omit them from its skip count. Accept only the observed
                # single-format shape: (1, 0), exact None, then end of export.
                skip_word = cursor + 8
                skip = struct.unpack_from('<q', raw, skip_word)[0]
                landing = skip_word + skip
                if (skip >= 8 and landing == len(raw) - 16
                        and raw[landing:] == struct.pack('<II', 1, 0) + none):
                    short_skips.append(skip_word)
        cursor = raw.find(marker, cursor + 1, min(len(raw), 65536))
    ends = set(ends)
    if not ends and len(short_skips) == 1:
        return 0, short_skips[0]
    if len(ends) != 1 or short_skips:
        raise RuntimeError('The cooked texture format chain could not be validated')
    remaining = raw[ends.pop():]
    if not remaining:
        return 0, None
    if remaining != none:
        raise RuntimeError('The texture has unrecognized trailing data; choose another game texture template')
    return len(none), None


def _staged_texture_tail(doc, injected):
    """Correct only the proven short skip in bytes just emitted by injection."""
    trim, skip_word = _format_tail_layout(doc, injected, allow_short_skip=True)
    if skip_word is None:
        return trim, False
    export = Path(injected).with_suffix('.uexp')
    payload = bytearray(export.read_bytes())
    count = struct.unpack_from('<q', payload, skip_word)[0]
    struct.pack_into('<q', payload, skip_word, count + 8)
    if _format_tail_layout(doc, injected, payload=payload) != (0, None):
        raise RuntimeError('Could not safely correct the cooked texture format skip')
    # Only the staged .uexp changes; the header, mip bytes and companions stay intact.
    import tempfile
    with tempfile.TemporaryDirectory(prefix='.texture-skip-', dir=export.parent) as tmp:
        repaired = Path(tmp) / export.name
        repaired.write_bytes(payload)
        os.replace(repaired, export)
    return 0, True


def _preserve_export_bytes(doc, injected, *, trim_tail=0):
    """Keep UE5 DATA_RESOURCES texture payloads opaque during a package rename.

    The native JSON texture reader can lose inline mip bytes and mistake their
    pixel data for subsequent mip headers. Renaming only needs the export table,
    so use UAssetAPI's RawExport for each validated byte range. Name indices stay
    stable (new names are appended), resource offsets are unchanged, and this
    game's UE5 texture skip offsets are relative. The writer still recalculates
    the package header and export offsets. Require an identical .uexp afterwards.
    """
    if doc.get('ObjectVersionUE5') != 'DATA_RESOURCES':
        return False
    if trim_tail and (trim_tail != 8 or _duplicate_none_bytes(doc, injected) != trim_tail):
        raise RuntimeError('The texture export trailer could not be validated')
    header=Path(injected).stat().st_size
    payload=Path(injected[:-7]+'.uexp').read_bytes()
    ranges=[]
    for export in doc.get('Exports',[]):
        offset,size=export.get('SerialOffset'),export.get('SerialSize')
        if type(offset) is not int or type(size) is not int or size<=0 or not 0<=offset-header<=len(payload)-size:
            raise RuntimeError('The encoded texture export range could not be validated')
        start=offset-header;ranges.append((start,start+size))
        export['$type']='UAssetAPI.ExportTypes.RawExport, UAssetAPI'
        export['Data']=base64.b64encode(payload[start:start+size-trim_tail]).decode('ascii')
        export['Extras']=''
    cursor=0
    for start,end in sorted(ranges):
        if start!=cursor:raise RuntimeError('The encoded texture has an unsupported export layout')
        cursor=end
    if cursor!=len(payload)-4 or payload[-4:]!=b'\xc1\x83\x2a\x9e':
        raise RuntimeError('The encoded texture payload could not be preserved completely')
    return True


def repair_export_tail(uasset, scratch):
    """Repair a confirmed duplicate terminator or short skip after texture injection.

    Older added-asset copies can carry this eight-byte trailer into every later
    injection. Keep the project source unchanged; rebuild its staged export.
    """
    folder = Path(scratch)
    folder.mkdir(parents=True, exist_ok=True)
    source = Path(uasset)
    result = uat(['to_json', str(source.resolve()), USMAP, str(folder.resolve())])
    document = folder / (source.stem + '.json')
    if result.returncode or not document.is_file():
        raise RuntimeError('Could not validate the texture export: ' + _uat_error(result, 'to_json failed'))
    doc = json.loads(document.read_text(encoding='utf-8-sig'))
    trim, corrected = _staged_texture_tail(doc, str(source))
    if not trim:
        return corrected
    original = source.with_suffix('.uexp').read_bytes()
    _preserve_export_bytes(doc, str(source), trim_tail=trim)
    document.write_text(json.dumps(doc), encoding='utf-8')
    output = folder / 'repaired' / source.name
    output.parent.mkdir()
    result = uat(['from_json', str(document.resolve()), str(output.resolve()), USMAP])
    expected = original[:-4-trim] + original[-4:]
    if result.returncode or not output.is_file() or not output.with_suffix('.uexp').is_file() or output.with_suffix('.uexp').read_bytes() != expected:
        raise RuntimeError('Could not safely repair the texture export trailer')
    for ext in ('.uasset', '.uexp'):
        shutil.copyfile(output.with_suffix(ext), source.with_suffix(ext))
    return True


def build_texture(scratch, template_game_rel, png, new_game_rel):
    """Encode a slot image as a new texture package. Returns the new asset's files."""
    from atelier.handlers.texture import ensure_work_base, missing_reason
    name = new_game_rel.rsplit("/", 1)[-1]
    work = ensure_work_base(template_game_rel)
    if not work or not os.path.isfile(work + ".uasset"):
        raise RuntimeError(missing_reason(template_game_rel, "texture"))
    template_name = os.path.basename(template_game_rel)
    parts = new_game_rel.split("/")
    injected = os.path.join(scratch, "inject", *parts) + ".uasset"
    os.makedirs(os.path.dirname(injected), exist_ok=True)
    from atelier.handlers import hdr_texture
    if hdr_texture.candidate(work):
        work, doc, original = _hdr_slot_template(work, Path(scratch)/'hdr-template')
        template_name = doc['Exports'][0]['ObjectName']
        cube = hdr_texture.prepare(Path(png).read_bytes(), Path(png).name, original.format,
                                   len(original.mips), Path(scratch)/'hdr-prepare')
        hdr_texture.inject(work, injected, cube, Path(scratch)/'hdr-inject', doc=doc)
    else:
        r = uat(["inject_texture", os.path.abspath(work + ".uasset"), os.path.abspath(png),
                 os.path.abspath(injected), "--usmap", USMAP])
        if r.returncode or not os.path.isfile(injected):
            raise RuntimeError("your image could not be encoded: " + _uat_error(r, "inject_texture failed"))
    json_dir = os.path.join(scratch, "json", *parts[:-1])
    os.makedirs(json_dir, exist_ok=True)
    r = uat(["to_json", os.path.abspath(injected), USMAP, os.path.abspath(json_dir)])
    jp = os.path.join(json_dir, name + ".json")
    if not os.path.isfile(jp):
        raise RuntimeError("could not read the encoded texture: " + _uat_error(r, "to_json produced no JSON"))
    with open(jp, encoding="utf-8-sig") as f:
        doc = json.load(f)
    trim, _ = _staged_texture_tail(doc, injected)
    rename_package(doc, template_name, name, GAME_PREFIX + new_game_rel)
    opaque=_preserve_export_bytes(doc,injected,trim_tail=trim)
    with open(jp, "w", encoding="utf-8") as f:
        json.dump(doc, f)
    built = os.path.join(scratch, "out", *parts) + ".uasset"
    os.makedirs(os.path.dirname(built), exist_ok=True)
    r = uat(["from_json", os.path.abspath(jp), os.path.abspath(built), USMAP])
    if r.returncode or not os.path.isfile(built):
        raise RuntimeError("could not rename the encoded texture: " + _uat_error(r, "from_json produced no uasset"))
    original_payload = Path(injected[:-7]+'.uexp').read_bytes() if opaque else b''
    expected_payload = original_payload[:-4-trim] + original_payload[-4:] if trim else original_payload
    if opaque and expected_payload!=Path(built[:-7]+'.uexp').read_bytes():
        raise RuntimeError('Renaming the texture altered its mip payload, so it was not shipped')
    # .uasset/.uexp from the rename; the bulk mips exactly as inject_texture wrote them.
    for ext in (".ubulk", ".uptnl"):
        if os.path.isfile(injected[:-7] + ext):
            shutil.copyfile(injected[:-7] + ext, built[:-7] + ext)
    _verify_rename(scratch, injected, built, name, trimmed=trim)
    return [built[:-7] + ext for ext in (".uasset", ".uexp", ".ubulk", ".uptnl")
            if os.path.isfile(built[:-7] + ext)]


def _decoded(uasset, out_png):
    """(size, sha256 of RGBA pixels) of what UAssetTool decodes from a texture package, or None."""
    from PIL import Image
    uat(["extract_texture", os.path.abspath(uasset), os.path.abspath(out_png), "--usmap", USMAP])
    if not os.path.isfile(out_png):
        return None
    with Image.open(out_png) as im:
        img = im.convert("RGBA")
        return img.size, hashlib.sha256(img.tobytes()).hexdigest()


def _export_serial_size(uasset, folder):
    """The texture export's declared SerialSize (what the engine will read), or None if unreadable."""
    os.makedirs(folder, exist_ok=True)
    uat(["to_json", os.path.abspath(uasset), USMAP, os.path.abspath(folder)])
    path = os.path.join(folder, Path(uasset).stem + ".json")
    try:
        with open(path, encoding="utf-8-sig") as stream:
            return json.load(stream)["Exports"][0].get("SerialSize")
    except (OSError, ValueError, KeyError, IndexError):
        return None


def _verify_rename(scratch, injected, built, name, trimmed=0):
    """Refuse a renamed texture that no longer decodes to what was injected.

    The rename rewrites the package header (two names are added) and re-emits the .uexp, while the
    bulk mips are carried over untouched. That is the same pass set_texture_group relies on, but a
    header that grew is the one thing a group change never does, so it is checked rather than
    trusted: the injected package and the renamed one must decode to identical pixels. Comparing
    the two isolates the rename — whatever inject_texture chose for the mip chain is the baseline.
    When the injected package itself cannot be decoded there is no baseline, and the texture ships
    as an ordinary texture edit would (stage_inject does not decode its output either)."""
    folder = os.path.join(scratch, "verify")
    os.makedirs(folder, exist_ok=True)
    from atelier.handlers import hdr_texture
    if hdr_texture.candidate(injected[:-7]):
        before_doc = hdr_texture.document(injected[:-7], Path(folder)/'before')
        after_doc = hdr_texture.document(built[:-7], Path(folder)/'after')
        before = hdr_texture.read_cooked(before_doc, injected[:-7])[0]
        after = hdr_texture.read_cooked(after_doc, built[:-7])[0]
        if before != after or after_doc['Exports'][0]['ObjectName'] != name:
            raise RuntimeError('Renaming the HDR cubemap changed its faces, mips or texture class.')
        return
    before = _decoded(injected, os.path.join(folder, name + ".injected.png"))
    if before is None:
        print(f"  [warn] {name}: the encoded texture could not be decoded, so the rename is unverified",
              file=sys.stderr, flush=True)
        return
    after = _decoded(built, os.path.join(folder, name + ".renamed.png"))
    if after != before:
        got = f"{after[0][0]}×{after[0][1]}" if after else "nothing"
        raise RuntimeError(f"renaming the encoded texture changed it (decoded {got} instead of "
                           f"{before[0][0]}×{before[0][1]}), so it was not shipped")
    # Pixels are not enough: UAssetTool before 1.5.8 decoded such a package fine, yet wrote 8
    # stray bytes after the texture data of a renamed package, and the game crashed loading it
    # ("ObjectSerializationError ... Serial size mismatch: Expected read size N+8, Actual read
    # size N"). Renaming changes names, never the texture payload, so the export's declared size
    # must equal that of the same image injected into the untouched template, less any duplicate
    # None trailer the rename deliberately dropped (`trimmed`, from _duplicate_none_bytes).
    expected = _export_serial_size(injected, os.path.join(folder, "size-injected"))
    actual = _export_serial_size(built, os.path.join(folder, "size-renamed"))
    if expected is not None:
        expected -= trimmed
    if expected is not None and actual != expected:
        raise RuntimeError(f"renaming the encoded texture changed its size ({actual} bytes instead of "
                           f"{expected}); the game would crash loading it, so it was not shipped. "
                           "Update Atelier's tools (Settings > Tools) and try again.")


def apply(doc, material_game_rel, slots, scratch, project_dir=None):
    """Build each assigned texture and point its slot at it, editing the material JSON `doc`.

    Returns [(files, new_game_rel)] for the caller to publish once the material itself has built,
    so a failure anywhere leaves nothing half-staged. Slots are resolved against the CURRENT game
    material (stage_material rebases onto vanilla), and a slot that no longer exists is an error
    rather than a silent drop — the same rule stage_material applies to colours and scalars."""
    from atelier.handlers.material import texture_slots
    from atelier.handlers.meshgraft import _add_import
    from atelier.properties import mark_changed
    if not slots:
        return []
    current = texture_slots(doc)
    missing = sorted(set(slots) - set(current))
    if missing:
        raise RuntimeError("Current material no longer has texture slots: " + ", ".join(missing))
    doc.setdefault("NameMap", [])
    folder = store_dir(project_dir)
    staged = []
    for slot in sorted(slots):
        rec, cur = slots[slot], current[slot]
        if cur["class"] not in ("Texture2D", "TextureCube"):
            raise RuntimeError(f"{slot}: only Texture2D and TextureCube slots can use your own image "
                               f"(this slot holds a {cur['class'] or 'non-texture'} asset)")
        if cur['class'] == 'TextureCube' and not rec.get('hdr_file'):
            raise RuntimeError(f'{slot}: TextureCube slots need an HDR image or six-face HDR DDS.')
        if cur['class'] == 'Texture2D' and rec.get('hdr_file'):
            raise RuntimeError(f'{slot}: an HDR cubemap cannot be assigned to a Texture2D slot.')
        png = os.path.join(folder, rec.get('hdr_file') or rec["file"])
        if not os.path.isfile(png):
            raise RuntimeError(f"{slot}: your image {rec.get('source') or rec['file']} is missing "
                               f"from the project — choose it again in the material editor")
        new_gr = _available(material_game_rel, slot, rec["name"], rec.get('folder'), project_dir or get_import_root())
        files = build_texture(scratch, cur["game_rel"], png, new_gr)
        pkg_idx = _add_import(doc, GAME_PREFIX + new_gr, 0, cur["package"])
        obj_idx = _add_import(doc, rec["name"], pkg_idx, cur["import"])
        mark_changed(cur["entry"], cur["value"])
        cur["value"]["Value"] = obj_idx
        staged.append((files, new_gr))
    return staged
