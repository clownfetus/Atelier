# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Save VFX Lab interchange files where Project Galacta's Companion App finds them."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile

from atelier import config, hostos
from atelier.inflight import key_lock


FILE_LIMIT = 128 * 1024
_OBJECT_PATH = re.compile(r"(?:/\w+){2,}\.\w+")
_NUMBER = r"([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))"
_TRANSFORMS = {field: re.compile(r"\s+".join(axis + r"\s*=\s*" + _NUMBER for axis in axes), re.I)
               for field, axes in (("Location", "XYZ"), ("Rotation", "PYR"), ("Scale", "XYZ"))}


def setup_folder():
    if hostos.IS_WINDOWS:
        local = os.environ.get("LOCALAPPDATA")
        return Path(local) / "Marvel/Saved/GalactaVFX" if local and Path(local).is_absolute() else None
    if sys.platform != "linux":
        return None

    paks = Path(config.PAKS)
    if not (paks.is_absolute() and paks.match("steamapps/common/*/MarvelGame/Marvel/Content/Paks") and paks.is_dir()):
        return None
    # Companion uses the Steam library containing the game, even when the game folder is a symlink.
    steamapps = paks.parents[5]
    user = steamapps / "compatdata/2767030/pfx/drive_c/users/steamuser"
    return user / "AppData/Local/Marvel/Saved/GalactaVFX" if user.is_dir() else None


def _name(value, field):
    if not isinstance(value, str) or not value.strip() or re.search(r"[\x00-\x1f\x7f|]", value):
        raise ValueError(f"{field} needs a name without control characters or |.")
    return value.strip()


def _validate_setup(document):
    if not isinstance(document, dict):
        raise ValueError("Choose a Galacta VFX Lab setup.")
    name = _name(document.get("VFXName"), "The setup")
    mod_folder = re.sub(r"[^A-Za-z0-9_]", "", name.replace(" ", "_"))
    if not mod_folder or not any(c.isalnum() for c in name):
        raise ValueError("Add a letter A–Z or a digit to the setup name.")
    hero, skin = document.get("TargetHeroID"), document.get("TargetSkinID")
    if type(hero) is not int or type(skin) is not int or not 1000 <= hero <= 9999 or skin // 1000 != hero:
        raise ValueError("Choose matching four-digit hero and seven-digit skin IDs.")
    mesh = document.get("TargetMesh")
    mesh_prefix = f"/game/marvel/projectgalacta/meshes/{hero}/{skin}/"
    if not isinstance(mesh, str) or (mesh and not (
            _OBJECT_PATH.fullmatch(mesh) and mesh.lower().startswith(mesh_prefix)
            and mesh[len(mesh_prefix):].count("/") == 1)):
        raise ValueError("TargetMesh must be empty or point to a Skin Swapper mesh for this costume.")
    entries = document.get("Entries")
    if not isinstance(entries, list) or not 1 <= len(entries) <= 16:
        raise ValueError("Choose a VFX Lab setup with 1 to 16 effects.")
    names = set()
    vfx_prefix = f"/game/marvel/projectgalacta/vfx/{hero}/{skin}/{mod_folder.lower()}/"
    for index, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            raise ValueError(f"Effect {index} could not be read.")
        label = _name(entry.get("EntryName"), f"Effect {index}")
        if label.lower() in names:
            raise ValueError("Give each effect a unique name.")
        names.add(label.lower())
        system = entry.get("System")
        if not isinstance(system, str) or not _OBJECT_PATH.fullmatch(system):
            raise ValueError(f"{label} needs a Niagara system object path.")
        if system.lower().startswith("/game/marvel/projectgalacta/") and not system.lower().startswith(vfx_prefix):
            raise ValueError(f"{label} must use a custom Niagara system in this setup's VFX folder.")
        if _name(entry.get("Bone"), f"The target bone for {label}").lower() == "none":
            raise ValueError(f"Choose a target bone for {label}.")
        for field, pattern in _TRANSFORMS.items():
            value = entry.get(field)
            match = pattern.fullmatch(value.strip()) if isinstance(value, str) else None
            if not match or not all(math.isfinite(float(n)) for n in match.groups()):
                raise ValueError(f"{label} needs three numeric axes for {field}.")
        form = entry.get("Form", -1)
        if type(form) is not int or not -1 <= form <= 9 or type(entry.get("Loop", False)) is not bool:
            raise ValueError(f"Check the form and loop settings for {label}.")
    return name


def save_setup(document, previous=None):
    folder = setup_folder()
    if folder is None:
        raise ValueError("Use Export setup to choose the GalactaVFX folder on this computer.")
    name = _validate_setup(document)
    # Only the setup name supplies a filename. No client-supplied directory is accepted.
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name.strip())[:100].strip()
    filename = f"GalactaVFX_{stem}.json"
    target = folder / filename
    data = (json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    if len(data) > FILE_LIMIT:
        raise ValueError("Use shorter names or paths to keep the setup under 128 KB.")

    folder.mkdir(parents=True, exist_ok=True)
    # Finish writing before checking the destination revision and publishing the new file.
    temporary = tempfile.NamedTemporaryFile(dir=folder, suffix=".tmp", delete=False)
    try:
        with temporary:
            temporary.write(data)
        with key_lock("galacta-vfx", filename):
            try:
                with target.open("rb") as stream:
                    existing = stream.read(FILE_LIMIT + 1)
            except FileNotFoundError:
                existing = None
            if existing == data:
                return {"ok": True, "filename": filename}
            if existing is not None:
                if len(existing) > FILE_LIMIT:
                    raise ValueError("A larger file already uses this name. Rename your setup before saving.")
                revision = hashlib.sha256(existing).hexdigest()
                if previous != revision:
                    return {"ok": False, "filename": filename, "conflict": revision}
                os.replace(temporary.name, target)
            elif previous is not None:
                raise ValueError("The previous setup was removed. Save again to create it.")
            elif os.name == "nt":
                os.rename(temporary.name, target)  # Windows refuses an existing destination.
            else:
                os.link(temporary.name, target)
    except FileExistsError:
        raise ValueError("Another program saved a setup with this name. Save again to review it.") from None
    finally:
        Path(temporary.name).unlink(missing_ok=True)
    return {"ok": True, "filename": filename}
