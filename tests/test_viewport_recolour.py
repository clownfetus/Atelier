# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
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
          const state = window.fixture = {reads:[], previews:[], writes:[], detected:[], samples:[], checks:[],
                                         previewReview:'a'.repeat(64), version:0};
          const api = {
            rebuild:() => {
              const section = state.closed ? null : editor.section('Body', info);
              document.querySelector('main').replaceChildren(...(section ? [section] : []));
            },
            modelScope:() => state.version,
            sourceReady:(_name, texture) => state.ready === texture,
            materials:() => [], retint() {}, note() {}, applied() {},
            confirmImpact:async () => {state.impacts = (state.impacts || 0) + 1; return true;},
            loader:{loadAsync:async () => ({dispose() {}})},
            async fetch(path, options = {}) {
              if (path.includes('?')) return new Promise(done => state.reads.push(body => done(json(body))));
              if (path.endsWith('/detect')) {
                state.checks.push(JSON.parse(options.body).game_rel);
                if (state.holdDetect) return new Promise(done => state.releaseDetect = colours => done(json({ok:true,colours})));
                if (state.failedDetect) return json({ok:false,error:'The original texture could not be read.'});
                return json({ok:true, colours:state.detected});
              }
              if (path.endsWith('/sample')) return new Promise(done => state.samples.push(colour => done(json({ok:true,colour}))));
              const recipe = JSON.parse(options.body);
              if (path.endsWith('/preview')) {
                state.previews.push(recipe);
                if (state.holdPreview) await new Promise(done => state.releasePreview = done);
                const review = state.previewReview;
                return {ok:true, blob:async () => new Blob(),
                  headers:{get:name => name === 'X-Atelier-Recolour' ? review : null}};
              }
              state.writes.push(recipe);
              if (state.holdSave) return new Promise(done => state.releaseSave = body => done(json(body)));
              return json({ok:true});
            },
          };
          const editor = state.editor = createViewportRecolour(api);
          state.selectTexture = texture => { info.texture_roles.basecolor = texture; state.closed = false; api.rebuild(); };
          state.readyTexture = warm => {
            state.ready = info.texture_roles.basecolor;
            editor.sourceLoaded('Body', state.ready, warm);
          };
          state.redraw = api.rebuild;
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
        self.page.get_by_role('tab', name='Whole texture').click()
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
        expect(page.get_by_role('status').get_by_text('Applied to project', exact=True)).to_be_visible()
        expected = [] if reduced or mode == 'off' else [mode]
        if expected:
            page.wait_for_function('fixture.animationStarts.length === 1')
        expect(page.locator('[data-worklight]')).to_have_count(0)
        page.get_by_role('tab', name='Colour regions').click()
        expect(page.get_by_text('Applied to project', exact=True)).to_be_visible()
        self.assertEqual(page.evaluate('fixture.animationStarts'), expected)

    def test_regions_default_and_detection_is_read_only_after_real_diffuse(self):
        page = self.page
        self.load()
        expect(self.regions).to_have_attribute('aria-selected', 'true')
        page.wait_for_timeout(100)
        self.assertEqual(page.evaluate('fixture.checks'), [])
        page.evaluate("fixture.detected=['#FF0000','#ff0000','#bad']")
        page.evaluate('fixture.readyTexture(false)')
        expect(page.locator('.vp-recolour-target')).to_have_value('#ff0000')
        page.evaluate('fixture.redraw();fixture.readyTexture(false)')
        expect(self.apply).to_be_disabled()
        self.assertEqual(page.evaluate('fixture.checks'), ['Fixture/T_Body_D'])
        self.assertEqual(page.evaluate('[fixture.previews,fixture.writes,fixture.editor.pending()]'), [[],[],False])

    def test_single_diffuse_warms_without_selection_and_does_not_run_twice(self):
        page = self.page
        page.evaluate('fixture.closed=true; fixture.editor.discard(); fixture.reads.length=0; fixture.redraw()')
        page.evaluate("fixture.detected=['#00FF00']; fixture.readyTexture(true)")
        page.wait_for_function('fixture.checks.length === 1')
        expect(page.locator('.vp-recolour')).to_have_count(0)
        page.evaluate("fixture.selectTexture('Fixture/T_Body_D')")
        self.load()
        expect(page.locator('.vp-recolour-target')).to_have_value('#00ff00')
        self.assertEqual(page.evaluate('fixture.checks'), ['Fixture/T_Body_D'])

    def test_stale_detection_ignored_and_manual_still_works_without_map(self):
        page = self.page
        self.load()
        page.evaluate('fixture.holdDetect=true;fixture.readyTexture(false)')
        page.wait_for_function('fixture.checks.length === 1')
        page.evaluate("fixture.selectTexture('Fixture/Other_D'); fixture.releaseDetect(['#FF0000'])")
        self.load()
        page.evaluate('fixture.holdDetect=false')
        expect(page.locator('.vp-recolour-target')).to_have_count(0)
        self.detect(['#44FF00'])
        expect(page.locator('.vp-recolour-target')).to_have_value('#44ff00')
        expect(self.apply).to_be_disabled()

    def test_whole_texture_choice_survives_rebuild_and_saved_whole_edit_opens_whole(self):
        page = self.page
        self.load({'colour':'#448899', 'mode':'color', 'strength':1})
        whole = page.get_by_role('tab', name='Whole texture')
        expect(whole).to_have_attribute('aria-selected', 'true')
        page.evaluate('fixture.readyTexture(false)')
        page.wait_for_timeout(100)
        self.assertEqual(page.evaluate('fixture.checks'), [])
        self.regions.click()
        page.wait_for_function('fixture.checks.length === 1')
        whole.click()
        page.evaluate('fixture.redraw()')
        expect(whole).to_have_attribute('aria-selected', 'true')

    def test_native_id_reads_only_verified_used_indices_and_exposes_shader_controls(self):
        page = self.page
        page.evaluate('''async () => {
          const {createNativeRegions} = await import('/viewport-native-regions.js');
          const info = {dyeable:true, game_rel:'Materials/MI_Body', textures:{
            BaseColor:'Fixtures/Body_D', DyeingTexture:'Fixtures/Body_ColorID'}, colors:[
              {name:'Region 0 - ColorA'}, {name:'Region 1 - ColorA'},
              {name:'Region 3 - ColorA'}, {name:'Region 7 - ColorA'}, {name:'Region 3 - ColorB'}]};
          const state = fixture.id = {ready:false, version:1, reads:[], changes:[], writes:[], mask:info.textures.DyeingTexture};
          const editor = createNativeRegions({
            scope:()=>state.version, sourceReady:()=>state.ready, selected:()=>true, rebuild:()=>state.render(),
            async fetch(path, options={}) {
              state.reads.push([path, options.method || 'GET']);
              return {ok:true,json:async () => ({dyeable:true, mask:state.mask, diffuse:'Fixtures/Body_D',
                used:{'0':10,'1':0,'3':12,'7':17}})};
            },
          });
          state.dyeOff = off => { info.dye_off = off; state.render(); };
          state.render = () => {
            const render = editor.section('Body', info, (colour, label) => {
              const field = document.createElement('input'); field.type='color';
              field.setAttribute('aria-label',label);
              field.oninput = () => state.changes.push([colour.name, field.value]);
              return field;
            });
            document.querySelector('main').replaceChildren(render.node);
            editor.sourceLoaded('Body', info);
          };
          state.render();
        }''')
        expect(page.get_by_text('Waiting for the native Colour ID preview.')).to_be_visible()
        self.assertEqual(page.evaluate('fixture.id.reads'), [])
        page.evaluate('fixture.id.ready=true; fixture.id.render()')
        expect(page.get_by_label('Region 3 colour')).to_be_visible()
        expect(page.get_by_label('Region 7 colour')).to_be_visible()
        expect(page.get_by_label('Region 0 colour')).to_have_count(0)
        expect(page.get_by_label('Region 1 colour')).to_have_count(0)
        self.assertEqual(page.evaluate('fixture.id.reads'), [['/api/dye_info?game_rel=Materials%2FMI_Body','GET']])
        self.assertEqual(page.evaluate('fixture.id.changes'), [])
        page.get_by_label('Region 3 colour').fill('#8844ff')
        self.assertEqual(page.evaluate('fixture.id.changes'), [['Region 3 - ColorA','#8844ff']])
        self.assertEqual(page.evaluate('fixture.id.writes'), [])
        page.evaluate("fixture.id.dyeOff(true)")
        expect(page.get_by_text('Dyeing is off.', exact=False)).to_be_visible()
        expect(page.get_by_label('Region 3 colour')).to_have_count(0)
        expect(page.locator('[data-colour-regions-target]')).to_have_count(0)
        page.evaluate("fixture.id.version++;fixture.id.render()")
        page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
        self.assertEqual(len(page.evaluate('fixture.id.reads')), 1)
        page.evaluate("fixture.id.dyeOff(false)")
        expect(page.get_by_label('Region 3 colour')).to_be_visible()
        page.evaluate("fixture.id.version++;fixture.id.mask='Fixtures/Other_ColorID';fixture.id.render()")
        expect(page.get_by_text('The Colour ID map could not be verified.')).to_be_visible()
        expect(page.get_by_label('Region 3 colour')).to_have_count(0)
        expect(page.locator('[data-colour-regions-target]')).to_have_count(0)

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
        expect(page.get_by_text('Applied to project', exact=True)).to_have_count(0)
        page.evaluate('fixture.releaseSave({ok:false,error:"Write failed"})')
        expect(page.get_by_text('Write failed', exact=True)).to_be_visible()
        expect(self.apply).to_be_enabled()
        expect(page.get_by_role('status').get_by_text('Failed', exact=True)).to_be_visible()
        page.get_by_role('button', name='Cancel preview').click()
        expect(page.get_by_text('Preview only', exact=True)).to_have_count(0)
        expect(page.locator('[data-worklight]')).to_have_count(0)
        expect(page.get_by_text('Applied to project', exact=True)).to_have_count(0)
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

    def test_status_tracks_the_exact_preview_and_undo_restores_one_gesture(self):
        page = self.page
        self.load()
        state = page.locator('.vp-recolour-preview')
        expect(state).to_have_text('Original texture')
        self.draft()
        page.evaluate("fixture.holdPreview = true")
        slider = page.get_by_role('slider', name='Strength', exact=True)
        slider.evaluate("""node => {
          for (const value of [85, 65, 42]) {
            node.value = value;
            node.dispatchEvent(new Event('input', {bubbles: true}));
          }
          node.dispatchEvent(new Event('change', {bubbles: true}));
        }""")
        expect(state).to_have_text('Unsaved')
        expect(page.get_by_text('42%', exact=True)).to_be_visible()
        page.wait_for_function('typeof fixture.releasePreview === "function"')
        page.evaluate('fixture.holdPreview = false; fixture.releasePreview()')
        expect(state).to_have_text('Preview only')
        page.get_by_role('button', name='Undo', exact=True).click()
        expect(slider).to_have_value('100')
        expect(page.get_by_label('Target colour', exact=True)).to_have_value('#558811')
        expect(state).to_have_text('Preview only')
        self.assertEqual(page.evaluate('fixture.previews.at(-1).strength'), 1)
        self.assertEqual(page.evaluate('fixture.writes.length'), 0)
        expect(page.locator('[data-worklight]')).to_have_count(0)

    def test_missing_preview_identity_keeps_the_draft_until_a_verified_retry(self):
        self.load()
        page = self.page
        page.evaluate("fixture.previewReview = null")
        page.get_by_role('tab', name='Whole texture').click()
        page.get_by_label('Target colour', exact=True).fill('#558811')
        status = page.locator('.vp-recolour-status')
        expect(status).to_have_text('The preview could not be verified. Try again.')
        for missing in (None, '', ' ', 'truncated'):
            page.evaluate('value => fixture.previewReview = value', missing)
            self.apply.click()
            expect(status).to_have_text('Preview the current texture again before applying this recolour.')
            self.assertEqual(page.evaluate('fixture.writes'), [])
            self.assertTrue(page.evaluate('fixture.editor.pending() && !fixture.impacts'))
            expect(page.get_by_text('Preview only', exact=True)).to_have_count(0)
        page.evaluate("fixture.previewReview = 'b'.repeat(64)")
        self.apply.click()
        page.wait_for_function('fixture.writes.length === 1')
        write = page.evaluate('fixture.writes[0]')
        self.assertEqual((write['review'], write['colour']), ('b'*64, '#558811'))
        self.assertFalse(write['replace'])
        self.assertEqual(page.evaluate('fixture.impacts'), 1)

    def test_invalid_replacement_identity_cannot_prompt_or_submit_a_replacement(self):
        self.load()
        page = self.page
        page.evaluate("""() => {
            fixture.holdSave = true;
            fixture.confirms = 0;
            window.AtelierDialog = {confirm:async () => {fixture.confirms++; return true;}};
        }""")
        self.draft()
        for i, invalid in enumerate((None, '', '   ', 'short', 1), 1):
            self.apply.click()
            page.wait_for_function('n => fixture.writes.length === n', arg=i)
            page.evaluate("value => fixture.releaseSave({needs_replace:true, review:value})", invalid)
            expect(page.locator('.vp-recolour-status')).to_have_text('The texture changed. Review the replacement again.')
            self.assertEqual(page.evaluate('fixture.confirms'), 0)
            self.assertEqual(len(page.evaluate('fixture.writes')), i)
            self.assertTrue(page.evaluate('fixture.writes.every(w => !w.replace) && fixture.editor.pending()'))

    def test_verified_preview_and_replacement_each_use_their_own_review(self):
        self.load()
        self.page.evaluate("""() => {
            fixture.previewReview = 'a'.repeat(64);
            fixture.holdSave = true;
            window.AtelierDialog = {confirm:async () => true};
        }""")
        self.draft()
        self.apply.click()
        self.page.wait_for_function('fixture.writes.length === 1')
        self.assertEqual(self.page.evaluate('fixture.writes[0].review'), 'a'*64)
        self.page.evaluate("""() => {
            fixture.holdSave = false;
            fixture.releaseSave({ok:false, needs_replace:true, review:'b'.repeat(64)});
        }""")
        self.page.wait_for_function('fixture.writes.length === 2')
        self.assertEqual(self.page.evaluate('fixture.writes[1].review'), 'b'*64)
        self.assertTrue(self.page.evaluate('fixture.writes[1].replace'))

    def test_stale_recolour_refreshes_preview_without_resubmitting(self):
        self.load()
        self.page.evaluate("fixture.previewReview = 'c'.repeat(64); fixture.holdSave = true")
        self.draft()
        self.apply.click()
        self.page.wait_for_function('fixture.writes.length === 1')
        self.page.evaluate("""() => {
            fixture.holdSave = false;
            fixture.previewReview = 'd'.repeat(64);
            fixture.releaseSave({ok:false, stale:true, error:'The original texture changed.'});
        }""")
        self.page.wait_for_function('fixture.previews.length === 2', timeout=4000)
        expect(self.page.get_by_text('The original texture changed.', exact=False).first).to_be_visible()
        self.assertEqual(self.page.evaluate('fixture.writes.length'), 1)
        self.apply.click()
        self.page.wait_for_function('fixture.writes.length === 2')
        self.assertEqual(self.page.evaluate('fixture.writes[1].review'), 'd'*64)

    def test_new_draft_in_same_panel_survives_in_flight_save(self):
        page = self.page
        self.load()
        self.draft()
        page.evaluate('fixture.holdSave = true')
        self.apply.click()
        page.wait_for_function('typeof fixture.releaseSave === "function"')
        state = page.locator('.vp-recolour-preview')
        expect(state).to_have_text('Saving recolour…')
        page.get_by_label('Target colour', exact=True).fill('#112255')
        expect(state).to_have_text('Unsaved')
        expect(page.get_by_role('button', name='Undo', exact=True)).to_be_disabled()
        page.evaluate('fixture.releaseSave({ok:true})')
        expect(page.get_by_label('Target colour', exact=True)).to_have_value('#112255')
        expect(self.apply).to_be_enabled()
        expect(page.get_by_text('Applied to project', exact=True)).to_have_count(0)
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

    def test_tone_curve_without_any_detected_colours_previews_and_applies(self):
        self.load()
        self.page.locator('.vp-recolour-curve > summary').click()
        self.page.get_by_role('button', name='Lighter').click()
        expect(self.apply).to_be_enabled(timeout=900)
        expect(self.page.locator('.vp-recolour-preview')).to_have_text('Preview only')
        self.apply.click()
        recipe = self.page.evaluate('fixture.writes[0]')
        self.assertEqual(recipe['strength'], 0)
        self.assertEqual(recipe['curve'], [[0, 0], [.5, .65], [1, 1]])
        self.assertNotIn('regions', recipe)

    def test_mode_change_pauses_the_exact_draft_and_its_undo_history(self):
        page = self.page
        self.load()
        self.draft()
        page.get_by_role('slider', name='Strength', exact=True).fill('42')
        expect(page.locator('.vp-recolour-preview')).to_have_text('Preview only')
        self.regions.click()
        expect(self.apply).to_be_disabled()
        self.assertEqual(page.evaluate('fixture.editor.draftStatus()'), 'paused')
        self.assertIsNone(page.evaluate('fixture.editor.previewing()'))
        expect(self.regions).to_be_focused()
        self.detect(['#FF5500'])
        page.locator('.vp-recolour-target').fill('#118822')
        whole = page.get_by_role('tab', name='Whole texture')
        whole.click()
        expect(whole).to_be_focused()
        expect(page.get_by_label('Target colour', exact=True)).to_have_value('#558811')
        expect(page.get_by_role('slider', name='Strength', exact=True)).to_have_value('42')
        page.get_by_role('button', name='Undo', exact=True).click()
        expect(page.get_by_role('slider', name='Strength', exact=True)).to_have_value('100')
        self.regions.click()
        expect(page.locator('.vp-recolour-target')).to_have_value('#118822')
        self.assertEqual(page.evaluate('fixture.writes'), [])
        self.apply.click()
        expect(page.locator('.vp-recolour-preview')).to_have_text('Applied to project')
        self.assertEqual(page.evaluate('fixture.writes[0].regions[0].colour'), '#118822')
        whole.click()
        expect(self.apply).to_be_disabled()

    def test_a_paused_preview_cannot_cross_texture_or_project_boundaries(self):
        self.load()
        self.draft()
        self.regions.click()
        self.page.evaluate("fixture.selectTexture('Fixture/Other')")
        self.load()
        self.page.get_by_role('tab', name='Whole texture').click()
        expect(self.apply).to_be_disabled()
        self.assertEqual(self.page.evaluate('fixture.editor.draftStatus()'), '')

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
        expect(self.page.get_by_text('Applied to project', exact=True)).to_be_visible()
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
        self.assertFalse(saved.pop('replace'))
        self.assertEqual(saved.pop('review'), 'a'*64)
        self.assertEqual(saved, self.page.evaluate('fixture.previews.at(-1)'))


if __name__ == "__main__":
    unittest.main()
