# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Export and verify a portable Atelier skill-pillars reference pack."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import subprocess
import sys
from urllib.parse import quote, unquote
import zipfile


ROOT = Path(__file__).resolve().parents[1]
REPO_URL = "https://github.com/clownfetus/Atelier"
PILLARS = (
    "atelier-design-system",
    "atelier-mod-workflows",
    "atelier-release-verification",
)
SHARED_FILES = (
    "docs/ATELIER_AGENT_WORKFLOW.md",
    "docs/ATELIER_MCP.md",
    "scripts/export_skill_pack.py",
)
LINK_RE = re.compile(r"\]\(([^\s)]+)\)")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_output(*args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return result.stdout.strip()


def git_object_exists(commit: str, repo_rel: str) -> bool:
    result = subprocess.run(
        ["git", "cat-file", "-e", f"{commit}:{repo_rel}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def resolve_commit(ref: str) -> tuple[str, tuple[int, int, int, int, int, int]]:
    sha = git_output("rev-parse", f"{ref}^{{commit}}")
    ts = int(git_output("show", "-s", "--format=%ct", sha))
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    return sha, (max(dt.year, 1980), dt.month, dt.day, dt.hour, dt.minute, dt.second)


def git_bytes(*args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=ROOT)


def collect_pack_entries(commit: str, pillar: str | None) -> dict[str, str]:
    """Enumerate tracked regular blobs at the requested commit, not the checkout."""
    mapping = {}
    for name in (pillar,) if pillar else PILLARS:
        prefix = f".agents/skills/{name}/"
        for record in git_bytes("ls-tree", "-rz", commit, "--", prefix).split(b"\0"):
            if not record:
                continue
            metadata, path = record.decode("utf-8").split("\t", 1)
            if not metadata.startswith(("100644 blob ", "100755 blob ")):
                raise ValueError(f"Unsupported source entry: {path}")
            relative = path.removeprefix(prefix)
            if relative != "source-manifest.json":
                mapping[path] = relative if pillar else f"{name}/{relative}"
        if prefix + "SKILL.md" not in mapping:
            raise ValueError(f"Missing skill at {commit}: {name}")
    if not pillar:
        mapping.update({path: path for path in SHARED_FILES})
    return mapping


def heading_anchors(text: str) -> set[str]:
    headings = re.findall(r"^#{1,6}\s+(.+)", text, re.M)
    return {
        re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-")
        for heading in headings
    }


def rewrite_markdown(
    source_path: str,
    raw_bytes: bytes,
    archive_path: str,
    link_commit: str,
    repo_to_archive: dict[str, str],
) -> bytes:
    text = raw_bytes.decode("utf-8")
    current_dir = posixpath.dirname(archive_path)

    def replace_link(match: re.Match[str]) -> str:
        raw_link = match.group(1)
        if re.match(r"\w+://", raw_link) or raw_link.startswith("#"):
            return match.group(0)
        name, has_hash, fragment = unquote(raw_link).partition("#")
        target_repo_rel = posixpath.normpath(posixpath.join(posixpath.dirname(source_path), name))
        if target_repo_rel.startswith(("../", "/")) or target_repo_rel == "..":
            raise ValueError(f"Escaping repository link in {source_path}: {raw_link}")
        suffix = f"#{fragment}" if has_hash else ""
        if name.endswith("/"):
            prefix = target_repo_rel + "/"
            children = [arc for repo_rel, arc in repo_to_archive.items() if repo_rel.startswith(prefix)]
            if children:
                directory = posixpath.commonpath([posixpath.dirname(arc) for arc in children])
                rebased = posixpath.relpath(directory, current_dir or ".")
                return f"]({quote(rebased, safe='/')}/{suffix})"
        if target_repo_rel in repo_to_archive:
            target_archive = repo_to_archive[target_repo_rel]
            rebased = posixpath.relpath(target_archive, current_dir or ".")
            return f"]({quote(rebased, safe='/')}{suffix})"
        if not git_object_exists(link_commit, target_repo_rel):
            raise ValueError(
                f"Externally pinned link target missing at {link_commit}: {target_repo_rel}"
            )
        kind = "tree" if name.endswith("/") else "blob"
        pinned = f"{REPO_URL}/{kind}/{link_commit}/{quote(target_repo_rel, safe='/')}{suffix}"
        return f"]({pinned})"

    rewritten = LINK_RE.sub(replace_link, text)
    return rewritten.encode("utf-8")


def write_zip_entry(
    zf: zipfile.ZipFile,
    arcname: str,
    data: bytes,
    date_time: tuple[int, int, int, int, int, int],
) -> None:
    info = zipfile.ZipInfo(filename=arcname, date_time=date_time)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    zf.writestr(info, data)


def export_pack(out_path: Path, ref: str, pillar: str | None) -> int:
    commit, date_time = resolve_commit(ref)
    repo_to_archive = collect_pack_entries(commit, pillar)

    records_by_pillar: dict[str, list[dict[str, str]]] = {p: [] for p in PILLARS}
    shared_records: list[dict[str, str]] = []
    archived_bytes: dict[str, bytes] = {}

    for repo_rel, arc_path in sorted(repo_to_archive.items()):
        raw_bytes = git_bytes("show", f"{commit}:{repo_rel}")
        if repo_rel.endswith(".md"):
            out_bytes = rewrite_markdown(repo_rel, raw_bytes, arc_path, commit, repo_to_archive)
        else:
            out_bytes = raw_bytes
        archived_bytes[arc_path] = out_bytes
        entry_record = {
            "source_path": repo_rel,
            "source_sha256": sha256_bytes(raw_bytes),
            "archive_path": arc_path,
            "archive_sha256": sha256_bytes(out_bytes),
        }
        if repo_rel in SHARED_FILES:
            shared_records.append(entry_record)
        else:
            owner = repo_rel.split("/")[2]
            # Keep per-pillar source-manifest archive_path relative to the pillar root
            # for compatibility with the existing pillar manifest format.
            pillar_rel = arc_path if pillar else arc_path.split("/", 1)[1]
            records_by_pillar[owner].append(
                {
                    **entry_record,
                    "archive_path": pillar_rel,
                }
            )

    names = [pillar] if pillar else list(PILLARS)
    for name in names:
        manifest = {
            "source": REPO_URL,
            "commit": commit,
            "skill": name,
            "files": records_by_pillar[name],
        }
        path = "source-manifest.json" if pillar else f"{name}/source-manifest.json"
        archived_bytes[path] = (json.dumps(manifest, indent=2) + "\n").encode()

    if not pillar:
        pack_manifest = {"source": REPO_URL, "commit": commit, "skills": names, "shared_docs": shared_records}
        archived_bytes["pack-manifest.json"] = (json.dumps(pack_manifest, indent=2) + "\n").encode()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
    with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arc_path in sorted(archived_bytes):
            write_zip_entry(zf, arc_path, archived_bytes[arc_path], date_time)
    tmp_path.replace(out_path)

    zip_digest = sha256_bytes(out_path.read_bytes())
    print(f"Exported {out_path} ({len(archived_bytes)} entries)")
    print(f"Commit:      {commit}")
    print(f"SHA-256:     {zip_digest}")
    return 0


def verify_pack(zip_path: Path, source_check: bool = False) -> int:
    if not zip_path.is_file():
        print(f"ERROR: Archive not found: {zip_path}", file=sys.stderr)
        return 1

    zip_digest = sha256_bytes(zip_path.read_bytes())
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()
        assert len(names) == len(set(names)), "Duplicate ZIP paths"
        assert all(not n.startswith("/") and ".." not in n.split("/") and "\\" not in n for n in names)
        entries = {name: zf.read(name) for name in names}

    standalone = "source-manifest.json" in entries
    pack_path = "source-manifest.json" if standalone else "pack-manifest.json"
    pack = json.loads(entries[pack_path])
    commit = pack["commit"]
    assert pack["source"] == REPO_URL and re.fullmatch(r"[0-9a-f]{40}", commit)
    expected = {pack_path}

    def verify_record(rec, path, source_path):
        assert path not in expected and path in entries, f"Missing or duplicated: {path}"
        expected.add(path)
        assert rec["source_path"] == source_path
        assert sha256_bytes(entries[path]) == rec["archive_sha256"], f"Digest mismatch: {path}"
        if source_check:
            raw = git_bytes("show", f"{commit}:{source_path}")
            assert sha256_bytes(raw) == rec["source_sha256"], f"Source digest mismatch: {path}"
            result = rewrite_markdown(source_path, raw, path, commit, mapping) if source_path.endswith(".md") else raw
            assert result == entries[path], f"Archive differs from the committed source: {path}"

    pillar = pack["skill"] if standalone else None
    assert pillar in (*PILLARS, None)
    mapping = collect_pack_entries(commit, pillar) if source_check else {}
    if not standalone:
        assert pack["skills"] == list(PILLARS)
        assert {rec["archive_path"] for rec in pack["shared_docs"]} == set(SHARED_FILES)
        for rec in pack["shared_docs"]:
            verify_record(rec, rec["archive_path"], rec["archive_path"])

    for name in [pillar] if standalone else PILLARS:
        prefix = "" if standalone else f"{name}/"
        manifest_path = prefix + "source-manifest.json"
        manifest = json.loads(entries[manifest_path])
        assert manifest["source"] == REPO_URL and manifest["commit"] == commit and manifest["skill"] == name
        expected.add(manifest_path)
        assert "SKILL.md" in {rec["archive_path"] for rec in manifest["files"]}
        for rec in manifest["files"]:
            path = rec["archive_path"]
            verify_record(rec, prefix + path, f".agents/skills/{name}/{path}")

    assert expected == set(entries), "Archive contains unlisted entries"
    if source_check:
        assert set(mapping.values()) == expected - {
            pack_path, *(f"{name}/source-manifest.json" for name in PILLARS)
        }, "Archive omits tracked source files"

    md_entries = {name: data.decode("utf-8") for name, data in entries.items() if name.endswith(".md")}
    anchors_cache = {name: heading_anchors(text) for name, text in md_entries.items()}

    for md_path, text in md_entries.items():
        base_dir = PurePosixPath(md_path).parent
        for link in LINK_RE.findall(text):
            if re.match(r"\w+://", link):
                assert "/blob/main/" not in link, f"Unpinned main URL in {md_path}: {link}"
                continue
            name, _, fragment = unquote(link).partition("#")
            if name:
                is_dir_link = name.endswith("/")
                resolved = posixpath.normpath(posixpath.join(base_dir.as_posix(), name))
                assert not resolved.startswith("..") and not resolved.startswith("/"), (
                    f"Escaping relative link in {md_path}: {link} -> {resolved}"
                )
                if is_dir_link:
                    prefix = resolved.rstrip("/") + "/"
                    assert any(entry.startswith(prefix) for entry in entries), (
                        f"Broken archive directory link in {md_path}: {link} -> {resolved}"
                    )
                    continue
            else:
                resolved = md_path
            assert resolved in entries, f"Broken archive link in {md_path}: {link} -> {resolved}"
            if fragment and resolved in anchors_cache:
                assert fragment in anchors_cache[resolved], (
                    f"Missing heading anchor in {md_path}: {link}"
                )

    print(f"PASS {zip_path} ({len(entries)} entries, commit {commit}, sha256 {zip_digest})")
    return 0


def main() -> int:
    if not __debug__:
        raise SystemExit("Run without Python optimisation so verification checks stay enabled.")
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path, help="Output ZIP path for portable skills pack")
    mode.add_argument("--verify", type=Path, help="Verify an exported portable skills pack ZIP")
    parser.add_argument("--ref", default="HEAD", help="Git ref recorded as the pack commit (default: HEAD)")
    parser.add_argument("--pillar", choices=PILLARS, help="Export one independently usable skill")
    parser.add_argument("--check-source", action="store_true", help="Also verify every archived byte against the recorded Git tree")
    args = parser.parse_args()
    try:
        if args.verify:
            return verify_pack(args.verify, args.check_source)
        return export_pack(args.out, args.ref, args.pillar)
    except (AssertionError, KeyError, ValueError, OSError, subprocess.CalledProcessError, zipfile.BadZipFile) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
