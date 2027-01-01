# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Regenerate the lossless, neutral PMREM used by both Three preview contexts.

Run with the browser smoke environment on Windows. Driver rounding may differ.
Refresh the pinned revision and compare the two lighting paths when upgrading Three.
"""
import argparse
import base64
import gzip
from pathlib import Path

from playwright.sync_api import sync_playwright

GUI = Path(__file__).resolve().parents[1] / "gui"
DESTINATION = GUI / "studio-room-r185.bin"

BAKE = """async () => {
  const T = await import('./vendor/three/three.module.min.js');
  const {RoomEnvironment} = await import('./vendor/three/jsm/environments/RoomEnvironment.js');
  const renderer = new T.WebGLRenderer({alpha:true, antialias:true});
  renderer.toneMapping = T.ACESFilmicToneMapping;
  const room = new RoomEnvironment(), generator = new T.PMREMGenerator(renderer);
  const output = generator.fromScene(room, .04);
  const w = output.width, h = output.height;
  const pixels = new Uint16Array(w*h*4);
  renderer.readRenderTargetPixels(output, 0, 0, w, h, pixels);
  if (T.REVISION !== '185' || w !== 768 || h !== 1024 || renderer.getContext().getError()) {
    throw new Error('Review the new Three PMREM format or check GPU availability.');
  }
  const file = await new Response(new Blob([pixels]).stream().pipeThrough(new CompressionStream('gzip'))).blob();
  return new Promise(resolve => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(',')[1]);
    reader.readAsDataURL(file);
  });
}"""


def serve(route):
    name = route.request.url.removeprefix("http://localhost/")
    if not name:
        route.fulfill(content_type="text/html", body=(
            '<script type="importmap">{"imports":{"three":"./vendor/three/three.module.min.js"}}</script>'))
    elif name.endswith(".js") and (GUI / name).resolve().is_relative_to(GUI / "vendor/three"):
        route.fulfill(content_type="text/javascript", path=GUI / name)
    else:
        route.abort()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Compare the current GPU output without writing.")
    args = parser.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page()
        page.route("**/*", serve)
        page.goto("http://localhost/")
        pixels = gzip.decompress(base64.b64decode(page.evaluate(BAKE)))
        browser.close()
    if (len(pixels) != 768 * 1024 * 8 or pixels[0::8] != pixels[2::8] or pixels[0::8] != pixels[4::8]
            or pixels[1::8] != pixels[3::8] or pixels[1::8] != pixels[5::8] or any(pixels[6::8])
            or set(pixels[7::8]) != {0, 60}):
        raise ValueError("The room is no longer neutral. Revisit the preview format.")
    packed = pixels[0::8] + pixels[1::8] + pixels[7::8]
    if args.check:
        if gzip.decompress(DESTINATION.read_bytes()) != packed:
            raise ValueError("GPU output differs from the bundled room.")
        print("All 786,432 linear RGBA16F samples match the live Three room.")
    else:
        DESTINATION.write_bytes(gzip.compress(packed, compresslevel=9, mtime=0))


if __name__ == "__main__":
    main()
