# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Verify a real secondary Audio Studio audition without moving its playhead."""

import io
import wave
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect


def run_audio_skim_checks(context, url, checks):
    page = context.new_page()
    audio = io.BytesIO()
    with wave.open(audio, "wb") as stream:
        stream.setparams((1, 2, 8000, 16000, "NONE", "not compressed"))
        stream.writeframes(bytes(32000))
    sample = audio.getvalue()
    theme = {"game_rel": "Audio/Streams/FixtureOne", "media_id": "10001", "kind": "stream",
             "label": "Fixture clip", "edited": False,
             "wem": {"codec": "PCM", "sample_rate": 8000, "duration": 2, "channels": 1},
             "original_wave": {"duration": 2, "peaks": [.1, .2, .42, .12]}}
    page.add_init_script("""(() => {
      const Original = window.Audio;
      const play = HTMLMediaElement.prototype.play;
      window.skimInstances = [];
      window.skimPlays = [];
      window.Audio = function(...args) {
        const instance = new Original(...args);
        window.skimInstances.push(instance);
        return instance;
      };
      HTMLMediaElement.prototype.play = function() {
        if (this.dataset.atelierAudioSkim === 'true')
          window.skimPlays.push({time:this.currentTime, source:this.currentSrc || this.src});
        return play.call(this);
      };
    })();""")
    page.route("**/api/audio/catalog*", lambda route: route.fulfill(json={
        "ok": True, "banks": [], "streams": [theme], "tools": {}}))
    page.route("**/api/audio/labels/**", lambda route: route.fulfill(json={"ok": True, "clips": []}))

    def clip(route):
        rel = parse_qs(urlsplit(route.request.url).query)["game_rel"][0]
        route.fulfill(json={**theme, "ok": True, "game_rel": rel})

    page.route("**/api/audio/clip?*", clip)
    page.route("**/api/audio/wav?*", lambda route: route.fulfill(body=sample, content_type="audio/wav"))
    try:
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_function("Boolean(window.AtelierAudioStudio && window.atelierProject)")
        page.evaluate("""async path => {
          document.querySelectorAll('#project-overlay,#setup-overlay').forEach(e=>e.classList.remove('active'));
          await window.AtelierAudioStudio.openClip(path);
        }""", theme["game_rel"])
        seek = page.get_by_role("slider", name="Playback position")
        wrap = page.locator("#as-wave-wrap")
        loop = page.get_by_role("button", name="Loop", exact=True)
        skim = page.get_by_role("button", name="Skim audio", exact=True)
        control = page.get_by_role("slider", name="Skim position")
        marker = page.locator("#as-skim-marker")
        expect(seek).to_be_visible()
        seek.press("PageUp")
        expect(seek).to_have_attribute("aria-valuenow", "10")
        loop.click()
        expect(loop).to_have_attribute("aria-pressed", "true")
        page.wait_for_function("""() => {
          const main = skimInstances.find(a => a.dataset.atelierAudioSkim !== 'true');
          return main?.readyState >= 1 && !main.seeking;
        }""")
        transport_state = page.evaluate("""() => {
          const main = skimInstances.find(a => a.dataset.atelierAudioSkim !== 'true');
          return [main.currentTime, main.loop, main.paused];
        }""")

        wrap.hover()
        assert page.evaluate("skimPlays.length") == 0
        expect(skim).to_have_attribute("aria-pressed", "false")
        expect(control).to_have_count(0)
        skim.click()
        expect(skim).to_have_attribute("aria-pressed", "true")
        expect(control).to_be_visible()
        bounds = wrap.bounding_box()
        page.mouse.move(bounds["x"] + bounds["width"] * .75, bounds["y"] + 25)
        expect(marker).to_be_visible()
        page.wait_for_function("skimPlays.length === 1")
        heard_at = page.evaluate("skimPlays[0]")
        assert 1.35 < heard_at["time"] < 1.7, (
            heard_at, control.input_value(), page.locator("#as-skim-controls output").text_content(),
            page.evaluate("""skimInstances.map(a => ({time:a.currentTime, duration:a.duration,
              seeking:a.seeking, seekable:a.seekable.length, source:a.currentSrc}))""")
        )
        expect(seek).to_have_attribute("aria-valuenow", "10")
        expect(loop).to_have_attribute("aria-pressed", "true")
        assert page.evaluate("""() => {
          const main = skimInstances.find(a => a.dataset.atelierAudioSkim !== 'true');
          return [main.currentTime, main.loop, main.paused];
        }""") == transport_state
        page.locator("#as-time").hover()
        expect(marker).to_be_hidden()
        assert page.evaluate("skimInstances.filter(a => a.dataset.atelierAudioSkim === 'true').every(a => a.paused)")

        page.emulate_media(reduced_motion="reduce", forced_colors="active")
        control.press("End")
        expect(control).to_have_value("100")
        expect(seek).to_have_attribute("aria-valuenow", "10")
        page.wait_for_function("skimPlays.length === 2")
        control.press("Escape")
        expect(skim).to_have_attribute("aria-pressed", "false")
        expect(skim).to_be_focused()
        expect(seek).to_be_visible()

        # Changing the exact clip while a sample is scheduled must not play
        # the old clip when its metadata/audio eventually becomes ready.
        skim.click()
        before = page.evaluate("skimPlays.length")
        page.evaluate("""() => {
          const wrap = document.querySelector('#as-wave-wrap');
          const b = wrap.getBoundingClientRect();
          wrap.dispatchEvent(new PointerEvent('pointermove', {
            bubbles:true, pointerType:'mouse', clientX:b.left+b.width*.6
          }));
          void AtelierAudioStudio.openClip('Audio/Streams/FixtureTwo');
        }""")
        expect(skim).to_have_attribute("aria-pressed", "false")
        expect(seek).to_have_attribute("aria-valuenow", "0")
        page.wait_for_timeout(240)
        assert page.evaluate("skimPlays.length") == before
        checks.append("Audio skimming is opt-in and isolated; mouse and keyboard never change the actual playhead or loop, and Escape, leave and clip changes cancel")
    finally:
        page.close()
