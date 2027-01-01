// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

// Explicit source/browser experiment. Never changes the normal loading path or export assets.
export function createPreviewGltfLoader(loader,
  enabled = new URLSearchParams(window.location.search).get('preview_meshopt') === '1') {
  return async url => {
    if (!enabled) return loader.loadAsync(url);
    const previewLoader = new GLTFLoader().setRequestHeader({ ...loader.requestHeader });
    try {
      const { MeshoptDecoder } = await import('./vendor/meshoptimizer/meshopt_decoder.mjs');
      if (MeshoptDecoder.supported) {
        await MeshoptDecoder.ready;
        previewLoader.setMeshoptDecoder(MeshoptDecoder);
        return await previewLoader.loadAsync(url + '&compression=meshopt');
      }
    } catch (error) {
      // Keep normal HTTP model errors; only an unavailable module or failed decode is retried.
      if (error?.response) throw error;
    }
    return previewLoader.loadAsync(url);
  };
}
