# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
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
import math
import os
from pathlib import Path
import posixpath
import re
import tempfile
import threading

from atelier import config, import_server, jobs
from atelier.handlers import audio_dsp, audio_labels, audio_subtitles, skinnames, wwise_bnk, wwise_events, wwise_pak, wwise_wem
from atelier.inflight import key_lock
from atelier.storage import atomic_json, publish_project_files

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
    "mute": False,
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
    if not (paks_dir if paks_dir is not None else config.PAKS) or not root.is_dir():
        return []
    # Sort ASCII ascending so base paks come before _P patch paks (later overrides earlier).
    paks = [p for p in root.iterdir() if p.is_file() and p.suffix.lower() == ".pak"
            and p.stem.lower() not in config.MODLOADER_STEMS]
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


def _subtitle_override(key: str, subtitle: str, label: str, event: str | None, project_dir: str | Path | None) -> tuple[Path, dict, dict]:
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
    return path, existing, entry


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
    path, existing, entry = _subtitle_override(key, subtitle, label, event, project_dir)
    atomic_json(path, existing)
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
    # One scan per game revision, even when a tray link and the browser open together.
    sig = _pak_sig(paks) + "|" + hashlib.sha256(config.get_aes_key().encode()).hexdigest()
    with key_lock("audio-catalogue", sig):
        return _scan_paks(paks, sig)


def _scan_paks(paks, sig):
    with _CACHE_LOCK:
        if _CATALOG_CACHE["key"] == sig and _CATALOG_CACHE["data"] is not None:
            return _CATALOG_CACHE["data"]

    banks: dict[str, dict] = {}
    streams: dict[str, dict] = {}
    info_files: list[dict] = []
    locres_files: list[dict] = []
    event_assets: set[str] = set()
    warnings: list[str] = []
    readers = {}

    for pak_path in paks:
        try:
            reader = wwise_pak.PakReader(pak_path)
        except Exception as exc:
            if "wwise" in pak_path.name.casefold():
                warnings.append(f"Could not read {pak_path.name}. {exc}")
            continue
        for entry_name in reader.names:
            entry_name = entry_name.replace("\\", "/")
            low = entry_name.casefold()
            if low.endswith((".bnk", ".wem", ".locres", "soundbanksinfo.json", "soundbanksinfo.xml")):
                # PakReader caches the directory only. Each payload gets its own file handle.
                readers[str(pak_path)] = reader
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
    # A numeric ID can be reused by several languages, or even by different
    # sources in one language. Only unambiguous pairs can back bank playback.
    by_media = {}
    for stream in stream_list:
        pair = (stream["media_id"], stream["locale"])
        by_media[pair] = None if pair in by_media else stream
    with _CACHE_LOCK:
        _CATALOG_CACHE.update(key=sig, data=data, readers=readers, by_media=by_media)
    return data


def _reader(catalogue, path):
    with _CACHE_LOCK:
        if _CATALOG_CACHE["data"] is catalogue:
            reader = _CATALOG_CACHE["readers"].get(path)
            if reader is not None:
                return reader
    return wwise_pak.PakReader(path)


def _matching_stream(catalogue, media_id, locale):
    key = str(media_id), locale
    with _CACHE_LOCK:
        if _CATALOG_CACHE["data"] is catalogue:
            return _CATALOG_CACHE["by_media"].get(key)
    matches = [s for s in catalogue["streams"] if (s["media_id"], s["locale"]) == key]
    return matches[0] if len(matches) == 1 else None


def _matches_language(locale, language):
    return (not locale or language == "all" or locale == language or
            (language == "english" and locale.casefold().split("(")[0].strip() == "english"))


def stream_page(query, language, category, offset=0, *, paks_dir=None, project_dir=None):
    """Filter at source. The full loose-media catalogue can exceed 50 MB."""
    catalogue = scan_audio_catalog(paks_dir)
    streams = catalogue["streams"]
    sheet = audio_labels.labels_for_streams(audio_labels.load(), streams)
    notes = load_custom_subtitles(project_dir)
    terms = query.casefold().split()
    clips, count = [], 0
    offset = max(0, offset)
    for stream in streams:
        if not _matches_language(stream["locale"], language):
            continue
        if category != "all" and stream["category"] != category:
            continue
        mid = stream["media_id"]
        note = notes.get(stream["game_rel"].casefold()) or notes.get(mid) or {}
        label = note.get("label") or sheet.get(mid, "")
        if terms:
            text = " ".join((mid, stream["group_label"], label, stream["locale"], stream["source_folder"],
                             note.get("subtitle", ""), note.get("event", ""))).casefold()
            if not all(term in text for term in terms):
                continue
        if offset <= count < offset + 100:
            clips.append({**{k: stream[k] for k in ("game_rel", "media_id", "locale", "group_label", "source_folder")},
                          "label": label, "label_source": "sheet" if label and not note.get("label") else "",
                          "subtitle": note.get("subtitle", ""), "subtitle_source": "custom" if note else ""})
        count += 1
    return {"ok": True, "catalogue_id": catalogue["catalogue_id"], "total": count, "clips": clips}


