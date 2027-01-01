# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in in-game audio preview check against an installed Marvel Rivals build."""

import argparse
import os
from pathlib import Path
import tempfile
import wave

from native_voice_authoring import event_hash, run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool", type=Path, required=True)
    parser.add_argument("--vgmstream", type=Path, required=True)
    parser.add_argument("--oodle", type=Path)
    args = parser.parse_args()
    if not os.environ.get("ATELIER_DATA_DIR"):
        raise SystemExit("Set ATELIER_DATA_DIR to a configured Atelier data directory.")

    from atelier import config
    from atelier.handlers import audio

    context = {"paks": config.PAKS, "aes": config.get_aes_key(), "usmap": config.USMAP,
               "language": "English(US)", "vgmstream": str(args.vgmstream.resolve())}
    if args.oodle:
        context["oodle"] = str(args.oodle.resolve())
    catalogue = audio.scan_audio_catalog()
    bank = next(item for item in catalogue["banks"]
                if item["stem"] == "bnk_sfx_1023001" and not item["locale"])
    music = next(item for item in catalogue["streams"] if item["media_id"] == "679409166" and not item["locale"])
    stop = event_hash("sfx_1023001_left_end_play")
    start = event_hash("sfx_1023001_left_lp_play")

    with tempfile.TemporaryDirectory(prefix="atelier-game-preview-test-") as directory:
        scratch = Path(directory)
        result = run(args.tool.resolve(), scratch, context, "game_preview",
                     bank_path=bank["source_path"], media_id=395501421, event_id=stop)
        assert result["bank_path"] == bank["source_path"]
        assert result["media_id"] == 395501421
        assert result["event_id"] == start, "The bank's Stop event cannot supply playback properties"
        assert result["event_name"] == "sfx_1023001_left_lp_play"
        assert result["properties"]["loop_count"] == 0
        assert result["properties"]["preview_passes"] == 4
        artifact = next(item for item in result["artifacts"] if item["role"] == "game_preview")
        with wave.open(str(scratch / artifact["path"]), "rb") as preview:
            assert abs(result["duration"] - preview.getnframes() / preview.getframerate()) < 0.001
            assert 0 < result["duration"] <= 120
            assert preview.getsampwidth() == 2 and any(preview.readframes(preview.getnframes()))
        print("PASS Rocket's exact bank, the real Play event, four bounded loop passes and a playable preview WAV")

        result = run(args.tool.resolve(), scratch, context, "game_preview",
                     source_path=music["source_path"], media_id=int(music["media_id"]))
        assert result["source_path"] == music["source_path"] and result["storage"] == "streamed"
        assert result["bank_path"].casefold().endswith("music_formal.bnk"), result["bank_path"]
        artifact = next(item for item in result["artifacts"] if item["role"] == "game_preview")
        with wave.open(str(scratch / artifact["path"]), "rb") as preview:
            assert abs(result["duration"] - preview.getnframes() / preview.getframerate()) < 0.001
            assert 0 < result["duration"] <= 120
        print("PASS exact loose music source, discovered the bank that plays it, and rendered a playable preview")


if __name__ == "__main__":
    main()
