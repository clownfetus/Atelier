# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Remember original, mounted material slots across game and mapping updates.

The .usmap describes serialisation. The old game path and its owner come from
the mounted reader. Keep these observations outside the disposable preview
cache so even a failed re-index cannot erase the last good evidence.
"""
from contextlib import closing, contextmanager
from functools import lru_cache
import gzip
import json
from pathlib import Path
import sqlite3
import sys

from atelier import config, jobs
from atelier.inflight import key_lock

MOUNT = "Marvel/Content/Marvel/"
CATALOGUE = Path(__file__).with_name("texture_bindings.json.gz")
MOVES_FILE = Path(__file__).parent / "vendor" / "mods_no_worky" / "texture_moves.json.gz"


@lru_cache(maxsize=1)
def stock_bindings():
    """Previous installed texture paths and their material slots, shared by Library and Repatch."""
    with gzip.open(CATALOGUE, "rt", encoding="utf-8") as stream:
        return json.load(stream)


@lru_cache(maxsize=1)
def verified_moves():
    """Slot-verified Mods No Worky data. Keep the mod's spelling for cooked paths."""
    with gzip.open(MOVES_FILE, "rt", encoding="utf-8") as stream:
        return json.load(stream)


@lru_cache(maxsize=1)
def _moves():
    return {path.lower(): links for path, links in verified_moves().items()}


def moves_for(path):
    return _moves().get(path.lower(), ())


_ULTRON = 'Characters/1028/1028500/'
_SHARED = 'Characters/Common/Textures/'

# 4159728 stock path -> 4190311 Gameplay/Lobby material, parameter and live stock input.
# These are exact bindings checked against the installed S11.5 game, not basename guesses.
# Never retarget the shared input itself, even if a recipe has only one material.
RELOCATIONS = {
    _ULTRON + 'Textures/T_1028500_' + old: tuple(
        (_ULTRON + 'Materials/' + form + 'MI_1028500_' + owner, slot, _SHARED + new)
        for form in ('', 'Lobby/'))
    for old, owner, slot, new in (
        ('Body_D', 'Body', 'BaseColor', 'T_Common_Body_D_1028'),
        ('Equip_01_D', 'Equip_01', 'BaseColor', 'T_Common_Equip_01_D_1028'),
        ('Equip_02_D', 'Equip_02', 'BaseColor', 'T_Common_Equip_02_D_1028_1037'),
        ('Equip_03_D', 'Equip_03', 'BaseColor', 'T_Common_Equip_03_D_1028'),
        ('Equip_03_S', 'Equip_03', 'SpecularTexture', 'CommonDedup/T_Common_Equip_03_S_1028'),
        ('Equip_04_D', 'Equip_04', 'BaseColor', 'CommonDedup/T_Common_Equip_04_D_1028'),
        ('Head_D', 'Head', 'BaseColor', 'T_Common_Head_D_1028_1037'),
    )
}
for size in ('Giant', 'Micro'):
    folder = _ULTRON + f'Weapons/SK_EQPT_1028500_{size}UAV/'
    stem = f'1028500_{size}UAV_Weapon'
    RELOCATIONS[folder + f'Textures/T_{stem}_D'] = (
        (folder + f'Materials/MI_{stem}', 'BaseColor', _SHARED + 'CommonDedup/T_Common_GiantUAV_Weapon_D_2'),
    )


# Exact old paths from standalone pre-11.5 packages and current stock slot bindings.
# A recipe is only a candidate: dimensions and package read-back still gate replacement.
for old, owner, slot, new in (
    ('1058/1058001/Textures/T_1058001_Head_D', 'Head', 'BaseColor', 'T_Common_Head_D_1058'),
    ('1055/1055001/Texture/T_1055001_Head_N', 'Head', 'Normal', 'T_Common_Head_N_1055'),
    ('1048/1048304/Textures/T_1048304_Body_D', 'Body', 'BaseColor', 'T_Common_Body_D_1048_312'),
    ('1063/1063001/Textures/T_1063001_Equip_01_D', 'Equip_01', 'BaseColor', 'T_Common_Equip_01_D_1063'),
    ('1063/1063001/Textures/T_1063001_Equip_02_D', 'Equip_02', 'BaseColor', 'CommonDedup/T_Common_Equip_02_D_1063'),
    ('1063/1063001/Textures/T_1063001_Equip_03_D', 'Equip_03', 'BaseColor', 'T_Common_Equip_03_D_1063'),
):
    hero, costume, *_ = old.split('/')
    RELOCATIONS['Characters/' + old] = tuple(
        (f'Characters/{hero}/{costume}/Materials/{form}MI_{costume}_{owner}', slot, _SHARED + new)
        for form in ('', 'Lobby/')
    )


