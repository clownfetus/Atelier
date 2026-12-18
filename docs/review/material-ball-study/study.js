let THREE, RoomEnvironment, modules;

async function loadRenderer() {
  if (!modules) modules = Promise.all([
    import('three'), import('/gui/vendor/three/jsm/environments/RoomEnvironment.js'),
  ]).then(([three, room]) => { THREE = three; RoomEnvironment = room.RoomEnvironment; })
    .catch(error => { modules = null; throw error; });
  return modules;
}

const labels = {weave: 'Woven copper', enamel: 'Enamel scales', glass: 'Translucent glass'};
const files = document.getElementById('files');
const status = document.getElementById('status');
const stage = document.getElementById('stage');
const compare = document.getElementById('compare');
const cache = new Map(), metrics = {contexts: 0, renders: 0, hits: 0, durations: []};
let rig, active = 0;

// All texture texels below are programmatically authored and synthetic.
function mapFor(kind, role) {
  const n = 256, bytes = new Uint8Array(n*n*4);
  for(let y=0;y<n;y++) for(let x=0;x<n;x++){
    const u=x/n, v=y/n;
    const sineX=Math.sin(u*Math.PI*2*34), sineY=Math.sin(v*Math.PI*2*58);
    const row=Math.floor(v*8), sx=((u*9+row*.5)%1-.5)*2, sy=(v*8)%1;
    const edge=Math.abs(sy-(.16+.64*Math.sqrt(Math.max(0,1-sx*sx))));
    const wale=Math.sin(2*Math.PI*(u*10+v*6));
    const isWeave=kind==='weave';
    const border=edge<.075, inset=edge<.15, gleam=.6+.24*sy+.13*Math.cos(sx*2);
    const tone=isWeave ? .78+.09*sineX+.075*sineY+.13*wale
      : border ? .51 : inset ? .69 : gleam;
    const colour=isWeave ? [187,91,66] : border ? [236,176,96] : [155,68,69];
    const i=(y*n+x)*4;
    if(role==='base') {
      for(let c=0;c<3;c++) bytes[i+c] = Math.round(colour[c] * tone);
    } else if(role==='normal') {
      bytes[i]=128+Math.round((isWeave?sineX:Math.sin(sx*3)*Number(inset))*34);
      bytes[i+1]=128+Math.round((isWeave?sineY:Math.sin(sy*7)*Number(inset))*34);
      bytes[i+2]=248;
    } else {
      bytes[i]=238;
      bytes[i+1]=isWeave?210:Math.round(70+58*Number(inset));
      bytes[i+2]=isWeave?0:border?105:35;
    }
    bytes[i+3]=255;
  }
  const t=new THREE.DataTexture(bytes,n,n,THREE.RGBAFormat);
  t.colorSpace=role==='base'?THREE.SRGBColorSpace:THREE.NoColorSpace;
  t.needsUpdate=true;
  t.generateMipmaps=true;
  t.minFilter=THREE.LinearMipmapLinearFilter;
  t.magFilter=THREE.LinearFilter;
  t.wrapS=t.wrapT=THREE.RepeatWrapping;
  return t;
}

function studio() {
  if(rig) return rig;
  const render=new THREE.WebGLRenderer({alpha:true, antialias:true, preserveDrawingBuffer:true});
  metrics.contexts++;
  render.setSize(224,224,false);
  render.setClearColor(0,0);
  render.outputColorSpace=THREE.SRGBColorSpace;
  render.toneMapping=THREE.NeutralToneMapping;
  render.toneMappingExposure=1.08;
  const scene=new THREE.Scene();
  const room=new RoomEnvironment(), pmrem=new THREE.PMREMGenerator(render);
  const lighting=pmrem.fromScene(room,.04);
  room.dispose(); pmrem.dispose();
  scene.environment=lighting.texture;
  scene.environmentIntensity=.68;
  const key=new THREE.DirectionalLight(0xfff0de,2.3);
  key.position.set(-2.6,3.1,3.8);
  scene.add(key);
  const fill=new THREE.DirectionalLight(0xcddcff,1.15);
  fill.position.set(2.7,.2,-2.1);
  scene.add(fill);
  const camera=new THREE.OrthographicCamera(-1.11,1.11,1.11,-1.11,.1,20);
  camera.position.set(0,0,4);
  const ball=new THREE.Mesh(new THREE.SphereGeometry(.97,48,36));
  ball.rotation.x=.06; ball.rotation.y=.22;
  scene.add(ball);
  return rig={render, scene, camera, ball};
}
function raster(kind) {
  const t0=performance.now();
  const {render,scene,camera,ball}=studio();
  const map=mapFor(kind,'base'), normalMap=mapFor(kind,'normal'), packed=mapFor(kind,'orm');
  const material=new THREE.MeshStandardMaterial({map,normalMap, roughnessMap:packed,metalnessMap:packed,
    roughness:1,metalness:1,normalScale:new THREE.Vector2(.65,.65)});
  ball.material=material;
  try {
    render.render(scene,camera);
    const png=render.domElement.toDataURL('image/png');
    if(!png.startsWith('data:image/png;base64,')) throw new Error('Preview raster unavailable');
    metrics.renders++;
    metrics.durations.push(Math.round(performance.now()-t0));
    return png;
  } finally {
    material.dispose();
    for(const data of [map,normalMap,packed]) data.dispose();
  }
}
function detail(id, message) {
  const p=document.createElement('p');p.textContent=message;stage.replaceChildren(p);
  status.textContent=id;
}
function paint(key, src) {
  const image=document.createElement('img');image.src=src;image.alt=labels[key]+' preview on a generic sphere';
  stage.replaceChildren(image);
  const tile=files.querySelector('[data-id='+key+'] .tile');
  const thumb=document.createElement('img');thumb.src=src;thumb.alt='';
  tile.replaceChildren(thumb);
  files.querySelector('[data-id='+key+'] small').textContent='Cached material ball';
  document.getElementById(key+'-proof').src=src;
  compare.hidden=!(cache.has('weave')&&cache.has('enamel'));
  status.textContent='Texture-backed approximation · fixed lighting and generic sphere';
}
async function select(key,{delay=0}={}) {
  const ticket=++active;
  for(const btn of files.querySelectorAll('button')) btn.setAttribute('aria-pressed',String(btn.dataset.id===key));
  document.getElementById('name').textContent=labels[key];
  if(key==='glass') {detail('Preview on the model instead.','A sphere can misrepresent transparency and refraction. No opacity or tint is guessed.');return;}
  if(cache.has(key)){metrics.hits++;paint(key,cache.get(key));return;}
  detail('Loading material preview…','Material controls can remain usable while the ball is prepared.');
  await new Promise(resolve=>setTimeout(resolve,delay));
  if(ticket!==active) return;
  try {
    await loadRenderer();
    if(ticket!==active) return;
    const src=raster(key);
    if(ticket!==active) return;
    cache.set(key,src);
    paint(key,src);
  } catch(err) {
    detail('Preview unavailable.','Keep the parameter stripes. WebGL or a required map is unavailable.');
  }
}
files.addEventListener('click', event=>{
  const key=event.target.closest('button')?.dataset.id;
  if(key) select(key);
});
window.study={select,metrics,cache};
