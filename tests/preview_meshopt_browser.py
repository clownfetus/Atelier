# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Benchmark Model Studio's real preview route and loader with an animated GLB.

Uses private, generated assets and Chromium WebGL, not the installed game.
Run with a development venv: python tests/preview_meshopt_browser.py
Pass --chromium /path/to/chromium to use a local executable or --fixture
/path/to/model.glb for an existing self-contained, standard GLB.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import struct
import sys
import tempfile
import threading
from unittest.mock import patch
from wsgiref.simple_server import WSGIRequestHandler

import numpy as np
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def fixture(width):
    binary = bytearray()
    views, accessors = [], []

    def add(data, kind, component, stride=None, target=None, bounds=False):
        binary.extend(b"\0" * (-len(binary) % 4))
        view = {"buffer": 0, "byteOffset": len(binary), "byteLength": data.nbytes}
        if stride:
            view["byteStride"] = stride
        if target:
            view["target"] = target
        binary.extend(data.tobytes())
        accessor = {"bufferView": len(views), "componentType": component, "count": len(data), "type": kind}
        if bounds:
            accessor.update(min=data[:, :3].min(axis=0).tolist(), max=data[:, :3].max(axis=0).tolist())
        views.append(view)
        accessors.append(accessor)
        return len(accessors) - 1

    u, v = np.meshgrid(np.linspace(0, 1, width, dtype="<f4"), np.linspace(0, 1, width, dtype="<f4"))
    u, v = u.ravel(), v.ravel()
    xyz_uv = np.column_stack([u * 2 - 1, v * 2 - 1, np.sin(u * 12) * np.cos(v * 8) / 4, u, v]).astype("<f4")
    position = add(xyz_uv, "VEC3", 5126, stride=20, target=34962, bounds=True)
    texcoord = len(accessors)
    accessors.append({"bufferView": 0, "byteOffset": 12, "componentType": 5126, "count": len(u), "type": "VEC2"})
    normal = add(np.tile(np.array([0, 0, 1], dtype="<f4"), (len(u), 1)), "VEC3", 5126, target=34962)
    joints = add(np.zeros((len(u), 4), dtype="<u2"), "VEC4", 5123, target=34962)
    weights = add(np.tile(np.array([1, 0, 0, 0], dtype="<f4"), (len(u), 1)), "VEC4", 5126, target=34962)
    grid = np.arange(width * width, dtype="<u4").reshape(width, width)
    a, b, c, d = (part.ravel() for part in (grid[:-1, :-1], grid[:-1, 1:], grid[1:, :-1], grid[1:, 1:]))
    indices = add(np.column_stack([a, b, c, c, b, d]).ravel().astype("<u4"), "SCALAR", 5125, target=34963)
    bind = add(np.eye(4, dtype="<f4").reshape(1, 16), "MAT4", 5126)
    times = np.linspace(0, 1, 600, dtype="<f4")
    time = add(times, "SCALAR", 5126)
    accessors[time].update(min=[0], max=[1])
    radians = np.sin(times * np.pi) / 2
    motion = add(np.column_stack([times * 0, np.sin(radians), times * 0, np.cos(radians)]).astype("<f4"), "VEC4", 5126)
    model = {
        "asset": {"version": "2.0"}, "buffers": [{"byteLength": len(binary)}], "bufferViews": views, "accessors": accessors,
        "scene": 0, "scenes": [{"nodes": [0, 1]}],
        "nodes": [{"name": "Character", "mesh": 0, "skin": 0}, {"name": "Hand", "children": [2]},
                  {"name": "Sceptre attachment", "translation": [0.3, 0.1, 0.2]}],
        "meshes": [{"primitives": [{"indices": indices, "attributes": {"POSITION": position, "NORMAL": normal,
                   "TEXCOORD_0": texcoord, "JOINTS_0": joints, "WEIGHTS_0": weights}}]}],
        "skins": [{"inverseBindMatrices": bind, "joints": [1]}],
        "animations": [{"name": "Idle", "samplers": [{"input": time, "output": motion}],
                        "channels": [{"sampler": 0, "target": {"node": 1, "path": "rotation"}}]}],
    }
    metadata = json.dumps(model).encode()
    metadata += b" " * (-len(metadata) % 4)
    return (struct.pack("<4sIIII", b"glTF", 2, 28 + len(metadata) + len(binary), len(metadata), 0x4E4F534A)
            + metadata + struct.pack("<II", len(binary), 0x004E4942) + binary)


