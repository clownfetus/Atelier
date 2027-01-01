// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

const enginePlane = '/Engine/BasicShapes/Plane';
const radians = THREE.MathUtils.degToRad;

function transform(object, {location, rotation, scale}) {
  if (location) object.position.set(location[0], location[2], location[1]).multiplyScalar(.01);
  if (rotation) {
    const [pitch, yaw, roll] = rotation.map(radians);
    // Unreal is Z-up and +X-forward. The native glTF exporter uses (X, Z, Y).
    object.rotation.set(roll, -yaw, pitch, 'YZX');
  }
  if (scale) object.scale.set(scale[0], scale[2], scale[1]);
}

function addNodes(scene, nodes) {
  const objects = new Map();
  const visiting = new Set();
  function add(id) {
    if (objects.has(id)) return objects.get(id);
    const node = nodes[id];
    if (!node || visiting.has(id)) return scene;
    visiting.add(id);
    const object = new THREE.Group();
    object.name = node.actor || node.name || '';
    object.visible = node.visible !== false;
    transform(object, node);
    add(node.parent).add(object);
    visiting.delete(id);
    objects.set(id, object);
    return object;
  }
  for (const id of Object.keys(nodes)) add(id);
  return objects;
}

function makeCamera(bundle, scene, nodes) {
  function hasPose(nodes, id) {
    const visited = new Set();
    while (nodes[id] && !visited.has(id)) {
      const node = nodes[id];
      if (node.location || node.rotation) return true;
      visited.add(id);
      id = node.parent;
    }
    return false;
  }
  const chosen = bundle.config?.cameras.find(camera =>
    bundle.config.nodes[camera.node]?.actor?.startsWith('CommonCenter_Stand_Camera')
    && hasPose(bundle.config.nodes, camera.node));
  const entry = bundle.world.cameras.find(camera => camera.node === bundle.world.entry_camera);
  const fallback = bundle.world.cameras.find(camera => hasPose(bundle.world.nodes, camera.node));
  const source = entry || chosen || fallback;
  if (!source) return null;
  const camera = new THREE.PerspectiveCamera(45, source.aspect, .04, 1500);
  camera.rotation.y = -Math.PI / 2;
  if (source === chosen) {
    const config = addNodes(scene, bundle.config.nodes);
    config.get(source.node)?.add(camera);
  } else {
    nodes.get(source.node)?.add(camera);
  }
  return {camera, source};
}

