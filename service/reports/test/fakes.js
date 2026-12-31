// An in-memory stand-in for the R2 bucket and GitHub's API, for the service tests.
import { generateKeyPairSync, createVerify } from 'node:crypto';

const toBytes = async value => {
  if (value == null) return new Uint8Array();
  if (typeof value === 'string') return new TextEncoder().encode(value);
  if (value instanceof ArrayBuffer) return new Uint8Array(value);
  if (ArrayBuffer.isView(value)) return new Uint8Array(value.buffer, value.byteOffset, value.byteLength);
  return new Uint8Array(await new Response(value).arrayBuffer());
};

export class FakeBucket {
  constructor() {
    this.objects = new Map();
    this.version = 0;
    this.beforePut = null; // (key) => void, to simulate another request writing in between
  }

  async put(key, value, options = {}) {
    if (this.beforePut) this.beforePut(key);
    const existing = this.objects.get(key);
    if (options.onlyIf?.etagMatches && existing?.etag !== options.onlyIf.etagMatches) return null;
    const body = await toBytes(value);
    const object = { key, body, size: body.length, etag: `e${(this.version += 1)}`, httpMetadata: options.httpMetadata };
    this.objects.set(key, object);
    return { key, size: object.size, etag: object.etag };
  }

  async get(key) {
    const object = this.objects.get(key);
    if (!object) return null;
    const bytes = object.body;
    return {
      key, size: object.size, etag: object.etag,
      body: new Response(bytes).body,
      text: async () => new TextDecoder().decode(bytes),
      json: async () => JSON.parse(new TextDecoder().decode(bytes)),
    };
  }

  async delete(keys) {
    for (const key of [].concat(keys)) this.objects.delete(key);
  }

  async list({ prefix = '' } = {}) {
    const objects = [...this.objects.values()].filter(o => o.key.startsWith(prefix)).map(o => ({ key: o.key, size: o.size }));
    return { objects, truncated: false };
  }

  keys(prefix = '') {
    return [...this.objects.keys()].filter(k => k.startsWith(prefix)).sort();
  }

  async read(key) {
    return (await this.get(key))?.json();
  }

  allText() {
    return [...this.objects.values()].map(o => new TextDecoder().decode(o.body)).join('\n');
  }
}

export function appKey() {
  const { privateKey, publicKey } = generateKeyPairSync('rsa', { modulusLength: 2048 });
  return {
    pkcs1: privateKey.export({ type: 'pkcs1', format: 'pem' }),
    pkcs8: privateKey.export({ type: 'pkcs8', format: 'pem' }),
    publicKey,
  };
}

// Answers the three GitHub calls the service makes, checking the app's JWT signature.
export function fakeGitHub(publicKey, { failIssues = 0, rejectLabels = false } = {}) {
  const state = { issues: [], calls: [], failIssues };
  const verifyJwt = auth => {
    const [header, payload, signature] = auth.replace('Bearer ', '').split('.');
    const verifier = createVerify('RSA-SHA256');
    verifier.update(`${header}.${payload}`);
    if (!verifier.verify(publicKey, Buffer.from(signature, 'base64url'))) throw new Error('bad JWT signature');
    return JSON.parse(Buffer.from(payload, 'base64url').toString());
  };
  state.fetch = async (input, init = {}) => {
    const url = new URL(typeof input === 'string' ? input : input.url);
    const auth = init.headers?.Authorization || '';
    state.calls.push(`${init.method || 'GET'} ${url.pathname}`);
    const reply = (status, body) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    if (url.pathname === '/repos/clownfetus/atelier-reports/installation') {
      state.jwt = verifyJwt(auth);
      return reply(200, { id: 42 });
    }
    if (url.pathname === '/app/installations/42/access_tokens') {
      verifyJwt(auth);
      return reply(201, { token: 'ghs_test_token', expires_at: new Date(Date.now() + 3600_000).toISOString() });
    }
    if (url.pathname === '/repos/clownfetus/atelier-reports/issues' && init.method === 'POST') {
      if (auth !== 'Bearer ghs_test_token') return reply(401, {});
      if (state.failIssues > 0) {
        state.failIssues -= 1;
        return reply(502, {});
      }
      const body = JSON.parse(init.body);
      if (rejectLabels && body.labels.length) return reply(422, {});
      state.issues.push(body);
      return reply(201, { number: state.issues.length });
    }
    return reply(404, {});
  };
  return state;
}
