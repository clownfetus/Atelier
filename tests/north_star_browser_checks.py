# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Run with Atelier's real frontend and explicitly synthetic API data."""
from hashlib import sha256
from pathlib import Path

from playwright.sync_api import expect

ROOT = Path(__file__).resolve().parents[1]
CANON = "a5b5bbe5324a032971234af3dd72c6f75bc7ad4532117c0c3800bbe44fbacd59"


def run(page, report=None):
    brand = page.locator('#topbar .studio-brand')
    page.evaluate("document.querySelectorAll('#project-overlay,#setup-overlay').forEach(e=>e.classList.remove('active'))")
    timing = page.evaluate("""() => ({
      duration: AtelierNorthStar.duration,
      impactMs: AtelierNorthStar.impactMs,
      screenMs: AtelierNorthStar.screenMs,
      hasPlayBoot: typeof AtelierNorthStar.playBoot === 'function',
    })""")
    assert timing == {'duration': 2200, 'impactMs': 1670, 'screenMs': 1810, 'hasPlayBoot': True}, timing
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
    page.evaluate("() => Promise.allSettled(document.querySelector('.export-review-modal').getAnimations().map(a => a.finished))")
    before = stage.bounding_box()
    page.evaluate("""() => {
      window.phaseJob = {project:northFixture.project, id:'north-star-fixture', kind:'export', state:'running',
        stage:'Packing mod containers', updated:1, export_trace:[
          {phase:'prepare',state:'ended',offset_ms:0,duration_ms:260},
          {phase:'build',state:'ended',offset_ms:260,duration_ms:920},
          {phase:'pack',state:'running',offset_ms:1180}]};
      AtelierExportReview.attachJob(northFixture, phaseJob);
    }""")
    phase_rail = page.get_by_role('list', name='Recorded export stages')
    expect(phase_rail.locator('[aria-current=step]')).to_contain_text('Pack')
    assert stage.bounding_box() == before, 'Worker milestones cannot displace the North Star'
    if report:
        page.screenshot(path=str(report / 'export-stage-building.png'))
    page.evaluate("""() => {
      phaseJob.export_trace[2] = {phase:'pack',state:'ended',offset_ms:1180,duration_ms:320};
      phaseJob.export_trace.push({phase:'publish',state:'ended',offset_ms:1500,duration_ms:130});
      AtelierExportReview.jobProgress({...phaseJob,state:'succeeded',updated:2});
    }""")
    finish(ok)
    expect(phase_rail.locator('[data-phase-state=ended]')).to_have_count(4)
    expect(phase_rail.locator('[aria-current]')).to_have_count(0)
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
        # Canonical B1 contact is 1670 ms into the full one-shot replay.
        page.wait_for_timeout(1720)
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
    page.evaluate("() => Promise.allSettled(document.querySelector('.export-review-modal').getAnimations().map(a => a.finished))")
    compact = stage.bounding_box()
    finish(ok)
    assert stage.bounding_box() == compact
    assert page.evaluate("""() => {
      const panel = document.querySelector('.export-review-modal');
      const body = panel.querySelector('.export-review-body');
      const report = panel.querySelector('.export-review-report');
      return report.getBoundingClientRect().top >= body.getBoundingClientRect().bottom;
    }"""), 'Compact receipts scroll; diagnostics must not overlap the output path'
    expect(stage.locator("canvas.north-star-stage")).to_have_count(0)
    expect(stage.locator("svg").first).to_be_visible()
    if report:
        page.screenshot(path=str(report / 'export-stage-compact.png'))
    page.locator('.export-review-modal').get_by_role('button', name='Close', exact=True).click()
    expect(stage.locator("canvas.north-star-stage")).to_have_count(0)
    page.set_viewport_size(viewport)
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

    run_relay(page, report)
    check_contact_frames(page)


