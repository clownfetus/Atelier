# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""One cross-editor link, reviewed, interrupted by an outside edit, saved and unlinked."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image
from playwright.sync_api import expect

from studio_continuity_checks import studio


class LinkedColours(unittest.TestCase):
    def test_review_is_bound_to_all_edits_and_keeps_hdr_alpha_and_other_points(self):
        with studio() as (context, url):
            from atelier import config, linked_colours, project_meta
            from atelier.handlers import texture_recolour as recolour
            from atelier.web import routes
            self.addCleanup(routes.shutdown, 5)
            root = Path(routes.PROJECTS_ROOT, 'Smoke A')
            folder = root / 'Characters'
            folder.mkdir()
            gr = 'Characters/T_Suit_D'
            original = root.parent / 'original.png'
            target = folder / 'T_Suit_D.png'
            image = Image.new('RGBA', (2,1))
            image.putdata([(255,0,0,15),(0,0,255,200)])
            image.save(original)
            spec = recolour.recipe(regions=[dict(source=s, colour=s, mode='color') for s in ('#FF0000','#0000FF')])
            stamp = recolour.save(original, target, spec)
            project_meta.set_recolour(str(root), gr, dict(spec,stamp=stamp))
            project_meta.set_palette(str(root), ['#00FF00'])
            mi = folder / 'MI_Trim.json'
            colour = dict(R=4.25,G=.25,B=.5,A=.432101)
            entry = dict(Value=[dict(Name='ParameterInfo',Value=[dict(Name='Name',Value='Glow')]),
                                dict(Name='ParameterValue',Value=[dict(Value=colour)])])
            mi.write_text(json.dumps(dict(Exports=[dict(Data=[dict(Name='VectorParameterValues',Value=[entry])])])))
            fx = folder / 'NS_Spark.json'
            group = dict(export_indices=[2],channels=4,sample_count=2,stops=[[7,1,0,.3],[3,1,1,.1]])
            fx.write_text(json.dumps(dict(vfx_edits=[group])))
            with patch.object(routes, '_texture_png', return_value=str(original)), \
                    patch.object(linked_colours.vfx, 'read_vfx',return_value={'groups':[dict(group,kind='emission')]}):
                with config.project_context(str(root)):
                    state = linked_colours.catalogue()
                    self.assertEqual(len(state['targets']), 5)
                    req = dict(id='', name='Mint', colour='#00ff00', revision=state['revision'], targets=state['targets'])
                    proof = linked_colours.review(req)
                    prior = target.read_bytes()
                    mi.write_text(mi.read_text()+' ')
                    with self.assertRaises(ValueError):
                        linked_colours.review(dict(req, review=proof['review']), apply=True)
                    self.assertEqual(target.read_bytes(), prior)
                    self.assertFalse(linked_colours.catalogue()['links'])
                page = context.new_page()
                page.set_default_timeout(7500)
                page.goto(url)
                page.wait_for_function('window.atelierProject?.() === "Smoke A" && window.AtelierLinkedColours')
                def open_links():
                    page.evaluate('AtelierLinkedColours.open()')
                    expect(page.locator('#lc-edit')).to_be_visible()
                open_links()
                page.evaluate("""() => {
                  window.brackets = [];
                  new MutationObserver(records => {
                    for (const record of records) for (const node of record.addedNodes) {
                      if (node.dataset?.trace !== 'links') continue;
                      brackets.push([node.parentNode.querySelectorAll('.lc-row').length,
                        node.firstChild.getAnimations()[0]?.effect.getTiming().duration]);
                    }
                  }).observe(document.querySelector('#lc-preview'), {childList:true, subtree:true});
                }""")
                page.fill('#lc-name','Mint')
                page.locator('#lc-palette button').click()
                for box in page.locator('#lc-choices input').all():
                    if 'point 2' not in box.locator('..').inner_text():
                        box.check()
                page.click('#lc-save')
                page.wait_for_function("!document.querySelector('#lc-save').disabled")
                self.assertEqual(page.locator('#lc-preview .lc-row').count(), 4, page.locator('#linked-colours footer').inner_text())
                self.assertEqual(target.read_bytes(), prior)
                expect(page.locator('#lc-back')).to_be_focused()
                self.assertEqual(page.evaluate('brackets'), [[4, 320]])
                page.click('#lc-back')
                expect(page.locator('.north-trace')).to_have_count(0)
                page.emulate_media(reduced_motion='reduce')
                page.click('#lc-save')
                expect(page.locator('#lc-save')).to_have_text('Save linked colour')
                self.assertEqual(page.evaluate('brackets'), [[4, 320]])
                page.emulate_media(reduced_motion='no-preference')
                page.click('#lc-save')
                page.wait_for_function("!document.querySelector('#linked-colours[open] #lc-save:disabled')", timeout=30000)
                self.assertFalse(page.locator('#linked-colours[open]').count(), page.locator('body').evaluate("()=>document.querySelector('#linked-colours footer')?.innerText"))
                expect(page.locator('#linked-colours')).to_have_count(0)
                saved = project_meta.get_recolour(str(root), gr)
                self.assertTrue(recolour.is_current(target, saved))
                self.assertEqual([r['colour'] for r in saved['regions']], ['#00FF00'] * 2)
                with Image.open(target) as png:
                    self.assertEqual(list(png.getchannel('A').tobytes()), [15,200])
                params = json.loads(mi.read_text())['Exports'][0]['Data'][0]['Value'][0]
                self.assertEqual(linked_colours.material._mat_color(params), dict(R=0,G=4.25,B=0,A=.432101))
                self.assertEqual(json.loads(fx.read_text())['vfx_edits'][0]['stops'], [[0,7,0,.3],[3,1,1,.1]])
                snapshots = [p.read_bytes() for p in (target,mi,fx)]
                open_links()
                page.select_option('#lc-link',label='Mint')
                expect(page.locator('#lc-choices input:checked')).to_have_count(4)
                page.click('#lc-unlink')
                page.click('#lc-save')
                expect(page.locator('#lc-save')).to_have_text('Unlink colour')
                expect(page.locator('#lc-preview .lc-linked, #lc-preview .north-trace')).to_have_count(0)
                page.click('#lc-save')
                page.wait_for_function("!document.querySelector('#linked-colours[open] #lc-save:disabled')", timeout=30000)
                self.assertFalse(page.locator('#linked-colours[open]').count(), page.locator('body').evaluate("()=>document.querySelector('#linked-colours footer')?.innerText"))
                expect(page.locator('#linked-colours')).to_have_count(0)
                self.assertEqual([p.read_bytes() for p in (target,mi,fx)], snapshots)
                self.assertFalse(project_meta.load(str(root))['linked_colours'])
                page.close()


if __name__ == '__main__':
    unittest.main()
