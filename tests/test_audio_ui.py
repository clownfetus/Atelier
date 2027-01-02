# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Node-backed unit tests for Audio & Voice Line Studio client helpers and UI wiring."""
import json
import subprocess
import unittest
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent


class AudioStudioUiTests(unittest.TestCase):
    def test_wav_encoder_peaks_and_subtitle_filters(self):
        script = r"""
const assert = require('node:assert/strict');
const studio = require('./gui/audio-studio.js');

// 1. PCM 16-bit WAV encoder produces valid RIFF/WAVE header and clamps samples
const sr = 48000;
const n = 480; // 10ms
const left = new Float32Array(n);
const right = new Float32Array(n);
for (let i = 0; i < n; i++) {
  left[i] = i === 0 ? 1.5 : Math.sin((2 * Math.PI * 440 * i) / sr) * 0.5;
  right[i] = i === 0 ? -1.5 : -Math.sin((2 * Math.PI * 440 * i) / sr) * 0.5;
}
const wav = studio.encodePcm16Wav([left, right], sr);
assert.equal(wav.length, 44 + n * 2 * 2);
const dv = new DataView(wav.buffer, wav.byteOffset, wav.byteLength);
assert.equal(String.fromCharCode(...wav.slice(0, 4)), 'RIFF');
assert.equal(String.fromCharCode(...wav.slice(8, 12)), 'WAVE');
assert.equal(dv.getUint16(20, true), 1); // PCM
assert.equal(dv.getUint16(22, true), 2); // Stereo
assert.equal(dv.getUint32(24, true), sr);
assert.equal(dv.getUint16(34, true), 16); // 16-bit
assert.equal(dv.getInt16(44, true), 32767); // clamped +1.5
assert.equal(dv.getInt16(46, true), -32768); // clamped -1.5

// Base64 roundtrip
const b64 = studio.uint8ToBase64(wav);
assert.deepEqual(Buffer.from(b64, 'base64'), Buffer.from(wav));

// 2. Waveform peaks helper
const peaks = studio.peaksFromChannels([left, right], sr, 60);
assert.equal(peaks.peaks.length, 60);
assert.ok(peaks.duration > 0.009 && peaks.duration < 0.011);
assert.ok(peaks.peaks[0] >= 0.99);

// 3. Time formatter
assert.equal(studio.formatTime(0), '0:00.00');
assert.equal(studio.formatTime(65.42), '1:05.42');
assert.equal(studio.formatTime(59.999), '1:00.00');

// 4. Subtitle-aware clip and bank filters
const clips = [
  { media_id: '111', subtitle: 'BEHOLD, DARKCHYLDE!', label: 'Ultimate', voice_category: 'Cast at allies', codec: 'Vorbis', event_names: ['sfx_magik_ult_play'] },
  { media_id: '222', subtitle: 'Time to swing!', label: 'Movement', codec: 'PCM' },
];
assert.equal(studio.filterClips(clips, 'darkchylde').length, 1);
assert.equal(studio.filterClips(clips, '222 pcm').length, 1);
assert.equal(studio.filterClips(clips, 'sfx_magik_ult').length, 1);
assert.deepEqual(studio.filterClips(clips, 'allies ultimate'), [clips[0]]);
assert.equal(studio.filterClips(clips, 'missing').length, 0);

const banks = [
  { bank_rel: 'b1.bnk', stem: 'Hero_1029_VO', group_label: 'Magik (1029)', bank_type: 'Voice lines', hero_id: '1029', category: 'hero' },
  { bank_rel: 'b2.bnk', stem: 'UI_Announcer', group_label: 'UI & Announcer', hero_id: '', category: 'ui' },
];
assert.deepEqual(studio.filterBanks(banks, 'magik', 'hero'), [banks[0]]);
assert.deepEqual(studio.filterBanks(banks, 'magik voice lines', 'hero'), [banks[0]]);
assert.equal(studio.filterBanks(banks, 'darkchylde', 'all', { 'b1.bnk': clips }).length, 1);
assert.equal(studio.filterBanks(banks, '', 'ui', {}).length, 1);

const localised = [
  { bank_id: 'bank-en', bank_rel: 'voices.bnk', stem: 'Voices', locale: 'English (US)' },
  { bank_id: 'bank-ja', bank_rel: 'voices.bnk', stem: 'Voices', locale: 'Japanese (JP)' },
];
assert.deepEqual(studio.filterBanks(localised, 'japanese', 'all', {}), [localised[1]]);
assert.deepEqual(studio.filterBanks(localised, 'darkchylde', 'all', { 'bank-en': clips }), [localised[0]]);


console.log(JSON.stringify({ ok: true }));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")
        self.assertTrue(json.loads(proc.stdout.strip())["ok"])

    def test_frontend_wiring_and_vendored_icons(self):
        html = (ROOT / "gui" / "index.html").read_text(encoding="utf-8")
        self.assertIn("/static/audio-studio.css", html)
        self.assertIn("/static/audio-studio-entry.js", html)

        app_js = (ROOT / "gui" / "app.js").read_text(encoding="utf-8")
        self.assertIn('case "audio":', app_js)
        self.assertIn("AtelierAudioStudio", app_js)
        self.assertIn('"audio"', app_js)

        sources = json.loads((ROOT / "gui" / "vendor" / "material-symbols" / "sources.json").read_text(encoding="utf-8"))
        valid_icons = set(sources["mapping"].keys())
        audio_js = (ROOT / "gui" / "audio-studio.js").read_text(encoding="utf-8")
        import re
        used = set(re.findall(r'data-lucide="([^"]+)"', audio_js))
        self.assertTrue(used, "Expected Audio Studio to reference vendored icons")
        missing = used - valid_icons
        self.assertEqual(missing, set(), f"Unvendored icon names found in audio-studio.js: {missing}")


class AudioStudioBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.page.set_content('<!doctype html><body></body>')

    def test_concurrent_launches_share_the_editor_request(self):
        self.page.route('http://atelier.test/', lambda route: route.fulfill(
            content_type='text/html', body='<!doctype html><body></body>'))
        requests = []
        def serve_editor(route):
            requests.append(route.request.url)
            route.fulfill(content_type='application/javascript', body="""
                AtelierAudioStudio.register(() => ({
                    open: () => calls.push('open'),
                    openClip: path => calls.push(path),
                }));
            """)

        self.page.route('**/static/audio-studio.js', serve_editor)
        self.page.goto('http://atelier.test/')
        self.page.add_script_tag(path=ROOT / 'gui/audio-studio-entry.js')
        with self.page.expect_request('**/static/audio-studio.js'):
            self.page.evaluate("""() => {
                window.calls = [];
                window.ready = Promise.all([
                    AtelierAudioStudio.open(), AtelierAudioStudio.openClip('fixture'),
                ]);
            }""")
        self.page.evaluate('window.ready')
        self.page.evaluate('AtelierAudioStudio.open()')
        self.assertEqual(self.page.evaluate('calls'), ['fixture', 'open'])
        self.assertEqual(len(requests), 1)

    def open_mod_tools(self):
        self.page.evaluate('''() => {
            window.requests = [];
            window.atelierFetch = async (path, { body }) => {
                const action = body.get('action');
                const source = body.get('source').name;
                const options = JSON.parse(body.get('options'));
                requests.push({ action, source, options });
                if (action === 'compare' && window.deferCompare) {
                    await new Promise(resolve => { window.completeCompare = resolve; });
                }
                const result = action === 'compare'
                    ? { entries: [{ key: source, event: source + ' clip' }] }
                    : {};
                return { ok: true, json: async () => ({ ok: true, result }) };
            };
        }''')
        self.page.add_script_tag(path=ROOT / 'gui/audio-mod-tools.js')
        self.page.evaluate('() => AtelierAudioTools.open()')

    def choose_mod_file(self, filename):
        self.page.get_by_label('Audio mod or container files').set_input_files({
            'name': filename, 'mimeType': 'application/octet-stream', 'buffer': b'fixture',
        })

    def test_mod_picker_change_invalidates_inspect_results_before_extraction(self):
        self.open_mod_tools()
        inspect = self.page.get_by_role('button', name='Inspect mod')
        choices = self.page.get_by_label('Changed clips')
        extract = self.page.get_by_role('button', name='Extract selected or all')
        self.choose_mod_file('first.pak')
        inspect.click()
        choices.select_option('first.pak')
        old_extract = extract.element_handle()

        self.choose_mod_file('second.pak')
        expect(extract).to_have_count(0, timeout=1000)
        old_extract.evaluate('button => button.click()')
        self.assertEqual(len(self.page.evaluate('requests')), 1)
        inspect.click()
        choices.select_option('second.pak')
        self.page.get_by_role('button', name='Listen to selected clip').click()
        self.assertEqual(self.page.evaluate('requests.at(-1)'), {
            'action': 'extract', 'source': 'second.pak',
            'options': {'keys': ['second.pak'], 'preview': True, 'language': 'English(US)'},
        })
        choices.select_option('second.pak')
        extract.click()
        self.assertEqual(self.page.evaluate('requests.at(-1)'), {
            'action': 'extract', 'source': 'second.pak',
            'options': {'keys': ['second.pak'], 'language': 'English(US)'},
        })

    def test_pending_inspect_cannot_restore_results_for_a_replaced_file(self):
        self.open_mod_tools()
        self.page.evaluate('() => { window.deferCompare = true; }')
        self.choose_mod_file('first.pak')
        inspect = self.page.get_by_role('button', name='Inspect mod')
        inspect.click()
        self.page.wait_for_function('!!window.completeCompare')
        self.choose_mod_file('second.pak')
        self.page.evaluate('() => window.completeCompare()')
        expect(inspect).to_be_enabled()
        expect(self.page.get_by_label('Changed clips')).to_have_count(0, timeout=1000)

    def test_waveform_refreshes_when_palette_changes_without_changing_mode(self):
        self.page.evaluate('''() => {
            document.documentElement.dataset.theme = 'dark';
            window.changePalette = colour => {
                document.documentElement.style.setProperty('--bg', colour);
                window.dispatchEvent(new Event('atelier:inks'));
            };
            changePalette('#112233');
            window.atelierProject = () => 'Project';
            window.atelierFetch = async path => {
                const result = path.startsWith('/api/audio/clip?')
                    ? {ok: true, kind: 'stream', game_rel: 'Audio/Fixture', original_wave: {duration: 2, peaks: [1]}}
                    : {ok: true, catalogue_id: 'fixture', banks: [], streams: [], labels: 0};
                return {ok: true, json: async () => result};
            };
            window.waveformPixel = () => {
                const ctx = document.getElementById('as-wave-canvas')?.getContext('2d');
                return ctx && Array.from(ctx.getImageData(1, 1, 1, 1).data);
            };
        }''')
        self.page.add_script_tag(path=ROOT / 'gui/audio-studio-entry.js')
        self.page.add_script_tag(path=ROOT / 'gui/viewer-rail.js')
        self.page.add_script_tag(path=ROOT / 'gui/audio-studio.js')
        self.page.evaluate("AtelierAudioStudio.openClip('Audio/Fixture')")
        self.page.wait_for_function('waveformPixel()?.join() === "17,34,51,255"')
        self.page.evaluate("changePalette('#334455')")
        self.page.wait_for_function('waveformPixel()?.join() === "51,68,85,255"', timeout=1000)

        self.page.evaluate("AtelierAudioStudio.close(); changePalette('#556677')")
        self.page.evaluate("AtelierAudioStudio.openClip('Audio/Fixture')")
        self.page.wait_for_function('waveformPixel()?.join() === "85,102,119,255"', timeout=1000)

    def open_sheet_studio(self, delay_initial_sheet=False):
        self.page.evaluate('''delay => {
            window.catalogue = 'first';
            window.sheetRequests = [];
            window.atelierProject = () => 'Project';
            window.atelierFetch = async path => {
                const revision = catalogue;
                const result = { ok: true, catalogue_id: revision };
                if (path === '/api/audio/labels/sheet') Object.assign(result, { cached: true, labels: 1 });
                if (path === '/api/audio/catalog') Object.assign(result, { banks: [], streams: [], tools: {} });
                if (path === '/api/audio/labels/clips') {
                    sheetRequests.push(revision);
                    if (delay && revision === 'first') {
                        await new Promise(resolve => { window.completeSheet = resolve; });
                    }
                    Object.assign(result, {
                        has_labels: true,
                        skipped_banks: 0,
                        clips: [{ game_rel: 'Audio/Streams/' + revision, media_id: '42',
                                  label: revision + ' sheet clip', label_source: 'sheet' }],
                    });
                }
                return { ok: true, json: async () => result };
            };
        }''', delay_initial_sheet)
        self.page.add_script_tag(path=ROOT / 'gui/audio-studio-entry.js')
        self.page.add_script_tag(path=ROOT / 'gui/viewer-rail.js')
        self.page.add_script_tag(path=ROOT / 'gui/audio-studio.js')
        self.page.evaluate('() => AtelierAudioStudio.open()')
        self.page.locator('#as-browse-filters summary').click()
        self.page.get_by_role('button', name='Sheet labels', exact=True).click()

    def reopen_sheet_studio(self, catalogue):
        self.page.evaluate('''revision => {
            AtelierAudioStudio.close();
            catalogue = revision;
            return AtelierAudioStudio.open();
        }''', catalogue)

    def test_sheet_results_are_reused_only_for_the_same_catalogue(self):
        self.open_sheet_studio()
        first = self.page.get_by_text('first sheet clip', exact=True)
        expect(first).to_be_visible()
        self.reopen_sheet_studio('first')
        expect(first).to_be_visible()
        self.assertEqual(self.page.evaluate('sheetRequests'), ['first'])

        self.reopen_sheet_studio('second')
        expect(self.page.get_by_text('second sheet clip', exact=True)).to_be_visible(timeout=1000)
        expect(first).to_have_count(0)
        self.assertEqual(self.page.evaluate('sheetRequests'), ['first', 'second'])

    def test_pending_sheet_result_cannot_return_after_catalogue_changes(self):
        self.open_sheet_studio(delay_initial_sheet=True)
        self.page.wait_for_function('!!window.completeSheet')
        self.reopen_sheet_studio('second')
        second = self.page.get_by_text('second sheet clip', exact=True)
        expect(second).to_be_visible(timeout=1000)
        self.page.evaluate('() => window.completeSheet()')
        expect(second).to_be_visible()
        expect(self.page.get_by_text('first sheet clip', exact=True)).to_have_count(0)


if __name__ == "__main__":
    unittest.main()
