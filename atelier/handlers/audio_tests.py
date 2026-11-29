"""Temporary in-game identification tests for Audio Studio SoundBank clips."""
import csv
from functools import lru_cache
from io import BytesIO, StringIO
import math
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
_HIRC_SOUND = 2
_HIRC_MUSIC_TRACK = 11
_SOURCE = struct.Struct("<IBIIB")
_TRACK_CLIP = struct.Struct("<IIIdddd")
_PCM = 0x00010001
_VORBIS = 0x00040001
_DATA, _PREFETCH, _STREAMING = range(3)
_PREFETCH_FLAG = 1 << 1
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


def _rewrite_hirc(payload: bytes, markers: dict[int, tuple[bytes, float]]) -> tuple[bytes, set[int]]:
    """Retarget exact local media references while preserving every other HIRC object."""
    if len(payload) < 4:
        raise ValueError("This SoundBank has no readable playback metadata for the test clips.")
    patched = bytearray(payload)
    handled = set()
    loose = set()

    def patch_source(offset, end):
        if offset + _SOURCE.size > end:
            raise ValueError("SoundBank playback metadata has a truncated media source.")
        plugin, source_type, media_id, _, flags = _SOURCE.unpack_from(payload, offset)
        changed = media_id in markers
        if changed:
            if plugin not in (_PCM, _VORBIS) or source_type not in (_DATA, _PREFETCH):
                raise ValueError(f"Media ID {media_id} uses an unsupported source type or codec for identification tests.")
            # A prefetched Vorbis WEM stores only a prefix in DATA and streams its rest
            # from a separate WEM. The marker is complete and plays directly from DATA.
            _SOURCE.pack_into(patched, offset, _PCM, _DATA, media_id,
                              len(markers[media_id][0]), flags & ~_PREFETCH_FLAG)
            handled.add(media_id)
        elif source_type == _STREAMING and (plugin & 0xFFFF) == 1 and media_id:
            loose.add(media_id)

        offset += _SOURCE.size
        if (plugin & 0x0F) == 2:
            # Non-file source plug-ins carry an extra size-prefixed settings block.
            if offset + 4 > end:
                raise ValueError("SoundBank playback metadata has truncated source settings.")
            offset += 4 + struct.unpack_from("<I", payload, offset)[0]
            if offset > end:
                raise ValueError("SoundBank playback metadata has truncated source settings.")
        return offset, media_id if changed else None

    (count,) = struct.unpack_from("<I", payload)
    offset = 4
    for _ in range(count):
        if offset + 5 > len(payload):
            raise ValueError("SoundBank playback metadata has a truncated object header.")
        kind, size = struct.unpack_from("<BI", payload, offset)
        body = offset + 5
        end = body + size
        if size < 4 or end > len(payload):
            raise ValueError("SoundBank playback metadata has an invalid object size.")
        if kind == _HIRC_SOUND:
            patch_source(body + 4, end)
        elif kind == _HIRC_MUSIC_TRACK:
            # A MusicTrack has a flags byte and a source count after its object ID.
            if body + 9 > end:
                raise ValueError("SoundBank playback metadata has a truncated music track.")
            (source_count,) = struct.unpack_from("<I", payload, body + 5)
            source_end = body + 9
            durations = {}
            for _ in range(source_count):
                source_end, media_id = patch_source(source_end, end)
                if media_id is not None:
                    durations[media_id] = markers[media_id][1]
            if durations:
                _rewrite_music_clips(patched, source_end, end, durations)
        offset = end

    missing = markers.keys() - handled
    if missing:
        media_id = min(missing)
        raise ValueError(f"Media ID {media_id} has no local playback source in this SoundBank.")
    return bytes(patched), loose


def _rewrite_music_clips(hirc, offset, end, durations):
    if offset + 4 > end:
        raise ValueError("SoundBank playback metadata has a truncated music playlist.")
    (clip_count,) = struct.unpack_from("<I", hirc, offset)
    offset += 4
    if offset + clip_count * _TRACK_CLIP.size > end:
        raise ValueError("SoundBank playback metadata has a truncated music playlist.")
    for _ in range(clip_count):
        track_id, media_id, event_id, play_at, begin_trim, _, _ = _TRACK_CLIP.unpack_from(hirc, offset)
        if media_id in durations:
            start = play_at + begin_trim
            if not math.isfinite(start):
                raise ValueError("SoundBank playback metadata has an invalid music clip start.")
            # Start the short marker where the original clip became audible. Keeping
            # the original source trim can seek past the end of the marker.
            _TRACK_CLIP.pack_into(hirc, offset, track_id, media_id, event_id,
                                  start, 0.0, 0.0, durations[media_id])
        offset += _TRACK_CLIP.size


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
    bank, clips = listing["bank"], listing["clips"]
    if not clips:
        raise ValueError("This SoundBank has no in-bank clips for identification tests.")
    if selected is not None and all(int(clip["media_id"]) != selected for clip in clips):
        raise LookupError(f"Media ID {selected} is not in the selected SoundBank.")

    bank_data = wwise_pak.PakReader(bank["pak_path"]).read_file(bank["bank_rel"])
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
