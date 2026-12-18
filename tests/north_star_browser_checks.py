"""Run with Atelier's real frontend and explicitly synthetic API data."""
from hashlib import sha256
from pathlib import Path

from playwright.sync_api import expect

ROOT = Path(__file__).resolve().parents[1]
CANON = "a5b5bbe5324a032971234af3dd72c6f75bc7ad4532117c0c3800bbe44fbacd59"


def run(page, report=None):
    brand = page.locator('#topbar .studio-brand')
    page.evaluate("document.querySelectorAll('#project-overlay,#setup-overlay').forEach(e=>e.classList.remove('active'))")
    expect(brand).to_have_attribute("role", "button")
    position = brand.bounding_box()
    brand.focus()
    brand.press("Enter")
    expect(brand.locator("canvas")).to_be_visible()
    brand.press("Escape")
    expect(brand.locator("canvas")).to_be_hidden()
    assert abs(brand.bounding_box()["x"] - position["x"]) < 1
    assert sha256((ROOT / "docs/north-star/reference/atelier_brand_identity_sheet.html").read_bytes()).hexdigest() == CANON

    def start():
        page.evaluate("""() => {
          const asset={name:'Body material', game_rel:'Characters/Fixture/MI_Body', file_type:'material'};
          window.northFixture={project:window.atelierProject(), modName:'North Star fixture',
            included:[asset], items:[asset], excluded:[], groups:[], profiles:[], skipped:0, copyToMods:false};
          AtelierExportReview.open(northFixture,{});
          AtelierExportReview.start(northFixture);
          window.northPanel=document.querySelector('.export-review-modal');
        }""")

    def finish(payload):
        page.evaluate("p => AtelierExportReview.finish(northFixture,p)", payload)
        assert page.evaluate("northPanel===document.querySelector('.export-review-modal')")
        assert page.locator('.overlay.active:has(.export-review-modal)').count() == 1

    ok={"ok":True, "pak_path":"exports/North_Star_Fixture_P.pak", "skipped":[]}
    stage=page.locator('.export-review-stage')
    start()
    before = stage.bounding_box()
    if report:
        page.screenshot(path=str(report / 'export-stage-building.png'))
    finish(ok)
    assert stage.bounding_box() == before, 'The stage must not move from building to receipt'
    assert page.locator('.export-review-modal').evaluate(
        "(panel) => getComputedStyle(panel, '::after').animationName === 'none'"
    ), 'Do not restart an old rim pulse underneath the canonical click'
    expect(page.get_by_role('button', name='Show exported files')).to_be_enabled()
    expect(stage.locator("canvas.north-star-stage")).to_be_visible()
    assert page.evaluate("""p => {
      const original = document.querySelector('canvas.north-star-stage');
      const scroll = document.querySelector('.export-review-scroll');
      scroll.dispatchEvent(new WheelEvent('wheel', {bubbles:true, deltaY:120}));
      window.dispatchEvent(new Event('atelier:preferences'));
      document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles:true}));
      AtelierExportReview.finish(northFixture,p); // repeated worker completion
      document.querySelector('#export-last-result').click(); // already open
      return original === document.querySelector('canvas.north-star-stage') && !!original;
    }""", ok), 'Feedback, wheel, click-away and duplicate result must not interrupt the same canvas'
    if report:
        # Canonical contact is 570 ms into the one-shot replay.
        page.wait_for_timeout(620)
        page.screenshot(path=str(report / 'export-stage-contact.png'))
    expect(stage.locator("canvas.north-star-stage")).to_have_count(0, timeout=4000)
    assert stage.bounding_box() == before, 'The settled mark must keep the same stage'
    if report:
        page.screenshot(path=str(report / 'export-stage-settled.png'))
    assert page.locator('.export-review-modal[data-worklight]').count() == 0
    page.locator('.export-review-modal').get_by_role('button', name='Close', exact=True).click()
    page.locator("#export-last-result").evaluate("button=>button.click()")
    expect(stage.locator("canvas.north-star-stage")).to_have_count(0)
    start()
    finish({"ok":False, "built":True, "pak_path":ok["pak_path"], "error":"Fixture copy failure"})
    expect(page.locator('#export-review-title')).to_have_text('Export built; copy failed')
    expect(page.get_by_text(ok["pak_path"], exact=True)).to_be_visible()
    expect(stage.locator("canvas.north-star-stage")).to_have_count(0)
    start()
    page.get_by_role('button', name='Hide', exact=True).click()
    page.evaluate("p=>AtelierExportReview.finish(northFixture,p)",ok)
    page.locator("#export-last-result").evaluate("button=>button.click()")
    expect(stage.locator("canvas.north-star-stage")).to_have_count(0)
    # A narrow, short surface still reserves its stage while receipt copy scrolls.
    viewport = page.viewport_size
    page.set_viewport_size({'width': 405, 'height': 395})
    start()
    compact = stage.bounding_box()
    finish(ok)
    assert stage.bounding_box() == compact
    assert page.evaluate("""() => {
      const panel = document.querySelector('.export-review-modal');
      const body = panel.querySelector('.export-review-body');
      const report = panel.querySelector('.export-review-report');
      return report.getBoundingClientRect().top >= body.getBoundingClientRect().bottom;
    }"""), 'Compact receipts scroll; diagnostics must not overlap the output path'
    expect(stage.locator("canvas.north-star-stage")).to_be_visible()
    if report:
        page.screenshot(path=str(report / 'export-stage-compact.png'))
    page.locator('.export-review-modal').get_by_role('button', name='Close', exact=True).click()
    expect(stage.locator("canvas.north-star-stage")).to_have_count(0)
    page.set_viewport_size(viewport)
    page.emulate_media(reduced_motion="reduce")
    start()
    finish(ok)
    expect(stage.locator("canvas.north-star-stage")).to_have_count(0)
    page.locator('.export-review-modal').get_by_role('button', name='Close', exact=True).click()
    page.emulate_media(reduced_motion="no-preference")
    page.evaluate("""() => {
      document.querySelector('#material-overlay').classList.add('active');
      document.querySelector('#mat-close').focus();
      const surface=document.querySelector('#material-overlay .mat-modal');
      window.confirmOutcome=AtelierDialog.confirm({title:'Discard test edits?', tone:'danger', owner:surface});
    }""")
    expect(page.locator('#material-overlay #atelier-confirm-title')).to_be_visible()
    expect(page.locator('body > #atelier-confirm')).to_have_count(0)
    page.keyboard.press('Escape')
    assert page.evaluate("confirmOutcome") is False
    expect(page.locator('#mat-close')).to_be_focused()


