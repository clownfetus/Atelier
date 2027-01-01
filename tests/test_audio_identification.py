# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Read back temporary Audio Studio test packages as Paks, SoundBanks and audio."""
from io import BytesIO, StringIO
import csv
from pathlib import Path
import struct
import tempfile
import unittest
from zipfile import ZipFile

import numpy as np

from atelier.handlers import audio, audio_dsp, wwise_bnk, wwise_pak, wwise_wem


ENGLISH = "Marvel/Content/WwiseAudio/English(US)/bnk_vo_1016001.bnk"
JAPANESE = "Marvel/Content/WwiseAudio/Japanese(JP)/bnk_vo_1016001.bnk"
VORBIS = 0x00040001
PCM = 0x00010001
SOURCE = struct.Struct("<IBIIB")


def _original_media(value):
    wav = audio_dsp.write_wav_pcm16(np.full(400, value, dtype=np.float32), 8000)
    return wwise_wem.encode_wav_to_wem_pcm(wav)


def _node(kind, body):
    return struct.pack("<BI", kind, len(body)) + body


def _sound(object_id, media_id, size, source_type=0, flags=1):
    return _node(2, struct.pack("<I", object_id) + SOURCE.pack(VORBIS, source_type, media_id, size, flags))


def _bank(media, nodes, version=145):
    index = bytearray()
    data = bytearray()
    for media_id, payload in media.items():
        index.extend(struct.pack("<III", media_id, len(data), len(payload)))
        data.extend(payload)
    return wwise_bnk.serialize_chunks([
        wwise_bnk.BnkChunk(b"BKHD", struct.pack("<II", version, 809)),
        wwise_bnk.BnkChunk(b"DIDX", bytes(index)),
        wwise_bnk.BnkChunk(b"DATA", bytes(data)),
        wwise_bnk.BnkChunk(b"HIRC", struct.pack("<I", len(nodes)) + b"".join(nodes)),
        wwise_bnk.BnkChunk(b"STID", b"extra game data"),
    ])


def _chunks(bank_bytes):
    return {chunk.tag: chunk.payload for chunk in wwise_bnk.parse_chunks(bank_bytes)}


def _sound_sources(hirc):
    sources = {}
    offset = 4
    while offset < len(hirc):
        kind, size = struct.unpack_from("<BI", hirc, offset)
        body = offset + 5
        if kind == 2:
            object_id = struct.unpack_from("<I", hirc, body)[0]
            sources[object_id] = SOURCE.unpack_from(hirc, body + 4)
        offset = body + size
    return sources


