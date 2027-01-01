// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';

export function staticAssetAngles({renderer, scene, object, grid}) {
  const box = new THREE.Box3().setFromObject(object, true);
  if (box.isEmpty() || renderer.getContext().isContextLost()) return null;
  const side = 180, output = document.createElement('canvas');
  output.width = side * 3; output.height = side;
  const ctx = output.getContext('2d');
  if (!ctx) return null;
  // Reuse the Studio context; neither alter the live camera nor create a second canvas renderer.
  const target = new THREE.WebGLRenderTarget(side, side);
  target.texture.colorSpace = THREE.SRGBColorSpace;
  const bounds = box.getBoundingSphere(new THREE.Sphere());
  const extent = Math.max(bounds.radius, .0001);
  const camera = new THREE.OrthographicCamera(-extent*1.1,extent*1.1,extent*1.1,-extent*1.1,extent*.01,extent*8);
  const data = new Uint8Array(side*side*4), pixels = ctx.createImageData(side, side);
  const previous = renderer.getRenderTarget(), visible = grid.visible;
  try {
    grid.visible = false;
    renderer.setRenderTarget(target);
    for (const [i, dir] of [[0,[0,0,1]],[1,[1,0,0]],[2,[0,0,-1]]]) {
      camera.position.copy(bounds.center).addScaledVector(new THREE.Vector3(...dir),extent*3);
      camera.lookAt(bounds.center);
      renderer.render(scene,camera);
      renderer.readRenderTargetPixels(target,0,0,side,side,data);
      for (let y=0; y<side; y++) {
        const row = (side-y-1)*side*4;
        pixels.data.set(data.subarray(row,row+side*4),y*side*4);
      }
      ctx.putImageData(pixels,i*side,0);
    }
    return output.toDataURL('image/webp',.85);
  } finally {
    grid.visible = visible;
    renderer.setRenderTarget(previous);
    target.dispose();
  }
}