def subtitle_index(paks_dir: str | Path | None = None, project_dir: str | Path | None = None, *, find_text=False) -> audio_subtitles.SubtitleIndex:
    """Build or reuse cached ``.locres`` + ``SoundbanksInfo`` subtitle resolver merged with custom tags."""
    cat = scan_audio_catalog(paks_dir)
    sig = (cat["catalogue_id"], find_text)
    base_locres = {}
    base_bank_info = {}

    with _CACHE_LOCK:
        cached = _SUB_CACHE["index"] if _SUB_CACHE["key"] == sig else None

    if cached is None:
        # Free-text lookup is for manually authored notes only. A locres key or a
        # similar filename cannot tie a particular voice recording to a line.
        ordered_loc = sorted(
            cat.get("locres_files", []) if find_text else [],
            key=lambda item: (0 if "/en/" in item["entry"].lower() or item["entry"].lower().endswith("/en.locres") else 1, item["entry"].lower()),
        )
        for item in ordered_loc[:3]:
            try:
                raw = _reader(cat, item["pak_path"]).read_file(item["entry"])
                parsed = audio_subtitles.parse_locres(raw)
                for ns, kv in parsed.items():
                    base_locres.setdefault(ns, {}).update(kv)
            except Exception:
                continue
        for item in (cat.get("info_files") or [])[:4]:
            try:
                raw = _reader(cat, item["pak_path"]).read_file(item["entry"]).decode("utf-8", errors="ignore")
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
    if not source.get("locale") or not source.get("skin_id"):
        return {}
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


# These category identifiers are not localised by the game. They are
# navigation labels only, never inputs to the subtitle match.
_VOICE_CATEGORIES = {
    "互动语音": "Dialogue", "特殊互动语音": "Special dialogue",
    "顺利护送运载目标": "Escorting the convoy", "护送运载目标不顺利": "Convoy stalled",
    "单人语音": "Solo line", "特殊单人语音": "Special solo line", "特殊单人": "Special solo line",
    "特殊表情动作": "Emote", "受到伤害": "Taking damage", "击败": "Elimination",
    "特殊击败": "Special elimination", "重生": "Respawn", "地图彩蛋": "Map interaction",
    "复仇": "Revenge", "看到击败": "Witnessing an elimination", "看到被击败": "Witnessing a defeat",
    "三重击败": "Triple elimination", "五重击败": "Quintuple elimination", "团灭": "Team wipe",
    "看到狙击手": "Sniper spotted", "助攻击败": "Assist", "敌方人数优势": "Outnumbered",
    "切换角色语音": "Switching hero", "地形击败": "Environmental elimination",
    "近战击败": "Melee elimination", "大招击败": "Ultimate elimination", "连携技能": "Team-up",
    "看到敌人出现": "Enemy spotted", "感谢": "Thanks", "当前状态-低血量": "Low health",
    "当前状态-高血量": "High health", "标记场景位置-标记破碎地形": "Ping destructible terrain",
}


def verified_line(event_names, voice_lines):
    """Require a direct playback event and agreement across all named events."""
    if not event_names or not getattr(event_names, "has_direct_event", True):
        return {}
    lines = [voice_lines.get(name.casefold(), {}) for name in event_names]
    if not all(line.get("verified") is True and line.get("subtitle") for line in lines):
        return {}
    if len({line["subtitle"] for line in lines}) != 1:
        return {}
    line = lines[0]
    category = line.get("category")
    if category in _VOICE_CATEGORIES:
        return {**line, "category": _VOICE_CATEGORIES[category]}
    return line


