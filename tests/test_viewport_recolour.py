"""Exercise Colour regions against delayed state, sampling and preview responses in Chromium."""
from pathlib import Path
import unittest

from playwright.sync_api import expect, sync_playwright


GUI = Path(__file__).resolve().parents[1] / 'gui'
HTML = '''<link rel="stylesheet" href="/viewport.css"><script src="/preferences.js"></script><main></main>
<script type="importmap">{"imports":{"three":"/vendor/three/three.module.min.js"}}</script>'''


class ColourRegionsBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = page = self.browser.new_page()
        self.addCleanup(page.close)
        self.errors = []
        page.on('pageerror', lambda error: self.errors.append(str(error)))
        page.route('http://atelier.test/', lambda route: route.fulfill(body=HTML, content_type='text/html'))
        page.route('http://atelier.test/**/*.js', lambda route: route.fulfill(
            path=GUI / route.request.url.removeprefix('http://atelier.test/'), content_type='text/javascript'))
        page.route('http://atelier.test/viewport.css', lambda route: route.fulfill(path=GUI / 'viewport.css', content_type='text/css'))
        page.goto('http://atelier.test/')
        page.evaluate("""async () => {
          const {createViewportRecolour} = await import('/viewport-recolour.js');
          const info = {texture_roles:{basecolor:'Fixture/T_Body_D'}};
          const json = body => ({ok:true, json:async () => body});
          const state = window.fixture = {reads:[], previews:[], writes:[], detected:[], samples:[]};
          const api = {
            rebuild:() => document.querySelector('main').replaceChildren(editor.section('Body', info)),
            materials:() => [], retint() {}, note() {}, applied() {},
            loader:{loadAsync:async () => ({dispose() {}})},
            async fetch(path, options = {}) {
              if (path.includes('?')) return new Promise(done => state.reads.push(body => done(json(body))));
              if (path.endsWith('/detect')) return json({ok:true, colours:state.detected});
              if (path.endsWith('/sample')) return new Promise(done => state.samples.push(colour => done(json({ok:true,colour}))));
              const recipe = JSON.parse(options.body);
              if (path.endsWith('/preview')) {
                state.previews.push(recipe);
                if (state.holdPreview) await new Promise(done => state.releasePreview = done);
                return {ok:true, blob:async () => new Blob()};
              }
              state.writes.push(recipe);
              if (state.holdSave) return new Promise(done => state.releaseSave = body => done(json(body)));
              return json({ok:true});
            },
          };
          const editor = state.editor = createViewportRecolour(api);
          state.selectTexture = texture => { info.texture_roles.basecolor = texture; api.rebuild(); };
          api.rebuild();
        }""")
        self.regions = page.get_by_role('tab', name='Colour regions')
        self.apply = page.get_by_role('button', name='Apply recolour')

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def load(self, recipe=None):
        self.page.evaluate('recipe => fixture.reads.shift()({ok:true, recipe})', recipe)

    def detect(self, colours):
        self.page.evaluate('colours => fixture.detected = colours', colours)
        self.page.get_by_role('button', name='Detect colours').click()

    def start_sample(self):
        self.page.get_by_role('button', name='Pick from model').click()
        self.page.evaluate("() => {fixture.editor.handlePick({materialName:'Body', u:0.5, v:0.5});}")

    def draft(self):
        self.page.get_by_label('Target colour', exact=True).fill('#558811')
        expect(self.page.get_by_text('Preview only', exact=True)).to_be_visible()

    def expect_save(self, mode, reduced=False):
        page = self.page
        self.load()
        page.emulate_media(reduced_motion='reduce' if reduced else 'no-preference')
        page.evaluate("""mode => {
          const root = document.documentElement;
          window.dispatchEvent(new StorageEvent('storage', {key:'atelier.motion', newValue:mode}));
          fixture.animationStarts = [];
          document.addEventListener('animationstart', e => {
            if (e.animationName === 'vp-worklight-fade') fixture.animationStarts.push(e.target.dataset.worklight);
          });
        }""", mode)
        self.draft()
        expect(page.locator('[data-worklight]')).to_have_count(0)
        self.apply.click()
        page.wait_for_function('fixture.reads.length === 1')
        expect(page.get_by_text('Saved to mod', exact=True)).to_have_count(0)
        self.load({'colour':'#558811', 'mode':'color', 'strength':1})
        expect(page.get_by_role('status').get_by_text('Saved to mod', exact=True)).to_be_visible()
        expected = [] if reduced or mode == 'off' else [mode]
        if expected:
            page.wait_for_function('fixture.animationStarts.length === 1')
        expect(page.locator('[data-worklight]')).to_have_count(0)
        page.get_by_role('tab', name='Colour regions').click()
        expect(page.get_by_text('Saved to mod', exact=True)).to_be_visible()
        self.assertEqual(page.evaluate('fixture.animationStarts'), expected)

    def test_confirmed_save_pulses_once_in_full_mode(self):
        self.expect_save('full')

    def test_calm_save_uses_quiet_pulse(self):
        self.expect_save('calm')

    def test_motion_off_keeps_saved_text_and_outline_only(self):
        self.expect_save('off')

    def test_os_reduced_motion_overrides_full(self):
        self.expect_save('full', reduced=True)

    def test_cancelled_or_failed_save_never_shows_success(self):
        page = self.page
        self.load()
        self.draft()
        page.evaluate('fixture.holdSave = true')
        self.apply.click()
        page.wait_for_function('typeof fixture.releaseSave === "function"')
        expect(page.get_by_text('Saved to mod', exact=True)).to_have_count(0)
        page.evaluate('fixture.releaseSave({ok:false,error:"Write failed"})')
        expect(page.get_by_text('Write failed', exact=True)).to_be_visible()
        expect(self.apply).to_be_enabled()
        expect(page.get_by_text('Preview only', exact=True)).to_be_visible()
        page.get_by_role('button', name='Cancel preview').click()
        expect(page.get_by_text('Preview only', exact=True)).to_have_count(0)
        expect(page.locator('[data-worklight]')).to_have_count(0)
        expect(page.get_by_text('Saved to mod', exact=True)).to_have_count(0)
        self.load()

    def test_late_save_on_other_texture_does_not_pulse_or_clear_new_draft(self):
        page = self.page
        self.load()
        self.draft()
        page.evaluate('fixture.holdSave = true')
        self.apply.click()
        page.wait_for_function('typeof fixture.releaseSave === "function"')
        page.evaluate('fixture.selectTexture("Fixture/Other")')
        self.load()
        self.draft()
        page.evaluate('fixture.releaseSave({ok:true})')
        expect(page.get_by_text('Preview only', exact=True)).to_be_visible()
        expect(self.apply).to_be_enabled()
        expect(page.locator('[data-worklight]')).to_have_count(0)

    def test_new_draft_in_same_panel_survives_in_flight_save(self):
        page = self.page
        self.load()
        self.draft()
        page.evaluate('fixture.holdSave = true')
        self.apply.click()
        page.wait_for_function('typeof fixture.releaseSave === "function"')
        page.get_by_label('Target colour', exact=True).fill('#112255')
        page.evaluate('fixture.releaseSave({ok:true})')
        page.wait_for_function('fixture.reads.length === 1')
        self.load({'colour':'#558811', 'mode':'color', 'strength':1})
        expect(page.get_by_label('Target colour', exact=True)).to_have_value('#112255')
        expect(self.apply).to_be_enabled()
        expect(page.get_by_text('Saved to mod', exact=True)).to_have_count(0)
        expect(page.locator('[data-worklight]')).to_have_count(0)

    def test_early_tab_selection_preserves_saved_regions_and_their_settings(self):
        saved = {'source':'#FF0000', 'colour':'#223388', 'mode':'overlay', 'strength':.43, 'tolerance':.72}
        self.regions.click()
        self.assertEqual(self.page.evaluate('fixture.reads.length'), 1)
        expect(self.page.get_by_role('button', name='Detect colours')).to_have_count(0)
        self.load({'regions':[saved]})
        expect(self.page.locator('.vp-recolour-target')).to_have_value('#223388')
        self.detect(['#00FF00'])
        self.page.locator('.vp-recolour-target').nth(1).fill('#441133')
        self.apply.click()
        regions = self.page.evaluate('fixture.writes[0].regions')
        self.assertEqual(regions[0], saved)
        self.assertEqual(regions[1]['colour'], '#441133')

    def test_late_sample_does_not_switch_tabs_or_modify_a_whole_texture_draft(self):
        self.load()
        self.regions.click()
        self.start_sample()
        self.page.get_by_role('tab', name='Whole texture').click()
        self.assertTrue(self.page.get_by_text('Target colour', exact=True).is_visible())
        self.assertTrue(self.apply.is_disabled())
        self.page.get_by_label('Target colour', exact=True).fill('#558811')
        self.page.evaluate("() => fixture.samples.shift()('#FF0000')")
        expect(self.page.get_by_role('tab', name='Whole texture')).to_have_attribute('aria-selected', 'true')
        self.apply.click()
        saved = self.page.evaluate('fixture.writes[0]')
        self.assertEqual(saved['colour'], '#558811')
        self.assertNotIn('regions', saved)

    def test_typing_or_reselecting_the_tab_cancels_pending_samples(self):
        self.load()
        self.regions.click()
        self.detect(['#440000'])
        for cancel in ('type', 'reselect'):
            with self.subTest(cancel=cancel):
                self.start_sample()
                if cancel == 'type':
                    self.page.get_by_label('Region 1 hex colour').fill('#112233')
                else:
                    self.regions.click()
                self.page.evaluate("() => fixture.samples.shift()('#FF5500')")
                expect(self.page.locator('.vp-recolour-region')).to_have_count(1)
                self.assertFalse(self.page.evaluate('fixture.editor.picking()'))

    def test_switching_textures_with_the_same_material_name_rejects_old_work(self):
        self.load()
        self.regions.click()
        self.detect(['#FF0000'])
        self.page.evaluate('fixture.holdPreview = true')
        self.page.locator('.vp-recolour-target').fill('#123456')
        self.page.wait_for_function('typeof fixture.releasePreview === "function"')
        self.start_sample()
        self.page.evaluate("() => fixture.selectTexture('Fixture/Other_D')")
        self.page.evaluate("() => fixture.samples.shift()('#FF5500')")
        self.assertEqual(self.page.evaluate('fixture.reads.length'), 1)
        self.page.evaluate("() => fixture.reads.shift()({ok:false,error:'Could not read this texture.'})")
        expect(self.page.get_by_role('button', name='Retry')).to_be_visible()
        self.page.evaluate('() => fixture.releasePreview()')
        self.page.get_by_role('button', name='Retry').click()
        self.load()
        self.regions.click()
        expect(self.page.locator('.vp-recolour-region')).to_have_count(0)
        expect(self.apply).to_be_disabled()

    def test_untouched_detected_swatches_do_not_change_the_preview_or_saved_pixels(self):
        self.load()
        self.regions.click()
        self.detect(['#FF0000', '#FF5500'])
        expect(self.apply).to_be_disabled()
        self.page.locator('.vp-recolour-target').first.fill('#0000FF')
        self.page.wait_for_function('fixture.previews.length === 1')
        preview = self.page.evaluate('fixture.previews[0].regions')
        self.assertEqual([row['source'] for row in preview], ['#FF0000'])
        self.apply.click()
        self.assertEqual(self.page.evaluate('fixture.writes[0].regions'), preview)

    def test_tone_curve_with_only_candidates_remains_an_editable_curve_only_recipe(self):
        self.load()
        self.regions.click()
        self.detect(['#FF5500'])
        self.page.locator('.vp-recolour-curve > summary').click()
        self.page.get_by_role('button', name='Lighter').click()
        self.page.wait_for_function('fixture.previews.length === 1')
        self.apply.click()
        saved = self.page.evaluate('fixture.writes[0]')
        self.assertEqual(saved['strength'], 0)
        self.assertNotIn('regions', saved)
        self.load(saved)
        self.detect(['#FF5500'])
        self.page.locator('.vp-recolour-target').fill('#118822')
        self.apply.click()
        updated = self.page.evaluate('fixture.writes[1]')
        self.assertEqual(updated['regions'][0]['strength'], 1)
        self.assertEqual(updated['curve'], saved['curve'])

    def test_adding_a_candidate_after_preview_preserves_the_recipe_sent_to_apply(self):
        self.load()
        self.regions.click()
        self.detect(['#FF0000'])
        self.page.locator('.vp-recolour-target').fill('#0000FF')
        self.page.wait_for_function('fixture.previews.length === 1')
        self.start_sample()
        self.page.evaluate("() => fixture.samples.shift()('#FF5500')")
        self.detect(['#DD2200'])
        expect(self.page.locator('.vp-recolour-target')).to_have_count(3)
        self.apply.click()
        saved = self.page.evaluate('fixture.writes[0]')
        saved.pop('replace')
        self.assertEqual(saved, self.page.evaluate('fixture.previews.at(-1)'))


if __name__ == "__main__":
    unittest.main()
