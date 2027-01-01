# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Build Atelier's scoped slot catalogue from the pinned Mods No Worky move table."""
import argparse
from collections import defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from atelier import import_server, index
from atelier.texture_history import MOUNT, MOVES_FILE

SOURCE_SHA256 = "32737a0a664848fc069a2e9f4ba9c2ad5b7c8586bd21fff87e27dbe2415449d1"
GAME = "/Game/Marvel/"


def verified_moves(rows, lookup, read):
    """Require a unique live Texture2D slot. A move alone does not name the parameter."""
    moves = defaultdict(set)
    slots = {}

    def mounted(path):
        hit = lookup.get(path.lower() + ".uasset")
        return hit[0][:-7] if hit and hit[2] == MOUNT else None

    for line in rows:
        owner, old, new, ambiguous = line.rstrip("\r\n").split("\t")
        if (ambiguous != "0" or not old.startswith(GAME + "Characters/")
                or not new.startswith(GAME + "Characters/") or not owner.startswith(GAME)):
            continue
        owner = owner[len(GAME):]
        if (not owner.startswith(("Characters/", "VFX/Materials/Characters/", "VFX/VAT/Characters/"))
                or not owner.rsplit("/", 1)[-1].startswith("MI_")):
            continue
        owner, old, new = mounted(owner), old[len(GAME):], mounted(new[len(GAME):])
        if not owner or not new:
            continue
        if owner not in slots:
            data = read(owner)
            slots[owner] = {s: p.lower() for s, p in data["textures"].items()
                            if s and data["texture_classes"].get(s) == "Texture2D" and p}
        names = [s for s, p in slots[owner].items() if p == new.lower()]
        if len(names) == 1 and old.lower() not in slots[owner].values():
            moves[old].add((owner, names[0], new))
    return {old: sorted(bindings) for old, bindings in moves.items()}


def build(table, output):
    raw = table.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        raise ValueError("The input does not match the reviewed Mods No Worky v1.0.0 table.")
    lookup = index.index_lookup()
    if not lookup or index.index_warnings() or not import_server.available():
        raise RuntimeError("A complete game index and the native material reader are required.")
    source = import_server._source()

    def read(owner):
        return import_server._request("material", {"asset": MOUNT + owner}, source)

    moves = verified_moves(gzip.decompress(raw).decode("utf-8").splitlines(), lookup, read)
    if not moves or import_server.source_version() != source[0]:
        raise RuntimeError("No verified moves or the game changed during capture.")
    data = json.dumps(moves, sort_keys=True, separators=(",", ":")).encode()
    output.write_bytes(gzip.compress(data, compresslevel=9, mtime=0))
    print(f"Verified {sum(map(len, moves.values()))} links across {len(moves)} old texture paths.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("table", type=Path, help="Original moved-textures.tsv.gz from the reviewed release")
    parser.add_argument("--output", type=Path, default=MOVES_FILE)
    args = parser.parse_args()
    build(args.table, args.output)