def check_contact_frames(page):
    # Replay the recorded frame gaps with a deterministic clock. A single
    # material relay must still reach the original complete, opaque impact.
    samples = page.evaluate("""() => {
      const host = document.createElement('div');
      host.style.cssText = 'position:fixed;width:440px;height:310px';
      host.dataset.glyphTier = 'stage';
      document.body.append(host);
      const raf = window.requestAnimationFrame;
      const foley = window.AtelierFoley;
      // An earlier Playwright clock can supply its own now() on this context.
      const now = Object.getOwnPropertyDescriptor(performance, 'now');
      let tick, stop;
      try {
        window.requestAnimationFrame = callback => { tick = callback; return 0; };
        performance.now = () => 0;
        function frame(ms) {
          tick(ms);
          return host.querySelector('canvas')?.toDataURL();
        }
        stop = AtelierNorthStar.playStage(host);
        const canvas = host.querySelector('canvas');
        const ctx = canvas.getContext('2d');
        const borderClear = ms => {
          tick(ms);
          const {width: w, height: h} = canvas;
          const img = ctx.getImageData(0, 0, w, h).data;
          for (let x = 0; x < w; x++) {
            if (img[x * 4 + 3] > 0 || img[((h - 1) * w + x) * 4 + 3] > 0) return ms;
          }
          for (let y = 0; y < h; y++) {
            if (img[y * w * 4 + 3] > 0 || img[(y * w + (w - 1)) * 4 + 3] > 0) return ms;
          }
          return null;
        };
        const clippedAt = [0, 260, 750, 1180, 1500, 1575, 1670, 1810, 1950, 2100]
          .map(borderClear).filter(v => v !== null);
        if (clippedAt.length) return ['clipped', clippedAt];
        const fit = frame(1180), impact = frame(1670), screen = frame(1810);
        stop();
        // Count calls before the audio cooldown can mask a repeated contact.
        let chimes = 0;
        window.AtelierFoley = {...foley, click: () => { chimes++; }};
        for (const [contacts, contact] of [[[], 1670], [['material'], 490]]) {
          for (const stageSuccess of [false, true]) {
            chimes = 0;
            stop = AtelierNorthStar.playStage(host, {contacts, stageSuccess});
            tick(contact - 1);
            if (chimes) return ['early chime', contacts, stageSuccess];
            tick(contact + 16); // Miss the exact frame, as on a busy display.
            if (chimes !== Number(stageSuccess)) return ['contact chime', contacts, stageSuccess, chimes];
            tick(contact + 32);
            tick(contact + 160);
            if (chimes !== Number(stageSuccess)) return ['repeated chime', contacts, stageSuccess, chimes];
            stop();
          }
        }
        stop = AtelierNorthStar.playStage(host, {contacts:['material']});
        return [frame(0) === fit, frame(490) === impact, frame(630) === screen,
                frame(1020) === undefined];
      } finally {
        stop?.();
        host.remove();
        window.AtelierFoley = foley;
        window.requestAnimationFrame = raf;
        if (now) Object.defineProperty(performance, 'now', now);
        else delete performance.now;
      }
    }""")
    assert samples == [True] * 4, ('fitting, impact, screen, settlement', samples)
    preview_clipped = page.evaluate("""() => {
      const canvas = document.createElement('canvas');
      canvas.width = 660;
      canvas.height = 378;
      const ctx = canvas.getContext('2d');
      AtelierNorthStar.drawPreview(ctx, 1810, false);
      const {width: w, height: h} = canvas;
      const img = ctx.getImageData(0, 0, w, h).data;
      let maxEdgeAlpha = 0;
      for (let x = 0; x < w; x++) {
        maxEdgeAlpha = Math.max(maxEdgeAlpha, img[x * 4 + 3], img[((h - 1) * w + x) * 4 + 3]);
      }
      for (let y = 0; y < h; y++) {
        maxEdgeAlpha = Math.max(maxEdgeAlpha, img[y * w * 4 + 3], img[(y * w + (w - 1)) * 4 + 3]);
      }
      const midAlpha = img[(Math.floor(h / 2) * w + Math.floor(w / 2)) * 4 + 3];
      return {maxEdgeAlpha, midAlpha};
    }""")
    assert preview_clipped['maxEdgeAlpha'] == 0 and preview_clipped['midAlpha'] > 0, preview_clipped


