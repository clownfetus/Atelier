"""Run with Atelier's real frontend and explicitly synthetic API data."""
from hashlib import sha256
from pathlib import Path

from playwright.sync_api import expect

ROOT = Path(__file__).resolve().parents[1]
CANON = "a5b5bbe5324a032971234af3dd72c6f75bc7ad4532117c0c3800bbe44fbacd59"


def run(page):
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
    # Native Settings reads the role synchronously, before mutation observers run.
    roles = brand.evaluate("""brand => {
      const dial = document.querySelector('#settings-motion');
      return ['off', 'full'].map(mode => {
        dial.value = mode;
        dial.dispatchEvent(new Event('change'));
        return [brand.getAttribute('role'), brand.tabIndex];
      });
    }""")
    assert roles == [['img', -1], ['button', 0]], roles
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
    finish(ok)
    expect(page.get_by_role('button', name='Show exported files')).to_be_enabled()
    expect(stage.locator("canvas.north-star-stage")).to_be_visible()
    expect(stage.locator("canvas.north-star-stage")).to_have_count(0, timeout=4000)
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
    original_size = page.viewport_size
    canvas = stage.locator("canvas.north-star-stage")
    for width in (1050, 1024, 600):
        page.set_viewport_size({"width": width, "height": 768})
        start()
        finish(ok)
        expect(stage).to_have_attribute("data-glyph-tier", "inline")
        expect(canvas).to_have_count(0)
        expect(stage.locator("svg").first).to_be_visible()
        expect(page.locator('.export-review-modal[data-worklight]')).to_have_count(0)
        expect(page.get_by_role('button', name='Show exported files')).to_be_enabled()
    page.set_viewport_size({"width": 1440, "height": 900})
    for height in (95, 96):
        style = page.add_style_tag(content=(
            "#export-review-overlay .export-review-result .export-review-stage "
            "{ height: %dpx !important }" % height))
        start()
        finish(ok)
        expect(canvas).to_have_count(int(height == 96))
        style.evaluate("node => node.remove()")
    for delay in (450, 900, 1350):
        start()
        finish(ok)
        expect(canvas).to_be_visible()
        page.wait_for_timeout(delay)
        page.set_viewport_size({"width": 1024, "height": 768})
        expect(stage).to_have_attribute("data-glyph-tier", "inline")
        expect(canvas).to_have_count(0, timeout=400)
        expect(stage.locator("svg").first).to_be_visible()
        page.set_viewport_size(original_size)
        expect(stage).to_have_attribute("data-glyph-tier", "stage")
        expect(canvas).to_have_count(0)
    for result, state in ((dict(ok, skipped=['Fixture/T']), 'warning'), (dict(ok=False, cancelled=True), 'info')):
        start()
        finish(result)
        expect(stage).to_have_attribute("data-glyph-state", state)
        expect(canvas).to_have_count(0)
    start()
    finish(ok)
    expect(canvas).to_be_visible()
    page.emulate_media(forced_colors="active")
    expect(canvas).to_have_count(0)
    page.emulate_media(forced_colors="none")
    page.emulate_media(reduced_motion="reduce")
    start()
    finish(ok)
    expect(stage.locator("canvas.north-star-stage")).to_have_count(0)
    page.locator('.export-review-modal').get_by_role('button', name='Close', exact=True).click()
    page.emulate_media(reduced_motion="no-preference")
    check_assembly_preview(page)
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


def check_assembly_preview(page):
    page.evaluate("openPaths()")
    view = page.locator('#assembly-preview')
    original_size = page.viewport_size
    page.set_viewport_size({"width": 600, "height": 550})
    view.locator('summary').click()
    expect(view.locator('canvas')).to_be_in_viewport(ratio=0.99)
    expect(view.locator('[data-time="570"]')).to_be_in_viewport(ratio=0.99)
    page.set_viewport_size(original_size)
    view.scroll_into_view_if_needed()
    canvas = view.locator('canvas')
    play = view.locator('[data-play]')
    slider = view.get_by_role('slider')
    contact = view.get_by_role('button', name='Contact close-up')
    expect(slider).to_have_value('1800')
    rest = canvas.evaluate("node => node.toDataURL()")
    view.get_by_role('button', name='Impact').click()
    expect(slider).to_have_value('570')
    impact = canvas.evaluate("node => node.toDataURL()")
    contact.click()
    expect(contact).to_have_attribute('aria-pressed', 'true')
    assert canvas.evaluate("node => node.toDataURL()") != impact
    slider.press("ArrowRight")
    expect(slider).to_have_value('571')
    view.get_by_role('button', name='Halftone').click()
    expect(slider).to_have_value('710')
    view.get_by_role('combobox').select_option('0.25')
    contact_x = contact.bounding_box()['x']
    play.click()
    expect(play).to_have_text('Pause')
    assert abs(contact.bounding_box()['x'] - contact_x) < 1
    page.wait_for_function("document.querySelector('#assembly-preview input').valueAsNumber > 710")
    play.click()
    expect(play).to_have_text('Resume')
    play.press('Escape')
    expect(play).to_be_focused()
    expect(slider).to_have_value('1800')
    assert canvas.evaluate("node => node.toDataURL()") == rest
    play.click()
    play.press('Escape')
    expect(play).to_have_text('Replay')
    expect(view).to_be_visible()
    play.click()
    page.emulate_media(forced_colors='active')
    expect(play).to_be_disabled()
    expect(slider).to_have_value('1800')
    page.emulate_media(forced_colors='none', reduced_motion='reduce')
    expect(slider).to_be_disabled()
    page.emulate_media(reduced_motion='no-preference')
    for mode in ('calm', 'off', 'full'):
        page.locator('#settings-motion').select_option(mode, force=True)
        expect(play).to_be_enabled(enabled=mode == 'full')
        expect(slider).to_have_value('1800')
    play.click()
    view.locator('summary').click()
    expect(play).to_have_text('Replay')
    page.locator('#setup-close').click()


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
