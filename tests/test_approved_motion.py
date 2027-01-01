# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Isolated Chromium interaction checks for existing editor motion destinations."""
from pathlib import Path
import unittest

from playwright.sync_api import expect, sync_playwright

GUI = Path(__file__).resolve().parents[1] / "gui"


class ApprovedMotionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = self.browser.new_page(viewport={"width": 1024, "height": 768})
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(3000)

    def test_undo_roughness_eases_only_the_owned_preview_and_new_edits_win(self):
        page = self.page
        page.set_content('<div id="mat-stage"></div>')
        page.evaluate("""() => {
          window.mode = 'full'; window.AtelierMotionPolicy = {mode:()=>mode};
          window.atelierProject = () => 'fixture';
          window.frames = []; window.edit = {scalars:[{name:'Roughness',value:.2}]};
          window.AtelierMaterialBall = {live:async () => ({ok:true, dispose(){},
            draw(draft){ frames.push(draft?.scalars[0]?.value); }
          })};
        }""")
        page.add_script_tag(path=GUI / "material-ball-ui.js")
        page.evaluate("""() => AtelierMaterialBallUI.hero(document.querySelector('#mat-stage'), {
          gameRel:'Fixture/MI_Exact',project:'fixture',current:()=>true,draft:()=>edit
        })""")
        page.wait_for_function("frames.at(-1) === .2")
        page.evaluate("""() => {
          edit.scalars[0].value = .8;
          AtelierMaterialBallUI.undoRoughness(document.querySelector('#mat-stage'), .2);
        }""")
        page.wait_for_function("frames.some(n => n > .2 && n < .8)")
        self.assertEqual(page.evaluate("edit.scalars[0].value"), .8)
        page.evaluate("""() => {
          edit.scalars[0].value = .35;
          AtelierMaterialBallUI.update(document.querySelector('#mat-stage'), true);
        }""")
        page.wait_for_function("frames.at(-1) === .35")
        page.evaluate("""() => {
          mode = 'calm'; frames.length = 0; edit.scalars[0].value = .5;
          AtelierMaterialBallUI.undoRoughness(document.querySelector('#mat-stage'), .35);
          AtelierMaterialBallUI.update(document.querySelector('#mat-stage'), true);
        }""")
        page.wait_for_function("frames.at(-1) === .5")
        self.assertEqual(page.evaluate("frames"), [.5])
        self.assertTrue(page.evaluate('''() => {
          mode = 'full'; edit.scalars[0].value = .15;
          const host = document.querySelector('#mat-stage');
          AtelierMaterialBallUI.undoRoughness(host, .5);
          const receipt = AtelierMaterialBallUI.snapshot(host);
          return !!receipt?.canvas && frames.at(-1) === .15;
        }'''))

    def test_focus_return_cues_only_the_origin_and_keeps_focus_without_motion(self):
        page = self.page
        page.set_content("""<div id=grid-area style="height:150px">
            <button class=card data-library-path=exact>Exact</button>
            <button class=card data-library-path=other>Other</button>
          </div><div id=overlay><button id=edit-action>Editing</button></div>""")
        page.evaluate("""() => {
          window.project = 'A'; window.atelierProject = () => project;
          window.AtelierMotionPolicy = {query:()=>matchMedia('(prefers-reduced-motion: reduce)')};
          window.AtelierAIMotion = {pulseClass:el=>{if(!matchMedia('(prefers-reduced-motion: reduce)').matches) el.dataset.cue='yes';}};
        }""")
        page.add_script_tag(path=GUI / "continuity.js")
        open_close = """() => {
          const overlay = document.querySelector('#overlay');
          AtelierContinuity.openEditor(overlay,'exact');
          document.querySelector('#edit-action').focus();
          AtelierContinuity.closeEditor(overlay);
        }"""
        page.evaluate(open_close)
        exact = page.get_by_role("button", name="Exact")
        expect(exact).to_be_focused()
        expect(exact).to_have_attribute("data-cue", "yes")
        self.assertFalse(page.get_by_role("button", name="Other").get_attribute("data-cue"))
        page.emulate_media(reduced_motion="reduce")
        exact.evaluate("el=>delete el.dataset.cue")
        page.evaluate(open_close)
        expect(exact).to_be_focused()
        self.assertFalse(exact.get_attribute("data-cue"))
        page.evaluate('''() => {
          const overlay = document.querySelector('#overlay');
          AtelierContinuity.openEditor(overlay, 'exact');
          document.querySelector('#edit-action').focus();
          project = 'B';
          AtelierContinuity.closeEditor(overlay);
        }''')
        self.assertFalse(exact.evaluate('el => document.activeElement === el'))

    def test_from_card_uses_expressive_280ms_spring_and_question_pops(self):
        page = self.page
        page.set_content("""<div id=grid-area><button class=card style="width:120px;height:120px">Card</button></div>
            <div id=material-overlay class=overlay><div class=mat-modal style="width:500px;height:400px"></div></div>
            <div id=question class=north-question style="width:240px;height:80px">Confirm?</div>""")
        page.add_script_tag(path=GUI / "motion" / "springs.js")
        page.evaluate("""() => {
          window.AtelierMotionPolicy = {mode: () => 'full', query: () => matchMedia('(prefers-reduced-motion: reduce)')};
          window.AtelierNorthStar = {mode: () => 'full'};
        }""")
        page.add_script_tag(path=GUI / "north-continuity.js")
        result = page.evaluate("""() => {
          const overlay = document.getElementById('material-overlay');
          const card = document.querySelector('.card');
          AtelierNorthContinuity.fromCard(overlay, card);
          const modalAnim = overlay.querySelector('.mat-modal').getAnimations()[0];
          const q = document.getElementById('question');
          AtelierNorthContinuity.acknowledge(q);
          const qAnim = q.getAnimations()[0];
          return {
            modalDur: modalAnim?.effect.getTiming().duration,
            qDur: qAnim?.effect.getTiming().duration,
            qHasScale: !!qAnim?.effect.getKeyframes().some(f => f.scale || String(f.transform || '').includes('scale')),
          };
        }""")
        self.assertEqual(result['modalDur'], 280, result)
        self.assertEqual(result['qDur'], 280, result)
        self.assertTrue(result['qHasScale'], result)


if __name__ == "__main__":
    unittest.main()