export async function loadGalleryScene(bundle, {fetch, signal}, reduced) {
  if (bundle?.schema !== 1 || !Object.keys(bundle.materials || {}).length) return null;
  const scene = new THREE.Scene();
  const objects = addNodes(scene, bundle.world.nodes);
  const view = makeCamera(bundle, scene, objects);
  if (!view) return null;

  const resources = new Set(), images = new Map(), materials = new Map(), models = new Map();
  const moving = [];
  const loader = new GLTFLoader();
  let ready = 0;
  const cleanup = () => { for (const resource of resources) resource.dispose(); resources.clear(); };

  function image(path) {
    if (!images.has(path)) {
      const query = new URLSearchParams({game_rel: path, original: '1', max_dim: '2048'});
      images.set(path, (async () => {
        const response = await fetch('/api/texture_png?' + query);
        if (!response.ok) throw new Error('Stage texture unavailable');
        return createImageBitmap(await response.blob(), {premultiplyAlpha: 'none', colorSpaceConversion: 'none'});
      })());
    }
    return images.get(path);
  }

  function material(path) {
    if (!materials.has(path)) materials.set(path, (async () => {
      const recipe = bundle.materials[path];
      if (!recipe) return null;
      const [colour, mask] = await Promise.all([image(recipe.texture), recipe.mask && image(recipe.mask)]);
      const map = new THREE.Texture(colour);
      map.colorSpace = THREE.SRGBColorSpace;
      map.needsUpdate = true;
      resources.add(map);
      let alphaMap = null;
      if (mask) {
        alphaMap = new THREE.Texture(mask);
        alphaMap.needsUpdate = true;
        resources.add(alphaMap);
      }
      const [u, v] = recipe.uv_tile || [1, 1];
      const [du, dv, x, y] = recipe.uv_motion || [0, 0, 0, 0];
      map.repeat.set(u, v);
      map.offset.set(x, y);
      if (recipe.uv_tile || recipe.uv_motion) map.wrapS = map.wrapT = THREE.RepeatWrapping;
      if (du || dv) moving.push({map, du, dv, x, y});
      const [r, g, b] = recipe.tint || [1, 1, 1];
      const surface = new THREE.MeshBasicMaterial({map, alphaMap, color: new THREE.Color(r, g, b),
        transparent: !!recipe.transparent, depthWrite: !recipe.transparent, toneMapped: false,
        side: recipe.two_sided ? THREE.DoubleSide : THREE.FrontSide, alphaTest: recipe.alpha_test || 0,
        opacity: THREE.MathUtils.clamp(recipe.opacity ?? 1, 0, 1)});
      resources.add(surface);
      return surface;
    })());
    return materials.get(path);
  }

  function model(path) {
    if (!models.has(path)) models.set(path, (async () => {
      if (path === enginePlane) {
        const geometry = new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2);
        const uv = geometry.attributes.uv;
        for (let i = 0; i < uv.count; i++) uv.setY(i, 1 - uv.getY(i));
        resources.add(geometry);
        return new THREE.Mesh(geometry, []);
      }
      const query = new URLSearchParams({game_rel: path, original: '1'});
      const response = await fetch('/api/model_gltf?' + query);
      if (!response.ok) throw new Error('Stage mesh unavailable');
      const {scene: mesh} = await loader.parseAsync(await response.arrayBuffer(), '');
      mesh.traverse(child => {
        if (!child.isMesh) return;
        resources.add(child.geometry);
        for (const original of [].concat(child.material)) resources.add(original);
      });
      return mesh;
    })());
    return models.get(path);
  }

  const items = Object.entries(bundle.world.nodes).filter(([, node]) =>
    node.visible && node.mesh && node.materials?.some(path => bundle.materials[path]));
  // Group repeated meshes and textures while keeping archive work bounded.
  let cursor = 0;
  await Promise.all(Array.from({length: Math.min(4, items.length)}, async () => {
    while (!signal.aborted && cursor < items.length) {
      const [id, node] = items[cursor++];
      try {
        const surfaces = await Promise.all(node.materials.map(path => material(path).catch(() => null)));
        if (!surfaces.some(Boolean)) continue;
        const object = (await model(node.mesh)).clone(true);
        let section = 0;
        const visible = [];
        object.traverse(child => {
          if (!child.isMesh) return;
          const cookedSlot = child.material?.userData?.atelier_slot_index;
          const position = section++;
          child.material = surfaces[Number.isInteger(cookedSlot) ? cookedSlot : position];
          child.visible = !!child.material;
          if (child.visible) visible.push(child);
        });
        if (visible.length) {
          objects.get(id)?.add(object);
          ready++;
        }
      } catch { /* A missing component leaves the remaining placed components usable. */ }
    }
  }));
  let emblem = null;
  if (ready && bundle.emblem && !signal.aborted) {
    try {
      const bitmap = await image(bundle.emblem);
      const texture = new THREE.Texture(bitmap);
      texture.colorSpace = THREE.SRGBColorSpace;
      texture.needsUpdate = true;
      const geometry = new THREE.PlaneGeometry(2, 2);
      const uv = geometry.attributes.uv;
      for (let i = 0; i < uv.count; i++) uv.setY(i, 1 - uv.getY(i));
      const material = new THREE.MeshBasicMaterial({map: texture, transparent: true, depthWrite: false,
        depthTest: false, toneMapped: false, opacity: .88});
      const mesh = new THREE.Mesh(geometry, material);
      mesh.frustumCulled = false;
      const overlay = new THREE.Scene();
      overlay.add(mesh);
      const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, .1, 2);
      camera.position.z = 1;
      resources.add(texture).add(geometry).add(material);
      emblem = {mesh, overlay, camera, aspect: bitmap.width / bitmap.height};
    } catch { /* The stage itself can still render. */ }
  }
  const dispose = () => {
    cleanup();
    for (const pending of images.values()) pending.then(bitmap => bitmap.close(), () => {});
  };
  if (signal.aborted || !ready) { dispose(); return null; }
  const time = performance.now();
  let aspect = 0;
  return {dispose, level: bundle.level, ready, moving: moving.length,
    render(renderer, width, height) {
      const next = width / Math.max(height, 1);
      if (next !== aspect) {
        aspect = next;
        const halfHorizontal = Math.tan(radians(view.source.fov) * .5);
        // Keep the authored vertical framing and let wider windows show more of the stage.
        view.camera.fov = THREE.MathUtils.radToDeg(Math.atan(halfHorizontal / view.source.aspect) * 2);
        view.camera.aspect = aspect;
        view.camera.updateProjectionMatrix();
      }
      const seconds = reduced() ? 0 : (performance.now() - time) / 1000;
      for (const {map, du, dv, x, y} of moving) map.offset.set(x + du * seconds, y + dv * seconds);
      renderer.render(scene, view.camera);
      if (emblem) {
        const scale = Math.min(.91, .85 * emblem.aspect / aspect);
        emblem.mesh.scale.set(scale, scale * aspect / emblem.aspect, 1);
        const clear = renderer.autoClear;
        try {
          renderer.autoClear = false;
          renderer.render(emblem.overlay, emblem.camera);
        } finally { renderer.autoClear = clear; }
      }
    }};
}
