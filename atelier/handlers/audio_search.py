# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Incrementally search unopened SoundBanks. Cache only game metadata, never project notes."""
from collections import defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from atelier import config, import_server
from atelier.handlers import audio, audio_labels, wwise_bnk, wwise_events
from atelier.inflight import key_lock

_BATCH = 48
_PAGE = 100


def _read_banks(banks, catalogue, paks_dir):
    by_version = defaultdict(dict)
    media = {}
    for bank in banks:
        key = bank["bank_id"]
        try:
            reader = audio._reader(catalogue, bank["pak_path"])
            chunks = wwise_bnk.parse_chunks(reader.read_file(bank["bank_rel"]))
            sections = {chunk.tag: chunk.payload for chunk in chunks}
            version = wwise_bnk.parse_bkhd(sections[b"BKHD"])["version"]
            ids = [entry.media_id for entry in wwise_bnk.parse_didx(sections.get(b"DIDX", b""))]
            loose = audio.bank_streams(catalogue, bank, chunks, version)
            media[key] = (ids, loose)
            if sections.get(b"HIRC"):
                by_version[version][key] = sections[b"HIRC"]
        except (LookupError, ValueError, OSError):
            continue

    events = {}
    for version, hierarchies in by_version.items():
        resolved = wwise_events.batch_clip_names(hierarchies, version, paks_dir=paks_dir,
                                                  loose_names=catalogue["event_assets"])
        events.update(resolved)
    for bank in banks:
        key = bank["bank_id"]
        if key not in media:
            continue
        ids, loose = media[key]
        names = events.get(key, {})
        lines = audio._voice_lines((event for group in names.values() for event in group), bank, paks_dir)
        # Do not cache a failed event read as an empty bank.
        complete = key in events or not any(key in group for group in by_version.values())
        rows = []
        for mid in ids + list(loose):
            link = loose[mid]["game_rel"] if mid in loose else ""
            labels = names.get(mid, [])
            line = audio.verified_line(labels, lines)
            rows.append([str(mid), link, labels, line.get("subtitle", ""), line.get("category", "")])
        yield key, rows, complete


def _bank_text(b):
    return " ".join(b.get(k, "") for k in ("stem", "group_label", "bank_type", "hero_id",
                                          "skin_id", "locale", "source_folder")).casefold()


def _batch(db, candidates, start, revision, catalogue, paks_dir):
    # Walk already indexed banks in a single request. Bound new work so the
    # browser can stop on a changed query without running a full-game scan.
    available = {row[0] for row in db.execute("SELECT id FROM banks WHERE revision=?", (revision,))}
    pending = []
    end = start
    for bank, _ in candidates[start:]:
        if bank["bank_id"] not in available:
            if len(pending) == _BATCH:
                break
            pending.append(bank)
        end += 1
    partial = {}
    for key, rows, complete in _read_banks(pending, catalogue, paks_dir):
        if complete:
            db.execute("INSERT OR REPLACE INTO banks VALUES(?,?,?)",
                       (key, revision, json.dumps(rows, ensure_ascii=False, separators=(",", ":"))))
        else:
            partial[key] = rows
    db.commit()
    return end, partial


def search(query, language, category, cursor="0.0", *, hero="", bank_type="", paks_dir=None, project_dir=None):
    """Return a bounded page of playable results with a resumable bank and clip offset."""
    terms = query.casefold().split()
    if not terms:
        raise ValueError("Enter a media ID, event, subtitle or note.")
    start, offset = map(int, cursor.split("."))
    if start < 0 or offset < 0:
        raise ValueError("Invalid audio search position.")
    catalogue = audio.scan_audio_catalog(paks_dir)
    revision = catalogue["catalogue_id"]
    if import_server.available() and paks_dir is None:
        try:
            revision += import_server.source_version()
        except (OSError, import_server.ImportError):
            pass
    candidates = []
    for bank in catalogue["banks"]:
        if ((category != "all" and bank["category"] != category)
                or (hero and hero != bank["hero_id"]) or (bank_type and bank_type != bank["bank_type"])
                or not audio._matches_language(bank["locale"], language)):
            continue
        text = _bank_text(bank)
        rest = [term for term in terms if term not in text]
        if rest:  # Bank-only matches already appear in the browser.
            candidates.append((bank, rest))
    candidates.sort(key=lambda pair: (len(pair[1]), pair[0]["bank_type"] != "Voice lines"))
    notes = audio.load_custom_subtitles(project_dir)
    sheet = audio_labels.load()
    clips = []
    skipped = 0
    path = Path(config._CACHE) / "audio-search-v2.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db:
        with key_lock(path):
            db.execute("CREATE TABLE IF NOT EXISTS banks(id TEXT PRIMARY KEY, revision TEXT, rows TEXT)")
            end, partial = _batch(db, candidates, start, revision, catalogue, paks_dir)
        next_cursor = f"{end}.0" if end < len(candidates) else None
        for i in range(start, end):
            bank, rest = candidates[i]
            key = bank["bank_id"]
            result = db.execute("SELECT rows FROM banks WHERE id=? AND revision=?", (key, revision)).fetchone()
            if result is None:
                skipped += 1
                rows = partial.get(key, ())
            else:
                rows = json.loads(result[0])
            for j, (mid, route, names, subtitle, voice_category) in enumerate(rows):
                if i == start and j < offset:
                    continue
                gr = route or audio.audio_game_rel_for_bank_clip(key, mid)
                note = notes.get(gr.casefold()) or notes.get(mid) or {}
                label = note.get("label") or audio_labels.label_for(sheet, bank["stem"], mid, names)
                subtitle = note.get("subtitle") or subtitle
                text = " ".join((mid, label, subtitle, voice_category, *names)).casefold()
                if not all(term in text for term in rest):
                    continue
                if len(clips) == _PAGE:
                    next_cursor = f"{i}.{j}"
                    break
                clips.append({"game_rel": gr, "media_id": mid, "bank_stem": bank["stem"],
                              "group_label": bank["group_label"], "locale": bank["locale"],
                              "event_names": names, "label": label or next(iter(names), ""),
                              "label_source": "custom" if note.get("label") else "sheet" if label else "",
                              "subtitle": subtitle, "subtitle_source": "custom" if note.get("subtitle") else "hero_voice",
                              "voice_category": voice_category})
            else:
                continue
            break
    return {"ok": True, "catalogue_id": catalogue["catalogue_id"], "clips": clips, "next": next_cursor,
            "searched": end, "total": len(candidates), "skipped": skipped}