def run_relay(page, report=None):
    modal = page.locator('.export-review-modal')
    canvas = modal.locator('canvas.north-star-stage')
    flight = page.locator('[data-export-relay-flight]')
    sockets = modal.locator('[data-relay-socket][data-docked]')
    stage = modal.locator('.export-review-stage')
    page.evaluate("document.querySelector('#material-overlay').classList.remove('active')")
    page.evaluate("""() => {
      const make = (game_rel, file_type) => ({game_rel, file_type, name:game_rel.split('/').pop(), selected:true});
      window.relayItems = [
        make('A/Meshes/Body','mesh'), make('B/Meshes/Body','mesh'),
        make('A/Textures/T_A','texture'),
        {...make('A/Materials/MI_A','material'), selected:false, includedWithModel:true}
      ];
      window.startRelay = () => {
        const assets = relayItems;
        window.relayFixture = {project:atelierProject(), modName:'Relay fixture',
          included:assets, items:assets, excluded:[], profiles:[], groups:[], skipped:0, copyToMods:false};
        window.relayTimeOrigin = Date.now()/1000;
        AtelierExportReview.open(relayFixture, {});
        AtelierExportReview.start(relayFixture);
      };
      window.relayEvent = (kind, path, sequence, updated, project=atelierProject(), id='relay-fixture') => {
        const job = {id, project, updated:relayTimeOrigin+updated/1000, kind:'export', state:'running', stage:path ? 'Building ' + path.split('/').pop() : 'Packing…'};
        if (path) job.export_asset = {kind, game_rel:path, sequence};
        AtelierExportReview.attachJob(relayFixture, job);
      };
      startRelay();
    }""")

    def event(kind, path, sequence, age, pause=None):
        page.evaluate("""([kind, path, sequence, age, pause]) => {
          relayEvent(kind, path, sequence, age);
          if (pause === null) return;
          const node = document.querySelector('[data-export-relay-flight="' + kind + '"]');
          const animation = node.getAnimations()[0];
          animation.pause();
          animation.currentTime = pause;
        }""", [kind, path, sequence, age, pause])

    assert not flight.count()
    event('mesh', 'X/Meshes/Body', 1, 1)
    assert not flight.count(), "A shared filename must not qualify as exact match"
    event('mesh', 'B/Meshes/Body', 2, 2, 0 if report else None)
    expect(flight).to_have_count(1)
    expect(flight).to_have_attribute('data-export-relay-flight','mesh')
    relay_arc = flight.evaluate("""node => {
      const anim = node.getAnimations()[0];
      if (!anim) return null;
      const frames = anim.effect.getKeyframes();
      return {count: frames.length, duration: anim.effect.getTiming().duration,
        hasStretch: frames.some(k => /scale\\([^,]+,[^)]+\\)/.test(k.transform || ''))};
    }""")
    assert relay_arc and relay_arc['count'] >= 7 and relay_arc['hasStretch'], relay_arc
    # Verify continuous unwrapped tangent angles and uniform 4-function transform lists on right-to-left arcs.
    rtl_style = page.add_style_tag(content="""
      .export-review-modal[data-stage] .export-review-content {
        grid-template-columns: var(--export-stage-width, 188px) minmax(0, 1fr) !important;
      }
      .export-review-stage { grid-column: 1 !important; }
      .export-review-scroll { grid-column: 2 !important; }
    """)
    try:
        flight.evaluate("(node) => { node.getAnimations()[0].finish(); }")
        stage.evaluate("(node) => { node.getAnimations({subtree: true}).forEach(a => a.finish()); }")
        expect(stage).not_to_have_attribute('data-relay-fitting', '')
        event('material', 'A/Materials/MI_A', 3, 3, 0)
        expect(flight).to_have_attribute('data-export-relay-flight', 'material')
        rtl_check = flight.evaluate("""node => {
          const anim = node.getAnimations()[0];
          const re = /^translate3d\\([^)]+\\)\\s+rotate\\((-?[\\d.]+)deg\\)\\s+scale\\([^,]+,[^)]+\\)\\s+rotate\\((-?[\\d.]+)deg\\)$/;
          const frames = anim.effect.getKeyframes();
          const parsed = frames.map(k => {
            const m = re.exec(k.transform || '');
            return m ? [Number(m[1]), Number(m[2])] : null;
          });
          if (parsed.some(p => !p)) return {ok: false, reason: 'bad-list', transforms: frames.map(k => k.transform)};
          let maxStep1 = 0, maxStep2 = 0;
          for (let i = 1; i < parsed.length; i++) {
            maxStep1 = Math.max(maxStep1, Math.abs(parsed[i][0] - parsed[i - 1][0]));
            maxStep2 = Math.max(maxStep2, Math.abs(parsed[i][1] - parsed[i - 1][1]));
          }
          return {ok: maxStep1 <= 90 && maxStep2 <= 90, count: parsed.length, maxStep1, maxStep2};
        }""")
        assert rtl_check['ok'], rtl_check
    finally:
        flight.evaluate("(node) => { node.getAnimations()[0].cancel(); }")
        rtl_style.evaluate("node => node.remove()")
    # Restart a clean relay fixture for the remaining left-to-right relay assertions.
    page.evaluate("AtelierExportReview.finish(relayFixture, {ok: true, pak_path: 'exports/RTL.pak'})")
    modal.get_by_role('button', name='Close', exact=True).click()
    page.evaluate('startRelay()')
    event('mesh', 'B/Meshes/Body', 2, 2, 0 if report else None)
    expect(flight).to_have_count(1)
    expect(flight).to_have_attribute('data-export-relay-flight','mesh')
    expect(page.locator('#export-job-stage .export-relay-label')).to_have_attribute('title','B/Meshes/Body')
    if report:
        # Freeze only local visual evidence; production uses live SVG with WAAPI.
        for at in (0, 90, 170, 250, 289):
            flight.evaluate("(node, t) => {node.getAnimations()[0].currentTime=t;}", at)
            page.screenshot(path=str(report/f'export-relay-mesh-{at:03}.png'))
        flight.evaluate("(node) => node.getAnimations()[0].play()")
    expect(flight).to_have_count(0)
    expect(sockets).to_have_count(1)
    expect(sockets).to_have_attribute('data-relay-socket','mesh')
    expect(stage).to_have_attribute('data-relay-complexity','1')
    expect(stage).to_have_attribute('data-relay-count','1')
    mesh_shape = stage.locator('[data-relay-socket="mesh"] path')
    # A later level retains the same active mesh. Only the status text changes.
    page.evaluate("""() => {
      AtelierExportReview.attachJob(relayFixture, {id:'relay-fixture', project:atelierProject(),
        kind:'export', state:'running', updated:relayTimeOrigin+.0025, stage:'Building Body · detail level 2 of 4…',
        export_asset:{kind:'mesh', game_rel:'B/Meshes/Body', sequence:2}});
    }""")
    expect(page.locator('#export-job-stage .export-relay-label')).to_have_text(
        'Building Body · detail level 2 of 4… · B/Meshes/Body')
    expect(flight).to_have_count(0)
    # A docked socket runs its landing spring and keeps animating live in Tier 1 (Solo).
    mesh_shape.evaluate("""async node => {
      const spring = node.closest('[data-relay-spring]');
      if (!spring) throw new Error('Mesh socket has no landing spring');
      await Promise.allSettled(spring.getAnimations().map(animation => animation.finished));
    }""")
    solo_frames = mesh_shape.evaluate("""async node => {
      const samples = new Set();
      for (let i = 0; i < 8; i++) {
        samples.add(node.getAttribute('transform') || '');
        await new Promise(requestAnimationFrame);
      }
      return samples.size;
    }""")
    assert solo_frames >= 3, ('Solo docked piece should animate smoothly while building', solo_frames)
    before_fit_mesh = mesh_shape.bounding_box()
    page.evaluate("""() => {
      const host = document.querySelector('.export-review-stage');
      const observer = new MutationObserver(() => {
        if (!host.hasAttribute('data-relay-fitting')) return;
        for (const animation of host.getAnimations({subtree:true})) {
          if (!animation.effect?.target?.closest('.export-relay-layer')) continue;
          animation.pause();
          animation.currentTime = 70;
        }
        observer.disconnect();
      });
      observer.observe(host, {attributes:true, attributeFilter:['data-relay-fitting']});
    }""")
    event('texture', 'A/Textures/T_A', 3, 3, 140)
    expect(flight).to_have_count(1)
    expect(flight).to_have_attribute('data-export-relay-flight','texture')
    if report:
        page.screenshot(path=str(report/'export-relay-texture-140.png'))
    # Duplicate and out-of-order snapshots must keep that one flight.
    event('texture', 'A/Textures/T_A', 3, 3)
    event('mesh', 'B/Meshes/Body', 2, 2)
    expect(flight).to_have_count(1)
    expect(flight).to_have_attribute('data-export-relay-flight','texture')
    flight.evaluate("(node) => node.getAnimations()[0].finish()")
    # Adding a second piece escalates choreography to Tier 2 (Duo) and fires the peer spring.
    expect(sockets).to_have_count(2)
    expect(stage).to_have_attribute('data-relay-complexity','2')
    expect(stage).to_have_attribute('data-relay-count','2')
    peer = stage.locator('[data-relay-socket="mesh"][data-docked]')
    expect(stage).to_have_attribute('data-relay-fitting', '')
    peer_spring_tf = peer.evaluate("node => getComputedStyle(node.querySelector('[data-relay-spring]')).transform")
    assert peer_spring_tf and peer_spring_tf != 'none', ('Peer spring should recoil on arrival', peer_spring_tf, before_fit_mesh)
    if report:
        page.screenshot(path=str(report/'export-relay-peer-fit.png'))
    peer.evaluate('(node) => node.getAnimations({subtree:true}).forEach(a => a.finish())')
    expect(stage).not_to_have_attribute('data-relay-fitting', '')

    # A second distinct asset of an already-docked kind also feeds into the stage and raises relay count.
    event('mesh', 'A/Meshes/Body', 4, 4, 0)
    expect(flight).to_have_count(1)
    expect(flight).to_have_attribute('data-export-relay-flight','mesh')
    flight.evaluate("(node) => node.getAnimations()[0].finish()")
    stage.evaluate("(node) => node.getAnimations({subtree:true}).forEach(a => a.finish())")
    expect(sockets).to_have_count(2)
    expect(stage).to_have_attribute('data-relay-complexity','2')
    expect(stage).to_have_attribute('data-relay-count','3')

    event('material', 'A/Materials/MI_A', 5, 5, 140)
    expect(flight).to_have_attribute('data-export-relay-flight','material')
    if report:
        page.screenshot(path=str(report/'export-relay-material-140.png'))
    before = stage.bounding_box()
    page.evaluate("""() => {
      const host = document.querySelector('.export-review-stage');
      window.relayBeats = [];
      new MutationObserver(items => {
        for (const item of items) window.relayBeats.push(item.oldValue);
      }).observe(host, {attributes:true, attributeOldValue:true, attributeFilter:['data-north-star-beat']});
      relayEvent(null, null, 0, 6); // no fake item while packing
      AtelierExportReview.finish(relayFixture, {ok:true, pak_path:'exports/Relay.pak'});
      document.querySelector('[data-export-relay-flight="material"]').getAnimations()[0].play();
    }""")
    expect(modal.get_by_role('button', name='Show exported files')).to_be_enabled()
    expect(flight).to_have_count(0)
    expect(canvas).to_be_visible()
    expect(stage).to_have_attribute('data-north-star-beat','fitting')
    if report:
        page.screenshot(path=str(report/'export-relay-final-fit.png'))
    expect(stage).to_have_attribute('data-north-star-beat','contact')
    assert page.evaluate('relayBeats.includes("fitting") && !relayBeats.includes("assembly")')
    assert stage.bounding_box() == before
    assert sockets.count() == 0, "The contact canvas exclusively owns finishing"
    if report:
        page.screenshot(path=str(report/'export-relay-contact.png'))
    expect(canvas).to_have_count(0, timeout=4000)
    modal.get_by_role('button', name='Close', exact=True).click()

    # Exercise full 3-piece Triad complexity (orbit + morph) and smooth transitions into Warning (!) and Error (X).
    def check_smooth_outcome(outcome_payload, expected_state, shot_prefix):
        page.evaluate('startRelay()')
        for seq, (kind, path) in enumerate((('mesh', 'B/Meshes/Body'), ('texture', 'A/Textures/T_A'), ('material', 'A/Materials/MI_A')), start=1):
            event(kind, path, seq, seq, 0)
            flight.evaluate("(node) => node.getAnimations()[0].finish()")
            stage.evaluate("(node) => node.getAnimations({subtree:true}).forEach(a => a.finish())")
        expect(sockets).to_have_count(3)
        expect(stage).to_have_attribute('data-relay-complexity', '3')
        expect(stage).to_have_attribute('data-relay-count', '3')
        triad = stage.evaluate("""async host => {
          const tile = host.querySelector('[data-relay-socket="texture"] path');
          const disc = host.querySelector('[data-relay-socket="material"] circle');
          const ds = new Set(), tfs = new Set();
          for (let i = 0; i < 16; i++) {
            ds.add(tile.getAttribute('d'));
            tfs.add((tile.getAttribute('transform') || '') + '|' + (disc.getAttribute('transform') || ''));
            await new Promise(requestAnimationFrame);
          }
          return {morphPaths: ds.size, transforms: tfs.size};
        }""")
        assert triad['transforms'] >= 6 and triad['morphPaths'] >= 2, ('Triad should orbit and morph smoothly', triad)
        if report:
            page.screenshot(path=str(report / f'{shot_prefix}-triad.png'))
        # Finish into warning (!) or error (X) and verify live transition frames (not a static cut).
        page.evaluate("payload => AtelierExportReview.finish(relayFixture, payload)", outcome_payload)
        expect(stage).to_have_attribute('data-glyph-state', expected_state)
        expect(canvas).to_have_count(0)
        expect(modal.locator('[data-relay-socket]')).to_have_count(0)
        expect(stage).not_to_have_attribute('data-relay-complexity', '3')
        transition = stage.evaluate("""async host => {
          const blue = host.querySelector('svg [data-piece="blue"]');
          const teal = host.querySelector('svg [data-piece="teal"]');
          const disc = host.querySelector('svg [data-piece="disc"]');
          const seen = new Set();
          for (let i = 0; i < 18; i++) {
            seen.add([blue?.getAttribute('transform'), teal?.getAttribute('transform'), disc?.getAttribute('transform')].join('|'));
            await new Promise(requestAnimationFrame);
          }
          return seen.size;
        }""")
        assert transition >= 4, (f'Expected smooth animated transition into {expected_state}', transition)
        if report:
            page.wait_for_timeout(450)
            page.screenshot(path=str(report / f'{shot_prefix}-settled.png'))
        modal.get_by_role('button', name='Close', exact=True).click()
        # Reopening the recorded receipt stays still (no replay).
        page.locator('#export-last-result').evaluate('button => button.click()')
        expect(stage).to_have_attribute('data-glyph-state', expected_state)
        reopen_moves = stage.evaluate("""async host => {
          const blue = host.querySelector('svg [data-piece="blue"]');
          const seen = new Set();
          for (let i = 0; i < 8; i++) {
            seen.add(blue?.getAttribute('transform') || '');
            await new Promise(requestAnimationFrame);
          }
          return seen.size;
        }""")
        assert reopen_moves == 1, (f'Reopened {expected_state} receipt must stay still', reopen_moves)
        modal.get_by_role('button', name='Close', exact=True).click()

    check_smooth_outcome({'ok': True, 'pak_path': 'exports/Warn.pak', 'skipped': ['Fixture/T_A']}, 'warning', 'export-relay-warning')
    check_smooth_outcome({'ok': False, 'error': 'Fixture build error'}, 'error', 'export-relay-error')

    # Mid-flight error (1 piece docked, 2nd piece paused mid-air) cancels the flight and transitions smoothly into X.
    page.evaluate('startRelay()')
    event('texture', 'A/Textures/T_A', 1, 1, 0)
    flight.evaluate("(node) => node.getAnimations()[0].finish()")
    stage.evaluate("(node) => node.getAnimations({subtree:true}).forEach(a => a.finish())")
    event('material', 'A/Materials/MI_A', 2, 2, 120)
    expect(flight).to_have_count(1)
    page.evaluate("AtelierExportReview.finish(relayFixture, {ok: false, error: 'Mid-flight failure'})")
    expect(flight).to_have_count(0)
    expect(modal.locator('[data-relay-socket]')).to_have_count(0)
    expect(stage).to_have_attribute('data-glyph-state', 'error')
    midflight_moves = stage.evaluate("""async host => {
      const blue = host.querySelector('svg [data-piece="blue"]');
      const teal = host.querySelector('svg [data-piece="teal"]');
      const disc = host.querySelector('svg [data-piece="disc"]');
      const seen = new Set();
      for (let i = 0; i < 16; i++) {
        seen.add([blue?.getAttribute('transform'), teal?.getAttribute('transform'), disc?.getAttribute('transform')].join('|'));
        await new Promise(requestAnimationFrame);
      }
      return seen.size;
    }""")
    assert midflight_moves >= 4, ('Mid-flight failure should smoothly transition into X', midflight_moves)
    modal.get_by_role('button', name='Close', exact=True).click()

    # In Calm mode, relay stays suppressed and fresh warning/error still animates smoothly; in Off mode it stays still.
    page.locator('#settings-motion').select_option('calm', force=True)
    page.evaluate('startRelay()')
    event('texture', 'A/Textures/T_A', 1, 1)
    expect(flight).to_have_count(0)
    expect(sockets).to_have_count(0)
    page.evaluate("AtelierExportReview.finish(relayFixture, {ok: true, pak_path: 'exports/CalmWarn.pak', skipped: ['T_Calm']})")
    expect(stage).to_have_attribute('data-glyph-state', 'warning')
    calm_warn_moves = stage.evaluate("""async host => {
      const blue = host.querySelector('svg [data-piece="blue"]');
      const teal = host.querySelector('svg [data-piece="teal"]');
      const seen = new Set();
      for (let i = 0; i < 18; i++) {
        seen.add([blue?.getAttribute('transform'), teal?.getAttribute('transform')].join('|'));
        await new Promise(requestAnimationFrame);
      }
      return seen.size;
    }""")
    assert calm_warn_moves >= 3, ('Fresh warning in Calm should transition smoothly instead of hard-cutting', calm_warn_moves)
    modal.get_by_role('button', name='Close', exact=True).click()

    page.locator('#settings-motion').select_option('off', force=True)
    page.evaluate('startRelay()')
    page.evaluate("AtelierExportReview.finish(relayFixture, {ok: false, error: 'Off failure'})")
    expect(stage).to_have_attribute('data-glyph-state', 'error')
    off_err_moves = stage.evaluate("""async host => {
      const blue = host.querySelector('svg [data-piece="blue"]');
      const seen = new Set();
      for (let i = 0; i < 8; i++) {
        seen.add(blue?.getAttribute('transform') || '');
        await new Promise(requestAnimationFrame);
      }
      return seen.size;
    }""")
    assert off_err_moves == 1, ('Off mode error outcome must remain still', off_err_moves)
    modal.get_by_role('button', name='Close', exact=True).click()
    page.locator('#settings-motion').select_option('full', force=True)

    # High Contrast cut mid-relay clears live relay nodes synchronously.
    page.evaluate('startRelay()')
    event('texture', 'A/Textures/T_A', 1, 1, 0)
    flight.evaluate("(node) => node.getAnimations()[0].finish()")
    expect(sockets).to_have_count(1)
    page.evaluate("document.documentElement.dataset.palette = 'contrast'")
    expect(modal.locator('[data-relay-socket]')).to_have_count(0)
    expect(stage).not_to_have_attribute('data-relaying', '')
    page.evaluate("delete document.documentElement.dataset.palette")
    page.evaluate("AtelierExportReview.finish(relayFixture, {ok: false, cancelled: true})")
    modal.get_by_role('button', name='Close', exact=True).click()
    page.evaluate('startRelay()')
    modal.get_by_role('button', name='Hide', exact=True).click()
    event('texture', 'A/Textures/T_A', 1, 1)
    page.locator('#export-last-result').evaluate('button => button.click()')
    event('texture', 'A/Textures/T_A', 1, 1)
    expect(flight).to_have_count(0)
    expect(sockets).to_have_count(0)

    page.emulate_media(reduced_motion='reduce')
    event('mesh', 'B/Meshes/Body', 2, 2)
    expect(flight).to_have_count(0)
    expect(page.locator('#export-job-stage')).to_contain_text('B/Meshes/Body')
    page.evaluate("AtelierExportReview.finish(relayFixture, {ok:false,error:'Sample failure'})")
    expect(canvas).to_have_count(0)
    expect(modal.get_by_role('heading', name='Export failed')).to_be_visible()
    page.emulate_media(reduced_motion='no-preference')

    # Only the latest still-active event may follow the accepted departure.
    modal.get_by_role('button', name='Close', exact=True).click()
    viewport = page.viewport_size
    page.set_viewport_size({'width':405, 'height':395})
    # Resizing deliberately drops in-flight geometry. Wait for the resize
    # to settle before sending a fresh worker event at the new dimensions.
    page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    page.evaluate("""() => {
      startRelay();
      relayEvent('mesh','B/Meshes/Body',1,1);
      const node = document.querySelector('[data-export-relay-flight=mesh]');
      window.relayFirst = node;
      node?.getAnimations()[0].pause();
      relayEvent('texture','A/Textures/T_A',2,2);
      relayEvent('material','A/Materials/MI_A',3,3);
    }""")
    expect(flight).to_have_attribute('data-export-relay-flight','mesh')
    expect(page.locator('#export-job-stage .export-relay-label')).to_have_attribute('title','A/Materials/MI_A')
    assert flight.evaluate('node => window.relayFirst === node')
    flight.evaluate('(node) => node.getAnimations()[0].finish()')
    expect(flight).to_have_attribute('data-export-relay-flight','material')
    # Wait for the reopened modal's unfold spring so compact_stage measures the settled box.
    page.wait_for_function("document.querySelector('.export-review-modal')?.getAnimations().length === 0", timeout=4000)
    compact_stage = stage.bounding_box()
    page.evaluate("AtelierExportReview.finish(relayFixture,{ok:true,pak_path:'Compact.pak'})")
    expect(canvas).to_have_count(0)
    expect(stage).not_to_have_attribute('data-north-star-beat', 'contact')
    expect(modal.get_by_role('button', name='Show exported files')).to_be_enabled()
    assert stage.bounding_box() == compact_stage
    assert not modal.locator('[data-relay-socket]').count()
    if report:
        page.screenshot(path=str(report/'export-relay-compact-still.png'))
    modal.get_by_role('button', name='Close', exact=True).click()
    expect(canvas).to_have_count(0)
    page.set_viewport_size(viewport)