def _clip_subtitle(index: audio_subtitles.SubtitleIndex, game_rel: str, media_id: int | str,
                   saved: dict | None, event_names: list[str], sheet_label: str, voice_lines: dict) -> dict:
    primary = next(iter(event_names), "")
    line = verified_line(event_names, voice_lines)
    fallback = {"subtitle": line.get("subtitle", ""), "label": primary, "event": primary,
                "source": "hero_voice" if line else "game_event" if primary else "",
                "voice_category": line.get("category", "")}
    imported = index.overrides.get(str(media_id)) or {}
    exact = index.overrides.get(game_rel.casefold()) or {}
    personal_label = exact.get("label", (saved or {}).get("label")) or imported.get("label")
    personal_subtitle = exact.get("subtitle", (saved or {}).get("subtitle")) or imported.get("subtitle")
    resolved = {**fallback, "label": personal_label or fallback["label"],
                "event": exact.get("event") or fallback["event"]}
    if personal_label:
        resolved["label_source"] = "custom"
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


def bank_streams(catalogue, bank, chunks, version):
    try:
        ids = wwise_bnk.streamed_ids(chunks, version)
    except ValueError:
        return {}
    return {mid: stream for mid in sorted(ids)
            if (stream := _matching_stream(catalogue, mid, bank["locale"]))}


