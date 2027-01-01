# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in authoring smoke test against an installed game and a built AtelierAudioTools."""

import argparse
from io import BytesIO
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import wave


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def event_hash(name):
    value = 2166136261
    for character in name.lower().encode("ascii"):
        value = ((value * 16777619) & 0xFFFFFFFF) ^ character
    return value


def media_in_bank(path, event_id):
    from atelier.handlers.wwise_bnk import parse_chunks, extract_media

    chunks = parse_chunks(path.read_bytes())
    manifest = json.loads(next(chunk.payload for chunk in chunks if chunk.tag == b"XZWV"))
    for entry in manifest.get("layers", []) + manifest.get("lines", []):
        if entry["eventId"] == event_id:
            return extract_media(chunks, entry["mediaId"])
    raise AssertionError(f"Built bank {path.name} did not record event {event_id}")


def run(tool, scratch, context, action, **values):
    request = json.dumps({**context, "action": action, **values})
    proc = subprocess.run([str(tool)], cwd=scratch, input=request, text=True,
                          encoding="utf-8", capture_output=True, timeout=420)
    try:
        reply = json.loads(proc.stdout)
    except ValueError:
        reply = {}
    if proc.returncode or not reply.get("ok"):
        detail = str(reply.get("error") or proc.stderr or "Invalid native response")
        if context["aes"]:
            detail = detail.replace(context["aes"], "[redacted]")
        raise AssertionError(f"{action} failed: {detail[-2500:]}")
    return reply["result"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool", type=Path, required=True)
    parser.add_argument("--vgmstream", type=Path)
    parser.add_argument("--oodle", type=Path)
    args = parser.parse_args()
    tool = args.tool.resolve()
    if not tool.is_file():
        raise SystemExit(f"AtelierAudioTools is missing at {tool}")
    if not os.environ.get("ATELIER_DATA_DIR"):
        raise SystemExit("Set ATELIER_DATA_DIR to a configured Atelier data directory.")
    import io_lib
    from atelier import config
    from atelier.handlers import audio, wwise_pak, wwise_wem

    context = {"paks": config.PAKS, "aes": config.get_aes_key(), "usmap": config.USMAP,
               "language": "English(US)"}
    for key in ("vgmstream", "oodle"):
        path = getattr(args, key)
        if path:
            context[key] = str(path.resolve())
    catalog = audio.scan_audio_catalog()["banks"]
    bank = next(item for item in catalog
                if item["stem"] == "bnk_sfx_1053001" and not item["locale"])
    bank_path = bank["source_path"]
    hela_bank_path = next(item["source_path"] for item in catalog
                          if item["stem"] == "bnk_vo_1024001" and item["locale"] == "English(US)")
    event_name = "sfx_1053001_q_start_play"
    event_id = event_hash(event_name)

    with tempfile.TemporaryDirectory(prefix="atelier-authoring-test-") as directory:
        scratch = Path(directory)
        with wave.open(str(scratch / "tone.wav"), "wb") as tone:
            tone.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
            frames = (int(2500 * math.sin(index * 2 * math.pi * 733 / 48000))
                      for index in range(24000))
            tone.writeframes(struct.pack("<24000h", *frames))

        sets = run(tool, scratch, context, "voice_sets", hero_id="1024")["sets"]
        voice_set = next(item for item in sets if item["is_default"])
        item = voice_set["item_packages"][0]
        targets = run(tool, scratch, context, "voice_targets", set_key=voice_set["key"],
                      item_package=item)
        trigger = next(entry for entry in targets["triggers"] if entry["field"] == "KillVoices")
        keys = {"HeroID": "1034", "SculptID": "0"}
        voice_id = targets["next_voice_id"]
        assert trigger["available"] and voice_id // 10000 == 1024
        create = all(entry["keys"] != keys for entry in trigger["entries"])

        layer_targets = run(tool, scratch, context, "layer_targets", bank_path=bank_path,
                            event_id=event_id)
        target = next(entry for entry in layer_targets["targets"] if entry["event_id"] == event_id)
        assert target["template_id"]
        hela_targets = run(tool, scratch, context, "layer_targets", bank_path=hela_bank_path)
        hela_layer = next(entry for entry in hela_targets["targets"]
                          if (entry["event_name"] or "").startswith("vo_1024"))

        built = run(tool, scratch, context, "stage_authoring", stage_dir="stage",
                    layers=[{"id": "emma-ult", "bank_path": bank_path, "event_id": event_id,
                             "event_name": event_name, "template_id": target["template_id"],
                             "audio_path": "tone.wav", "stops_with_event": False},
                            {"id": "hela-layer", "bank_path": hela_bank_path,
                             "event_id": hela_layer["event_id"], "event_name": hela_layer["event_name"],
                             "template_id": hela_layer["template_id"], "audio_path": "tone.wav",
                             "stops_with_event": False}],
                    voices=[{"id": "hela-kill", "voice_id": voice_id, "set_key": voice_set["key"],
                             "item_package": item, "trigger": {"field": "KillVoices", "keys": keys,
                                                                 "create": create},
                             "audio_path": "tone.wav", "subtitle": "Atelier test line",
                             "hear_self": True, "hear_allies": True, "hear_enemies": False}])
        stage = built["receipt"]
        output = scratch / "stage"
        voice_event = event_hash(f"vo_{voice_id}_xzw_play")
        layer_wem = media_in_bank(output / bank_path, event_id)
        assert wwise_wem.inspect_wem(layer_wem)["format_tag"] == 0xFFFF
        banks = [path for path in stage["bank_paths"] if path.casefold().endswith("bnk_vo_1024001.bnk")]
        assert {Path(path).parent.name for path in banks} >= {"English(US)", "Japanese(JP)", "Chinese(CN)"}
        for path in banks:
            assert wwise_wem.inspect_wem(media_in_bank(output / path, voice_event))["format_tag"] == 0xFFFF
        assert media_in_bank(output / hela_bank_path, hela_layer["event_id"]) == layer_wem
        authored = [Path(path).name for path in stage["files"] if path.endswith(".uasset")]
        assert set(authored) >= {"1024001_HeroVoice.uasset", "1024001_VoiceItem.uasset",
                                 f"vo_{voice_id}_xzw_play.uasset"}, authored
        artifacts = {Path(item["path"]).suffix: scratch / item["path"] for item in built["artifacts"]}
        assert set(artifacts) >= {".pak", ".utoc", ".ucas"}
        for artifact in artifacts.values():
            assert artifact.stat().st_size
        toc = io_lib.parse_toc(artifacts[".utoc"])
        cooked_paths = io_lib.parse_dir_index(toc)
        assert set(authored) <= {Path(path).name for path, _ in cooked_paths}
        pak = wwise_pak.PakReader(artifacts[".pak"])
        mounted = {audio._mounted_path(pak.mount, entry): entry for entry in pak.names}
        for path in (bank_path, *banks):
            assert pak.read_file(mounted[path]) == (output / path).read_bytes()
        decoder_dir = args.vgmstream.resolve().parent if args.vgmstream else None
        with wave.open(BytesIO(wwise_wem.decode_wem_to_wav(layer_wem, tools_dir=decoder_dir))) as decoded:
            assert decoded.getframerate() == 48000 and decoded.getnchannels() == 1
            assert abs(decoded.getnframes() - 24000) < 480
            assert any(decoded.readframes(decoded.getnframes()))
        print(f"PASS real-game layer and voice staging, including both edits in one bank, across {len(banks) + 1} banks")


if __name__ == "__main__":
    main()
