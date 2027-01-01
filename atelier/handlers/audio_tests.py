# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Temporary in-game identification tests for Audio Studio SoundBank clips."""
import csv
from functools import lru_cache
from io import BytesIO, StringIO
from pathlib import Path
import re
import struct
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np

from atelier import config, jobs
from atelier.handlers import audio, audio_dsp, wwise_bnk, wwise_pak, wwise_wem


# Marvel Rivals uses version 145 banks. The structure sizes below match that version's
# Wwise AkBankSourceData (Sound and MusicTrack) and AkTrackSrcInfo (MusicTrack playlist).
_BANK_VERSION = 145
_SAMPLE_RATE = 16000
_DIGIT_ASSETS = Path(config.GUI_DIR) / "vendor" / "audio-test-digits"


@lru_cache(maxsize=1)
def _spoken_digits():
    digits = []
    for digit in range(10):
        samples, rate = audio_dsp.read_wav_float((_DIGIT_ASSETS / f"{digit}_jackson_5.wav").read_bytes())
        samples = audio_dsp.resample_audio(samples, rate, _SAMPLE_RATE)
        # Set a consistent peak level across digits while leaving headroom for the game mix.
        digits.append(samples * (0.8 / np.max(np.abs(samples))))
    return digits


def _marker(number: int | None) -> tuple[bytes, float]:
    if number is None:
        samples = np.zeros((_SAMPLE_RATE // 4, 1), dtype=np.float32)
    else:
        digits = _spoken_digits()
        gap = np.zeros((_SAMPLE_RATE // 12, 1), dtype=np.float32)
        parts = [gap]
        for digit in str(number):
            parts.extend((digits[int(digit)], gap))
        samples = np.concatenate(parts)
    wav = audio_dsp.write_wav_pcm16(samples, _SAMPLE_RATE)
    return wwise_wem.encode_wav_to_wem_pcm(wav, compact=True), len(samples) * 1000 / _SAMPLE_RATE


def _rewrite_hirc(payload, markers):
    return wwise_bnk.rewrite_sources(payload, {mid: entry[0] for mid, entry in markers.items()},
                                     marker_durations={mid: entry[1] for mid, entry in markers.items()})


def _csv_field(value):
    text = value or ""
    # Project labels or subtitles can begin with spreadsheet formula characters.
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def _instructions(bank, pak_name, *, has_speech, loose_count):
    instructions = [
        "Atelier Audio Studio identification test",
        "",
        f"SoundBank {bank['source_path']}",
        "",
        f"1. With Marvel Rivals closed, extract {pak_name} into the game's Paks/~mods folder.",
        "2. Disable any other test or installed mod that changes this SoundBank.",
        "3. Start the game with the exact costume and audio language for this SoundBank,",
        "   then trigger the sound you want to identify.",
        "4. Look up the number or the silent entry in number-legend.csv. The Media ID and",
        "   game path identify the clip in Audio Studio.",
        "5. Close the game and remove the test .pak from ~mods when you finish.",
        "",
    ]
    if has_speech:
        instructions.append("Numbers are spoken digit by digit. For example, 'one, two' is 12.")
    instructions.extend([
        "Number assignments follow the order of media entries in the full SoundBank "
        "and may change after a game update.",
        "This test covers the clips listed for this SoundBank in Audio Studio.",
    ])
    if loose_count:
        instructions.append(f"The bank also references {loose_count} separate loose media ID(s) outside this test.")
    instructions.extend([
        "Other banks or overlapping game sounds can still be audible.",
        "Short test markers can change the timing of a sound sequence.",
    ])
    return "\n".join(instructions) + "\n"


def build_bundle(
    bank_rel: str,
    *,
    media_id: int | str | None = None,
    mode: str = "numbered",
    isolate: bool = False,
    paks_dir: str | Path | None = None,
    project_dir: str | Path | None = None,
) -> bytes:
    """Build a manually installed identification ZIP from one exact game SoundBank."""
    if mode not in ("numbered", "silent"):
        raise ValueError("Choose a numbered or silent audio test.")
    if isolate and (media_id is None or mode != "numbered"):
        raise ValueError("Isolation is available for a single numbered test clip.")
    selected = None
    if media_id is not None:
        if not isinstance(media_id, (int, str)) or not re.fullmatch(r"[0-9]{1,10}", str(media_id)):
            raise ValueError("Choose a valid Media ID.")
        selected = int(media_id)
        if not 0 < selected <= 0xFFFFFFFF:
            raise ValueError("Choose a valid Media ID.")

    listing = audio.list_bank_clips(bank_rel, paks_dir=paks_dir, project_dir=project_dir)
    bank = listing["bank"]
    clips = [c for c in listing["clips"] if c["kind"] == "bank"]
    if not clips:
        raise ValueError("This SoundBank has no in-bank clips for identification tests.")
    if selected is not None and all(int(clip["media_id"]) != selected for clip in clips):
        raise LookupError(f"Media ID {selected} is not in the selected SoundBank.")

    bank_data = audio._reader(audio.scan_audio_catalog(paks_dir), bank["pak_path"]).read_file(bank["bank_rel"])
    chunks = wwise_bnk.parse_chunks(bank_data)
    version = wwise_bnk.parse_bkhd(chunks[0].payload)["version"]
    if version != _BANK_VERSION:
        raise ValueError(f"SoundBank version {version} is unsupported for identification tests.")
    hirc = next((chunk.payload for chunk in chunks if chunk.tag == b"HIRC"), b"")

    legend = StringIO(newline="")
    writer = csv.writer(legend)
    writer.writerow(("number", "media_id", "action", "bank", "locale", "costume_id",
                     "game_rel", "category", "event", "label", "subtitle"))
    markers = {}
    silent_marker = _marker(None)
    for number, clip in enumerate(clips, start=1):
        jobs.checkpoint()
        mid = int(clip["media_id"])
        is_selected = selected is None or mid == selected
        if not is_selected and not isolate:
            continue
        numbered = mode == "numbered" and is_selected
        markers[mid] = _marker(number) if numbered else silent_marker
        writer.writerow((number, mid, "numbered" if numbered else "silent",
                         _csv_field(bank["source_path"]), _csv_field(bank["locale"]),
                         _csv_field(bank["skin_id"]), _csv_field(clip["game_rel"]),
                         _csv_field(clip["voice_category"]), _csv_field(clip["event"]),
                         _csv_field(clip["label"]), _csv_field(clip["subtitle"])))

    patched_hirc, loose = _rewrite_hirc(hirc, markers)
    replacements = {mid: payload for mid, (payload, _) in markers.items()}
    repacked = wwise_bnk.repack_bnk(bank_data, replacements, hirc_payload=patched_hirc)
    stem = "_".join(filter(None, (bank["stem"], bank["locale"])))
    safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", stem).strip("_")[:100]
    pak_name = f"Atelier_Audio_Test_{safe_stem}_9999999_P.pak"
    has_speech = mode == "numbered"
    output = BytesIO()
    with tempfile.TemporaryDirectory(prefix="atelier-audio-test-") as tmp:
        pak_path = Path(tmp) / pak_name
        wwise_pak.write_loose_pak(pak_path, {bank["source_path"]: repacked})
        with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
            archive.write(pak_path, pak_name)
            archive.writestr("number-legend.csv", legend.getvalue().encode("utf-8-sig"))
            archive.writestr("README.txt", _instructions(bank, pak_name, has_speech=has_speech, loose_count=len(loose)))
            if has_speech:
                archive.write(_DIGIT_ASSETS / "NOTICE.txt", "spoken-digits-licence.txt")
    return output.getvalue()
