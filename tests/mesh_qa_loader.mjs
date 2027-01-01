// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import assert from 'node:assert/strict'
import {registerHooks} from 'node:module'
import {pathToFileURL} from 'node:url'

const localUrl = p => pathToFileURL(p).href
registerHooks({
  resolve(specifier, context, next) {
    if (specifier === 'three') return {
      url: localUrl('./gui/vendor/three/three.module.min.js'), shortCircuit: true
    }
    if (specifier.startsWith('three/addons/')) return {
      url: localUrl('./gui/vendor/three/jsm/' + specifier.slice('three/addons/'.length)), shortCircuit: true
    }
    return next(specifier, context)
  }
})
globalThis.ProgressEvent ??= class ProgressEvent {}
await import(localUrl('./gui/viewport-skinning.js'))
const {analyseMeshObjects} = await import(localUrl('./gui/viewport-mesh-qa.js'))
const {GLTFLoader} = await import('three/addons/loaders/GLTFLoader.js')

for (const count of [4, 8]) {
  // Three vertices, one joint. Only the first vertex has a non-zero weight.
  const buffer = Buffer.concat([
    Buffer.from(new Float32Array([0,0,0, 1,0,0, 0,1,0]).buffer),
    Buffer.alloc(12),
    Buffer.from(new Float32Array([1,0,0,0, 0,0,0,0, 0,0,0,0]).buffer),
    Buffer.alloc(12), Buffer.alloc(48)
  ])
  const primitive = {attributes: {POSITION: 0, JOINTS_0: 1, WEIGHTS_0: 2}}
  if (count === 8) Object.assign(primitive.attributes, {JOINTS_1: 3, WEIGHTS_1: 4})
  const scene = {
    asset: {version: '2.0'},
    buffers: [{uri: 'data:application/octet-stream;base64,'+buffer.toString('base64'), byteLength: buffer.length}],
    bufferViews: [[0,36], [36,12], [48,48], [96,12], [108,48]].map(
      ([byteOffset,byteLength]) => ({buffer:0, byteOffset, byteLength})
    ),
    accessors: [5126,5121,5126,5121,5126].map((componentType,i) => ({
      bufferView:i, componentType, count:3, type:i?'VEC4':'VEC3',
      ...(i ? {} : {min:[0,0,0], max:[1,1,0]})
    })),
    meshes: [{primitives:[primitive]}],
    nodes: [{mesh:0, skin:0}, {name:'Bone'}],
    skins: [{joints:[1]}], scenes:[{nodes:[0,1]}], scene:0
  }
  const gltf = await new GLTFLoader().parseAsync(JSON.stringify(scene), '')
  const result = analyseMeshObjects([{root:gltf.scene}])
  assert.equal(result.unweighted, 2)
  assert.equal(result.healthy, false)
  gltf.scene.traverse(mesh => {
    if (!mesh.isSkinnedMesh) return
    // The renderer still has a valid fallback for the two unweighted vertices.
    assert.equal(mesh.geometry.attributes.skinWeight.getX(1), 1)
    mesh.normalizeSkinWeights()
  })
  assert.equal(analyseMeshObjects([{root:gltf.scene}]).unweighted, 2)
}

const {createMeshQa} = await import(localUrl('./gui/viewport-mesh-qa.js'))
for (const initial of ['', 'idle']) {
  for (const outcome of ['success', 'stopped', 'failed', 'timeout']) {
    let tick, bound = false
    const requested = [], times = [], warnings = []
    const qa = await createMeshQa({GLTFLoader:class {}, notify: message => warnings.push(message)})
    const select = {
      options: [{value:'',textContent:'Rest pose'}, {value:'idle',textContent:'Stand Idle'}, {value:'wave',textContent:'Wave'}],
      value: initial,
      dispatchEvent() { requested.push(this.value); this.disabled = true },
    }
    const scrub = {
      closest: () => bound ? null : 'hidden',
      max: '2',
      dispatchEvent() { times.push([select.value, Number(this.value)]) },
    }
    const interval = globalThis.setInterval
    const clear = globalThis.clearInterval
    try {
      globalThis.setInterval = callback => { tick = callback; return 1 }
      globalThis.clearInterval = () => {}
      assert.equal(qa.toggleStress(select, scrub), true)
      tick()
      assert.deepEqual(requested, ['wave'])
      assert.deepEqual(times, [])
      if (outcome === 'stopped') qa.toggleStress(select, scrub)
      select.disabled = outcome === 'timeout'
      bound = outcome !== 'failed'
      for (let i = 0; i < (outcome === 'timeout' ? 11 : 4); i++) tick()
      assert.equal(qa.state().stress, outcome === 'success')
      assert.deepEqual(times, outcome === 'success' ? [0, .5, 1, 1.5].map(t => ['wave', t]) : [])
      assert.equal(warnings.length, ['failed', 'timeout'].includes(outcome) ? 1 : 0)
      qa.clearAll()
    } finally {
      globalThis.setInterval = interval
      globalThis.clearInterval = clear
    }
  }
}