HARNESS = """<!DOCTYPE html><script type=importmap>
{"imports":{"three":"/static/vendor/three/three.module.min.js","three/addons/":"/static/vendor/three/jsm/"}}
</script><script type=module>
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { createPreviewGltfLoader } from '/static/viewport-preview-gltf.js';
const renderer = new THREE.WebGLRenderer();
renderer.setSize(352, 352);
document.body.appendChild(renderer.domElement);
const camera = new THREE.PerspectiveCamera(45, 1, .01, 1000);
const light = new THREE.HemisphereLight(0xffffff, 0xffffff, 2);
window.check = async (enabled, rel, snapshots) => {
  const timer = performance.now();
  const load = createPreviewGltfLoader(new GLTFLoader(), enabled);
  const url = '/api/model_gltf?game_rel=' + encodeURIComponent(rel);
  const gltf = await load(url);
  const parsed = performance.now() - timer;
  const bounds = new THREE.Box3().setFromObject(gltf.scene);
  const size = Math.max(bounds.getSize(new THREE.Vector3()).length(), 0.5);
  const center = bounds.getCenter(new THREE.Vector3());
  camera.position.copy(center).add(new THREE.Vector3(size * .2, size * .2, size));
  camera.lookAt(center);
  const mixer = new THREE.AnimationMixer(gltf.scene);
  if (gltf.animations.length) {
    mixer.clipAction(gltf.animations[0]).play();
    mixer.setTime(0.4);
  }
  gltf.scene.add(light);
  renderer.render(gltf.scene, camera);
  // The following animation frame is the next display opportunity, not a GPU timestamp.
  const submitted = performance.now() - timer;
  await new Promise(requestAnimationFrame);
  const nextFrame = performance.now() - timer;
  const views = gltf.parser.json.bufferViews;
  const extension = 'EXT_meshopt_compression';
  const count = views.filter(view => view.extensions?.[extension]).length;
  const resource = performance.getEntriesByName(location.origin + url +
    (count ? '&compression=meshopt' : '')).at(-1);
  const result = {copies: count, bytes: resource?.encodedBodySize, parsed, submitted, nextFrame};
  if (snapshots) {
    const sha = async buffer => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', buffer)));
    result.views = await Promise.all(views.map((_, i) => gltf.parser.getDependency('bufferView', i).then(sha)));
    result.pose = [];
    gltf.scene.traverse(node => {
      if (node.isBone || node.name.toLowerCase().includes('attachment')) result.pose.push([node.name, node.matrixWorld.toArray()]);
    });
    result.clips = gltf.animations.map(clip => [clip.name, clip.duration, clip.tracks.map(track => track.name)]);
  }
  gltf.scene.traverse(node => {
    node.geometry?.dispose();
    for (const item of [node.material].flat().filter(Boolean)) item.dispose();
  });
  return result;
};
</script><body></body>"""


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    parser.add_argument("--fixture", action="append", type=Path, default=[])
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="atelier-meshopt-bench-") as folder:
        os.environ["ATELIER_DATA_DIR"] = folder
        from atelier.web.app import local_server
        from atelier.web import routes as R

        assets = {}
        for width in (120, 360):
            path = Path(folder) / f"animated-{width}.glb"
            path.write_bytes(fixture(width))
            assets[path.stem] = path
        assets.update({p.stem: p.resolve(strict=True) for p in args.fixture})
        originals = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in assets.items()}
        try:
            with patch.object(R, "_model_glb", side_effect=lambda rel, **_: str(assets[rel])), \
                 local_server(R.app, QuietHandler) as server, sync_playwright() as play:
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    browser = play.chromium.launch(executable_path=args.chromium,
                                                    args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
                    origin = f"http://127.0.0.1:{server.server_port}"
                    page = browser.new_page()
                    assert page.request.get(origin + server.session.launch_path).ok
                    page.route(origin + "/meshopt-benchmark", lambda route: route.fulfill(body=HARNESS, content_type="text/html"))
                    page.goto(origin + "/meshopt-benchmark")
                    page.wait_for_function("typeof window.check === 'function'")
                    for name in assets:
                        def check(enabled, snapshots=False):
                            return page.evaluate("args => window.check(...args)", [enabled, name, snapshots])
                        plain, candidate = check(False, True), check(True, True)
                        for key in ("views", "clips", "pose"):
                            assert plain[key] == candidate[key], (name, key)
                        if name.startswith("animated-"):
                            assert not plain["copies"] and candidate["copies"], name
                            assert candidate["bytes"] < plain["bytes"], (plain["bytes"], candidate["bytes"])
                        print(name, "first loads (plain then meshopt)", {key: [round(r[key], 1) for r in (plain, candidate)]
                                             for key in ("bytes", "parsed", "nextFrame")}, "parity confirmed")
                        samples = [[], []]
                        for i in range(args.runs):
                            for mode in ((0, 1) if i % 2 == 0 else (1, 0)):
                                samples[mode].append(check(bool(mode)))
                        print(name, "warm medians (plain, meshopt)", {
                            key: [round(statistics.median(r[key] for r in runs), 1) for runs in samples]
                            for key in ("bytes", "parsed", "submitted", "nextFrame")})
                    compressed = "**/api/model_gltf?*compression=meshopt"
                    page.route(compressed, lambda route: route.fulfill(body=b"not a GLB"))
                    try:
                        result = check(True)
                    finally:
                        page.unroute(compressed)
                    assert not result["copies"], "broken compressed response didn't fall back"
                    print("Corrupt response fell back to plain transport")
                    browser.close()
                finally:
                    server.shutdown()
                    worker.join()
        finally:
            R._observer.stop()
            R._observer.join()
        assert originals == {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in assets.items()}
        print("All source GLBs unchanged.")


if __name__ == "__main__":
    main()
