# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Chromium proof for direct Studio-only light and camera cues."""
from pathlib import Path
import unittest

from studio_continuity_checks import studio

HOOK = """
window.__viewCues = {
  fixture() {
    init();
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(1,2,1), new THREE.MeshStandardMaterial({color:0xaaaabb}));
    modelRoot.add(mesh);
    inspection.show();
    // A user pan owns the camera even if the View panel is still resizing.
    controls.dispatchEvent({type:'start'});
    controls.target.set(.2,.3,.4);
    camera.position.set(.2,.3,3.4);
    camera.zoom=1.25;
    camera.updateProjectionMatrix();
    controls.update();
    controls.dispatchEvent({type:'end'});
  },
  select(id, value) {
    const el = document.getElementById(id);
    el.value = value; el.focus({preventScroll:true});
    el.dispatchEvent(new Event('change',{bubbles:true}));
  },
  clock(run) {
    const real = performance.now;
    let now = real.call(performance);
    performance.now = () => now;
    try { return run((ms, captured=false) => { now += ms; return inspection.render(captured); }); }
    finally { performance.now = real; }
  },
  rig() {
    return [
      scene.environmentIntensity, renderer.toneMappingExposure,
      ...scene.children.filter(node=>node.isDirectionalLight||node.isHemisphereLight)
        .map(node=>[node.visible,node.intensity,...node.color.toArray(),...node.position.toArray(),
          ...node.groundColor?.toArray()||[]]),
    ];
  },
  camera() {
    return {position:camera.position.toArray(),target:controls.target.toArray(),
      offset:camera.position.clone().sub(controls.target).toArray(),
      distance:camera.position.distanceTo(controls.target),zoom:camera.zoom,
      moving:inspection.presentationState().moving,focus:document.activeElement.id};
  },
  posterRig() {
    const render = renderer.render;
    let rig;
    renderer.render = (...args) => {
      if (args[0] === scene) rig = this.rig();
      return render.apply(renderer, args);
    };
    try { inspection.render(true, true, true); return rig; }
    finally { renderer.render = render; }
  },
  cancelOrbit() { controls.dispatchEvent({type:'start'}); },
};
"""

