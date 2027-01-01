# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Extend Repatch's texture history from an installed game or an earlier Atelier cache.

Only mounted paths and parameter names belong in the catalogue. Never include
material values, image data, container locations or project edits.
"""
import argparse
from collections import defaultdict
import gzip
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from atelier import import_server, index
from atelier.texture_history import CATALOGUE, MOUNT


def capture(entries, read):
    mounted = {p[:-7].lower(): p[:-7] for p, _, mount in entries
               if mount == MOUNT and p.endswith(".uasset")}
    for name, owner in sorted(mounted.items()):
        if not name.startswith("characters/") or not name.rsplit("/", 1)[-1].startswith("mi_"):
            continue
        slots = read(owner)
        for slot, path in slots.items():
            texture = mounted.get(path.lower())
            if slot and texture and texture.rsplit("/", 1)[-1].startswith("T_"):
                yield texture, owner, slot


def installed():
    entries = index.ensure_index()
    if not entries or index.index_warnings() or not import_server.available():
        raise RuntimeError("A complete game index and the native material reader are required.")
    source = import_server._source()

    def read(owner):
        # One mounted reader. Avoid creating a permanent preview file for every material.
        try:
            data = import_server._request("material", {"asset": MOUNT + owner}, source)
        except import_server.AssetError as error:
            if "not a material instance" in str(error):
                return {}
            raise
        return {s: p for s, p in data["textures"].items() if data["texture_classes"].get(s) == "Texture2D"}

    yield from capture(entries, read)
    if import_server.source_version() != source[0]:
        raise RuntimeError("The game changed during capture. Restart and try again.")


def previous(cache):
    """Bootstrap from game-only preview data if a historical build is unavailable."""
    snapshot = json.loads((cache / "cli_index_cache.json").read_text(encoding="utf-8"))
    if snapshot.get("failed"):
        raise ValueError("The historical game index is incomplete.")
    for root in (cache / "imports" / "v1").glob("*/materials/Marvel/Content/Marvel"):
        materials = {}
        for path in (root / "Characters").rglob("MI_*.json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            materials[path.relative_to(root).with_suffix("").as_posix().lower()] = {
                s: p for s, p in data["textures"].items() if data["texture_classes"].get(s) == "Texture2D"}
        yield from capture(snapshot["entries"], lambda owner: materials.get(owner.lower(), {}))


def extend(path, rows):
    bindings = defaultdict(set)
    if path.exists():
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            for texture, links in json.load(stream).items():
                bindings[texture].update(map(tuple, links))
    count = 0
    for texture, owner, slot in rows:
        bindings[texture].add((owner, slot))
        count += 1
    if not count:
        raise ValueError("No texture bindings found.")
    data = {key: sorted(links) for key, links in bindings.items()}
    payload = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    staged = path.with_suffix(".tmp")
    staged.write_bytes(gzip.compress(payload, compresslevel=9, mtime=0))
    staged.replace(path)
    print(f"Read {count} bindings. History covers {len(data)} texture paths.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous-cache", type=Path, help="Earlier game-only _cache to include instead of the live game")
    parser.add_argument("--output", type=Path, default=CATALOGUE)
    args = parser.parse_args()
    extend(args.output, previous(args.previous_cache) if args.previous_cache else installed())
