# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""End-to-end tests for Audio & Voice Line Studio handler (scan, subtitles, DSP save, BNK repack, pak export)."""
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from atelier import config, hostos, import_server, legacy_pak
from atelier.handlers import skinnames, texture
from atelier.handlers import audio, audio_dsp, audio_search, audio_subtitles, wwise_bnk, wwise_pak, wwise_wem


def _sine_wav(freq: float = 440.0, seconds: float = 0.25, rate: int = 48000, amp: float = 0.25, channels: int = 2) -> bytes:
    t = np.arange(int(rate * seconds), dtype=np.float32) / float(rate)
    sig = (amp * np.sin(2.0 * np.pi * freq * t)).astype(np.float32)
    arr = np.repeat(sig[:, None], channels, axis=1)
    return audio_dsp.write_wav_pcm16(arr, rate)


def _synthetic_locres(entries: dict[str, dict[str, str]]) -> bytes:
    def fstr(s: str) -> bytes:
        raw = s.encode("utf-8") + b"\x00"
        return struct.pack("<i", len(raw)) + raw

    strings, idx_map = [], {}
    for m in entries.values():
        for txt in m.values():
            if txt not in idx_map:
                idx_map[txt] = len(strings)
                strings.append(txt)
    body = bytearray(struct.pack("<II", sum(len(m) for m in entries.values()), len(entries)))
    for ns, m in entries.items():
        body.extend(struct.pack("<I", 0) + fstr(ns) + struct.pack("<I", len(m)))
        for k, txt in m.items():
            body.extend(struct.pack("<I", 0) + fstr(k) + struct.pack("<Ii", 0, idx_map[txt]))
    str_off = 25 + len(body)
    st = bytearray(struct.pack("<I", len(strings)))
    for txt in strings:
        st.extend(fstr(txt) + struct.pack("<i", 1))
    return bytes(audio_subtitles._LOCRES_MAGIC + struct.pack("<Bq", 2, str_off) + body + st)


def _synthetic_bnk(media: dict[int, bytes]) -> bytes:
    bkhd = struct.pack("<II", 145, 999)
    didx, data = bytearray(), bytearray()
    for mid, wem in media.items():
        pad = (-len(data)) % 16
        if pad:
            data.extend(b"\x00" * pad)
        off = len(data)
        data.extend(wem)
        didx.extend(struct.pack("<III", mid, off, len(wem)))
    return wwise_bnk.serialize_chunks([
        wwise_bnk.BnkChunk(b"BKHD", bkhd),
        wwise_bnk.BnkChunk(b"DIDX", bytes(didx)),
        wwise_bnk.BnkChunk(b"DATA", bytes(data)),
    ])


