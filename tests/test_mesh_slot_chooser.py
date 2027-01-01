# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Chromium interaction checks for the real mesh-fit material slot controls."""

import os
from pathlib import Path
import unittest

from playwright.sync_api import expect, sync_playwright


GUI = Path(__file__).resolve().parents[1] / 'gui'
BODICE = 'Characters/0010/0010001/Materials/Lobby/MI_Coat'
COLLAR = 'Characters/0010/0010001/Materials/Gameplay/MI_Coat'
OLD = 'Characters/OLD/Materials/MI_Delayed'
LONG = 'Characters/0010/0010001/CostumeWithAnEspeciallyLongDirectoryNameForAtelier/Materials/Gameplay/MI_LongName'
FIXTURE = """<!doctype html><body style="margin:12px"><main class="mesh-edit-modal" style="padding:4px;width:100%;box-sizing:border-box">
<div id="fit" class="mesh-slot-review"></div><button id="after">After review</button></main></body>"""


class MeshSlotChooserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = cls.enterClassContext(sync_playwright())
        cls.browser = pw.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def make_page(self, *, compact=False, motion='full', reduced=False, forced=False):
        context = self.browser.new_context(
            viewport={'width': 390 if compact else 1024, 'height': 560 if compact else 768},
            color_scheme='light' if compact else 'dark',
            reduced_motion='reduce' if reduced else 'no-preference',
            forced_colors='active' if forced else 'none',
        )
        self.addCleanup(context.close)
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        self.addCleanup(lambda: self.assertFalse(errors, errors))
        page.route('http://atelier.test/', lambda route: route.fulfill(content_type='text/html', body=FIXTURE))
        page.goto('http://atelier.test/', wait_until='domcontentloaded')
        page.set_default_timeout(5000)
        page.evaluate("""({compact,motion}) => {
          document.documentElement.dataset.theme=compact?"light":"dark";
          if(compact) localStorage.setItem("atelier.density","compact");
          localStorage.setItem("atelier.motion",motion);
        }""", dict(compact=compact,motion=motion))
        for css in ('tokens.css', 'mesh-edit.css'):
            page.add_style_tag(path=GUI/css)
        for js in ('preferences.js', 'motion/timing.js', 'mesh-slot-review.js'):
            page.add_script_tag(path=GUI/js)
        page.evaluate("""() => {
          window.mock = {requests:[], pending:{}, previews:[], dirty:[], escaped:0, unfolds:[]};
          const unfold = AtelierMotion.unfold;
          AtelierMotion.unfold = (el, ...args) => {
            mock.unfolds.push([el.id, ...args]); return unfold(el, ...args);
          };
          document.addEventListener('keydown',e => {if (e.key === 'Escape' && !e.defaultPrevented) mock.escaped++});
          window.mountFit = () => AtelierMeshSlotReview.mount(document.getElementById('fit'), {
            imported_slots:[{source:'Imported coat',targets:['Body'],matched:false}],
            materials:['Body','Hair'],
          }, {keep_morphs:true}, {
            search:term => new Promise(resolve => {
              mock.requests.push(term);
              (mock.pending[term] ||= []).push(resolve);
            }),
            preview:choices => mock.previews.push(choices), onDirty:flag => mock.dirty.push(flag),
          });
          mountFit();
        }""")
        return page

    def respond(self, page, query, materials, *, more=False):
        page.wait_for_function('q => mock.pending[q]?.length', arg=query, timeout=4000)
        page.evaluate("""({query,materials,more}) => mock.pending[query].shift()({
          ok:true,materials,labels:Object.fromEntries(materials.map(p=>[p,'Special coat'])),more
        })""", dict(query=query, materials=materials, more=more))

    def test_keyboard_keeps_exact_donor_and_stale_results_cannot_steal_focus(self):
        page = self.make_page()
        field = page.get_by_role('combobox', name='Find a donor')
        results = page.get_by_role('listbox', name='Matching donor materials')
        assign = page.get_by_role('button', name='Use donor')
        preview = page.get_by_role('button', name='Preview slot changes')
        page.get_by_role('combobox', name='Imported coat').select_option('Hair')
        field.fill('old coat')  # Type-ahead, not an explicit Find click.
        page.wait_for_function("mock.pending['old coat']?.length", timeout=4000)
        field.fill('special coat')
        self.respond(page, 'special coat', [BODICE, COLLAR])
        expect(results.get_by_role('option')).to_have_count(2)
        expect(field).to_have_attribute('aria-expanded', 'true')
        expect(field).to_be_focused()
        expect(assign).to_be_disabled()
        assert page.evaluate('mock.unfolds.length') == 1

        self.respond(page, 'old coat', [OLD])
        expect(results.get_by_role('option')).to_have_count(2)
        expect(results).not_to_contain_text(OLD)
        field.press('ArrowDown')
        field.press('ArrowDown')
        selected = results.get_by_role('option', name=f'Special coat {COLLAR}', exact=True)
        expect(selected).to_have_attribute('aria-selected', 'true')
        expect(field).to_have_attribute('aria-activedescendant', selected.get_attribute('id'))
        field.press('Escape')
        expect(results).to_be_hidden()
        expect(field).to_be_focused()
        expect(field).to_have_value('special coat')
        assert page.evaluate('mock.escaped') == 0
        field.press('ArrowDown')
        expect(selected).to_have_attribute('aria-selected', 'true')
        field.press('Enter')
        expect(results).to_be_hidden()
        expect(field).to_be_focused()
        expect(page.locator('.mesh-slot-chosen')).to_contain_text(COLLAR)
        expect(assign).to_be_enabled()
        assert page.evaluate('mock.previews') == []

        field.fill('reordered coat')
        expect(assign).to_be_disabled()
        self.respond(page, 'reordered coat', [COLLAR, BODICE])
        expect(results.get_by_role('option', selected=True)).to_contain_text(COLLAR)
        field.press('Enter')
        field.press('Tab')
        expect(page.get_by_role('button', name='Find materials')).to_be_focused()
        page.keyboard.press('Tab')
        expect(assign).to_be_focused()
        assign.press('Enter')
        expect(page.get_by_role('status')).to_contain_text('Donor selected for Hair')
        preview.focus()
        preview.press('Enter')
        self.assertEqual(page.evaluate('mock.previews'), [{
            'keep_morphs': True,
            'material_slot_map': {'Imported coat': 'Hair'},
            'material_donors': {'Hair': COLLAR},
        }])

    def test_compact_reduced_chooser_stays_anchored_and_ignores_switched_fit(self):
        page = self.make_page(compact=True, reduced=True, forced=True)
        field = page.get_by_role('combobox', name='Find a donor')
        results = page.get_by_role('listbox', name='Matching donor materials')
        field.fill('long')
        self.respond(page, 'long', [LONG], more=True)
        expect(results).to_be_visible()
        expect(field).to_be_focused()
        expect(page.get_by_role('status')).to_contain_text('Narrow')
        fbox, rbox = field.bounding_box(), results.bounding_box()
        self.assertGreaterEqual(rbox['y'], fbox['y']+fbox['height']-1)
        self.assertLessEqual(rbox['x']+rbox['width'], page.viewport_size['width'])
        self.assertEqual(page.evaluate('mock.unfolds'), [])
        self.assertLessEqual(results.evaluate('el=>el.scrollWidth-el.clientWidth'), 1)
        field.press('ArrowDown')
        self.assertEqual(results.get_by_role('option', selected=True).evaluate(
            "el => getComputedStyle(el).outlineStyle"), 'solid')
        results.get_by_role('option').click()
        expect(field).to_be_focused()
        expect(page.locator('.mesh-slot-chosen')).to_contain_text(LONG)

        field.fill('delayed')
        page.wait_for_function("mock.pending.delayed?.length", timeout=4000)
        page.evaluate('mountFit()')
        field.focus()
        self.respond(page, 'delayed', [OLD])
        expect(results).to_be_hidden()
        expect(field).to_have_value('')
        expect(page.get_by_role('button', name='Use donor')).to_be_disabled()
        self.assertEqual(page.evaluate('mock.previews'), [])
        if os.environ.get('ATELIER_SLOT_REPORT_DIR'):
            directory = Path(os.environ['ATELIER_SLOT_REPORT_DIR'])
            directory.mkdir(parents=True, exist_ok=True)
            field.fill('long')
            self.respond(page, 'long', [LONG])
            field.press('ArrowDown')
            page.screenshot(path=directory/'mesh-slot-compact-forced-colours.png')

    def test_still_options_keep_same_identity_and_focus_in_calm_off_and_os_reduce(self):
        for settings in ({'motion':'calm'}, {'motion':'off'}, {'reduced':True}):
            with self.subTest(settings=settings):
                page = self.make_page(compact=True, **settings)
                field = page.get_by_role('combobox', name='Find a donor')
                field.fill('coat')
                self.respond(page, 'coat', [BODICE,COLLAR])
                expect(page.get_by_role('listbox', name='Matching donor materials')).to_be_visible()
                field.press('ArrowDown')
                field.press('ArrowDown')
                field.press('Enter')
                expect(page.locator('.mesh-slot-chosen')).to_contain_text(COLLAR)
                expect(field).to_be_focused()
                self.assertEqual(page.evaluate('mock.unfolds'), [])


if __name__ == '__main__':
    unittest.main()
