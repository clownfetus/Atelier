"""Remember original, mounted material slots across game and mapping updates.

The .usmap describes serialisation. The old game path and its owner come from
the mounted reader. Keep these observations outside the disposable preview
cache so even a failed re-index cannot erase the last good evidence.
"""
from contextlib import closing
from functools import lru_cache
from pathlib import Path
import sqlite3
import sys

from atelier import config

MOUNT = "Marvel/Content/Marvel/"


def _path():
    return Path(config.DATA_ROOT, "_state", "texture-history.sqlite3")


def observe(asset, data):
    if not asset.startswith(MOUNT + "Characters/") or not asset.rsplit("/", 1)[-1].startswith("MI_"):
        return
    classes = data.get("texture_classes") or {}
    slots = tuple((slot, path) for slot, path in (data.get("textures") or {}).items()
                  if slot and classes.get(slot) == "Texture2D" and path.rsplit("/", 1)[-1].startswith("T_"))
    if not slots:
        return
    try:
        _remember(_path(), asset[len(MOUNT):], slots)
    except (OSError, sqlite3.Error) as error:
        # Previewing an asset must still work if the history is read-only.
        print(f"  [warn] Could not record texture history. {error}", file=sys.stderr)


@lru_cache(maxsize=8192)
def _remember(path, owner, slots):
    from atelier import index
    lookup = index.index_lookup()

    def mounted(name):
        entry = lookup.get(name.lower() + ".uasset")
        return entry[0][:-7] if entry and entry[2] == MOUNT else None

    if index.index_warnings() or not (material := mounted(owner)):
        return
    rows = [(texture, material, slot) for slot, value in slots if (texture := mounted(value))]
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=0.5)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS bindings (
            texture TEXT, material TEXT, slot TEXT, retired INTEGER DEFAULT 0,
            PRIMARY KEY (texture, material, slot)) WITHOUT ROWID""")
        db.executemany("INSERT OR IGNORE INTO bindings(texture, material, slot) VALUES (?, ?, ?)", rows)


def compare(current):
    """Compare the last confirmed game paths before publishing a new clean index."""
    path = _path()
    if not current or not path.is_file():
        return
    try:
        with closing(sqlite3.connect(path, timeout=0.5)) as db, db:
            old = db.execute("SELECT DISTINCT texture FROM bindings WHERE retired = 0")
            missing = [(name,) for name, in old if name.lower() + ".uasset" not in current]
            db.executemany("UPDATE bindings SET retired = 1 WHERE texture = ?", missing)
    except (OSError, sqlite3.Error) as error:
        print(f"  [warn] Could not compare texture history. {error}", file=sys.stderr)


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