class AudioHandlerEndToEndTests(unittest.TestCase):
    def test_shared_voiceline_requires_all_events_to_verify_the_same_subtitle(self):
        ok = {"subtitle": "On my way", "verified": True}
        names = ["VO_A", "vo_b"]
        self.assertEqual(audio.verified_line(names, {"vo_a": ok, "vo_b": ok}), ok)
        for other in ({}, {"subtitle": "On my way"}, {"subtitle": "On my way", "verified": False},
                      {"subtitle": "Something else", "verified": True}):
            self.assertEqual(audio.verified_line(names, {"vo_a": ok, "vo_b": other}), {})
        events = audio.wwise_events._resolved({"1": [1, 2], "2": [1], "3": [3, 4]}, {1: "VO_A", 3: "VO_B"})
        self.assertEqual(events[1], ["VO_A"])
        self.assertEqual(audio.verified_line(events[1], {"vo_a": ok}), {})
        self.assertEqual(audio.verified_line(events[3], {"vo_b": ok}), ok)
        self.assertEqual(audio.verified_line([], {"vo_a": ok}), {})

    def test_preview_save_and_reopen_share_one_mix_and_invalid_trim_preserves_it(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        paks, proj = root / "Paks", root / "Project"
        proj.mkdir()
        opts = {"paks_dir": paks, "project_dir": proj}
        original = wwise_wem.encode_wav_to_wem_pcm(_sine_wav(rate=44100))
        wwise_pak.write_loose_pak(paks / "base.pak", {"WwiseAudio/42.wem": original})
        rel = audio.scan_audio_catalog(paks)["streams"][0]["game_rel"]
        wav = _sine_wav(550, seconds=1, channels=1)
        dsp = {"trim_start": 0.1, "trim_end": 0.7, "gain_db": -2.0, "fade_out_ms": 80}
        preview, wave = audio.preview_audio_edit(rel, wav_bytes=wav, dsp=dsp, **opts)
        self.assertAlmostEqual(wave["duration"], 0.6, places=4)
        self.assertFalse(audio.inspect_clip(rel, **opts)["edited"])
        saved = audio.save_audio_edit(rel, wav_bytes=wav, dsp=dsp, **opts)
        self.assertEqual(saved["edited_wave"], wave)
        self.assertEqual(audio.clip_wav_bytes(rel, version="edited", **opts), preview)
        with self.assertRaises(ValueError):
            audio.save_audio_edit(rel, wav_bytes=_sine_wav(), dsp={"trim_start": 0.8, "trim_end": 0.4}, **opts)
        self.assertEqual(audio.clip_wav_bytes(rel, version="edited", **opts), preview)
        muted, _ = audio.preview_audio_edit(rel, dsp={"mute": True}, **opts)
        self.assertFalse(np.any(audio_dsp.read_wav_float(muted)[0]))
        self.assertEqual(audio.clip_wav_bytes(rel, version="edited", **opts), preview)

    def test_save_clip_and_note_through_an_aliased_project_path(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        paks, project = root / "Paks", root / "Project"
        project.mkdir()
        # Exercise the same spelling mismatch as a Windows short-name temp folder.
        alias = project / ".." / project.name
        original = wwise_wem.encode_wav_to_wem_pcm(_sine_wav())
        wwise_pak.write_loose_pak(paks / "base.pak", {"WwiseAudio/42.wem": original})
        rel = audio.scan_audio_catalog(paks)["streams"][0]["game_rel"]
        audio.save_audio_edit(rel, wav_bytes=_sine_wav(), label="Take 2",
                              paks_dir=paks, project_dir=alias)
        self.assertEqual(audio.load_custom_subtitles(project)[rel.casefold()]["label"], "Take 2")
        self.assertTrue(audio.inspect_clip(rel, paks_dir=paks, project_dir=project)["edited"])

    def test_search_pages_unopened_banks_and_reads_current_notes_outside_the_cache(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        paks, project = root / "Paks", root / "Project"
        project.mkdir()
        opts = {"paks_dir": paks, "project_dir": project}
        self.enterContext(patch.object(config, "_CACHE", str(root / "cache")))
        wem = wwise_wem.encode_wav_to_wem_pcm(_sine_wav(seconds=0.01))
        media = {10000 + i: wem for i in range(103)}
        wwise_pak.write_loose_pak(paks / "game.pak", {
            "English(US)/bnk_vo_1016001.bnk": _synthetic_bnk(media),
            "Japanese(JP)/bnk_vo_1016001.bnk": _synthetic_bnk(media),
            **{f"English(US)/{mid}.wem": wem for mid in media},
        }, mount="../../../Marvel/Content/WwiseAudio/")
        first = audio_search.search("10", "english", "all", **opts)
        # A hero ID also contains 10. Use a media-only term for the paged query.
        self.assertEqual(first["clips"], [])
        with patch.object(audio_search, "_PAGE", 3):
            first = audio_search.search("1009", "english", "all", **opts)
            self.assertEqual(len(first["clips"]), 3)
            second = audio_search.search("1009", "english", "all", first["next"], **opts)
            self.assertFalse({c["game_rel"] for c in first["clips"]} & {c["game_rel"] for c in second["clips"]})
        streams = audio.stream_page("", "english", "all", **opts)
        self.assertEqual((len(streams["clips"]), streams["total"]), (100, 103))
        more = audio.stream_page("", "english", "all", 100, **opts)
        self.assertEqual(len(more["clips"]), 3)
        clip = first["clips"][0]
        audio.save_custom_subtitle(clip["media_id"], game_rel=clip["game_rel"], subtitle="My project note", **opts)
        hits = audio_search.search("project note", "all", "all", **opts)["clips"]
        self.assertEqual([c["game_rel"] for c in hits], [clip["game_rel"]])
        self.assertEqual(hits[0]["subtitle_source"], "custom")
        self.assertFalse(audio_search.search("project note", "all", "all", paks_dir=paks,
                                             project_dir=root / "Other")["clips"])

    def test_sheet_browser_lists_only_exact_installed_bank_and_stream_matches(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "_CACHE", tmp):
            root = Path(tmp)
            paks = root / "Paks"
            wem = wwise_wem.encode_wav_to_wem_pcm(_sine_wav())
            wwise_pak.write_loose_pak(paks / "audio.pak", {
                "WwiseAudio/English(US)/bnk_vo_1048001.bnk": _synthetic_bnk({42: wem}),
                "WwiseAudio/Japanese(JP)/bnk_vo_1048001.bnk": _synthetic_bnk({42: wem}),
                "WwiseAudio/50.wem": wem,
                "WwiseAudio/English(US)/51.wem": wem,
                "WwiseAudio/Japanese(JP)/51.wem": wem,
            })
            (root / "audio-sheet-labels.json").write_text(json.dumps({"version": 1, "banks": {
                "bnk_vo_1048001": {"42": [["", "Voice line"]], "99": [["", "Missing clip"]]},
                "": {"50": [["", "Music"]], "51": [["", "Ambiguous stream"]]},
            }}), encoding="utf-8")

            result = audio.list_sheet_clips(paks_dir=paks)
            self.assertEqual({(clip["label"], clip["locale"]) for clip in result["clips"]}, {
                ("Voice line", "English(US)"), ("Voice line", "Japanese(JP)"), ("Music", ""),
            })
            self.assertEqual(len({clip["game_rel"] for clip in result["clips"]}), 3)
            self.assertTrue(all(clip["label_source"] == "sheet" for clip in result["clips"]))
            self.assertEqual({(clip["label"], clip["category"]) for clip in result["clips"]}, {
                ("Voice line", "hero"), ("Music", "other"),
            })

    def test_sheet_results_identify_the_exact_catalogue_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "_CACHE", tmp):
            root = Path(tmp)
            paks = root / "Paks"
            pak = paks / "audio.pak"
            wem = wwise_wem.encode_wav_to_wem_pcm(_sine_wav())
            wwise_pak.write_loose_pak(pak, {"WwiseAudio/50.wem": wem})
            (root / "audio-sheet-labels.json").write_text(json.dumps({"version": 1, "banks": {
                "": {"50": [["", "First clip"]], "51": [["", "Second clip"]]},
            }}), encoding="utf-8")
            first = audio.list_sheet_clips(paks_dir=paks)
            first_id = audio.scan_audio_catalog(paks)["catalogue_id"]
            self.assertRegex(first_id, r"^[0-9a-f]{64}$")
            self.assertEqual(first["catalogue_id"], first_id)
            self.assertEqual([clip["label"] for clip in first["clips"]], ["First clip"])

            wwise_pak.write_loose_pak(pak, {"WwiseAudio/51.wem": wem, "WwiseAudio/52.wem": wem})
            second = audio.list_sheet_clips(paks_dir=paks)
            self.assertEqual(second["catalogue_id"], audio.scan_audio_catalog(paks)["catalogue_id"])
            self.assertNotEqual(second["catalogue_id"], first_id)
            self.assertEqual([clip["label"] for clip in second["clips"]], ["Second clip"])

    def test_prefetch_preview_uses_the_exact_language_stream(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "_CACHE", tmp):
            paks = Path(tmp) / "Paks"
            english = wwise_wem.encode_wav_to_wem_pcm(_sine_wav(freq=440))
            japanese = wwise_wem.encode_wav_to_wem_pcm(_sine_wav(freq=660))
            root = "Marvel/Content/WwiseAudio"
            wwise_pak.write_loose_pak(paks / "audio.pak", {
                f"{root}/English(US)/bnk_vo_1048001.bnk": _synthetic_bnk({42: english[:256]}),
                f"{root}/English(US)/42.wem": english,
                f"{root}/Japanese(JP)/42.wem": japanese,
            })
            options = {"paks_dir": paks, "project_dir": Path(tmp) / "Project"}
            clip = audio.list_bank_clips("bnk_vo_1048001", **options)["clips"][0]
            self.assertEqual(audio.clip_wav_bytes(clip["game_rel"], **options),
                             wwise_wem.decode_wem_to_wav(english))
            self.assertAlmostEqual(audio.inspect_clip(clip["game_rel"], **options)["original_wave"]["duration"], 0.25)

    def test_prefetch_preview_keeps_bank_audio_when_the_stream_prefix_differs(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "_CACHE", tmp):
            paks = Path(tmp) / "Paks"
            fragment = wwise_wem.encode_wav_to_wem_pcm(_sine_wav(freq=440))[:256]
            unrelated = wwise_wem.encode_wav_to_wem_pcm(_sine_wav(freq=660))
            root = "Marvel/Content/WwiseAudio"
            wwise_pak.write_loose_pak(paks / "audio.pak", {
                f"{root}/English(US)/bnk_vo_1048001.bnk": _synthetic_bnk({42: fragment}),
                f"{root}/Media/English(US)/42/42.wem": unrelated,
            })
            options = {"paks_dir": paks, "project_dir": Path(tmp) / "Project"}
            clip = audio.list_bank_clips("bnk_vo_1048001", **options)["clips"][0]
            self.assertEqual(audio.clip_wav_bytes(clip["game_rel"], **options),
                             wwise_wem.decode_wem_to_wav(fragment))

    def test_character_banks_are_named_from_costume_ids_and_keep_their_locale(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seed = root / "heroes.md"
            seed.write_text("| 1048 | Psylocke | 1048301 | Fleeting Butterfly |\n", encoding="utf-8")
            paks = root / "Paks"
            bnk = _synthetic_bnk({})
            wwise_pak.write_loose_pak(paks / "audio.pak", {
                "Marvel/Content/WwiseAudio/bnk_sfx_1048301.bnk": bnk,
                "Marvel/Content/WwiseAudio/Japanese(JP)/bnk_vo_1048301.bnk": bnk,
                "Marvel/Content/WwiseAudio/bnk_amb_asgard_common.bnk": bnk,
            })
            with patch.object(skinnames, "_md_path", return_value=str(seed)):
                banks = {bank["stem"]: bank for bank in audio.scan_audio_catalog(paks)["banks"]}

            sfx = banks["bnk_sfx_1048301"]
            self.assertEqual((sfx["category"], sfx["hero_id"], sfx.get("skin_id")), ("hero", "1048", "1048301"))
            self.assertEqual(sfx["group_label"], "Psylocke · Fleeting Butterfly")
            self.assertEqual(sfx["bank_type"], "Sound effects")
            voice = banks["bnk_vo_1048301"]
            self.assertEqual(voice["bank_type"], "Voice lines")
            self.assertEqual(voice["locale"], "Japanese(JP)")
            ambience = banks["bnk_amb_asgard_common"]
            self.assertEqual((ambience["category"], ambience["group_label"]), ("music", "Asgard Common"))

    def test_shipped_event_names_label_bank_clips_and_their_detail_view(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "_CACHE", tmp):
            root = Path(tmp)
            paks, project = root / "Paks", root / "Project"
            (root / "audio-sheet-labels.json").write_text(json.dumps({
                "version": 1,
                "banks": {
                    "bnk_sfx_1048301": {"42": [["sfx_1048301_q_loop_play", "Ultimate activation"]]},
                    "bnk_sfx_1048001": {"43": [["", "Different costume"]]},
                },
            }), encoding="utf-8")
            wem = wwise_wem.encode_wav_to_wem_pcm(_sine_wav())
            hierarchy = struct.pack("<IBIIB", 1, 4, 5, 2945269550, 0)
            bank = _synthetic_bnk({42: wem, 43: wem}) + wwise_bnk.serialize_chunks([
                wwise_bnk.BnkChunk(b"HIRC", hierarchy),
            ])
            wwise_pak.write_loose_pak(paks / "audio.pak", {
                "Marvel/Content/WwiseAudio/bnk_sfx_1048301.bnk": bank,
                "Marvel/Content/Marvel/Wwise/Assets/Events/SFX_1048301_Q_Loop_Play.uasset": b"",
                "Marvel/Content/Marvel/Wwise/Assets/Events/SFX_1048301_Q_Play.uasset": b"",
                "Marvel/Content/Marvel/Animation/SFX_1048301_Extra_Play.uasset": b"",
            })
            result = subprocess.CompletedProcess([], 0, '{"42":[2945269550,1182905989],"43":[400519380]}', "")
            with patch.object(hostos, "installed_tool", return_value="AtelierNative.exe"), \
                    patch.object(hostos, "run_exe", return_value=result):
                options = {"paks_dir": paks, "project_dir": project}
                first, second = audio.list_bank_clips("bnk_sfx_1048301", **options)["clips"]
                detail = audio.inspect_clip(first["game_rel"], **options)
                self.assertEqual(first["event"], "SFX_1048301_Q_Loop_Play")
                self.assertEqual(first["event_names"], ["SFX_1048301_Q_Loop_Play", "SFX_1048301_Q_Play"])
                self.assertEqual(first["label"], "Ultimate activation")
                self.assertEqual(detail["label"], first["label"])
                self.assertEqual(detail["label_source"], "sheet")
                indexed = audio.list_sheet_clips(paks_dir=paks)["clips"]
                self.assertEqual([(clip["game_rel"], clip["label"]) for clip in indexed],
                                 [(first["game_rel"], "Ultimate activation")])
                self.assertEqual(second["label"], "")
                audio.save_custom_subtitle(42, game_rel=first["game_rel"], subtitle="My subtitle", **options)
                subtitled = audio.inspect_clip(first["game_rel"], **options)
                self.assertEqual((subtitled["label"], subtitled["subtitle"]), ("Ultimate activation", "My subtitle"))
                audio.save_custom_subtitle(42, game_rel=first["game_rel"], label="My ultimate note", **options)
                edited = audio.inspect_clip(first["game_rel"], **options)
                self.assertEqual(edited["label"], "My ultimate note")
                self.assertEqual(edited["event_names"], first["event_names"])

    def test_localised_audio_keeps_exact_sources_through_preview_and_export(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "_CACHE", tmp):
            root = Path(tmp)
            paks, project = root / "Paks", root / "Project"
            en = "Marvel/Content/Audio/English(US)"
            ja = "Marvel/Content/Audio/Japanese(JP)"
            wem_en_old, wem_ja, wem_en = [
                wwise_wem.encode_wav_to_wem_pcm(_sine_wav(freq=freq)) for freq in (330, 440, 550)
            ]
            wwise_pak.write_loose_pak(paks / "audio.pak", {
                f"{en}/Voice.bnk": _synthetic_bnk({42: wem_en_old}),
                f"{ja}/Voice.bnk": _synthetic_bnk({42: wem_ja}),
                f"{en}/42.wem": wem_en_old,
                f"{ja}/42.wem": wem_ja,
            })
            initial = audio.scan_audio_catalog(paks)
            bank_ids = {bank["locale"]: bank["bank_id"] for bank in initial["banks"]}
            stream_ids = {stream["locale"]: stream["stream_id"] for stream in initial["streams"]}
            wwise_pak.write_loose_pak(paks / "audio_P.pak", {
                "Audio/English(US)/Voice.bnk": _synthetic_bnk({42: wem_en}),
                "Audio/English(US)/42.wem": wem_en,
            }, mount="../../../Marvel/Content/")
            cat = audio.scan_audio_catalog(paks)
            self.assertEqual({bank["locale"]: bank["bank_id"] for bank in cat["banks"]}, bank_ids)
            self.assertEqual({stream["locale"]: stream["stream_id"] for stream in cat["streams"]}, stream_ids)
            self.assertEqual(len(cat["banks"]), 2)
            self.assertEqual(len(cat["streams"]), 2)

            options = {"paks_dir": paks, "project_dir": project}
            clips = {locale: audio.list_bank_clips(key, **options)["clips"][0] for locale, key in bank_ids.items()}
            for locale, original in (("English(US)", wem_en), ("Japanese(JP)", wem_ja)):
                stream = next(s for s in cat["streams"] if s["locale"] == locale)
                for item in (clips[locale], stream):
                    self.assertEqual(audio.clip_wav_bytes(item["game_rel"], **options),
                                     wwise_wem.decode_wem_to_wav(original))
            self.assertNotEqual(clips["English(US)"]["game_rel"], clips["Japanese(JP)"]["game_rel"])
            with self.assertRaises(LookupError):
                audio.clip_wav_bytes("Audio/Banks/Voice/42", **options)
            with self.assertRaises(LookupError):
                audio.clip_wav_bytes("Audio/Streams/42", **options)

            audio.import_subtitles("media_id,subtitle\n42,Community caption\n", "community.csv", project)
            en_game_rel = clips["English(US)"]["game_rel"]
            audio.save_custom_subtitle("42", game_rel=en_game_rel, subtitle="English-only note", **options)
            self.assertEqual(audio.inspect_clip(en_game_rel, **options)["subtitle"], "English-only note")
            self.assertEqual(audio.inspect_clip(clips["Japanese(JP)"]["game_rel"], **options)["subtitle"],
                             "Community caption")

            output = root / "Audio_P.pak"
            edits = {}
            for item, hz in zip([*clips.values(), *cat["streams"]], (600, 700, 800, 900), strict=True):
                wav = _sine_wav(freq=hz)
                dsp = {"match_lufs": False, "fade_out_ms": 0}
                audio.save_audio_edit(item["game_rel"], wav_bytes=wav, dsp=dsp, **options)
                edits[item["source_path"]] = audio.clip_wav_bytes(item["game_rel"], version="edited", **options)
            result = audio.build_audio_pak([i["game_rel"] for i in [*clips.values(), *cat["streams"]]], output, **options)
            self.assertTrue(result["ok"], result)
            self.assertEqual(len(result["applied"]), 4)
            self.assertEqual(set(result["applied_paths"]), {i["game_rel"] for i in [*clips.values(), *cat["streams"]]})
            reader = wwise_pak.PakReader(output)
            self.assertEqual(set(reader.names), set(edits))
            for path, edited_wav in edits.items():
                packed = reader.read_file(path)
                wem = wwise_bnk.extract_wem(packed, 42) if path.endswith(".bnk") else packed
                self.assertEqual(wwise_wem.decode_wem_to_wav(wem), edited_wav)

            legacy = "Audio/Banks/Voice/42"
            audio.reset_audio_edit(en_game_rel, **options)
            legacy_base = Path(config.project_base(legacy, str(project)))
            legacy_base.parent.mkdir(parents=True)
            edit_wav = _sine_wav(freq=990)
            legacy_base.with_suffix(".wav").write_bytes(edit_wav)
            legacy_base.with_suffix(".audio.json").write_text(json.dumps({
                "game_rel": legacy, "bank_rel": "Audio/English(US)/Voice.bnk",
                "mount": "../../../Marvel/Content/", "dsp": {"match_lufs": False},
            }), encoding="utf-8")
            self.assertEqual(audio.clip_wav_bytes(legacy, **options), wwise_wem.decode_wem_to_wav(wem_en))
            self.assertTrue(audio.inspect_clip(en_game_rel, **options)["edited"])
            self.assertIn(en_game_rel.casefold(), audio._edited_map(project, catalog=cat))
            self.assertEqual(audio.clip_wav_bytes(en_game_rel, version="edited", **options),
                             audio.clip_wav_bytes(legacy, version="edited", **options))
            audio.reset_audio_edit(en_game_rel, **options)
            self.assertFalse(legacy_base.with_suffix(".audio.json").exists())
            self.assertTrue(audio.inspect_clip(clips["Japanese(JP)"]["game_rel"], **options)["edited"])

    def test_hero_voice_is_costume_specific_and_keeps_the_sheet_label(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "_CACHE", tmp):
            root = Path(tmp)
            paks, project = root / "Paks", root / "Project"
            wem = wwise_wem.encode_wav_to_wem_pcm(_sine_wav())
            event = "vo_fixture_ult_play"
            bank_root = "Marvel/Content/WwiseAudio/Japanese(JP)"
            wwise_pak.write_loose_pak(paks / "audio.pak", {
                f"{bank_root}/bnk_vo_1048001.bnk": _synthetic_bnk({42: wem}),
                f"{bank_root}/bnk_vo_1048301.bnk": _synthetic_bnk({42: wem}),
            })
            (root / "audio-sheet-labels.json").write_text(json.dumps({
                "version": 1, "banks": {"bnk_vo_1048301": {"42": [[event, "Community ultimate"]]}},
            }), encoding="utf-8")

            def voice_lines(events, *, hero_id, skin_id, locale, paks_dir):
                self.assertEqual({name.casefold() for name in events}, {event})
                self.assertEqual((hero_id, locale), ("1048", "Japanese(JP)"))
                return {event: {"subtitle": "Costume dialogue" if skin_id == "1048301" else "Default dialogue",
                                "category": "Ultimate callout", "verified": True}}

            with patch.object(audio.wwise_events, "clip_names", return_value={42: [event.upper()]}), \
                    patch.object(import_server, "voice_lines", side_effect=voice_lines, create=True):
                options = {"paks_dir": paks, "project_dir": project}
                costume = audio.list_bank_clips("bnk_vo_1048301", **options)["clips"][0]
                default = audio.list_bank_clips("bnk_vo_1048001", **options)["clips"][0]
                self.assertEqual(default["subtitle"], "Default dialogue")
                for clip in (costume, audio.inspect_clip(costume["game_rel"], **options)):
                    self.assertEqual(clip["subtitle"], "Costume dialogue")
                    self.assertEqual(clip["subtitle_source"], "hero_voice")
                    self.assertEqual(clip["voice_category"], "Ultimate callout")
                    self.assertEqual((clip["label"], clip["label_source"]), ("Community ultimate", "sheet"))
                audio.save_custom_subtitle(42, game_rel=costume["game_rel"], subtitle="Project note", **options)
                noted = audio.inspect_clip(costume["game_rel"], **options)
                self.assertEqual((noted["subtitle"], noted["subtitle_source"]), ("Project note", "custom"))
                self.assertEqual((noted["label"], noted["voice_category"]), ("Community ultimate", "Ultimate callout"))

    def test_scan_subtitle_resolution_save_and_pak_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paks = root / "Paks"
            proj = root / "ProjectA"
            out_dir = root / "Out"
            paks.mkdir()
            proj.mkdir()
            out_dir.mkdir()

            wem1 = wwise_wem.encode_wav_to_wem_pcm(_sine_wav(freq=330.0, amp=0.3))
            wem2 = wwise_wem.encode_wav_to_wem_pcm(_sine_wav(freq=660.0, amp=0.25))
            bnk = _synthetic_bnk({681577199: wem1, 681577200: wem2})
            sbi = """{"SoundBanksInfo":{"SoundBanks":[{"ShortName":"bnk_vo_1029","Events":[{"Name":"Play_VO_1029_Ult_01","MediaRefs":[{"Id":"681577199"}]}]}]}}""".encode("utf-8")
            loc = _synthetic_locres({"VO_1029": {"1029_Ult_01": "BEHOLD, DARKCHYLDE!"}})

            wwise_pak.write_loose_pak(paks / "pakchunkWwise-Windows.pak", {
                "Marvel/Content/WwiseAudio/Windows/bnk_vo_1029.bnk": bnk,
                "Marvel/Content/WwiseAudio/Windows/SoundbanksInfo.json": sbi,
                "Marvel/Content/Localization/Game/en/Game.locres": loc,
            })

            cat = audio.scan_audio_catalog(paks)
            self.assertEqual(len(cat["banks"]), 1)
            self.assertEqual(cat["banks"][0]["hero_id"], "1029")

            bank_res = audio.list_bank_clips("bnk_vo_1029", paks_dir=paks, project_dir=proj)
            self.assertEqual(bank_res["clip_count"], 2)
            ult = next(c for c in bank_res["clips"] if c["media_id"] == "681577199")
            self.assertEqual(ult["subtitle"], "")  # A similar locres key is not a verified voice line.
            self.assertFalse(ult["edited"])

            # Save a custom replacement WAV with LUFS matching + trim + fade.
            custom_wav = _sine_wav(freq=520.0, seconds=0.4, rate=44100, amp=0.08, channels=1)
            saved = audio.save_audio_edit(
                ult["game_rel"],
                wav_bytes=custom_wav,
                dsp={"match_lufs": True, "trim_start": 0.05, "trim_end": 0.30, "fade_out_ms": 20.0},
                label="Custom Darkchylde Ult",
                subtitle="BEHOLD, CUSTOM LINE!",
                paks_dir=paks,
                project_dir=proj,
            )
            self.assertTrue(saved["ok"])

            detail = audio.inspect_clip(ult["game_rel"], paks_dir=paks, project_dir=proj)
            self.assertTrue(detail["edited"])
            self.assertIsNotNone(detail["original_wave"])
            self.assertIsNotNone(detail["edited_wave"])
            self.assertEqual(detail["subtitle"], "BEHOLD, CUSTOM LINE!")

            # Export to a clean UE5 v11 .pak and verify round-trip unpacking.
            out_pak = out_dir / "DarkchyldeAudio_9999999_P.pak"
            built = audio.build_audio_pak([ult["game_rel"]], out_pak, paks_dir=paks, project_dir=proj)
            self.assertTrue(built["ok"])
            self.assertTrue(out_pak.is_file())

            names, problem = legacy_pak.check(str(out_pak))
            self.assertIsNone(problem)
            self.assertEqual(names, ["Marvel/Content/WwiseAudio/Windows/bnk_vo_1029.bnk"])

            repacked_bnk = wwise_pak.PakReader(out_pak).read_file(names[0])
            new_wem1 = wwise_bnk.extract_wem(repacked_bnk, 681577199)
            untouched_wem2 = wwise_bnk.extract_wem(repacked_bnk, 681577200)
            self.assertNotEqual(new_wem1, wem1)
            self.assertEqual(untouched_wem2, wem2)
            new_info = wwise_wem.inspect_wem(new_wem1)
            self.assertEqual(new_info["sample_rate"], 48000)
            self.assertEqual(new_info["channels"], 2)
            self.assertAlmostEqual(new_info["duration"], 0.25, places=2)

            # Exercise the same staging and publication entry point as Export Review.
            with config.project_context(str(proj)), patch.object(config, "PAKS", str(paks)), \
                    patch.object(texture, "_CACHE", str(root / "cache")):
                published = texture.build_mod("VoiceTest", [], [], str(out_dir), audio_items=[ult["game_rel"]])
            self.assertTrue(published["ok"], published)
            artifact = out_dir / "VoiceTest_9999999_P.pak"
            self.assertEqual([Path(path) for path in published["artifacts"]], [artifact])
            self.assertEqual(legacy_pak.check(str(artifact)), (names, None))


if __name__ == "__main__":
    unittest.main()
