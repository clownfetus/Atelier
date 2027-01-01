# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Read back the real Audio Tools companion with synthetic game and mod files."""
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

import io_lib

from atelier.handlers import wwise_bnk, wwise_pak, wwise_wem


ENGLISH = "Marvel/Content/WwiseAudio/English(US)/bnk_vo_1016001.bnk"
JAPANESE = "Marvel/Content/WwiseAudio/Japanese(JP)/bnk_vo_1016001.bnk"
STREAM = "Marvel/Content/WwiseAudio/Media/12/1234.wem"


def _wem(amplitude):
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        cycle = [0, amplitude, amplitude // 2, -amplitude, -amplitude // 2, 0]
        wav.writeframes(struct.pack("<2880h", *(cycle * 480)))
    return wwise_wem.encode_wav_to_wem_pcm(output.getvalue())


def _bank(media, players=()):
    index = bytearray()
    payload = bytearray()
    for media_id, wem in media.items():
        payload.extend(b"\0" * (-len(payload) % 16))
        index.extend(struct.pack("<III", media_id, len(payload), len(wem)))
        payload.extend(wem)
    chunks = [
        wwise_bnk.BnkChunk(b"BKHD", struct.pack("<IIIII", 145, 809, 0, 0, 0)),
        wwise_bnk.BnkChunk(b"DIDX", bytes(index)),
        wwise_bnk.BnkChunk(b"DATA", bytes(payload)),
    ]
    if players:
        objects = [struct.pack("<BIIIBII", 2, 17, sound, 0x00040001, 2, media_id, 0)
                   for sound, media_id in players]
        chunks.append(wwise_bnk.BnkChunk(b"HIRC", struct.pack("<I", len(objects)) + b"".join(objects)))
    return wwise_bnk.serialize_chunks(chunks)


@unittest.skipUnless(os.environ.get("ATELIER_AUDIO_TOOLS_EXE"), "set ATELIER_AUDIO_TOOLS_EXE to the built companion")
class AudioModOperationsTests(unittest.TestCase):
    def setUp(self):
        scratch = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(scratch)
        self.exe = Path(os.environ["ATELIER_AUDIO_TOOLS_EXE"]).resolve()
        self.paks = self.root / "Paks"
        self.outputs = self.root / "out"
        self.outputs.mkdir()
        self.a, self.b, self.c, self.d = (_wem(i) for i in (1000, 2000, 3000, 4000))
        self._pak(self.paks / "Game.pak", {
            ENGLISH: _bank({42: self.a, 76: self.a}),
            JAPANESE: _bank({42: self.b}),
            STREAM: self.a,
        })

    @staticmethod
    def _pak(path, files):
        wwise_pak.write_loose_pak(path, files)
        return path

    def _run(self, action, **options):
        request = {
            "action": action, "paks": str(self.paks), "aes": "0x" + "00" * 32,
            "language": "English(US)", "vgmstream": os.environ.get("ATELIER_AUDIO_TOOLS_VGMSTREAM", ""),
            **options,
        }
        run = subprocess.run(
            [str(self.exe)], input=json.dumps(request), text=True, encoding="utf-8",
            cwd=self.outputs, capture_output=True, timeout=60,
        )
        response = json.loads(run.stdout)
        self.assertTrue(response["ok"], (response, run.stderr))
        self.assertEqual(run.returncode, 0, run.stderr)
        return response["result"]

    def _artifacts(self, result, role):
        return [self.outputs / item["path"] for item in result.get("artifacts", []) if item["role"] == role]

    def test_extract_pairs_with_the_exact_localised_original(self):
        mod = self._pak(self.root / "Mod.pak", {
            ENGLISH: _bank({42: self.a, 76: self.a}),
            JAPANESE: _bank({42: self.c}),
        })
        read = self._run("compare", source=str(mod))
        self.assertEqual(
            [(row["path"], row["media_id"], row["status"]) for row in read["entries"]],
            [(JAPANESE, 42, "changed")],
        )
        picked = self._run("extract", source=str(mod), keys=[read["entries"][0]["key"]])
        self.assertEqual([p.read_bytes() for p in self._artifacts(picked, "modded")], [self.c])
        self.assertEqual([p.read_bytes() for p in self._artifacts(picked, "original")], [self.b])

    def test_priority_collisions_do_not_merge_other_language_banks(self):
        priority = self._pak(self.root / "Priority.pak", {ENGLISH: _bank({42: self.c, 76: self.a})})
        secondary = self._pak(self.root / "Secondary.pak", {
            ENGLISH: _bank({42: self.d, 76: self.b}),
            JAPANESE: _bank({42: self.d}),
        })
        merged = self._run("merge", priority=str(priority), secondary=str(secondary))
        self.assertEqual([(entry["path"], entry["media_id"]) for entry in merged["collisions"]], [(ENGLISH, 42)])
        (pak,) = self._artifacts(merged, "mod")
        self.enterContext(patch.object(io_lib, "AES_KEY", bytes(32)))
        output = wwise_pak.PakReader(pak)
        self.assertEqual(set(output.names), {ENGLISH, JAPANESE})
        eng = output.read_file(ENGLISH)
        self.assertEqual(wwise_bnk.extract_wem(eng, 42), self.c)
        self.assertEqual(wwise_bnk.extract_wem(eng, 76), self.b)
        self.assertEqual(wwise_bnk.extract_wem(output.read_file(JAPANESE), 42), self.d)

    def test_grouped_containers_and_bare_wems_keep_their_installed_targets(self):
        group = self.root / "group"
        self._pak(group / "nested" / "Mod.pak", {JAPANESE: _bank({42: self.c})})
        loose = group / "1234-alternative.wem"
        loose.write_bytes(self.d)
        result = self._run("compare", source=str(group))
        self.assertEqual(
            {(entry["path"], entry["media_id"], entry["status"]) for entry in result["entries"]},
            {(JAPANESE, 42, "changed"), (STREAM, 1234, "changed")},
        )

    def test_two_ambiguous_bare_banks_remain_separately_extractable(self):
        group = self.root / "group"
        for folder, sample in (("left", self.c), ("right", self.d)):
            subfolder = group / folder
            subfolder.mkdir(parents=True)
            (subfolder / "bnk_vo_1016001.bnk").write_bytes(_bank({42: sample}))
        read = self._run("compare", source=str(group))
        self.assertEqual({(row["path"], row["status"]) for row in read["entries"]},
                         {("left/bnk_vo_1016001.bnk", "unmatched"),
                          ("right/bnk_vo_1016001.bnk", "unmatched")})
        result = self._run("extract", source=str(group))
        self.assertEqual({path.read_bytes() for path in self._artifacts(result, "modded")}, {self.c, self.d})
        self.assertEqual(self._artifacts(result, "original"), [])

    def test_gain_applies_to_original_pcm_without_changing_its_codec(self):
        source = self.root / "original.wem"
        source.write_bytes(self.a)
        result = self._run("process", source=str(source), gain_db=6.020599913279624)
        (adjusted,) = self._artifacts(result, "wem")
        data = adjusted.read_bytes()
        self.assertEqual(wwise_wem.inspect_wem(data)["format_tag"], 0xFFFE)
        with wave.open(io.BytesIO(wwise_wem.decode_wem_pcm_to_wav(data)), "rb") as adjusted_wav:
            self.assertEqual(adjusted_wav.getnframes(), 2880)
            self.assertEqual(struct.unpack("<6h", adjusted_wav.readframes(6)), (0, 2000, 1000, -2000, -1000, 0))
        self.assertEqual(source.read_bytes(), self.a)

    def test_unverified_loose_update_preserves_the_sound_for_manual_placement(self):
        mod = self._pak(self.root / "Old.pak", {STREAM: self.c})
        history = self.root / "history"
        history.mkdir()
        updated = self._run("update", source=str(mod), history_dir=str(history))
        self.assertEqual(updated["unplaced"], 1)
        self.assertEqual(self._artifacts(updated, "mod"), [])
        self.assertEqual([p.read_bytes() for p in self._artifacts(updated, "unplaced")], [self.c])

    def test_rebase_packages_a_verified_id_move_and_keeps_the_unverified_wem_separate(self):
        new_stream = "Marvel/Content/WwiseAudio/Media/55/5566.wem"
        unplaced_stream = "Marvel/Content/WwiseAudio/Media/22/2222.wem"
        previous = self.root / "Previous"
        self._pak(previous / "Game.pak", {ENGLISH: _bank({}, [(900, 1234)]), STREAM: self.a})
        self._pak(self.paks / "Game.pak", {
            ENGLISH: _bank({}, [(900, 5566), (901, 2222)]),
            new_stream: self.a,
            unplaced_stream: self.a,
        })
        history = self.root / "history"
        saved = self._run("snapshot", paks=str(previous), history_dir=str(history))
        self.assertTrue(saved["saved"])
        mod = self._pak(self.root / "Old.pak", {STREAM: self.c, unplaced_stream: self.d})
        updated = self._run("update", source=str(mod), history_dir=str(history), made_for=saved["label"])

        self.assertEqual(updated["carried"], 1)
        self.assertEqual(updated["loose_unverified"], 1)
        self.assertEqual([path.read_bytes() for path in self._artifacts(updated, "unplaced")], [self.d])
        (archive,) = self._artifacts(updated, "mod")
        self.enterContext(patch.object(io_lib, "AES_KEY", bytes(32)))
        reader = wwise_pak.PakReader(archive)
        self.assertEqual(reader.names, [new_stream])
        self.assertEqual(reader.read_file(new_stream), self.c)

    def test_import_history_loads_a_snapshot_and_nested_soundkit_lists(self):
        history = self.root / "history"
        temporary_history = self.root / "original-history"
        recorded = self._run("snapshot", history_dir=str(temporary_history))
        (snapshot,) = temporary_history.glob("*.xzh")
        found = self._run("import_history", source=str(snapshot), history_dir=str(history))
        self.assertEqual(found["versions"], [recorded["label"]])

        root = self.root / "soundkit"
        subtitles = root / "archive" / "SUBS-OLD" / "en-10"
        subtitles.mkdir(parents=True)
        (subtitles / "Hero.txt").write_text('1234-vo_fixture, "Hello."\n', encoding="utf-8")
        (subtitles / "other.txt").write_text("unrelated", encoding="utf-8")
        found = self._run("import_history", source=str(root), history_dir=str(history))
        self.assertEqual(found["versions"], ["en-10"])
        listed = self._run("history", history_dir=str(history))
        self.assertEqual(set(listed["versions"]), {recorded["label"], "en-10"})
        self.assertFalse((history / "subs" / "en-10" / "other.txt").exists())

    def test_organiser_copies_unknown_wems_without_touching_the_sources(self):
        folder = self.root / "Loose"
        folder.mkdir()
        clip = folder / "97248-unmapped.WEM"
        clip.write_bytes(self.d)
        organised = self._run("organise", input_dir=str(folder))
        self.assertEqual(organised["unknown"], 1)
        self.assertEqual(clip.read_bytes(), self.d)
        (destination,) = self._artifacts(organised, "organised")
        self.assertEqual((destination / "_unknown" / clip.name).read_bytes(), self.d)

    def test_recompress_publishes_a_vorbis_wem_and_retains_the_pcm_input(self):
        clip = self.root / "42.wem"
        clip.write_bytes(self.a)
        result = self._run("recompress", source=str(clip))
        self.assertEqual(result["converted"], 1)
        (compressed,) = self._artifacts(result, "wem")
        self.assertEqual(wwise_wem.inspect_wem(compressed.read_bytes())["format_tag"], 0xFFFF)
        self.assertEqual(clip.read_bytes(), self.a)

    def test_recompress_updates_the_embedded_wwise_codec_and_size(self):
        source = self.root / "bnk_sfx_1016001.bnk"
        base = wwise_bnk.parse_chunks(_bank({42: self.a}))
        sound = struct.pack("<IIBIIB", 901, 0x00010001, 0, 42, len(self.a), 1)
        hirc = struct.pack("<IBI", 1, 2, len(sound)) + sound
        source.write_bytes(wwise_bnk.serialize_chunks([*base, wwise_bnk.BnkChunk(b"HIRC", hirc)]))
        result = self._run("recompress", source=str(source))
        (bank,) = self._artifacts(result, "bank")
        bank_bytes = bank.read_bytes()
        wem = wwise_bnk.extract_wem(bank_bytes, 42)
        chunks = {chunk.tag: chunk.payload for chunk in wwise_bnk.parse_chunks(bank_bytes)}
        plugin, mode, media, size = struct.unpack_from("<IBII", chunks[b"HIRC"], 13)
        self.assertEqual(wwise_wem.inspect_wem(wem)["format_tag"], 0xFFFF)
        self.assertEqual((plugin, mode, media, size), (0x00040001, 0, 42, len(wem)))

    def test_recompress_grouped_pak_uses_the_active_game_key_and_preserves_paths(self):
        group = self.root / "group"
        source = self._pak(group / "nested" / "Mod_9999999_P.pak", {STREAM: self.a})
        original = source.read_bytes()
        result = self._run("recompress", source=str(group))
        self.assertEqual(result["converted"], 1)
        (compressed,) = self._artifacts(result, "mod")
        self.enterContext(patch.object(io_lib, "AES_KEY", bytes(32)))
        archive = wwise_pak.PakReader(compressed)
        self.assertEqual(archive.names, [STREAM])
        self.assertEqual(wwise_wem.inspect_wem(archive.read_file(STREAM))["format_tag"], 0xFFFF)
        self.assertEqual(source.read_bytes(), original)

    def test_vorbis_mute_preserves_the_source_loop_points(self):
        pcm = self.root / "audio.wem"
        pcm.write_bytes(self.a)
        compressed = self._run("recompress", source=str(pcm))
        (vorbis,) = self._artifacts(compressed, "wem")
        source = self.root / "looped.wem"
        frames = bytearray(60)
        struct.pack_into("<I", frames, 28, 1)
        struct.pack_into("<II", frames, 44, 480, 2400)
        payload = bytearray(vorbis.read_bytes())
        payload.extend(bytes(len(payload) & 1))
        payload.extend(b"smpl" + struct.pack("<I", len(frames)) + frames)
        struct.pack_into("<I", payload, 4, len(payload) - 8)
        self.assertTrue(wwise_wem.inspect_wem(payload)["looped"])
        source.write_bytes(payload)

        result = self._run("process", source=str(source), mute=True)
        (muted,) = self._artifacts(result, "wem")
        info = wwise_wem.inspect_wem(muted.read_bytes())
        self.assertEqual(info["num_samples"], 2880)
        self.assertTrue(info["looped"])
        self.assertEqual((info["loop_start"], info["loop_end"]), (480, 2400))

    def test_mute_is_a_full_length_silent_wem(self):
        vgmstream = os.environ.get("ATELIER_AUDIO_TOOLS_VGMSTREAM")
        if not vgmstream:
            self.skipTest("set ATELIER_AUDIO_TOOLS_VGMSTREAM to verify the decoded output")
        source = self.root / "original.wem"
        source.write_bytes(self.a)
        result = self._run("process", source=str(source), mute=True)
        (muted,) = self._artifacts(result, "wem")
        wave_path = self.outputs / "muted.wav"
        subprocess.run([vgmstream, "-i", "-o", str(wave_path), str(muted)], check=True, capture_output=True)
        with wave.open(str(wave_path), "rb") as decoded:
            self.assertEqual(decoded.getnframes(), 2880)
            self.assertEqual(decoded.readframes(2880), bytes(5760))
        self.assertEqual(source.read_bytes(), self.a)


if __name__ == "__main__":
    unittest.main()