def list_bank_clips(bank_rel: str, *, paks_dir: str | Path | None = None, project_dir: str | Path | None = None) -> dict:
    """List every embedded ``.wem`` clip in a SoundBank with codec, duration, subtitle & edit status."""
    cat = scan_audio_catalog(paks_dir)
    low = (bank_rel or "").replace("\\", "/").lstrip("/").casefold()
    matches = [b for b in cat["banks"] if low in (b["bank_id"], b["source_path"].casefold())]
    if not matches:
        matches = [b for b in cat["banks"] if low in (b["bank_rel"].casefold(), b["stem"].casefold())]
    bank = _select_source(matches, f"SoundBank '{bank_rel}'")

    bnk_bytes = _reader(cat, bank["pak_path"]).read_file(bank["bank_rel"])
    chunks = wwise_bnk.parse_chunks(bnk_bytes)
    parsed = wwise_bnk.describe_chunks(chunks)
    data = next((chunk.payload for chunk in chunks if chunk.tag == b"DATA"), b"")
    events = wwise_events.clip_names(chunks, parsed["version"], paks_dir=paks_dir, loose_names=cat["event_assets"])
    subs = subtitle_index(paks_dir, project_dir)
    # A streaming-only source has no DIDX entry. Give it the exact loose
    # route while retaining the bank's event and voice context for browsing.
    loose = bank_streams(cat, bank, chunks, parsed["version"])
    mids = [entry["media_id"] for entry in parsed["media"]] + list(loose)
    events_by_clip = {mid: _clip_events(subs, mid, events.get(mid)) for mid in mids}
    voice_lines = _voice_lines((name for names in events.values() for name in names), bank, paks_dir)
    sheet = audio_labels.load()
    edited = _edited_map(project_dir, catalog=cat)

    clips = []
    for entry in parsed["media"] + [{"media_id": mid, "valid": False, "size": 0, "stream": item}
                                    for mid, item in loose.items()]:
        mid = entry["media_id"]
        stream = entry.get("stream")
        gr = stream["game_rel"] if stream else audio_game_rel_for_bank_clip(bank["bank_id"], mid)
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
        label = audio_labels.label_for(sheet, bank["stem"], mid, event_names) if entry["valid"] or stream else ""
        sub_info = _clip_subtitle(subs, gr, mid, ed, event_names, label, voice_lines if events.get(mid) else {})
        clips.append({
            **_source_fields(stream or bank),
            "kind": "stream" if stream else "bank",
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
    clips, candidates, hierarchies = [], [], {}
    skipped_banks = 0
    for bank in catalogue["banks"]:
        entries = sheet.get(bank["stem"].casefold())
        if not entries:
            continue
        try:
            reader = _reader(catalogue, bank["pak_path"])
            chunks = wwise_bnk.parse_chunks(reader.read_file(bank["bank_rel"]))
            parsed = wwise_bnk.describe_chunks(chunks)
        except (LookupError, OSError, ValueError):
            skipped_banks += 1
            continue
        for item in parsed["media"]:
            mid = str(item["media_id"])
            if not item["valid"] or mid not in entries:
                continue
            qualified = any(event for event, _ in entries[mid])
            if qualified:
                hirc = next((chunk.payload for chunk in chunks if chunk.tag == b"HIRC"), None)
                if hirc:
                    hierarchies.setdefault(parsed["version"], {})[bank["bank_id"]] = hirc
            candidates.append((bank, mid, qualified))

    # Pass just the playback metadata to the native helper. This avoids
    # launching one process for every localised copy of every labelled bank.
    events = {}
    options = {"paks_dir": paks_dir, "loose_names": catalogue["event_assets"]}
    for version, group in hierarchies.items():
        if len(group) == 1:
            key, hirc = next(iter(group.items()))
            events[key] = wwise_events.clip_names([wwise_bnk.BnkChunk(b"HIRC", hirc)], version, **options)
        else:
            events.update(wwise_events.batch_clip_names(group, version, **options))
    subtitles = None
    for bank, mid, qualified in candidates:
        names = []
        if qualified:
            if subtitles is None:
                subtitles = subtitle_index(paks_dir)
            names = _clip_events(subtitles, mid, events.get(bank["bank_id"], {}).get(int(mid)))
        label = audio_labels.label_for(sheet, bank["stem"], mid, names)
        if label:
            clips.append({"game_rel": audio_game_rel_for_bank_clip(bank["bank_id"], mid),
                          "media_id": mid, "group_label": bank["group_label"], "locale": bank["locale"],
                          "category": bank["category"], "bank_stem": bank["stem"], "label": label,
                          "label_source": "sheet", "event_names": names})

    streams = catalogue["streams"]
    loose_labels = audio_labels.labels_for_streams(sheet, streams)
    for stream in streams:
        if label := loose_labels.get(stream["media_id"]):
            clips.append({**{key: stream[key] for key in ("game_rel", "media_id", "locale", "group_label", "category")},
                          "label": label, "label_source": "sheet"})
    return {"clips": clips, "has_labels": True, "skipped_banks": skipped_banks}


def _locate_clip(game_rel: str, paks_dir: str | Path | None, project_dir: str | Path | None, *, catalog=None) -> dict:
    requested = "/".join(config.validate_game_rel(game_rel))
    requested_meta = _read_edit_metadata(_project_audio_paths(requested, project_dir)[0])
    catalog = catalog or scan_audio_catalog(paks_dir)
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
                         bank_cache: dict | None = None) -> dict:
    """Locate original ``.wem`` bytes and target metadata for ``game_rel``."""
    catalog = scan_audio_catalog(paks_dir)
    source = _locate_clip(game_rel, paks_dir, project_dir, catalog=catalog)
    pak_path = source["pak_path"]
    reader = _reader(catalog, pak_path)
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
            version = wwise_bnk.parse_bkhd(chunks[0].payload)["version"]
            event_names = wwise_events.clip_names(chunks, version, paks_dir=paks_dir,
                                                 loose_names=catalog["event_assets"])
            source["event_names"] = event_names.get(media_id, [])
    else:
        source["wem_bytes"] = reader.read_file(source["pak_entry"])
    return source


def _original_wem(source, paks_dir=None):
    data = source["wem_bytes"]
    if (source["kind"] == "bank" and data.startswith(b"RIFF") and len(data) >= 12
            and int.from_bytes(data[4:8], "little") + 8 > len(data)):
        # A prefetch WEM contains the opening bytes of a larger loose stream.
        # Use it only when the exact language and media ID identify one stream.
        catalog = scan_audio_catalog(paks_dir)
        match = _matching_stream(catalog, source["media_id"], source["locale"])
        if match:
            reader = _reader(catalog, match["pak_path"])
            # A different recording can reuse the same ID and language.
            stream = reader.read_file(match["pak_entry"])
            if len(stream) > len(data) and stream.startswith(data):
                return stream
    return data


def _decode_original_wav_cached(wem_bytes: bytes, *, tools_dir: str | Path | None = None) -> bytes:
    digest = hashlib.sha256(wem_bytes).hexdigest()[:24]
    cache_dir = Path(config._CACHE) / "audio_preview"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = cache_dir / f"{digest}-single.wav"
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


def _mix_settings(settings):
    def number(key, low=0.0, high=5000.0):
        value = float(settings.get(key, DEFAULT_DSP[key]))
        if not math.isfinite(value):
            raise ValueError("Enter a finite value for each mix control.")
        return max(low, min(high, value))

    return {
        "match_lufs": bool(settings.get("match_lufs", True)),
        "mute": bool(settings.get("mute", False)),
        "gain_db": number("gain_db", -24, 24),
        "trim_start": number("trim_start", high=math.inf),
        "trim_end": number("trim_end", high=math.inf),
        "fade_in_ms": number("fade_in_ms"),
        "fade_out_ms": number("fade_out_ms"),
        "prefer_vorbis": bool(settings.get("prefer_vorbis", True)),
    }


def _render_mix(wav, original, dsp, *, tools_dir=None, original_wave=None):
    """Use the exact same signal path for audition, save, reopen and export."""
    info = wwise_wem.inspect_wem(original)
    target = None
    if dsp["match_lufs"] and not dsp["mute"]:
        if original_wave is None:
            decoded = _decode_original_wav_cached(original, tools_dir=tools_dir)
            original_wave = audio_dsp.waveform_peaks(decoded)
        target = original_wave["lufs"]
    return audio_dsp.process_audio(
        wav, target_rate=info["sample_rate"] or 48000, target_channels=info["channels"] or 2,
        trim_start=dsp["trim_start"], trim_end=dsp["trim_end"],
        fade_in_ms=dsp["fade_in_ms"], fade_out_ms=dsp["fade_out_ms"],
        match_lufs=target, gain_db=dsp["gain_db"], mute=dsp["mute"],
    )


def _prepare_edit(src, wav_bytes, dsp, paks_dir):
    if wav_bytes is None:
        if not src["saved_meta"] or not src["wav_path"].is_file():
            raise ValueError("Choose or drop an audio file before saving.")
        wav_bytes = src["wav_path"].read_bytes()
    settings = _mix_settings({**((src["saved_meta"] or {}).get("dsp") or {}), **(dsp or {})})
    processed, info = _render_mix(wav_bytes, _original_wem(src, paks_dir), settings)
    return settings, processed, audio_dsp.waveform_peaks(processed, lufs=info["lufs_after"])


def preview_audio_edit(game_rel, *, wav_bytes=None, dsp=None, paks_dir=None, project_dir=None):
    src = _resolve_clip_source(game_rel, paks_dir=paks_dir, project_dir=project_dir)
    _, processed, wave = _prepare_edit(src, wav_bytes, dsp, paks_dir)
    return processed, wave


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
    voice_lines = _voice_lines(src.get("event_names") or [], src, paks_dir)
    sub_info = _clip_subtitle(subs, src["game_rel"], src["media_id"], saved, event_names, label, voice_lines)

    orig_wave = None
    orig_error = ""
    try:
        orig_wav = _decode_original_wav_cached(original, tools_dir=tools_dir)
        orig_wave = audio_dsp.waveform_peaks(orig_wav)
    except Exception as exc:
        orig_error = str(exc)

    edited_wave = None
    dsp_settings = _mix_settings((saved or {}).get("dsp") or {})
    edited_error = ""
    if saved:
        try:
            proc_wav, meta = _render_mix(src["wav_path"].read_bytes(), original, dsp_settings,
                                         tools_dir=tools_dir, original_wave=orig_wave)
            edited_wave = audio_dsp.waveform_peaks(proc_wav, lufs=meta["lufs_after"])
        except (OSError, ValueError, RuntimeError) as exc:
            edited_error = str(exc)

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
        "edited_error": edited_error,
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
        dsp = _mix_settings(src["saved_meta"].get("dsp") or {})
        proc_wav, _ = _render_mix(src["wav_path"].read_bytes(), original, dsp, tools_dir=tools_dir)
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
    # Sidecars and project notes must share one spelling, including Windows 8.3 paths.
    root = Path(project_dir or config.get_import_root()).resolve()
    src = _resolve_clip_source(game_rel, paks_dir=paks_dir, project_dir=root)
    meta_path, wav_path = src["meta_path"], src["wav_path"]
    if wav_bytes is None and wav_b64:
        wav_bytes = base64.b64decode(wav_b64, validate=True)
    clean_dsp, _, wave = _prepare_edit(src, wav_bytes, dsp, paks_dir)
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
        "dsp": clean_dsp,
        "label": str(label if label is not None else ((src["saved_meta"] or {}).get("label") or "")).strip()[:120],
        "subtitle": str(subtitle if subtitle is not None else ((src["saved_meta"] or {}).get("subtitle") or "")).strip()[:400],
    }
    # Validate the entire recipe before replacing any part of a previous edit.
    # Publish the source, sidecar and optional note as one recoverable change.
    files = {meta_path: json.dumps(meta).encode()}
    if wav_bytes is not None:
        files[wav_path] = wav_bytes
    if meta["label"] or meta["subtitle"]:
        path, notes, _ = _subtitle_override(src["game_rel"].casefold(), meta["subtitle"], meta["label"], None, root)
        files[path] = json.dumps(notes).encode()
    with tempfile.TemporaryDirectory(prefix="atelier-audio-save-") as tmp:
        changes = []
        for i, (path, content) in enumerate(files.items()):
            staged = Path(tmp) / str(i)
            staged.write_bytes(content)
            before = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
            changes.append({"path": path.relative_to(root).as_posix(), "before": before, "source": staged})
        publish_project_files(str(root), changes)
    return {"ok": True, "game_rel": src["game_rel"], "meta": meta, "edited_wave": wave}


