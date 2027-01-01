# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Optional human-written clip labels from the Marvel Rivals audio spreadsheet."""
from collections import Counter
from io import BytesIO
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from atelier import config
from atelier.inflight import key_lock
from atelier.storage import atomic_json

SHEET_URL = "https://docs.google.com/spreadsheets/d/14gbnE0TD2O4e8zrn2jSJm9HsNl5vWxFYWm4ZsndQJlA"
_EXPORT_URL = SHEET_URL + "/export?format=xlsx"
_VERSION = 1
_DOWNLOAD_LIMIT = 2 * 1024 * 1024
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_SHEET_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_MEDIA = re.compile(r"([0-9]{1,10})(?:\s*-\s*(.+))?")
_KEY_AUDIO = re.compile(r"(.+?)\s*-\s*(bnk_[a-z0-9_]+)(?:\.bnk)?(?:\s*\[[^\]]*\])?\s*:\s*([0-9]{1,10})", re.I)
_initial_attempts: set[Path] = set()


class _SheetRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or not (target.hostname or "").endswith(".googleusercontent.com"):
            raise ValueError("Unexpected audio spreadsheet redirect.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download():
    request = Request(_EXPORT_URL, headers={"User-Agent": "Atelier-AudioStudio"})
    with build_opener(_SheetRedirect()).open(request, timeout=8) as response:
        data = response.read(_DOWNLOAD_LIMIT + 1)
    if len(data) > _DOWNLOAD_LIMIT:
        raise ValueError("Audio spreadsheet is too large.")
    return data


def _xml(archive, path):
    return ET.fromstring(archive.read(path))


def _text(node):
    return "".join(chunk.text or "" for chunk in node.iter(_NS + "t"))


def _rows(sheet, strings):
    for row in sheet.findall(f"{_NS}sheetData/{_NS}row"):
        values = {}
        for cell in row.findall(_NS + "c"):
            column = cell.get("r", "").rstrip("0123456789")
            if column not in ("A", "B", "C"):
                continue
            value = cell.findtext(_NS + "v") or ""
            cell_type = cell.get("t")
            if cell_type == "s" and value:
                index = int(value)
                value = strings[index] if 0 <= index < len(strings) else ""
            elif cell_type == "inlineStr":
                value = _text(cell)
            values[column] = value.strip()
        yield tuple(values.get(column, "") for column in "ABC")


def _add_label(banks, bank, media_id, description, event=""):
    media_id = int(media_id)
    label = " ".join(description.split())[:160]
    if (not 0 < media_id <= 0xffffffff or not any(char.isalnum() for char in label) or
            label.casefold() in {"unknown", "unidentified", "n/a"}):
        return
    candidates = banks.setdefault(bank, {}).setdefault(str(media_id), [])
    pair = [event, label]
    if pair not in candidates:
        candidates.append(pair)


def _collect_labels(rows, banks, *, loose):
    header = next((row for row in rows if any(row)), ("", "", ""))
    if not header[1].casefold().startswith("decimal wem id") or header[2].casefold() not in ("event", "voice line"):
        return
    bank = "" if loose else None
    for bank_cell, media_cell, description in rows:
        if bank_cell and not loose:
            token = bank_cell.split()[0].casefold().removesuffix(".bnk")
            bank = token if re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+)+", token) else None
        if bank is None or not (match := _MEDIA.fullmatch(media_cell)):
            continue
        hint = (match[2] or "").casefold().removesuffix(".wem")
        event = hint if "_" in hint and re.fullmatch(r"[a-z0-9_]+", hint) else ""
        _add_label(banks, bank, match[1], description, event)


def parse_workbook(data):
    banks = {}
    key_audio = {}
    try:
        with ZipFile(BytesIO(data)) as archive:
            members = archive.infolist()
            if len(members) > 512 or sum(member.file_size for member in members) > 32 * 1024 * 1024:
                raise ValueError("Audio spreadsheet is too large.")
            workbook = _xml(archive, "xl/workbook.xml")
            relations = {node.get("Id"): node.get("Target", "") for node in _xml(archive, "xl/_rels/workbook.xml.rels")}
            strings = ([_text(node) for node in _xml(archive, "xl/sharedStrings.xml")]
                       if "xl/sharedStrings.xml" in archive.namelist() else [])
            for tab in workbook.findall(f"{_NS}sheets/{_NS}sheet"):
                title = tab.get("name", "")
                loose = title.casefold() == "!! media sfx !!"
                key_list = title.casefold().startswith("!! key audios id list")
                if tab.get("state") in ("hidden", "veryHidden") or (title.startswith("!!") and not (loose or key_list)):
                    continue
                target = relations.get(tab.get(_SHEET_ID), "")
                path = target.lstrip("/") if target.startswith("/") else "xl/" + target
                if not re.fullmatch(r"xl/worksheets/[^/]+\.xml", path):
                    continue
                rows = _rows(_xml(archive, path), strings)
                if key_list:
                    for text, _, _ in rows:
                        if not text.startswith("#") and (match := _KEY_AUDIO.fullmatch(text)):
                            _add_label(key_audio, match[2].casefold(), match[3], match[1])
                else:
                    _collect_labels(rows, banks, loose=loose)
    except (BadZipFile, ET.ParseError, KeyError, RuntimeError) as exc:
        raise ValueError("Could not read the audio spreadsheet.") from exc
    for bank, media in key_audio.items():
        table = banks.setdefault(bank, {})
        for media_id, labels in media.items():
            table.setdefault(media_id, labels)
    return banks


def _cache_path():
    return Path(config._CACHE) / "audio-sheet-labels.json"


def load():
    try:
        doc = json.loads(_cache_path().read_text(encoding="utf-8"))
        if doc.get("version") == _VERSION and isinstance(doc.get("banks"), dict):
            return doc["banks"]
    except (OSError, AttributeError, ValueError):
        pass
    return {}


def refresh(*, initial=False):
    path = _cache_path()
    with key_lock(path):
        banks = load()
        cached = bool(banks)
        if not initial or (not banks and path not in _initial_attempts):
            if initial:
                _initial_attempts.add(path)
            try:
                fresh = parse_workbook(_download())
                if not fresh:
                    raise ValueError("The audio spreadsheet contains no matching label columns.")
                atomic_json(path, {"version": _VERSION, "banks": fresh})
            except (OSError, ValueError) as exc:
                if not banks and not initial:
                    raise ValueError("Could not load labels from the audio spreadsheet. Try again when online.") from exc
            else:
                banks, cached = fresh, False
        return {"labels": sum(len(media) for media in banks.values()), "cached": cached}


def label_for(banks, bank, media_id, events=()):
    candidates = banks.get(bank.casefold(), {}).get(str(media_id), [])
    known = {name.casefold() for name in events}
    exact = [label for event, label in candidates if event and event in known]
    eligible = exact or [label for event, label in candidates if not event or not known]
    unique = set(eligible)
    return unique.pop() if len(unique) == 1 else ""


def labels_for_streams(banks, streams):
    loose_ids = banks.get("", {})
    if not loose_ids:
        return {}
    counts = Counter(stream["media_id"] for stream in streams if stream["media_id"] in loose_ids)
    return {media_id: label for media_id, count in counts.items()
            if count == 1 and (label := label_for(banks, "", media_id))}