def _path():
    return Path(config.DATA_ROOT, "_state", "texture-history.sqlite3")


_comparison = 0


class _StaleHistory(Exception):
    """Roll back a superseded transaction without caching it as a success."""


def _stock_epoch():
    from atelier import asset_evidence
    return asset_evidence._epoch


@contextmanager
def _transaction(path, epoch):
    with closing(sqlite3.connect(path, timeout=0.5)) as db, db:
        yield db
        jobs.checkpoint()
        if epoch != _stock_epoch():
            raise _StaleHistory


def observe(asset, data):
    if not asset.startswith(MOUNT + "Characters/") or not asset.rsplit("/", 1)[-1].startswith("MI_"):
        return
    classes = data.get("texture_classes") or {}
    slots = tuple((slot, path) for slot, path in (data.get("textures") or {}).items()
                  if slot and classes.get(slot) == "Texture2D" and path.rsplit("/", 1)[-1].startswith("T_"))
    if not slots:
        return
    from atelier import index
    try:
        # Finish the cold build (including its own comparison) before
        # sampling the retirement counter. A later comparison during lookup
        # supersedes this observation. Never take the writer lock first.
        epoch = _stock_epoch()
        index.ensure_index()
        comparison = _comparison
        lookup = index.index_lookup()

        def mounted(name):
            entry = lookup.get(name.lower() + ".uasset")
            return entry and entry[0] == name + ".uasset" and entry[2] == MOUNT

        owner = asset[len(MOUNT):]
        if index.index_warnings() or not mounted(owner):
            return
        rows = tuple((value, owner, slot) for slot, value in slots if mounted(value))
        if rows:
            path = _path()
            with key_lock("texture-history", path):
                if comparison == _comparison and epoch == _stock_epoch():
                    _remember(path, rows, epoch)
    except _StaleHistory:
        return
    except (OSError, sqlite3.Error) as error:
        # Previewing an asset must still work if the history is read-only.
        print(f"  [warn] Could not record texture history. {error}", file=sys.stderr)


@lru_cache(maxsize=8192)
def _remember(path, rows, epoch):
    path.parent.mkdir(parents=True, exist_ok=True)
    with _transaction(path, epoch) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS bindings (
            texture TEXT, material TEXT, slot TEXT, retired INTEGER DEFAULT 0,
            PRIMARY KEY (texture, material, slot)) WITHOUT ROWID""")
        db.executemany("""INSERT INTO bindings(texture, material, slot) VALUES (?, ?, ?)
                          ON CONFLICT(texture, material, slot) DO UPDATE SET retired = 0""", rows)


def compare(current):
    """Compare the last confirmed game paths before publishing a new clean index."""
    global _comparison
    path = _path()
    try:
        epoch = _stock_epoch()
        with key_lock("texture-history", path):
            if epoch != _stock_epoch():
                return
            # Only a fresh observation of the original slot can restore a
            # returning package. Retire queued observations and cache hits.
            _comparison += 1
            _remember.cache_clear()
            if not current or not path.is_file():
                return
            with _transaction(path, epoch) as db:
                old = db.execute("SELECT DISTINCT texture FROM bindings WHERE retired = 0")
                missing = [(name,) for name, in old if name.lower() + ".uasset" not in current]
                db.executemany("UPDATE bindings SET retired = 1 WHERE texture = ?", missing)
    except _StaleHistory:
        return
    except (OSError, sqlite3.Error) as error:
        print(f"  [warn] Could not compare texture history. {error}", file=sys.stderr)


def material_candidates(texture, slot):
    """Moved and previously seen textures give hints. The current slot must confirm each link."""
    owners = {owner for links in _moves().values() for owner, name, target in links
              if name == slot and target == texture}
    path = _path()
    if path.is_file():
        try:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.5)) as db:
                owners.update(row[0] for row in db.execute(
                    "SELECT material FROM bindings WHERE texture = ? AND slot = ? AND retired = 0",
                    (texture, slot)))
        except sqlite3.Error:
            pass
    return owners


def retired():
    path = _path()
    result = {}
    if path.is_file():
        try:
            with closing(sqlite3.connect(path, timeout=0.5)) as db:
                for name, owner, slot in db.execute("SELECT texture, material, slot FROM bindings WHERE retired = 1"):
                    result.setdefault(name, []).append((owner, slot))
        except (OSError, sqlite3.Error) as error:
            print(f"  [warn] Could not read texture history. {error}", file=sys.stderr)
    return result