def reset_audio_edit(game_rel: str, *, paks_dir: str | Path | None = None, project_dir: str | Path | None = None) -> dict:
    try:
        source = _locate_clip(game_rel, paks_dir, project_dir)
    except LookupError:
        meta_path, wav_path = _project_audio_paths(game_rel, project_dir)
    else:
        meta_path, wav_path = source["meta_path"], source["wav_path"]
        game_rel = source["game_rel"]
    for path in (wav_path, meta_path):
        path.unlink(missing_ok=True)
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
    applied_paths: list[str] = []
    skipped: list[str] = []
    bank_groups: dict[str, dict] = {}
    pak_payloads: dict[str, bytes] = {}
    mount = "../../../"
    bank_cache: dict[tuple[str, str], tuple[bytes, list]] = {}

    for gr in audio_items or []:
        jobs.checkpoint()
        try:
            src = _resolve_clip_source(
                gr, paks_dir=paks_dir, project_dir=project_dir,
                bank_cache=bank_cache,
            )
            if not src["wav_path"].is_file() or not src["saved_meta"]:
                skipped.append(f"{os.path.basename(gr)}: replacement audio file missing")
                continue
            original = _original_wem(src, paks_dir)
            wem_info = wwise_wem.inspect_wem(original)
            dsp = _mix_settings(src["saved_meta"].get("dsp") or {})
            proc_wav, _ = _render_mix(src["wav_path"].read_bytes(), original, dsp, tools_dir=tools_dir)
            prefer_vorbis = wem_info["format_tag"] == 0xFFFF and (src["kind"] == "stream" or dsp["prefer_vorbis"])
            wem_out, codec_used = wwise_wem.encode_wav_to_wem(proc_wav, prefer_vorbis=prefer_vorbis, tools_dir=tools_dir)
            if src["kind"] == "stream" and wem_info["format_tag"] == 0xFFFF and codec_used != "Wwise Vorbis":
                # A loose replacement cannot change the plugin in its parent bank.
                raise ValueError("This stream requires the Wwise Vorbis encoder. Restore the audio tools and retry.")
            payload_path = src["source_path"]

            if src["kind"] == "bank":
                grp = bank_groups.setdefault(payload_path.casefold(), {
                    "bank_rel": src["bank_rel"],
                    "pak_path": src["pak_path"],
                    "payload_path": payload_path,
                    "replacements": {},
                    "labels": {},
                    "paths": {},
                })
                media_id = int(src["media_id"])
                grp["replacements"][media_id] = wem_out
                grp["paths"][media_id] = gr
                grp["labels"][media_id] = f"audio:{src['bank_stem']}/{src['media_id']} ({codec_used})"
            else:
                pak_payloads[payload_path] = wem_out
                applied_paths.append(gr)
                applied.append(f"audio:{src['media_id']} ({codec_used})")
        except Exception as exc:
            skipped.append(f"{os.path.basename(gr)}: {exc}")

    for grp in bank_groups.values():
        jobs.checkpoint()
        try:
            bank_key = (grp["pak_path"], grp["bank_rel"])
            orig_bnk, chunks = bank_cache[bank_key]
            hirc = next((part.payload for part in chunks if part.tag == b"HIRC"), None)
            if hirc and wwise_bnk.parse_bkhd(chunks[0].payload)["version"] == 145:
                hirc, _ = wwise_bnk.rewrite_sources(hirc, grp["replacements"])
            else:
                hirc = None
            repacked = wwise_bnk.repack_bnk(orig_bnk, grp["replacements"], hirc_payload=hirc)
            pak_payloads[grp["payload_path"]] = repacked
            applied.extend(grp["labels"].values())
            applied_paths.extend(grp["paths"].values())
        except Exception as exc:
            skipped.append(f"{grp['bank_rel']}: repack failed ({exc})")

    if not pak_payloads:
        return {"ok": False, "pak": None, "applied": applied, "skipped": skipped, "error": "No audio files staged."}

    pak_path = wwise_pak.write_loose_pak(out_pak_path, pak_payloads, mount=mount)
    return {"ok": True, "pak": pak_path, "applied": applied, "applied_paths": applied_paths, "skipped": skipped}