def check_assembly_preview(page):
    page.evaluate("openPaths()")
    # Exercise the documented tab. Asynchronous status rows above the
    # inspector in All can still change during a compact-to-wide resize.
    page.locator('#settings-tab-behaviour').click()
    view = page.locator('#assembly-preview')
    original_size = page.viewport_size
    page.set_viewport_size({"width": 600, "height": 550})
    view.locator('summary').click()
    expect(view.locator('canvas')).to_be_in_viewport(ratio=0.99)
    expect(view.locator('[data-time="1670"]')).to_be_in_viewport(ratio=0.99)
    expect(view.locator('[data-time="1810"]')).to_be_visible()
    page.set_viewport_size(original_size)
    view.evaluate("el => el.scrollIntoView({block:'center', behavior:'instant'})")
    canvas = view.locator('canvas')
    play = view.locator('[data-play]')
    slider = view.get_by_role('slider')
    contact = view.get_by_role('button', name='Contact close-up')
    # Leaving the visible pane returns the inspector to the finished mark.
    # Recheck the large layout before comparing two views of the same frame.
    expect(canvas).to_be_in_viewport(ratio=0.99)
    expect(slider).to_be_in_viewport(ratio=0.99)
    expect(slider).to_be_enabled()
    expect(slider).to_have_value('2200')
    rest = canvas.evaluate("node => node.toDataURL()")
    view.get_by_role('button', name='Impact').click()
    expect(slider).to_have_value('1670')
    impact = canvas.evaluate("node => node.toDataURL()")
    contact.click()
    expect(contact).to_have_attribute('aria-pressed', 'true')
    slider.focus()
    expect(slider).to_be_focused()
    expect(canvas).to_be_in_viewport(ratio=0.99)
    expect(slider).to_have_value('1670')
    assert canvas.evaluate("node => node.toDataURL()") != impact
    slider.press("ArrowRight")
    expect(slider).to_have_value('1671')
    expect(view.locator('.assembly-time')).to_have_text('1671 ms')
    view.get_by_role('button', name='Halftone').click()
    expect(slider).to_have_value('1810')
    view.get_by_role('combobox').select_option('0.25')
    contact_x = contact.bounding_box()['x']
    play.click()
    expect(play).to_have_text('Pause')
    assert abs(contact.bounding_box()['x'] - contact_x) < 1
    page.wait_for_function("document.querySelector('#assembly-preview input').valueAsNumber > 1810")
    play.click()
    expect(play).to_have_text('Resume')
    play.press('Escape')
    expect(play).to_be_focused()
    expect(slider).to_have_value('2200')
    assert canvas.evaluate("node => node.toDataURL()") == rest
    play.click()
    play.press('Escape')
    expect(play).to_have_text('Replay')
    expect(view).to_be_visible()
    play.click()
    page.emulate_media(forced_colors='active')
    expect(play).to_be_disabled()
    expect(slider).to_have_value('2200')
    page.emulate_media(forced_colors='none', reduced_motion='reduce')
    expect(slider).to_be_disabled()
    page.emulate_media(reduced_motion='no-preference')
    boot_btn = page.locator('#motion-preview [data-preview-boot]')
    expect(boot_btn).to_have_text('Startup assembly')
    for mode in ('calm', 'off', 'full'):
        page.locator('#settings-motion').select_option(mode, force=True)
        expect(play).to_be_enabled(enabled=mode == 'full')
        expect(boot_btn).to_be_enabled(enabled=mode == 'full')
        expect(slider).to_have_value('2200')
    boot_btn.click()
    expect(page.locator('#atelier-boot-stage')).to_be_visible()
    dismissed = page.evaluate("""() => {
      document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}));
      return document.getElementById('atelier-boot-stage') === null;
    }""")
    assert dismissed, 'Startup assembly preview must dismiss synchronously on keydown'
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
