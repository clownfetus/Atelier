# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Unit tests for audio_dsp (LUFS/trim/fade/waveform), wwise_pak (UE5 v11 pak R/W), and audio_subtitles (.locres)."""
import ctypes
from pathlib import Path
import random
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import zlib

import numpy as np

import io_lib
from atelier import legacy_pak
from atelier.handlers import audio, audio_dsp, audio_subtitles, wwise_bnk, wwise_pak, wwise_wem


def _sine_wav(freq: float = 440.0, seconds: float = 0.4, rate: int = 48000, amp: float = 0.2, channels: int = 2) -> bytes:
    t = np.arange(int(rate * seconds), dtype=np.float32) / float(rate)
    sig = (amp * np.sin(2.0 * np.pi * freq * t)).astype(np.float32)
    arr = np.repeat(sig[:, None], channels, axis=1)
    return audio_dsp.write_wav_pcm16(arr, rate)


def _build_synthetic_locres(entries: dict[str, dict[str, str]]) -> bytes:
    """Build a valid binary UE5 .locres v2 buffer for roundtrip parser testing."""
    def fstr(s: str) -> bytes:
        raw = s.encode("utf-8") + b"\x00"
        return struct.pack("<i", len(raw)) + raw

    strings: list[str] = []
    str_idx_map: dict[str, int] = {}
    for ns_map in entries.values():
        for txt in ns_map.values():
            if txt not in str_idx_map:
                str_idx_map[txt] = len(strings)
                strings.append(txt)

    body = bytearray()
    total_entries = sum(len(m) for m in entries.values())
    body.extend(struct.pack("<II", total_entries, len(entries)))
    for ns, ns_map in entries.items():
        body.extend(struct.pack("<I", 0))
        body.extend(fstr(ns))
        body.extend(struct.pack("<I", len(ns_map)))
        for k, txt in ns_map.items():
            body.extend(struct.pack("<I", 0))
            body.extend(fstr(k))
            body.extend(struct.pack("<Ii", 0, str_idx_map[txt]))

    str_table_offset = 25 + len(body)
    str_table = bytearray()
    str_table.extend(struct.pack("<I", len(strings)))
    for txt in strings:
        str_table.extend(fstr(txt))
        str_table.extend(struct.pack("<i", 1))

    header = audio_subtitles._LOCRES_MAGIC + struct.pack("<Bq", 2, str_table_offset)
    return bytes(header + body + str_table)


class AudioDspPakSubtitleTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows CNG only")
    def test_windows_aes_releases_native_handles_on_key_change_and_thread_exit(self):
        first_key = bytes(range(32))
        first_encrypted = bytes.fromhex("8ea2b7ca516745bfeafc49904b496089")
        second_key = bytes(32)
        second_encrypted = bytes.fromhex("dc95c078a2408989ad48a21492842087")
        outputs = []
        bcrypt = Mock(wraps=ctypes.windll.bcrypt)

        def read():
            outputs.extend((decrypt(first_encrypted, first_key), decrypt(first_encrypted, first_key),
                            decrypt(second_encrypted, second_key)))

        with patch.object(ctypes.windll, "bcrypt", bcrypt):
            decrypt = io_lib._load_aes()
            for _ in range(2):
                worker = threading.Thread(target=read)
                worker.start()
                worker.join()
        plain = bytes.fromhex("00112233445566778899aabbccddeeff")
        self.assertEqual(outputs, [plain, plain, bytes(16)] * 2)
        self.assertEqual(bcrypt.BCryptOpenAlgorithmProvider.call_count, 4)
        self.assertEqual(bcrypt.BCryptGenerateSymmetricKey.call_count, 4)
        self.assertEqual(bcrypt.BCryptDestroyKey.call_count, 4)
        self.assertEqual(bcrypt.BCryptCloseAlgorithmProvider.call_count, 4)

    def test_music_loudness_uses_bounded_windows_without_counting_the_overlap(self):
        samples, rate = audio_dsp.read_wav_float(_sine_wav(seconds=1, channels=1))
        expected = audio_dsp.measure_lufs(samples, rate)
        with patch.object(np.fft, "rfft", wraps=np.fft.rfft) as transform:
            measured = audio_dsp.measure_lufs(np.tile(samples, (7, 1)), rate)
        self.assertAlmostEqual(measured, expected, delta=0.02)
        self.assertGreater(transform.call_count, 1)
        self.assertLessEqual(max(call.kwargs["n"] for call in transform.call_args_list), 131072)

    def test_lufs_matching_trim_fade_and_peak_safety(self):
        quiet = _sine_wav(amp=0.05, seconds=0.5, rate=44100, channels=1)
        loud = _sine_wav(amp=0.45, seconds=0.5, rate=48000, channels=2)

        loud_info = audio_dsp.waveform_peaks(loud, bars=64)
        self.assertEqual(len(loud_info["peaks"]), 64)
        self.assertGreater(loud_info["lufs"], -20.0)

        processed, meta = audio_dsp.process_audio(
            quiet,
            target_rate=48000,
            target_channels=2,
            trim_start=0.05,
            trim_end=0.35,
            fade_in_ms=20,
            fade_out_ms=20,
            match_lufs=loud_info["lufs"],
        )
        self.assertEqual(meta["sample_rate"], 48000)
        self.assertEqual(meta["channels"], 2)
        self.assertAlmostEqual(meta["duration"], 0.30, places=2)
        # Matched LUFS should move much closer to the target and never exceed -0.95 dBFS peak ceiling.
        self.assertGreater(meta["lufs_after"], meta["lufs_before"] + 6.0)
        self.assertLessEqual(meta["peak_dbfs"], -0.95)
        self.assertTrue(processed.startswith(b"RIFF"))

    def test_ue5_pak_v11_write_and_read_roundtrip_with_legacy_pak_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            pak_path = Path(tmp) / "AudioMod_P.pak"
            files = {
                "Marvel/Content/WwiseAudio/Windows/bnk_vo_1029.bnk": b"BKHD" + b"\x01\x02\x03\x04" * 20,
                "Marvel/Content/WwiseAudio/Windows/681577199.wem": b"RIFF" + b"\x05\x06\x07\x08" * 10,
            }
            wwise_pak.write_loose_pak(pak_path, files)

            # Verify Atelier's existing legacy_pak.Pak & safety checker accept it!
            names, problem = legacy_pak.check(str(pak_path))
            self.assertIsNone(problem)
            self.assertEqual(sorted(names), sorted(files.keys()))

            # Verify PakReader extracts every byte verbatim.
            reader = wwise_pak.PakReader(pak_path)
            for rel, expected in files.items():
                self.assertEqual(reader.read_file(rel), expected)

    def test_unencoded_entry_still_refuses_to_guess_the_layout(self):
        reader = wwise_pak.PakReader.__new__(wwise_pak.PakReader)
        reader.entries = {"Audio/unknown.wem": -1}
        with self.assertRaisesRegex(legacy_pak.PakError, "Unencoded pak directory entries"):
            reader.read_file("Audio/unknown.wem")

    def test_ue5_v11_path_hash_uses_additive_seed_and_serialised_trailer(self):
        with tempfile.TemporaryDirectory() as tmp:
            pak_path = Path(tmp) / "AudioMod_P.pak"
            wwise_pak.write_loose_pak(pak_path, {"Audio/Test.wem": b"test"})
            pak = pak_path.read_bytes()
            _, _, idx_offset, idx_size = struct.unpack_from("<Iiqq", pak, len(pak) - 204)
            index = legacy_pak._Reader(pak[idx_offset:idx_offset + idx_size])
            index.fstring()
            index.take(12)
            self.assertEqual(index.u32(), 1)
            path_offset, path_size = struct.unpack("<QQ", index.take(16))
            self.assertEqual(
                pak[path_offset:path_offset + path_size],
                struct.pack("<IQiI", 1, 0x1E6A31DBABB2F573, 0, 0),
            )

    def test_rivals_pak_reads_partially_encrypted_payloads(self):
        payload = random.Random(81).randbytes(5113)
        path = "Audio/Test.wem"
        encrypted_prefix = 2112  # Verified BLAKE3-derived limit for marvel/audio/test.wem.

        def invert(data):
            return bytes(value ^ 0xFF for value in data)

        with tempfile.TemporaryDirectory() as tmp:
            pak_path = Path(tmp) / "Test.pak"
            for block_size in (0, len(payload), 3000):
                with self.subTest(block_size=block_size):
                    chunks = (
                        [zlib.compress(payload[i:i + block_size]) for i in range(0, len(payload), block_size)]
                        if block_size else [payload]
                    )
                    padded = [chunk + bytes(-len(chunk) % 16) for chunk in chunks]
                    packed = b"".join(padded)
                    stored = invert(packed[:encrypted_prefix]) + packed[encrypted_prefix:]
                    block_count = len(chunks) if block_size else 0
                    flags = 0xC0400000 | (block_count << 6)
                    if block_count:
                        flags |= 0x2080003F
                        encoded = struct.pack("<IIIII", flags, block_size, 0, len(payload), len(stored))
                        encoded += b"".join(struct.pack("<I", len(chunk)) for chunk in chunks)
                    else:
                        encoded = struct.pack("<III", flags, 0, len(payload))
                    header_size = 53 + (4 + 16 * block_count if block_count else 0)
                    pak_path.write_bytes(bytes(header_size) + stored)

                    reader = wwise_pak.PakReader.__new__(wwise_pak.PakReader)
                    reader.path = pak_path
                    reader.mount = "../../../Marvel/"
                    reader.version = 11
                    reader.cipher = "swapped"
                    reader.compression_methods = ["None", "Zlib"]
                    reader.entries = {path: 0}
                    reader._encoded = encoded
                    with patch.dict(legacy_pak._CIPHERS, {"swapped": invert}):
                        self.assertEqual(reader.read_file(path), payload)

    def test_audio_export_preserves_mounted_paths_and_reports_only_packaged_edits(self):
        wav = _sine_wav()
        wem = wwise_wem.encode_wav_to_wem_pcm(wav)
        bank = wwise_bnk.serialize_chunks([
            wwise_bnk.BnkChunk(b"BKHD", struct.pack("<II", 145, 1)),
            wwise_bnk.BnkChunk(b"DIDX", struct.pack("<III", 3, 0, len(wem))),
            wwise_bnk.BnkChunk(b"DATA", wem),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paks = root / "Paks"
            wwise_pak.write_loose_pak(paks / "content.pak", {"Audio/1.wem": wem, "Audio/Test.bnk": bank},
                                    mount="../../../Marvel/Content/")
            wwise_pak.write_loose_pak(paks / "game.pak", {"Audio/2.wem": wem}, mount="../../../Marvel/")
            edits = ["Audio/Streams/1", "Audio/Streams/2", "Audio/Banks/Test/3"]
            for edit in edits:
                audio.save_audio_edit(edit, wav_bytes=wav, paks_dir=paks, project_dir=root / "project")

            out = root / "out.pak"
            with patch.object(wwise_bnk, "repack_bnk", side_effect=ValueError("bad bank")):
                result = audio.build_audio_pak(edits, out, paks_dir=paks, project_dir=root / "project")
            self.assertTrue(result["ok"])
            self.assertEqual(len(result["applied"]), 2)
            self.assertEqual(len(result["skipped"]), 1)
            reader = wwise_pak.PakReader(out)
            self.assertEqual(reader.mount, "../../../")
            self.assertEqual(set(reader.names), {"Marvel/Content/Audio/1.wem", "Marvel/Audio/2.wem"})

    def test_locres_parser_and_soundbanks_info_subtitle_resolution(self):
        loc_bytes = _build_synthetic_locres({
            "VO_Subtitles": {
                "1029_Ult_01": "BEHOLD, DARKCHYLDE!",
                "1029_Greeting_01": "Limbo waits for no one.",
            },
        })
        tables = audio_subtitles.parse_locres(loc_bytes)
        self.assertEqual(tables["VO_Subtitles"]["1029_Ult_01"], "BEHOLD, DARKCHYLDE!")

        sbi_json = """{
          "SoundBanksInfo": {
            "SoundBanks": [{
              "ShortName": "bnk_vo_1029",
              "Language": "English(US)",
              "Media": [{"Id": "681577199", "ShortName": "VO_1029_Ult_01.wav"}],
              "Events": [{"Name": "Play_VO_1029_Ult_01", "MediaRefs": [{"Id": "681577199"}]}]
            }]
          }
        }"""
        bank_info = audio_subtitles.parse_soundbanks_info_json(sbi_json)
        idx = audio_subtitles.SubtitleIndex(tables, bank_info)
        hit = idx.resolve(681577199)
        self.assertEqual(hit["subtitle"], "BEHOLD, DARKCHYLDE!")
        self.assertEqual(hit["source"], "locres")

        hero_hits = idx.hero_subtitles("1029", query="limbo")
        self.assertEqual(len(hero_hits), 1)
        self.assertIn("Limbo", hero_hits[0]["text"])

        csv_map = audio_subtitles.parse_subtitle_map("media_id,subtitle,label\n999999,\"Maximum Pulse!\",Ult\n", "subs.csv")
        self.assertEqual(csv_map["999999"]["subtitle"], "Maximum Pulse!")


if __name__ == "__main__":
    unittest.main()
