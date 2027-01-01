# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in MCP entry point. Keep all Atelier imports behind scratch-root validation."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import sys


_MARKER = ".atelier-mcp.json"
_PROJECT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,63}")
_REPO = Path(__file__).resolve().parents[1]


def _absolute(path):
    path = Path(path)
    if not path.is_absolute():
        raise ValueError("Use an absolute path for ATELIER_DATA_DIR and any setup paths.")
    return path.resolve()


def _root():
    raw = os.environ.get("ATELIER_DATA_DIR", "")
    root = _absolute(raw)
    if root == _REPO or root in _REPO.parents or root == Path.home().resolve():
        raise ValueError("Use a dedicated scratch directory for ATELIER_DATA_DIR.")
    return root


def _initialise(args, root):
    if not _PROJECT_NAME.fullmatch(args.project) or args.project != args.project.strip():
        raise ValueError("Use a short scratch project name with letters, numbers, spaces, _ or -.")
    if re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", args.project):
        raise ValueError("Choose a non-reserved project name.")
    if not args.asset and not args.material:
        raise ValueError("Approve at least one exact texture or material path.")
    if len(args.asset + args.material) != len(set(args.asset + args.material)):
        raise ValueError("List each approved asset once.")
    paks = _absolute(args.paks) if args.paks else root / "fixture-paks"
    if args.paks and (not paks.is_dir() or root == paks or paks in root.parents):
        raise ValueError("Supply an existing Paks directory separate from scratch data.")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise ValueError("Initialisation requires an empty scratch directory.")
    # Claim the empty directory before creating instance data.
    with (root / _MARKER).open("x", encoding="utf-8") as marker:
        if not args.paks:
            paks.mkdir()
        (root / "assets" / "projects" / args.project).mkdir(parents=True)
        (root / "mr_config.json").write_text(json.dumps({"paks": paks.as_posix()}, indent=2) + "\n",
                                            encoding="utf-8")
        json.dump({"version": 1, "root": str(root), "project": args.project, "assets": args.asset,
                   "materials": args.material, "paks": str(paks)}, marker)


def _read_instance(root):
    for folder, dirs, files in os.walk(root):
        for name in (*dirs, *files):
            path = Path(folder, name)
            if path.is_symlink() or path.is_junction():
                raise ValueError("Scratch instance data must not contain symlinks or junctions.")
    marker = json.loads((root / _MARKER).read_text(encoding="utf-8"))
    if marker["version"] != 1 or marker["root"] != str(root):
        raise ValueError("Initialise this absolute scratch directory before serving.")
    config = json.loads((root / "mr_config.json").read_text(encoding="utf-8"))
    if set(config) - {"paks", "aes_key", "usmap"} or _absolute(config["paks"]) != Path(marker["paks"]):
        raise ValueError("Use the scratch configuration created by init. Keep desktop settings separate.")
    if config.get("usmap") and not _absolute(config["usmap"]).is_relative_to(root):
        raise ValueError("Keep the scratch mapping file inside ATELIER_DATA_DIR.")
    return marker


@contextmanager
def _lease(root):
    """One server per instance, with OS release on process exit."""
    with (root / ".atelier-mcp.lock").open("a+b") as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError("Another MCP server owns this scratch instance.") from error
        yield


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Create an isolated instance and approve exact asset paths.")
    init.add_argument("--project", required=True)
    init.add_argument("--asset", action="append", default=[], help="Exact texture path without extension. Repeat to approve multiple textures.")
    init.add_argument("--material", action="append", default=[], help="Exact material path without extension, approved for inspection only. Repeat as needed.")
    init.add_argument("--paks", help="Absolute read-only source Paks directory. Omit for fixtures.")
    commands.add_parser("serve", help="Run the local stdio server for this instance.")
    args = parser.parse_args()
    try:
        root = _root()
        if args.command == "init":
            _initialise(args, root)
            print(f"Initialised scratch project {args.project!r} in {root}")
        else:
            marker = _read_instance(root)
            with _lease(root):
                os.environ["ATELIER_DATA_DIR"] = str(root)
                protocol_out, sys.stdout = sys.stdout, sys.stderr
                from atelier.mcp_texture import run
                run(root, marker, protocol_out)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Atelier MCP: {error}\n")


if __name__ == "__main__":
    main()