class StudioViewCues(unittest.TestCase):
    def test_direct_lighting_and_camera_cues_keep_exact_targets(self):
        with studio() as (context, url):
            page = context.new_page()
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            source = Path(__file__).resolve().parents[1] / 'gui' / 'viewport.js'
            page.route('**/static/viewport.js', lambda r: r.fulfill(
                body=source.read_text(encoding='utf-8') + HOOK, content_type='text/javascript'))
            page.goto(url)
            page.wait_for_function('window.atelierProject?.() === "Smoke A" && window.__viewCues')
            page.emulate_media(reduced_motion='no-preference', forced_colors='none')
            page.evaluate("""() => {
              document.querySelectorAll('#project-overlay,#setup-overlay,#update-overlay').forEach(node=>node.classList.remove('active'));
              const mode=document.getElementById('settings-motion');
              mode.value='full'; mode.dispatchEvent(new Event('change'));
              __viewCues.fixture();
              document.getElementById('viewport-settings-menu').open=true;
            }""")
            result = page.evaluate("""() => __viewCues.clock(frame => {
              const p=__viewCues, select=(key,value)=>p.select('viewport-'+key,value);
              const studio=p.rig();
              select('lighting','tokyo2099');
              const before=p.rig(); frame(105); const middle=p.rig();
              // Compare the fully settled capture rig to an immediate preset change.
              frame(0,true); const captured=p.rig();
              select('lighting','flat'); const noPipelineCue=p.rig();
              select('lighting','tokyo2099'); const exact=p.rig();
              // A hidden rim must not retain the colour or position of a previous rig.
              select('lighting','studio-fixed'); frame(0,true);
              select('lighting','tokyo2099'); frame(0,true); const fromFixed=p.rig();
              select('lighting','studio'); frame(80); const retargetFrom=p.rig();
              select('lighting','wakanda'); const retargetAt=p.rig();
              frame(220); const final=p.rig();
              select('lighting','flat'); select('lighting','wakanda');
              const reference=p.rig();
              const canvas=document.getElementById('viewport-canvas'); canvas.focus(); const cameraStart=p.camera();
              const view=document.getElementById('viewport-view'); view.value='back'; view.dispatchEvent(new Event('change')); frame(69); const cameraMiddle=p.camera();
              frame(291); const cameraEnd=p.camera();
              select('view','right'); frame(75); const beforeDrag=p.camera();
              p.cancelOrbit(); frame(300); const afterDrag=p.camera();
              return {studio,before,middle,captured,noPipelineCue,exact,fromFixed,retargetFrom,retargetAt,final,reference,
                cameraStart,cameraMiddle,cameraEnd,beforeDrag,afterDrag};
            })""")
            self.assertEqual(result['before'], result['studio'])
            self.assertNotEqual(result['middle'], result['studio'])
            self.assertNotEqual(result['middle'], result['exact'])
            self.assertEqual(result['captured'], result['exact'])
            self.assertEqual(result['fromFixed'], result['exact'])
            self.assertEqual(result['noPipelineCue'][0], result['studio'][0])
            self.assertEqual(result['retargetFrom'], result['retargetAt'])
            self.assertEqual(result['final'], result['reference'])
            start, end, middle = (result['cameraStart'], result['cameraEnd'], result['cameraMiddle'])
            self.assertTrue(middle['moving'])
            self.assertFalse(end['moving'])
            self.assertAlmostEqual(start['distance'], middle['distance'], places=7)
            self.assertAlmostEqual(start['distance'], end['distance'], places=7)
            self.assertEqual(start['target'], end['target'])
            self.assertEqual(start['zoom'], end['zoom'])
            self.assertGreater(abs(middle['offset'][0]), start['distance'] * 0.99)
            self.assertAlmostEqual(end['offset'][2], -start['distance'], places=6)
            self.assertEqual(end['focus'], 'viewport-canvas')
            self.assertFalse(result['afterDrag']['moving'])
            self.assertEqual(result['beforeDrag']['position'], result['afterDrag']['position'])
            def quiet():
                return page.evaluate("""() => __viewCues.clock(frame => {
                  const p=__viewCues;
                  p.select('viewport-lighting','tokyo2099');
                  const rig=p.rig(); p.select('viewport-view','left');
                  const camera=p.camera(); frame(100);
                  return {rig,persist:p.rig(),camera,later:p.camera()};
                })""")
            for mode in ('calm', 'off'):
                page.evaluate("""mode => { const el=document.getElementById('settings-motion');
                  el.value=mode; el.dispatchEvent(new Event('change')); }""", mode)
                q = quiet()
                self.assertEqual(q['rig'], q['persist'])
                self.assertFalse(q['camera']['moving'])
                self.assertEqual(q['camera'], q['later'])
            page.emulate_media(reduced_motion='reduce')
            page.evaluate("""() => { const el=document.getElementById('settings-motion');
              el.value='full'; el.dispatchEvent(new Event('change')); }""")
            q = quiet()
            self.assertEqual(q['rig'], q['persist'])
            self.assertFalse(q['camera']['moving'])
            self.assertEqual(q['camera'], q['later'])
            # Confirm Studio's Send to Blender button ignores confirmAction under reduced motion and fires in Full mode.
            reduced_confirm = page.evaluate("""() => {
              const btn = document.getElementById('viewport-blender-send');
              if (!btn) return {missing: true};
              AtelierPolish.confirmAction(btn);
              return {missing: false, flagged: btn.dataset.confirmed || null};
            }""")
            self.assertFalse(reduced_confirm.get('missing'), reduced_confirm)
            self.assertIsNone(reduced_confirm['flagged'], reduced_confirm)
            page.emulate_media(reduced_motion='no-preference', forced_colors='none')
            confirm = page.evaluate("""() => {
              const btn = document.getElementById('viewport-blender-send');
              AtelierPolish.confirmAction(btn);
              return {flagged: btn.dataset.confirmed || null};
            }""")
            self.assertEqual(confirm['flagged'], 'true', confirm)
            # Flat and Emissive still use a lit toon material in the mod-card poster.
            posters = page.evaluate("""() => __viewCues.clock(frame => {
              const p = __viewCues;
              return ['studio-fixed', 'studio', 'flat', 'emissive'].map(mode => {
                p.select('viewport-lighting', mode); frame(0, true);
                const before = p.rig(), poster = p.posterRig();
                return {mode, before, poster, after:p.rig()};
              });
            })""")
            fixed = posters[0]['before']
            for row in posters:
                self.assertEqual(row['before'], row['after'], row['mode'])
                self.assertEqual(row['poster'], fixed, row['mode'])
            self.assertEqual(errors, [])

if __name__ == '__main__':
    unittest.main()
