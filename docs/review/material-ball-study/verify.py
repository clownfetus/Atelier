"""Run synthetic browser verification and capture the side-by-side image.

Uses Atelier's existing Playwright test dependency and vendored Three.js.
Starts a temporary loopback-only server; serves only study and 3D vendor files.
"""
from __future__ import annotations

import argparse
from base64 import b64decode
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

STUDY = Path(__file__).resolve().parent
IMPLICIT_REPO = STUDY.parents[2] if (STUDY.parents[2] / "gui/vendor/three").is_dir() else STUDY.parent / "atelier-ui"


def run(repo: Path, output: Path):
    repo = repo.resolve()
    vendor_dir = repo / "gui/vendor/three"
    assert (vendor_dir / "three.module.min.js").is_file(), "Atelier's vendored Three.js was not found."

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            route = urlsplit(self.path).path
            prefix = "/gui/vendor/three/"
            if route in ("/", "/index.html"):
                path = STUDY / "index.html"
            elif route == "/study.js":
                path = STUDY / "study.js"
            elif route.startswith(prefix):
                path = (vendor_dir / route[len(prefix):]).resolve()
                if not path.is_relative_to(vendor_dir):
                    return self.send_error(404)
            else:
                return self.send_error(404)
            if not path.is_file():
                return self.send_error(404)
            data = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript" if path.suffix == ".js" else
                             mimetypes.guess_type(path)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    output.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/"
    flags = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
    try:
        with sync_playwright() as playwright, playwright.chromium.launch(args=flags) as browser:
            page = browser.new_page(viewport={"width": 1112, "height": 840})
            requests = []
            rejects = []
            page.on("request", lambda request: requests.append(request.url))
            page.on("pageerror", lambda error: rejects.append(str(error)))
            page.goto(url, wait_until="networkidle")
            assert not any("/gui/vendor/" in request for request in requests)
            assert page.evaluate("study.metrics.contexts") == 0
            before = page.locator(".file:not(.unsupported) .stripe").evaluate_all(
                "(nodes) => nodes.map(node => getComputedStyle(node).backgroundImage)"
            )
            assert len(before) == 2 and before[0] == before[1] != "none"
            page.get_by_role("button", name="Woven copper").click()
            expect(page.locator("#stage img")).to_be_visible()
            first = page.locator("#stage img").get_attribute("src")
            expect(page.locator(".file[data-id='enamel'] .stripe")).to_be_visible()
            page.get_by_role("button", name="Enamel scales").click()
            expect(page.locator("#compare")).to_be_visible()
            second = page.locator("#stage img").get_attribute("src")
            assert first != second and min(len(first), len(second)) > 10000
            difference = page.evaluate("""async ([a,b]) => {
                const images = await Promise.all([a,b].map(src => {
                    const img = new Image(); img.src=src; return img.decode().then(()=>img);
                }));
                const canvas = document.createElement('canvas'); canvas.width = canvas.height = 224;
                const ctx = canvas.getContext('2d',{willReadFrequently:true});
                const [left,right] = images.map(img => {
                    ctx.clearRect(0,0,224,224);ctx.drawImage(img,0,0);return ctx.getImageData(0,0,224,224).data;
                });
                let opaque=0, changed=0;
                for(let i=0;i<left.length;i+=4) if(left[i+3]>250 && right[i+3]>250) {
                    opaque++;
                    if(Math.abs(left[i]-right[i])+Math.abs(left[i+1]-right[i+1])+Math.abs(left[i+2]-right[i+2])>24) changed++;
                }
                return {opaque, changed, percent:Math.round(100*changed/opaque)};
            }""", [first, second])
            assert difference["opaque"] > 25_000 and difference["percent"] > 25, difference
            for label, src in (("weave", first), ("enamel", second)):
                (output / f"{label}.png").write_bytes(b64decode(src.split(",", 1)[1]))
            page.get_by_role("button", name="Woven copper").click()
            expect(page.locator("#stage img")).to_have_attribute("src", first)
            assert page.evaluate("study.metrics.renders") == 2
            assert page.evaluate("study.metrics.hits") == 1
            assert page.evaluate("study.metrics.contexts") == 1
            page.screenshot(path=output / "material-ball-comparison.png", full_page=True)
            page.get_by_role("button", name="Translucent glass").click()
            expect(page.locator("#status")).to_have_text("Preview on the model instead.")
            expect(page.locator("#stage img")).to_have_count(0)
            assert page.evaluate("study.metrics.renders") == 2
            no_webgl = browser.new_page(viewport={"width": 720, "height": 800})
            no_webgl.add_init_script("""(() => {
              const original = HTMLCanvasElement.prototype.getContext;
              HTMLCanvasElement.prototype.getContext = function(kind, ...args) {
                return /webgl/.test(kind) ? null : original.call(this,kind,...args);
              };
            })()""")
            no_webgl.goto(url)
            no_webgl.get_by_role("button", name="Woven copper").click()
            expect(no_webgl.locator("#status")).to_have_text("Preview unavailable.")
            expect(no_webgl.locator(".file[data-id='weave'] .stripe")).to_be_visible()
            no_webgl.close()
            race = browser.new_page(viewport={"width": 600, "height": 850})
            race.goto(url)
            race.wait_for_function("window.study")
            race.evaluate("Promise.all([study.select('weave',{delay:120}), study.select('enamel')])")
            expect(race.locator("#stage img")).to_have_attribute("alt", "Enamel scales preview on a generic sphere")
            assert race.evaluate("study.metrics.renders") == 1
            assert race.evaluate("study.cache.has('weave')") is False
            assert all(request.startswith(url) for request in requests), requests
            assert not rejects, rejects
            metrics = page.evaluate("study.metrics")
            result = {"pixel_comparison": difference, "renderer": metrics,
                      "raster_bytes": [len((output / f"{label}.png").read_bytes()) for label in ("weave", "enamel")],
                      "checks": ["no 3D fetch/context on entry", "identical parameter stripes before opening",
                                 "different raster pixels from texture maps", "one graphics context",
                                 "cached reopen had zero additional renders", "unsupported shader fallback",
                                 "no WebGL fallback kept parameter stripes", "rapid selection ignored stale result"]}
            (output / "verification.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(result, indent=2))
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, default=IMPLICIT_REPO, help="Atelier checkout for vendored Three.js.")
    parser.add_argument("--output", type=Path, required=True, help="Write evidence to a separate directory.")
    options = parser.parse_args()
    run(options.repo, options.output)