class AudioIdentificationTests(unittest.TestCase):
    def setUp(self):
        scratch = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(scratch)
        self.paks = self.root / "Paks"
        self.project = self.root / "Project"
        self.project.mkdir()
        (self.project / "keep.txt").write_text("existing project file", encoding="utf-8")
        self.media = {91: _original_media(0.1), 42: _original_media(0.2)}
        self.nodes = [
            _sound(1001, 91, len(self.media[91])),
            _sound(1002, 42, len(self.media[42]), source_type=1, flags=11),
            _sound(1003, 42, len(self.media[42])),
            _sound(1004, 99, 0, source_type=2),
        ]
        self.vanilla = self.paks / "vanilla.pak"
        wwise_pak.write_loose_pak(self.vanilla, {
            "English(US)/bnk_vo_1016001.bnk": _bank(self.media, self.nodes),
            "Japanese(JP)/bnk_vo_1016001.bnk": _bank(self.media, self.nodes),
        }, mount="../../../Marvel/Content/WwiseAudio/")
        self.source = next(bank for bank in audio.scan_audio_catalog(self.paks)["banks"]
                           if bank["source_path"] == JAPANESE)
        self.options = {"paks_dir": self.paks, "project_dir": self.project}

    def build(self, **options):
        from atelier.handlers.audio_tests import build_bundle
        return build_bundle(self.source["bank_id"], **self.options, **options)

    def read_bundle(self, bundle):
        with ZipFile(BytesIO(bundle)) as archive:
            pak_name, = [name for name in archive.namelist() if name.endswith(".pak")]
            pak_path = self.root / pak_name
            pak_path.write_bytes(archive.read(pak_name))
            legend = list(csv.DictReader(StringIO(archive.read("number-legend.csv").decode("utf-8-sig"))))
            instructions = archive.read("README.txt").decode("utf-8")
            files = archive.namelist()
        self.assertTrue(pak_name.endswith("_9999999_P.pak"))
        reader = wwise_pak.PakReader(pak_path)
        self.assertEqual(reader.mount, "../../../")
        self.assertEqual(list(reader.names), [JAPANESE])
        return reader.read_file(JAPANESE), legend, instructions, files

    def test_normal_mod_rewrites_all_selected_sources_and_keeps_siblings(self):
        rel = audio.audio_game_rel_for_bank_clip(self.source["bank_id"], 42)
        wav = audio_dsp.write_wav_pcm16(np.full(800, 0.25, dtype=np.float32), 8000)
        audio.save_audio_edit(rel, wav_bytes=wav, dsp={"match_lufs": False}, **self.options)
        out = self.root / "audio.pak"
        result = audio.build_audio_pak([rel], out, **self.options)
        self.assertEqual(result["skipped"], [])
        reader = wwise_pak.PakReader(out)
        self.assertEqual(list(reader.names), [JAPANESE])
        bank = reader.read_file(JAPANESE)
        selected = wwise_bnk.extract_wem(bank, 42)
        sources = _sound_sources(_chunks(bank)[b"HIRC"])
        self.assertEqual(sources[1002], (PCM, 0, 42, len(selected), 9))
        self.assertEqual(sources[1003], (PCM, 0, 42, len(selected), 1))
        original = _sound_sources(_chunks(_bank(self.media, self.nodes))[b"HIRC"])
        for key in (1001, 1004):
            self.assertEqual(sources[key], original[key])
        self.assertEqual(wwise_bnk.extract_wem(bank, 91), self.media[91])
        self.assertEqual(wwise_wem.decode_wem_to_wav(selected),
                         audio.clip_wav_bytes(rel, version="edited", **self.options))

    def test_stream_only_sound_uses_exact_language_and_exports_as_loose_media(self):
        en, ja = _original_media(0.3), _original_media(0.5)
        wwise_pak.write_loose_pak(self.paks / "streams.pak", {
            "English(US)/99.wem": en, "Japanese(JP)/99.wem": ja,
        }, mount="../../../Marvel/Content/WwiseAudio/")
        result = audio.list_bank_clips(self.source["bank_id"], **self.options)
        stream, = [item for item in result["clips"] if item["kind"] == "stream"]
        self.assertEqual(stream["media_id"], "99")
        rel = stream["game_rel"]
        self.assertEqual(audio.clip_wav_bytes(rel, **self.options), wwise_wem.decode_wem_to_wav(ja))
        audio.save_audio_edit(rel, wav_bytes=wwise_wem.decode_wem_to_wav(en),
                              dsp={"match_lufs": False, "mute": True}, **self.options)
        out = self.root / "loose.pak"
        result = audio.build_audio_pak([rel], out, **self.options)
        self.assertEqual(result["skipped"], [])
        reader = wwise_pak.PakReader(out)
        self.assertEqual(list(reader.names), ["Marvel/Content/WwiseAudio/Japanese(JP)/99.wem"])
        samples, _ = audio_dsp.read_wav_float(wwise_wem.decode_wem_to_wav(reader.read_file(next(iter(reader.names)))))
        self.assertFalse(np.any(samples))

    def test_numbered_selection_retargets_prefetch_without_touching_sibling_sources(self):
        vanilla = self.vanilla.read_bytes()
        output, legend, instructions, files = self.read_bundle(self.build(media_id=42))
        self.assertEqual([(row["number"], row["media_id"], row["action"]) for row in legend],
                         [("2", "42", "numbered")])
        self.assertEqual(legend[0]["bank"], JAPANESE)
        self.assertEqual(legend[0]["locale"], "Japanese(JP)")
        self.assertEqual(legend[0]["costume_id"], "1016001")
        self.assertIn("~mods", instructions)
        self.assertTrue(any("licence" in path.lower() for path in files))

        selected = wwise_bnk.extract_wem(output, 42)
        self.assertEqual(wwise_wem.inspect_wem(selected)["format_tag"], 0xFFFE)
        self.assertEqual(struct.unpack_from("<I", selected, 16)[0], 24)
        self.assertEqual(struct.unpack_from("<I", selected, 40)[0], 0x4101)
        speech, _ = audio_dsp.read_wav_float(wwise_wem.decode_wem_pcm_to_wav(selected))
        self.assertGreater(float(np.max(np.abs(speech))), 0.1)
        self.assertEqual(wwise_bnk.extract_wem(output, 91), self.media[91])
        sections = _chunks(output)
        self.assertEqual(sections[b"BKHD"], struct.pack("<II", 145, 809))
        self.assertEqual(sections[b"STID"], b"extra game data")
        sources = _sound_sources(sections[b"HIRC"])
        self.assertEqual(sources[1001], (VORBIS, 0, 91, len(self.media[91]), 1))
        self.assertEqual(sources[1002], (PCM, 0, 42, len(selected), 9))
        self.assertEqual(sources[1003], (PCM, 0, 42, len(selected), 1))
        self.assertEqual(sources[1004], (VORBIS, 2, 99, 0, 1))
        self.assertEqual(self.vanilla.read_bytes(), vanilla)
        self.assertEqual([path.name for path in self.project.iterdir()], ["keep.txt"])

    def test_isolation_and_silent_selection_use_real_silence(self):
        for options, silent_id, audible_id, rows in (
            ({"media_id": "42", "isolate": True}, 91, 42, [("91", "silent"), ("42", "numbered")]),
            ({"media_id": 42, "mode": "silent"}, 42, 91, [("42", "silent")]),
        ):
            with self.subTest(options=options):
                output, legend, _, _ = self.read_bundle(self.build(**options))
                self.assertEqual([(row["media_id"], row["action"]) for row in legend], rows)
                silent = wwise_bnk.extract_wem(output, silent_id)
                frames, _ = audio_dsp.read_wav_float(wwise_wem.decode_wem_pcm_to_wav(silent))
                self.assertTrue(len(frames))
                self.assertFalse(frames.any())
                audible = wwise_bnk.extract_wem(output, audible_id)
                frames, _ = audio_dsp.read_wav_float(wwise_wem.decode_wem_pcm_to_wav(audible))
                self.assertTrue(frames.any())

    def test_whole_bank_numbers_follow_index_order_and_ambiguous_stem_is_rejected(self):
        output, legend, _, _ = self.read_bundle(self.build())
        self.assertEqual([(row["number"], row["media_id"], row["action"]) for row in legend],
                         [("1", "91", "numbered"), ("2", "42", "numbered")])
        self.assertNotEqual(wwise_bnk.extract_wem(output, 91), wwise_bnk.extract_wem(output, 42))
        from atelier.handlers.audio_tests import build_bundle
        with self.assertRaises(LookupError):
            build_bundle("bnk_vo_1016001", **self.options)
        with self.assertRaises(LookupError):
            self.build(media_id=99)

    def test_music_clip_keeps_its_audible_start_after_replacing_trimmed_media(self):
        local = SOURCE.pack(VORBIS, 0, 42, len(self.media[42]), 1)
        loose = SOURCE.pack(VORBIS, 2, 99, 0, 1)
        playlist = (
            struct.pack("<IIIdddd", 0, 42, 0, -550.0, 600.0, -500.0, 2500.0) +
            struct.pack("<IIIdddd", 0, 99, 0, 0.0, 0.0, 0.0, 2500.0)
        )
        track = _node(11, struct.pack("<IBI", 2000, 0, 2) + local + loose +
                      struct.pack("<I", 2) + playlist + struct.pack("<I", 1))
        wwise_pak.write_loose_pak(self.paks / "z_patch_P.pak", {
            JAPANESE: _bank({42: self.media[42]}, [track]),
        })

        output, _, instructions, _ = self.read_bundle(self.build())
        wem = wwise_bnk.extract_wem(output, 42)
        metadata = wwise_wem.inspect_wem(wem)
        expected_ms = metadata["num_samples"] * 1000 / metadata["sample_rate"]
        hirc = _chunks(output)[b"HIRC"]
        self.assertEqual(SOURCE.unpack_from(hirc, 18), (PCM, 0, 42, len(wem), 1))
        self.assertEqual(hirc[32:46], loose)
        self.assertEqual(struct.unpack_from("<dddd", hirc, 62), (50.0, 0.0, 0.0, expected_ms))
        self.assertEqual(hirc[94:138], playlist[44:])
        self.assertIn("loose", instructions)

    def test_numbering_a_sound_leaves_an_unrelated_music_playlist_unchanged(self):
        from atelier.handlers.audio_tests import _rewrite_hirc

        sound = _sound(1001, 42, len(self.media[42]))
        loose = SOURCE.pack(VORBIS, 2, 99, 0, 1)
        playlist = struct.pack("<I", 1) + struct.pack("<IIIdddd", 0, 42, 0, 0.0, 0.0, 0.0, 2500.0)
        track = _node(11, struct.pack("<IBI", 2000, 0, 1) + loose + playlist)
        hirc = struct.pack("<I", 2) + sound + track

        rewritten, streams = _rewrite_hirc(hirc, {42: (self.media[42], 50.0)})

        self.assertTrue(rewritten.endswith(track))
        self.assertEqual(streams, {99})

    def test_unknown_hirc_version_is_rejected_before_creating_a_mod(self):
        wwise_pak.write_loose_pak(self.paks / "z_patch_P.pak", {
            JAPANESE: _bank(self.media, self.nodes, version=146),
        })
        with self.assertRaisesRegex(ValueError, "146"):
            self.build()


if __name__ == "__main__":
    unittest.main()