def run_shader(page):
    """Compile the actual standard-material shader, measure no idle tint."""
    return page.evaluate("""async () => {
      const T = await import('three');
      const {createViewportEffects, paintNorthScan} = await import('/static/viewport-effects.js');
      const canvas = document.createElement('canvas');
      if (!canvas.getContext('webgl2')) return false;
      const renderer = new T.WebGLRenderer({canvas, preserveDrawingBuffer:true});
      renderer.setSize(128,128);
      const errors=[];
      renderer.debug.onShaderError = (gl,program,vertex,fragment) => {
        errors.push(gl.getProgramInfoLog(program),gl.getShaderInfoLog(vertex),gl.getShaderInfoLog(fragment));
      };
      const scene=new T.Scene(), group=new T.Group(), grid=new T.Group();
      const camera=new T.PerspectiveCamera(38,1,.1,40);
      camera.position.set(0,0,5);
      const source=new T.MeshStandardMaterial({color:0x494852});
      const display=source.clone();
      const mesh=new T.Mesh(new T.SphereGeometry(1,24,24),display);
      const px=new Uint8Array([255,255,255,255]);
      const map=new T.DataTexture(px,1,1);
      map.needsUpdate=true;
      source.map=display.map=map;
      group.add(mesh);
      scene.add(group,grid,new T.AmbientLight(0xffffff,2));
      const effects=createViewportEffects({renderer,scene,camera,modelRoot:group,grid,reduced:{matches:false}});
      effects.tint(display,source,true,false,false,mesh);
      const grab=()=>{renderer.render(scene,camera);return renderer.domElement.toDataURL()};
      try {
        const rest=grab();
        paintNorthScan(.9,.49);
        const lit=grab();
        paintNorthScan(0);
        const after=grab();
        if (errors.length) throw Error(errors.join('\\n'));
        if (rest===lit || rest!==after || source.map!==map || display.map!==map) throw Error('Scan should light only the display and return to its original pixels');
        return true;
      } finally {
        paintNorthScan(0);
        effects.clear(); renderer.dispose(); mesh.geometry.dispose();
        source.dispose(); display.dispose(); map.dispose();
      }
    }""")
