"""Audio & Voice Line Studio backend: Wwise bank discovery, subtitle linking, preview & mod export.

Project edit layout (first-class Mod tray entries):
  - ``<project>/<audio_rel>.audio.json`` — sidecar recording target pak/bank/media_id, DSP settings
    (LUFS match, gain dB, trim, fade), friendly label and linked subtitle.
  - ``<project>/<audio_rel>.wav``        — user's uploaded PCM WAV source audio.

Subtitle notes (tags without replacing audio) persist separately in
``<project>/.atelier/audio_subtitles.json`` so tagging clips never pollutes the Mod tray.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import tempfile
import threading

from atelier import config, import_server, jobs
from atelier.handlers import audio_dsp, audio_labels, audio_subtitles, skinnames, wwise_bnk, wwise_events, wwise_pak, wwise_wem
from atelier.inflight import key_lock
from atelier.storage import atomic_json

_HERO_ID_RE = re.compile(r"(?<!\d)(10\d{2})(?!\d)")
_COSTUME_ID_RE = re.compile(r"(?<!\d)(\d{7})(?!\d)")
_LOCALE_FOLDER_RE = re.compile(r"[^()]+\([A-Za-z]{2}\)")
_BANK_TYPES = {
    "amb": ("music", "Ambience"),
    "announcer": ("ui", "Announcer"),
    "bgm": ("music", "Music"),
    "cutscene": ("other", "Cinematics"),
    "diaplay": ("other", "Display audio"),
    "display": ("other", "Display audio"),
    "hud": ("ui", "Interface"),
    "level": ("music", "Maps"),
    "map": ("music", "Maps"),
    "mus": ("music", "Music"),
    "music": ("music", "Music"),
    "npc": ("other", "Non-player characters"),
    "scene": ("music", "Maps"),
    "sfx": ("other", "Sound effects"),
    "ui": ("ui", "Interface"),
    "vo": ("other", "Voice lines"),
}
_CHARACTER_BANK_TYPES = {"diaplay", "display", "sfx", "vo"}
_CACHE_LOCK = threading.Lock()
_CATALOG_CACHE = {"key": None, "data": None}
_SUB_CACHE = {"key": None, "index": None}
_SHEET_CLIP_CACHE = {"catalogue": None, "sheet": None, "result": None}
_CUSTOM_SUBS_FILE = os.path.join(".atelier", "audio_subtitles.json")

DEFAULT_DSP = {
    "match_lufs": True,
    "gain_db": 0.0,
    "trim_start": 0.0,
    "trim_end": 0.0,
    "fade_in_ms": 0.0,
    "fade_out_ms": 15.0,
    "prefer_vorbis": True,
}


def _bank_labels(stem: str, source_path: str) -> dict:
    # The game's character banks are usually <type>_<seven-digit costume ID>.
    # Event costumes may have another ID earlier in the name, so use the last one.
    parts = stem.split("_")
    if parts[0].casefold() == "bnk":
        parts = parts[1:]
    family = next((part.casefold() for part in parts[:2] if part.casefold() in _BANK_TYPES), "")
    category, bank_type = _BANK_TYPES.get(family, ("other", ""))
    candidates = _COSTUME_ID_RE.findall(stem)
    skin_id = candidates[-1] if candidates else ""
    hero_id = skin_id[:4]
    hero = skinnames.char_name(hero_id) if hero_id else None
    if not hero and (family not in _CHARACTER_BANK_TYPES or not hero_id.startswith("10")):
        skin_id, hero_id = "", ""
        legacy = _HERO_ID_RE.search(stem) or _HERO_ID_RE.search(source_path.rpartition("/")[0])
        if legacy:
            hero_id = legacy.group()
            hero = skinnames.char_name(hero_id)

    if hero_id:
        hero = hero or f"Hero {hero_id}"
        costume = (skinnames.skin_name(skin_id) or skin_id) if skin_id else ""
        label = f"{hero} · {costume}" if costume and costume.casefold() != hero.casefold() else hero
        return {"category": "hero", "hero_id": hero_id, "skin_id": skin_id,
                "group_label": label, "bank_type": bank_type}

    label_parts = [part for part in parts if part.casefold() != family]
    label = " ".join(label_parts).title() or bank_type or stem
    return {"category": category, "hero_id": "", "skin_id": "",
            "group_label": label, "bank_type": bank_type}


def _stream_group(source_path: str) -> tuple[str, str, str]:
    directory = source_path.rpartition("/")[0]
    hero = _HERO_ID_RE.search(directory)
    if hero:
        hero_id = hero.group()
        return "hero", hero_id, skinnames.char_name(hero_id) or f"Hero {hero_id}"
    for part in re.split(r"[/_]", directory.casefold()):
        category, label = _BANK_TYPES.get(part, ("other", ""))
        if category != "other":
            return category, "", label
    return "other", "", "Streamed media"


def _pak_files(paks_dir: str | Path | None = None) -> list[Path]:
    root = Path(paks_dir if paks_dir is not None else config.PAKS)
    if not str(root) or not root.is_dir():
        return []
    # Sort ASCII ascending so base paks come before _P patch paks (later overrides earlier).
    paks = [p for p in root.iterdir() if p.is_file() and p.suffix.lower() == ".pak"]
    return sorted(paks, key=lambda p: p.name.casefold())


def _pak_sig(paks: list[Path]) -> str:
    parts = []
    for p in paks:
        try:
            st = p.stat()
            parts.append(f"{p.resolve()}:{st.st_size}:{st.st_mtime_ns}")
        except OSError:
            pass
    return "|".join(parts)


def _mounted_path(mount: str, entry: str) -> str:
    mount_dir = mount.replace("\\", "/").removeprefix("../../../").strip("/")
    entry = entry.replace("\\", "/").lstrip("/")
    return posixpath.normpath(f"/{mount_dir}/{entry}").lstrip("/")


def _describe_source(kind: str, source_path: str) -> dict:
    source_folder = source_path.rpartition("/")[0]
    locale = next((part for part in reversed(source_folder.split("/")) if _LOCALE_FOLDER_RE.fullmatch(part)), "")
    digest = hashlib.sha256(source_path.casefold().encode("utf-8")).hexdigest()[:32]
    return {
        f"{kind}_id": f"{kind}-{digest}",
        "source_path": source_path,
        "source_folder": source_folder,
        "locale": locale,
    }


def _source_fields(item: dict) -> dict:
    return {key: item[key] for key in ("bank_id", "stream_id", "source_path", "source_folder", "locale") if key in item}


def load_custom_subtitles(project_dir: str | Path | None = None) -> dict[str, dict]:
    merged: dict[str, dict] = {}
    # Optional global community subtitle map under Tools/audio/subtitles.json
    global_path = Path(config.TOOLS) / "audio" / "subtitles.json"
    for path in (global_path, Path(project_dir or config.get_import_root()) / _CUSTOM_SUBS_FILE):
        if path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    merged.update(raw)
            except Exception:
                pass
    return merged


def _save_subtitle_override(key: str, subtitle: str, label: str, event: str | None, project_dir: str | Path | None) -> dict:
    root = Path(project_dir or config.get_import_root())
    path = root / _CUSTOM_SUBS_FILE
    existing = _read_edit_metadata(path) or {}
    previous = existing.get(key)
    if event is None and isinstance(previous, dict):
        event = previous.get("event")
    entry = {
        "subtitle": str(subtitle or "").strip()[:400],
        "label": str(label or "").strip()[:120],
        "event": str(event or "").strip()[:120],
    }
    if not any(entry.values()):
        existing.pop(key, None)
    else:
        existing[key] = entry
    atomic_json(path, existing)
    return entry


def save_custom_subtitle(
    media_id: str,
    *,
    game_rel: str | None = None,
    subtitle: str = "",
    label: str = "",
    event: str = "",
    paks_dir: str | Path | None = None,
    project_dir: str | Path | None = None,
) -> dict:
    if game_rel:
        source = _locate_clip(game_rel, paks_dir, project_dir)
        game_rel, sid = source["game_rel"], source["media_id"]
    else:
        sid = str(media_id or "").replace(".wem", "").strip()
        if not sid:
            raise ValueError("Missing audio media ID.")
    key = game_rel.casefold() if game_rel else sid
    entry = _save_subtitle_override(key, subtitle, label, event, project_dir)
    return {"ok": True, "media_id": sid, **entry}


def import_subtitles(raw_text: str, filename: str = "", project_dir: str | Path | None = None) -> dict:
    parsed = audio_subtitles.parse_subtitle_map(raw_text, filename)
    if not parsed:
        raise ValueError("No valid subtitle entries found. Expected JSON or CSV/TSV with media_id and subtitle columns.")
    root = Path(project_dir or config.get_import_root())
    path = root / _CUSTOM_SUBS_FILE
    existing = {}
    if path.is_file():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            existing = {}
    if not isinstance(existing, dict):
        existing = {}
    existing.update(parsed)
    atomic_json(path, existing)
    return {"ok": True, "imported_count": len(parsed), "total_custom": len(existing)}


def scan_audio_catalog(paks_dir: str | Path | None = None) -> dict:
    """Scan game ``.pak`` archives for Wwise ``.bnk`` SoundBanks, loose ``.wem`` streams, and metadata."""
    paks = _pak_files(paks_dir)
    sig = _pak_sig(paks)
    with _CACHE_LOCK:
        if _CATALOG_CACHE["key"] == sig and _CATALOG_CACHE["data"] is not None:
            return _CATALOG_CACHE["data"]

    banks: dict[str, dict] = {}
    streams: dict[str, dict] = {}
    info_files: list[dict] = []
    locres_files: list[dict] = []
    event_assets: set[str] = set()
    warnings: list[str] = []

    for pak_path in paks:
        try:
            reader = wwise_pak.PakReader(pak_path)
        except Exception:
            # Skip non-readable or IoStore stub paks silently (IoStore .pak stubs often have 0 loose entries).
            continue
        for entry_name in reader.names:
            entry_name = entry_name.replace("\\", "/")
            low = entry_name.casefold()
            if low.endswith(".bnk"):
                stem = posixpath.basename(entry_name)[:-4]
                source_path = _mounted_path(reader.mount, entry_name)
                banks[source_path.casefold()] = {
                    **_describe_source("bank", source_path),
                    **_bank_labels(stem, source_path),
                    "bank_rel": entry_name,
                    "stem": stem,
                    "pak_path": str(pak_path),
                    "pak_name": pak_path.name,
                    "mount": reader.mount,
                }
            elif low.endswith(".wem"):
                stem = posixpath.basename(entry_name)[:-4]
                source_path = _mounted_path(reader.mount, entry_name)
                cat, hid, group_label = _stream_group(source_path)
                source = _describe_source("stream", source_path)
                streams[source_path.casefold()] = {
                    **source,
                    "game_rel": f"Audio/Streams/{source['stream_id']}",
                    "pak_entry": entry_name,
                    "media_id": stem,
                    "pak_path": str(pak_path),
                    "pak_name": pak_path.name,
                    "mount": reader.mount,
                    "category": cat,
                    "hero_id": hid,
                    "group_label": group_label,
                }
            elif low.endswith(("soundbanksinfo.json", "soundbanksinfo.xml")):
                info_files.append({"pak_path": str(pak_path), "entry": entry_name})
            elif low.endswith(".locres"):
                locres_files.append({"pak_path": str(pak_path), "entry": entry_name})
            elif low.endswith(".uasset") and (event_name := wwise_events.asset_name(_mounted_path(reader.mount, entry_name))):
                event_assets.add(event_name)

    bank_list = sorted(banks.values(), key=lambda b: (b["category"] != "hero", b["group_label"].casefold(), b["stem"].casefold()))
    stream_list = sorted(streams.values(), key=lambda s: (s["category"] != "hero", s["group_label"].casefold(), s["media_id"].casefold()))
    data = {
        "ok": True,
        "catalogue_id": hashlib.sha256(os.fsencode(sig)).hexdigest(),
        "banks": bank_list,
        "streams": stream_list,
        "info_files": info_files,
        "locres_files": locres_files,
        "event_assets": tuple(sorted(event_assets)),
        "warnings": warnings,
        "tools": wwise_wem.audio_tools_status(),
    }
    with _CACHE_LOCK:
        _CATALOG_CACHE["key"] = sig
        _CATALOG_CACHE["data"] = data
    return data


def subtitle_index(paks_dir: str | Path | None = None, project_dir: str | Path | None = None) -> audio_subtitles.SubtitleIndex:
    """Build or reuse cached ``.locres`` + ``SoundbanksInfo`` subtitle resolver merged with custom tags."""
    cat = scan_audio_catalog(paks_dir)
    sig = _pak_sig(_pak_files(paks_dir))
    base_locres = {}
    base_bank_info = {}

    with _CACHE_LOCK:
        cached = _SUB_CACHE["index"] if _SUB_CACHE["key"] == sig else None

    if cached is None:
        # Prefer English localization first, then any other available .locres as fallback.
        ordered_loc = sorted(
            cat.get("locres_files") or [],
            key=lambda item: (0 if "/en/" in item["entry"].lower() or item["entry"].lower().endswith("/en.locres") else 1, item["entry"].lower()),
        )
        for item in ordered_loc[:3]:
            try:
                raw = wwise_pak.PakReader(item["pak_path"]).read_file(item["entry"])
                parsed = audio_subtitles.parse_locres(raw)
                for ns, kv in parsed.items():
                    base_locres.setdefault(ns, {}).update(kv)
            except Exception:
                continue
        for item in (cat.get("info_files") or [])[:4]:
            try:
                raw = wwise_pak.PakReader(item["pak_path"]).read_file(item["entry"]).decode("utf-8", errors="ignore")
                parsed = (
                    audio_subtitles.parse_soundbanks_info_json(raw)
                    if item["entry"].lower().endswith(".json")
                    else audio_subtitles.parse_soundbanks_info_xml(raw)
                )
                base_bank_info.update(parsed)
            except Exception:
                continue
        base_index = audio_subtitles.SubtitleIndex(base_locres, base_bank_info)
        with _CACHE_LOCK:
            _SUB_CACHE["key"] = sig
            _SUB_CACHE["index"] = base_index
    else:
        base_index = cached

    return base_index.with_overrides(load_custom_subtitles(project_dir))


def _voice_lines(events, source: dict, paks_dir) -> dict:
    return import_server.voice_lines(events, hero_id=source.get("hero_id", ""),
                                    skin_id=source.get("skin_id", ""), locale=source.get("locale", ""),
                                    paks_dir=paks_dir)


def _clip_events(index, media_id, names):
    if names:
        return names
    try:
        media_id = int(media_id)
    except (TypeError, ValueError):
        return []
    return index.bank_info.get(media_id, {}).get("events") or []


def _clip_subtitle(index: audio_subtitles.SubtitleIndex, game_rel: str, media_id: int | str,
                   saved: dict | None, event_names: list[str], sheet_label: str, voice_lines: dict) -> dict:
    primary = next(iter(event_names), "")
    match = next(((name, voice_lines[name.casefold()]) for name in event_names if name.casefold() in voice_lines), None)
    fallback = index.resolve(media_id, event_hint=primary)
    custom_label = fallback["label"] if fallback["source"] == "custom" else ""
    if match:
        event, line = match
        fallback["voice_category"] = line.get("category", "")
        if line.get("subtitle") and not (fallback["source"] == "custom" and fallback["subtitle"]):
            fallback.update(subtitle=line["subtitle"], source="hero_voice", event=event)
    if primary:
        fallback["label"] = fallback["label"] or primary
        fallback["event"] = fallback["event"] or primary
        fallback["source"] = fallback["source"] or "game_event"
    exact = index.overrides.get(game_rel.casefold()) or {}
    personal_label = exact.get("label") or (saved or {}).get("label") or custom_label
    personal_subtitle = exact.get("subtitle") or (saved or {}).get("subtitle")
    resolved = {**fallback, "label": personal_label or fallback["label"],
                "event": exact.get("event") or fallback["event"]}
    if personal_subtitle:
        resolved.update(subtitle=personal_subtitle, source="custom")
    if sheet_label and not personal_label:
        resolved.update(label=sheet_label, label_source="sheet")
    return resolved


def _project_audio_paths(game_rel: str, project_dir: str | Path | None = None) -> tuple[Path, Path]:
    base = config.project_base(game_rel, str(project_dir) if project_dir else None)
    return Path(base + ".audio.json"), Path(base + ".wav")


def _read_edit_metadata(path: Path) -> dict | None:
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return meta if isinstance(meta, dict) and meta else None


def _edited_map(project_dir: str | Path | None = None, *, catalog: dict | None = None) -> dict[str, dict]:
    root = Path(project_dir or config.get_import_root())
    out: dict[str, dict] = {}
    if not root.is_dir():
        return out
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".atelier", ".atelier-trash")]
        for fname in files:
            if not fname.endswith(".audio.json"):
                continue
            meta = _read_edit_metadata(Path(dirpath) / fname)
            if not meta or not isinstance(gr := meta.get("game_rel"), str) or not gr:
                continue
            route = gr
            if catalog is not None:
                try:
                    _, item, media_id, route, _ = _find_clip_source(gr, catalog, meta)
                    meta = {**meta, **_source_fields(item), "game_rel": route, "media_id": media_id,
                            "hero_id": item["hero_id"], "group_label": item["group_label"]}
                except (LookupError, ValueError):
                    pass
            # Prefer a canonical sidecar if a project already contains both versions of an edit.
            if route.casefold() not in out or gr.casefold() == route.casefold():
                out[route.casefold()] = meta
    return out


def audio_game_rel_for_bank_clip(bank_id: str, media_id: int | str) -> str:
    return f"Audio/Banks/{bank_id}/{media_id}"


def _select_source(matches: list[dict], label: str) -> dict:
    if not matches:
        raise LookupError(f"{label} was not found in your game paks.")
    if len(matches) != 1:
        raise LookupError(f"{label} matches multiple files. Select the exact source in Audio Studio.")
    return matches[0]


def _find_clip_source(game_rel: str, catalog: dict, saved_meta: dict | None) -> tuple[str, dict, str, str, str]:
    parts = config.validate_game_rel(game_rel)
    section = [part.casefold() for part in parts[:2]]
    if len(parts) == 4 and section == ["audio", "banks"]:
        kind, items = "bank", catalog["banks"]
        alias_field, entry_field = "stem", "bank_rel"
        media_id = str(int(parts[3]))
    elif len(parts) == 3 and section == ["audio", "streams"]:
        kind, items = "stream", catalog["streams"]
        alias_field, entry_field = "media_id", "pak_entry"
        media_id = ""
    else:
        raise ValueError(f"Unrecognised audio asset path: {game_rel}")

    key = parts[2].casefold()
    matches = [item for item in items if item[f"{kind}_id"] == key]
    if not matches:
        matches = [item for item in items if item[alias_field].casefold() == key]
        if saved_meta:
            saved_path = saved_meta.get("source_path")
            saved_entry = saved_meta.get(entry_field)
            if isinstance(saved_path, str) and saved_path:
                matches = [item for item in matches if item["source_path"].casefold() == saved_path.casefold()]
            elif isinstance(saved_entry, str) and saved_entry:
                mount = saved_meta.get("mount")
                if isinstance(mount, str) and mount:
                    path = _mounted_path(mount, saved_entry).casefold()
                    matches = [item for item in matches if item["source_path"].casefold() == path]
                else:
                    entry = saved_entry.replace("\\", "/").lstrip("/").casefold()
                    matches = [item for item in matches if item[entry_field].casefold() == entry]
    item = _select_source(matches, f"Audio source '{parts[2]}'")
    if kind == "bank":
        canonical = audio_game_rel_for_bank_clip(item["bank_id"], media_id)
        legacy = audio_game_rel_for_bank_clip(item["stem"], media_id)
        return kind, item, media_id, canonical, legacy
    return kind, item, item["media_id"], item["game_rel"], f"Audio/Streams/{item['media_id']}"


def list_bank_clips(bank_rel: str, *, paks_dir: str | Path | None = None, project_dir: str | Path | None = None) -> dict:
    """List every embedded ``.wem`` clip in a SoundBank with codec, duration, subtitle & edit status."""
    cat = scan_audio_catalog(paks_dir)
    low = (bank_rel or "").replace("\\", "/").lstrip("/").casefold()
    matches = [b for b in cat["banks"] if low in (b["bank_id"], b["source_path"].casefold())]
    if not matches:
        matches = [b for b in cat["banks"] if low in (b["bank_rel"].casefold(), b["stem"].casefold())]
    bank = _select_source(matches, f"SoundBank '{bank_rel}'")

    bnk_bytes = wwise_pak.PakReader(bank["pak_path"]).read_file(bank["bank_rel"])
    chunks = wwise_bnk.parse_chunks(bnk_bytes)
    parsed = wwise_bnk.describe_chunks(chunks)
    data = next((chunk.payload for chunk in chunks if chunk.tag == b"DATA"), b"")
    events = wwise_events.clip_names(chunks, parsed["version"], paks_dir=paks_dir, loose_names=cat["event_assets"])
    subs = subtitle_index(paks_dir, project_dir)
    events_by_clip = {entry["media_id"]: _clip_events(subs, entry["media_id"], events.get(entry["media_id"]))
                      for entry in parsed["media"]}
    voice_lines = _voice_lines((name for names in events_by_clip.values() for name in names), bank, paks_dir)
    sheet = audio_labels.load()
    edited = _edited_map(project_dir, catalog=cat)

    clips = []
    for entry in parsed["media"]:
        mid = entry["media_id"]
        gr = audio_game_rel_for_bank_clip(bank["bank_id"], mid)
        wem_info = {"codec": "Unknown", "duration": 0.0, "sample_rate": 48000, "channels": 2}
        if entry["valid"]:
            try:
                offset = entry["offset"]
                wem_bytes = data[offset:offset + entry["size"]]
                wem_info = wwise_wem.inspect_wem(wem_bytes)
            except Exception:
                pass
        ed = edited.get(gr.casefold())
        event_names = events_by_clip[mid]
        label = audio_labels.label_for(sheet, bank["stem"], mid, event_names) if entry["valid"] else ""
        sub_info = _clip_subtitle(subs, gr, mid, ed, event_names, label, voice_lines)
        clips.append({
            **_source_fields(bank),
            "game_rel": gr,
            "media_id": str(mid),
            "bank_rel": bank["bank_rel"],
            "bank_stem": bank["stem"],
            "hero_id": bank["hero_id"],
            "group_label": bank["group_label"],
            "size": entry["size"],
            "codec": wem_info.get("codec", "Unknown"),
            "duration": wem_info.get("duration", 0.0),
            "sample_rate": wem_info.get("sample_rate", 48000),
            "channels": wem_info.get("channels", 2),
            "subtitle": sub_info.get("subtitle", ""),
            "label": sub_info.get("label", ""),
            "label_source": sub_info.get("label_source", ""),
            "event": sub_info.get("event", ""),
            "event_names": event_names,
            "voice_category": sub_info.get("voice_category", ""),
            "subtitle_source": sub_info.get("source", ""),
            "edited": ed is not None,
        })
    return {
        "ok": True,
        "bank": bank,
        "clip_count": len(clips),
        "clips": clips,
        "tools": wwise_wem.audio_tools_status(),
    }


def list_sheet_clips(*, paks_dir: str | Path | None = None) -> dict:
    """Resolve workbook labels to exact installed audio sources without decoding clips."""
    paks_dir = config.PAKS if paks_dir is None else paks_dir
    sheet = audio_labels.load()
    catalogue = scan_audio_catalog(paks_dir)
    catalogue_id = catalogue["catalogue_id"]
    if not sheet:
        return {"catalogue_id": catalogue_id, "clips": [], "has_labels": False, "skipped_banks": 0}
    with key_lock("audio-sheet-clips"):
        if _SHEET_CLIP_CACHE["catalogue"] is catalogue and _SHEET_CLIP_CACHE["sheet"] == sheet:
            return _SHEET_CLIP_CACHE["result"]
        result = {"catalogue_id": catalogue_id, **_match_sheet_clips(catalogue, sheet, paks_dir)}
        if not result["skipped_banks"]:
            _SHEET_CLIP_CACHE.update(catalogue=catalogue, sheet=sheet, result=result)
        return result


def _match_sheet_clips(catalogue, sheet, paks_dir):
    clips, readers = [], {}
    subtitles = None
    skipped_banks = 0
    for bank in catalogue["banks"]:
        entries = sheet.get(bank["stem"].casefold())
        if not entries:
            continue
        try:
            path = bank["pak_path"]
            if path not in readers:
                readers[path] = wwise_pak.PakReader(path)
            chunks = wwise_bnk.parse_chunks(readers[path].read_file(bank["bank_rel"]))
            parsed = wwise_bnk.describe_chunks(chunks)
        except (LookupError, OSError, ValueError):
            skipped_banks += 1
            continue
        events = None
        for item in parsed["media"]:
            media_id = str(item["media_id"])
            if not item["valid"] or media_id not in entries:
                continue
            # Event-qualified rows use the same matching rules as the normal bank browser.
            if any(event for event, _ in entries[media_id]):
                if subtitles is None:
                    subtitles = subtitle_index(paks_dir)
                if events is None:
                    events = wwise_events.clip_names(chunks, parsed["version"], paks_dir=paks_dir,
                                                     loose_names=catalogue["event_assets"])
                names = _clip_events(subtitles, item["media_id"], events.get(item["media_id"]))
            else:
                names = []
            label = audio_labels.label_for(sheet, bank["stem"], media_id, names)
            if label:
                clips.append({"game_rel": audio_game_rel_for_bank_clip(bank["bank_id"], media_id),
                              "media_id": media_id, "group_label": bank["group_label"], "locale": bank["locale"],
                              "category": bank["category"],
                              "bank_stem": bank["stem"], "label": label, "label_source": "sheet", "event_names": names})

    streams = catalogue["streams"]
    loose_labels = audio_labels.labels_for_streams(sheet, streams)
    for stream in streams:
        if label := loose_labels.get(stream["media_id"]):
            clips.append({**{key: stream[key] for key in ("game_rel", "media_id", "locale", "group_label", "category")},
                          "label": label, "label_source": "sheet"})
    return {"clips": clips, "has_labels": True, "skipped_banks": skipped_banks}


def _locate_clip(game_rel: str, paks_dir: str | Path | None, project_dir: str | Path | None) -> dict:
    requested = "/".join(config.validate_game_rel(game_rel))
    requested_meta = _read_edit_metadata(_project_audio_paths(requested, project_dir)[0])
    catalog = scan_audio_catalog(paks_dir)
    kind, item, media_id, canonical, legacy = _find_clip_source(requested, catalog, requested_meta)
    meta_path, wav_path = _project_audio_paths(canonical, project_dir)
    saved_meta = requested_meta if requested == canonical else _read_edit_metadata(meta_path)
    storage_rel = canonical
    if saved_meta is None:
        if requested.casefold() != canonical.casefold():
            legacy = requested
        legacy_paths = _project_audio_paths(legacy, project_dir)
        legacy_meta = requested_meta if legacy == requested else _read_edit_metadata(legacy_paths[0])
        if legacy_meta:
            try:
                _, _, _, legacy_target, _ = _find_clip_source(legacy, catalog, legacy_meta)
            except LookupError:
                legacy_target = None
            if legacy_target == canonical:
                storage_rel = legacy
                meta_path, wav_path = legacy_paths
                saved_meta = legacy_meta

    return {
        **item,
        "kind": kind,
        "game_rel": canonical,
        "media_id": media_id,
        "bank_stem": item.get("stem", ""),
        "saved_meta": saved_meta,
        "meta_path": meta_path,
        "wav_path": wav_path,
        "storage_rel": storage_rel,
    }


def _resolve_clip_source(game_rel: str, *, paks_dir: str | Path | None = None,
                         project_dir: str | Path | None = None, include_events: bool = False,
                         pak_readers: dict | None = None, bank_cache: dict | None = None) -> dict:
    """Locate original ``.wem`` bytes and target metadata for ``game_rel``."""
    source = _locate_clip(game_rel, paks_dir, project_dir)
    pak_path = source["pak_path"]
    if pak_readers is not None:
        reader = pak_readers.get(pak_path)
        if reader is None:
            reader = wwise_pak.PakReader(pak_path)
            pak_readers[pak_path] = reader
    else:
        reader = wwise_pak.PakReader(pak_path)
    if source["kind"] == "bank":
        bank_key = (pak_path, source["bank_rel"])
        if bank_cache is not None and bank_key in bank_cache:
            bank, chunks = bank_cache[bank_key]
        else:
            bank = reader.read_file(source["bank_rel"])
            chunks = wwise_bnk.parse_chunks(bank)
            if bank_cache is not None:
                bank_cache[bank_key] = (bank, chunks)
        media_id = int(source["media_id"])
        source["wem_bytes"] = wwise_bnk.extract_media(chunks, media_id)
        if include_events:
            catalog = scan_audio_catalog(paks_dir)
            version = wwise_bnk.parse_bkhd(chunks[0].payload)["version"]
            event_names = wwise_events.clip_names(chunks, version, paks_dir=paks_dir,
                                                 loose_names=catalog["event_assets"])
            source["event_names"] = event_names.get(media_id, [])
    else:
        source["wem_bytes"] = reader.read_file(source["pak_entry"])
    return source


def _original_wem(source, paks_dir=None, pak_readers: dict | None = None):
    data = source["wem_bytes"]
    if (source["kind"] == "bank" and data.startswith(b"RIFF") and len(data) >= 12
            and int.from_bytes(data[4:8], "little") + 8 > len(data)):
        # A prefetch WEM contains the opening bytes of a larger loose stream.
        # Use it only when the exact language and media ID identify one stream.
        matches = [item for item in scan_audio_catalog(paks_dir)["streams"]
                   if str(item["media_id"]) == str(source["media_id"]) and item["locale"] == source["locale"]]
        if len(matches) == 1:
            match = matches[0]
            mpak = match["pak_path"]
            if pak_readers is not None:
                reader = pak_readers.get(mpak)
                if reader is None:
                    reader = wwise_pak.PakReader(mpak)
                    pak_readers[mpak] = reader
            else:
                reader = wwise_pak.PakReader(mpak)
            # A different recording can reuse the same ID and language.
            stream = reader.read_file(match["pak_entry"])
            if len(stream) > len(data) and stream.startswith(data):
                return stream
    return data


def _decode_original_wav_cached(wem_bytes: bytes, *, tools_dir: str | Path | None = None) -> bytes:
    digest = hashlib.sha256(wem_bytes).hexdigest()[:24]
    cache_dir = Path(config._CACHE) / "audio_preview"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = cache_dir / f"{digest}.wav"
    with key_lock(cached):
        if cached.is_file():
            return cached.read_bytes()
        wav_bytes = wwise_wem.decode_wem_to_wav(wem_bytes, tools_dir=tools_dir)
        fd, name = tempfile.mkstemp(dir=cache_dir, suffix=".wav.tmp")
        tmp = Path(name)
        try:
            with os.fdopen(fd, "wb") as temp:
                temp.write(wav_bytes)
            os.replace(tmp, cached)
        finally:
            tmp.unlink(missing_ok=True)
        return wav_bytes


def inspect_clip(game_rel: str, *, paks_dir: str | Path | None = None, project_dir: str | Path | None = None, tools_dir: str | Path | None = None) -> dict:
    """Return full studio metadata, original & edited waveform envelopes, subtitle, and DSP settings."""
    src = _resolve_clip_source(game_rel, paks_dir=paks_dir, project_dir=project_dir, include_events=True)
    original = _original_wem(src, paks_dir)
    wem_info = wwise_wem.inspect_wem(original)
    subs = subtitle_index(paks_dir, project_dir)
    saved = src["saved_meta"]
    event_names = _clip_events(subs, src["media_id"], src.get("event_names"))
    sheet = audio_labels.load()
    label = audio_labels.label_for(sheet, src["bank_stem"], src["media_id"], event_names)
    if label and src["kind"] == "stream":
        streams = scan_audio_catalog(paks_dir)["streams"]
        label = audio_labels.labels_for_streams(sheet, streams).get(src["media_id"], "")
    voice_lines = _voice_lines(event_names, src, paks_dir)
    sub_info = _clip_subtitle(subs, src["game_rel"], src["media_id"], saved, event_names, label, voice_lines)

    orig_wave = None
    orig_error = ""
    try:
        orig_wav = _decode_original_wav_cached(original, tools_dir=tools_dir)
        orig_wave = audio_dsp.waveform_peaks(orig_wav)
    except Exception as exc:
        orig_error = str(exc)

    edited_wave = None
    dsp_settings = {**DEFAULT_DSP, **((saved or {}).get("dsp") or {})}
    if saved and src["wav_path"].is_file():
        try:
            raw_edit = src["wav_path"].read_bytes()
            target_lufs = orig_wave["lufs"] if (dsp_settings.get("match_lufs") and orig_wave) else None
            proc_wav, _meta = audio_dsp.process_audio(
                raw_edit,
                target_rate=wem_info["sample_rate"] or 48000,
                target_channels=wem_info["channels"] or 2,
                trim_start=dsp_settings.get("trim_start", 0.0),
                trim_end=dsp_settings.get("trim_end", 0.0),
                fade_in_ms=dsp_settings.get("fade_in_ms", 0.0),
                fade_out_ms=dsp_settings.get("fade_out_ms", 15.0),
                match_lufs=target_lufs,
                gain_db=dsp_settings.get("gain_db", 0.0),
            )
            edited_wave = audio_dsp.waveform_peaks(proc_wav, lufs=_meta.get("lufs_after"))
        except Exception:
            pass

    return {
        **_source_fields(src),
        "ok": True,
        "game_rel": src["game_rel"],
        "media_id": src["media_id"],
        "kind": src["kind"],
        "bank_rel": src.get("bank_rel", ""),
        "bank_stem": src.get("bank_stem", ""),
        "hero_id": src.get("hero_id", ""),
        "skin_id": src.get("skin_id", ""),
        "group_label": src.get("group_label", ""),
        "wem": wem_info,
        "original_wave": orig_wave,
        "original_error": orig_error,
        "edited": bool(saved and src["wav_path"].is_file()),
        "edited_wave": edited_wave,
        "dsp": dsp_settings,
        "subtitle": sub_info.get("subtitle", ""),
        "label": sub_info.get("label", ""),
        "label_source": sub_info.get("label_source", ""),
        "event": sub_info.get("event", ""),
        "event_names": event_names,
        "voice_category": sub_info.get("voice_category", ""),
        "subtitle_source": sub_info.get("source", ""),
        "tools": wwise_wem.audio_tools_status(tools_dir),
    }


def clip_wav_bytes(game_rel: str, *, version: str = "original", paks_dir: str | Path | None = None, project_dir: str | Path | None = None, tools_dir: str | Path | None = None) -> bytes:
    """Return playable WAV bytes for ``original`` or processed ``edited`` playback."""
    src = _resolve_clip_source(game_rel, paks_dir=paks_dir, project_dir=project_dir)
    original = _original_wem(src, paks_dir)
    if version == "edited":
        if not src["wav_path"].is_file() or not src["saved_meta"]:
            raise FileNotFoundError("No edited audio saved for this clip yet.")
        wem_info = wwise_wem.inspect_wem(original)
        dsp = {**DEFAULT_DSP, **(src["saved_meta"].get("dsp") or {})}
        target_lufs = None
        if dsp.get("match_lufs"):
            try:
                orig_wav = _decode_original_wav_cached(original, tools_dir=tools_dir)
                target_lufs = audio_dsp.waveform_peaks(orig_wav)["lufs"]
            except Exception:
                target_lufs = None
        proc_wav, _ = audio_dsp.process_audio(
            src["wav_path"].read_bytes(),
            target_rate=wem_info["sample_rate"] or 48000,
            target_channels=wem_info["channels"] or 2,
            trim_start=dsp.get("trim_start", 0.0),
            trim_end=dsp.get("trim_end", 0.0),
            fade_in_ms=dsp.get("fade_in_ms", 0.0),
            fade_out_ms=dsp.get("fade_out_ms", 15.0),
            match_lufs=target_lufs,
            gain_db=dsp.get("gain_db", 0.0),
        )
        return proc_wav
    return _decode_original_wav_cached(original, tools_dir=tools_dir)


def save_audio_edit(
    game_rel: str,
    *,
    wav_bytes: bytes | None = None,
    wav_b64: str | None = None,
    dsp: dict | None = None,
    label: str | None = None,
    subtitle: str | None = None,
    paks_dir: str | Path | None = None,
    project_dir: str | Path | None = None,
) -> dict:
    """Save an uploaded replacement WAV and DSP recipe for an audio clip into the active project."""
    src = _resolve_clip_source(game_rel, paks_dir=paks_dir, project_dir=project_dir)
    meta_path, wav_path = src["meta_path"], src["wav_path"]
    meta_path.parent.mkdir(parents=True, exist_ok=True)

    raw_wav = wav_bytes
    if raw_wav is None and wav_b64:
        raw_wav = base64.b64decode(wav_b64)
    if raw_wav is not None:
        # Validate WAV structure before writing to disk.
        audio_dsp.read_wav_float(raw_wav)
        tmp = wav_path.with_suffix(".wav.tmp")
        tmp.write_bytes(raw_wav)
        os.replace(tmp, wav_path)
    elif not wav_path.is_file():
        raise ValueError("Choose or drop an audio file before saving.")

    clean_dsp = {
        **DEFAULT_DSP,
        **((src["saved_meta"] or {}).get("dsp") or {}),
        **(dsp or {}),
    }
    meta = {
        **_source_fields(src),
        "version": 1,
        "game_rel": src["storage_rel"],
        "kind": src["kind"],
        "media_id": src["media_id"],
        "bank_rel": src.get("bank_rel", ""),
        "bank_stem": src.get("bank_stem", ""),
        "pak_entry": src.get("pak_entry", ""),
        "mount": src.get("mount", "../../../"),
        "hero_id": src.get("hero_id", ""),
        "group_label": src.get("group_label", ""),
        "dsp": {
            "match_lufs": bool(clean_dsp.get("match_lufs", True)),
            "gain_db": max(-24.0, min(24.0, float(clean_dsp.get("gain_db", 0.0)))),
            "trim_start": max(0.0, float(clean_dsp.get("trim_start", 0.0))),
            "trim_end": max(0.0, float(clean_dsp.get("trim_end", 0.0))),
            "fade_in_ms": max(0.0, min(5000.0, float(clean_dsp.get("fade_in_ms", 0.0)))),
            "fade_out_ms": max(0.0, min(5000.0, float(clean_dsp.get("fade_out_ms", 15.0)))),
            "prefer_vorbis": bool(clean_dsp.get("prefer_vorbis", True)),
        },
        "label": str(label if label is not None else ((src["saved_meta"] or {}).get("label") or "")).strip()[:120],
        "subtitle": str(subtitle if subtitle is not None else ((src["saved_meta"] or {}).get("subtitle") or "")).strip()[:400],
    }
    atomic_json(meta_path, meta)
    if meta["label"] or meta["subtitle"]:
        _save_subtitle_override(src["game_rel"].casefold(), meta["subtitle"], meta["label"], None, project_dir)
    return {"ok": True, "game_rel": src["game_rel"], "meta": meta}


def reset_audio_edit(game_rel: str, *, paks_dir: str | Path | None = None, project_dir: str | Path | None = None) -> dict:
    try:
        source = _locate_clip(game_rel, paks_dir, project_dir)
    except LookupError:
        meta_path, wav_path = _project_audio_paths(game_rel, project_dir)
    else:
        meta_path, wav_path = source["meta_path"], source["wav_path"]
        game_rel = source["game_rel"]
    for p in (meta_path, wav_path):
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass
    return {"ok": True, "game_rel": game_rel}


def build_audio_pak(
    audio_items: list[str],
    out_pak_path: str | Path,
    *,
    paks_dir: str | Path | None = None,
    project_dir: str | Path | None = None,
    tools_dir: str | Path | None = None,
) -> dict:
    """Process, encode, repack SoundBanks, and package all selected audio edits into one UE5 v11 ``.pak``."""
    applied: list[str] = []
    skipped: list[str] = []
    bank_groups: dict[str, dict] = {}
    pak_payloads: dict[str, bytes] = {}
    mount = "../../../"
    pak_readers: dict[str, wwise_pak.PakReader] = {}
    bank_cache: dict[tuple[str, str], tuple[bytes, list]] = {}

    for gr in audio_items or []:
        jobs.checkpoint()
        try:
            src = _resolve_clip_source(
                gr, paks_dir=paks_dir, project_dir=project_dir,
                pak_readers=pak_readers, bank_cache=bank_cache,
            )
            if not src["wav_path"].is_file() or not src["saved_meta"]:
                skipped.append(f"{os.path.basename(gr)}: replacement audio file missing")
                continue
            original = _original_wem(src, paks_dir, pak_readers=pak_readers)
            wem_info = wwise_wem.inspect_wem(original)
            dsp = {**DEFAULT_DSP, **(src["saved_meta"].get("dsp") or {})}
            target_lufs = None
            if dsp.get("match_lufs"):
                try:
                    orig_wav = _decode_original_wav_cached(original, tools_dir=tools_dir)
                    target_lufs = audio_dsp.waveform_peaks(orig_wav)["lufs"]
                except Exception:
                    target_lufs = None

            proc_wav, _dsp_meta = audio_dsp.process_audio(
                src["wav_path"].read_bytes(),
                target_rate=wem_info["sample_rate"] or 48000,
                target_channels=wem_info["channels"] or 2,
                trim_start=dsp.get("trim_start", 0.0),
                trim_end=dsp.get("trim_end", 0.0),
                fade_in_ms=dsp.get("fade_in_ms", 0.0),
                fade_out_ms=dsp.get("fade_out_ms", 15.0),
                match_lufs=target_lufs,
                gain_db=dsp.get("gain_db", 0.0),
            )
            prefer_vorbis = bool(dsp.get("prefer_vorbis", True)) and wem_info["format_tag"] == 0xFFFF
            wem_out, codec_used = wwise_wem.encode_wav_to_wem(proc_wav, prefer_vorbis=prefer_vorbis, tools_dir=tools_dir)
            payload_path = src["source_path"]

            if src["kind"] == "bank":
                grp = bank_groups.setdefault(payload_path.casefold(), {
                    "bank_rel": src["bank_rel"],
                    "pak_path": src["pak_path"],
                    "payload_path": payload_path,
                    "replacements": {},
                    "labels": {},
                })
                media_id = int(src["media_id"])
                grp["replacements"][media_id] = wem_out
                grp["labels"][media_id] = f"audio:{src['bank_stem']}/{src['media_id']} ({codec_used})"
            else:
                pak_payloads[payload_path] = wem_out
                applied.append(f"audio:{src['media_id']} ({codec_used})")
        except Exception as exc:
            skipped.append(f"{os.path.basename(gr)}: {exc}")

    for grp in bank_groups.values():
        jobs.checkpoint()
        try:
            bank_key = (grp["pak_path"], grp["bank_rel"])
            if bank_key in bank_cache:
                orig_bnk = bank_cache[bank_key][0]
            else:
                reader = pak_readers.get(grp["pak_path"])
                if reader is None:
                    reader = wwise_pak.PakReader(grp["pak_path"])
                    pak_readers[grp["pak_path"]] = reader
                orig_bnk = reader.read_file(grp["bank_rel"])
            repacked = wwise_bnk.repack_bnk(orig_bnk, grp["replacements"])
            pak_payloads[grp["payload_path"]] = repacked
            applied.extend(grp["labels"].values())
        except Exception as exc:
            skipped.append(f"{grp['bank_rel']}: repack failed ({exc})")

    if not pak_payloads:
        return {"ok": False, "pak": None, "applied": applied, "skipped": skipped, "error": "No audio files staged."}

    pak_path = wwise_pak.write_loose_pak(out_pak_path, pak_payloads, mount=mount)
    return {"ok": True, "pak": pak_path, "applied": applied, "skipped": skipped}
