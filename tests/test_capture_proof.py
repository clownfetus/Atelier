# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Capture guide and authored camera preview checks using Chromium's real scene."""
from pathlib import Path
import unittest
from studio_continuity_checks import studio

HOOK = """
window.__captureProof = {
  setup() {
    init();
    const body = new THREE.Mesh(new THREE.BoxGeometry(.55,2.5,.6), new THREE.MeshStandardMaterial({color:0xff8428}));
    body.position.set(.65,.18,.23);
    modelRoot.add(body);
    inspection.show();
    const menu=document.getElementById('viewport-capture-menu');
    menu.open=true;
    const mode=document.getElementById('settings-motion');mode.value='full';mode.dispatchEvent(new Event('change'));
  },
  camera() {
    return {position:camera.position.toArray(), target:controls.target.toArray(), zoom:camera.zoom, aspect:camera.aspect};
  },
  setCamera() {
    camera.position.set(1.4,.75,5.5); controls.target.set(.05,-.3,.15);
    camera.zoom=1.12; camera.updateProjectionMatrix();controls.update();
    invalidateFrame();
  },
  stats() {
    const c=document.querySelector('#viewport-capture-proof canvas'),ctx=c.getContext('2d');
    const data=ctx.getImageData(0,0,c.width,c.width).data;
    let xMin=c.width,xMax=0,yMin=c.width,yMax=0;
    for(let p=0;p<data.length;p+=4) {
      if(data[p]<140||data[p]<data[p+1]*1.35||data[p]<data[p+2]*1.4) continue;
      const x=(p/4)%c.width,y=Math.floor(p/4/c.width);
      xMin=Math.min(xMin,x);xMax=Math.max(xMax,x);yMin=Math.min(yMin,y);yMax=Math.max(yMax,y);
    }
    return {width:c.width,height:c.height,box:[xMin,yMin,xMax,yMax],pixels:c.toDataURL()};
  },
};
"""

class CaptureProof(unittest.TestCase):
    def test_capture_guide_and_manual_angle_preview(self):
        with studio() as (context, url):
            page=context.new_page()
            source=Path(__file__).resolve().parents[1]/'gui'/'viewport.js'
            page.route('**/static/viewport.js',lambda r:r.fulfill(
              body=source.read_text(encoding='utf-8')+HOOK,content_type='text/javascript'))
            page.goto(url)
            page.wait_for_function('window.atelierProject?.() === "Smoke A" && window.__captureProof')
            page.evaluate("""() => {document.querySelectorAll('#project-overlay,#setup-overlay,#update-overlay')
              .forEach(el=>el.classList.remove('active'));__captureProof.setup();}""")
            page.wait_for_selector('#viewport-overlay.active')
            page.evaluate('__captureProof.setCamera()')
            before=page.evaluate('__captureProof.camera()')
            for dims in ({'width':1450,'height':880},{'width':730,'height':920}):
                page.set_viewport_size(dims)
                page.wait_for_timeout(120)
                page.evaluate('__captureProof.setCamera()')
                before=page.evaluate('__captureProof.camera()')
                page.locator('#viewport-crop-preview').click()
                panel=page.locator('#viewport-capture-proof')
                panel.locator('.vp-proof-accept').wait_for()
                page.wait_for_function("!document.querySelector('#viewport-capture-proof canvas').hidden")
                fit=page.evaluate('__captureProof.stats()')
                self.assertEqual((fit['width'],fit['height']),(420,456))
                panel.get_by_label('Capture framing').select_option('use')
                page.wait_for_function("document.querySelector('#viewport-capture-proof [role=status]').textContent.includes('kept')")
                crop=page.evaluate('__captureProof.stats()')
                self.assertNotEqual(crop['box'],fit['box'])
                self.assertNotEqual(crop['pixels'],fit['pixels'])
                self.assertEqual(page.evaluate("""() => {
                  document.querySelector('.vp-proof-safe').style.visibility='hidden';
                  return __captureProof.stats().pixels;
                }"""),crop['pixels'])
                self.assertEqual(page.evaluate('__captureProof.camera()'),before)
                panel.get_by_role('button',name='Cancel',exact=True).click()
                self.assertFalse(panel.is_visible())
                self.assertEqual(page.evaluate("document.activeElement.id"), 'viewport-crop-preview')
                page.locator('#viewport-crop-preview').click()
                self.assertEqual(panel.get_by_label('Capture framing').input_value(),'fit')
                panel.get_by_role('button',name='Cancel',exact=True).click()
            proof=page.evaluate("""async () => {
              const {createAngleBeat,playAngleBeat,ANGLE_BEAT_MS}=await import('/static/viewport-capture-preview.js');
              const a={position:[0,0,3],target:[0,0,0],up:[0,1,0],aspect:1,zoom:1};
              const b={position:[0,0,-3],target:[0,0,0],up:[0,1,0],aspect:1,zoom:1};
              const sample=createAngleBeat(a,b), mid=sample(.5);
              const samples=[]; let completed=false;
              await new Promise((resolve,reject)=>{
                playAngleBeat({left:a,right:b,valid:()=>true,paint:angle=>samples.push(angle),
                  done:()=>{completed=true;resolve();},failed:reject});
              });
              const cancelled=[];
              const stop=playAngleBeat({left:a,right:b,valid:()=>true,paint:angle=>cancelled.push(angle),done:()=>{},failed:()=>{}});
              stop();
              await new Promise(requestAnimationFrame);
              return {mid,start:sample(0)===a,end:sample(1)===b,duration:ANGLE_BEAT_MS,
                first:samples[0]===a,last:samples.at(-1)===b,completed,cancelled};
            }""")
            self.assertTrue(proof['start'] and proof['end'] and proof['first'] and proof['last'] and proof['completed'])
            self.assertEqual(proof['duration'],1050)
            self.assertAlmostEqual(abs(proof['mid']['position'][0]),3,places=7)
            self.assertEqual(proof['cancelled'],[])
            self.assertEqual(page.evaluate('__captureProof.camera()'),before)

if __name__=='__main__':
    unittest.main()
