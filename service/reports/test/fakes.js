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

// Answers the GitHub calls the service makes, checking the app's JWT signature and that each
// installation token is used only on the repository it was made for. `issues` are the private
// repo's, `public` the public repo's. Helpers change issues the way a maintainer would.
export function fakeGitHub(publicKey, { failIssues = 0, rejectLabels = false, failComments = 0, installed } = {}) {
  const PRIVATE = 'clownfetus/atelier-reports';
  const PUBLIC = 'clownfetus/Atelier';
  const state = { issues: [], public: [], calls: [], tokens: [], failIssues, failComments };
  const repos = { [PRIVATE]: state.issues, [PUBLIC]: state.public };
  const onApp = new Set(installed || [PRIVATE, PUBLIC]);
  let commentId = 1000;
  const stamp = at => (at ? new Date(at) : new Date()).toISOString();
  const verifyJwt = auth => {
    const [header, payload, signature] = auth.replace('Bearer ', '').split('.');
    const verifier = createVerify('RSA-SHA256');
    verifier.update(`${header}.${payload}`);
    if (!verifier.verify(publicKey, Buffer.from(signature, 'base64url'))) throw new Error('bad JWT signature');
    return JSON.parse(Buffer.from(payload, 'base64url').toString());
  };
  const render = (repo, issue) => ({
    number: issue.number, title: issue.title, state: issue.state, state_reason: issue.state_reason,
    closed_at: issue.closed_at, updated_at: issue.updated_at, labels: issue.labels.map(name => ({ name })),
    assignees: issue.assignees.map(login => ({ login })), milestone: issue.milestone ? { title: issue.milestone } : null,
    comments: issue.thread.length, html_url: `https://github.com/${repo}/issues/${issue.number}`,
  });
  const touch = (issue, at) => { issue.updated_at = stamp(at); };

  state.comment = (number, body, { association = 'OWNER', bot = false, at, login = 'maintainer' } = {}) => {
    const issue = state.issues[number - 1];
    const comment = {
      id: (commentId += 1), body, created_at: stamp(at), author_association: association,
      user: bot ? { login: 'atelier-reports[bot]', type: 'Bot' } : { login, type: 'User' },
      performed_via_github_app: bot ? { id: 6486296 } : null,
    };
    issue.thread.push(comment);
    touch(issue, at);
    return comment;
  };
  state.label = (number, ...names) => {
    const issue = state.issues[number - 1];
    issue.labels.push(...names);
    touch(issue);
  };
  state.close = (number, reason = 'completed', at) => {
    const issue = state.issues[number - 1];
    Object.assign(issue, { state: 'closed', state_reason: reason, closed_at: stamp(at) });
    touch(issue, at);
  };
  state.set = (number, fields) => {
    Object.assign(state.issues[number - 1], fields);
    touch(state.issues[number - 1]);
  };
  state.thread = number => state.issues[number - 1].thread;
  state.count = prefix => state.calls.filter(c => c.startsWith(prefix)).length;

  state.fetch = async (input, init = {}) => {
    const url = new URL(typeof input === 'string' ? input : input.url);
    const method = init.method || 'GET';
    const auth = init.headers?.Authorization || '';
    state.calls.push(`${method} ${url.pathname}`);
    const reply = (status, body) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    const installation = /^\/repos\/([^/]+\/[^/]+)\/installation$/.exec(url.pathname);
    if (installation) {
      state.jwt = verifyJwt(auth);
      return onApp.has(installation[1]) ? reply(200, { id: 42 }) : reply(404, {});
    }
    if (url.pathname === '/app/installations/42/access_tokens') {
      verifyJwt(auth);
      const body = JSON.parse(init.body);
      state.tokens.push(body);
      return reply(201, { token: `ghs_${body.repositories.join('_')}`, expires_at: new Date(Date.now() + 3600_000).toISOString() });
    }
    const match = /^\/repos\/([^/]+\/[^/]+)\/issues(?:\/(\d+))?(?:\/(comments|labels))?$/.exec(url.pathname);
    if (!match || !repos[match[1]]) return reply(404, {});
    const [, repo, number, part] = match;
    if (auth !== `Bearer ghs_${repo.split('/')[1]}`) return reply(401, {});
    const list = repos[repo];
    if (!number && method === 'POST') {
      if (state.failIssues > 0) {
        state.failIssues -= 1;
        return reply(502, {});
      }
      const body = JSON.parse(init.body);
      if (rejectLabels && body.labels?.length) return reply(422, {});
      const issue = {
        ...body, labels: body.labels || [], number: list.length + 1, state: 'open', state_reason: null, closed_at: null,
        updated_at: stamp(), assignees: [], milestone: null, thread: [],
      };
      list.push(issue);
      return reply(201, render(repo, issue));
    }
    const issue = list[Number(number) - 1];
    if (!issue) return reply(404, {});
    if (!part && method === 'GET') return reply(200, render(repo, issue));
    if (part === 'comments' && method === 'GET') {
      const perPage = Number(url.searchParams.get('per_page') || 30);
      const page = Number(url.searchParams.get('page') || 1);
      return reply(200, issue.thread.slice((page - 1) * perPage, page * perPage));
    }
    if (part === 'comments' && method === 'POST') {
      if (state.failComments > 0) {
        state.failComments -= 1;
        return reply(502, {});
      }
      const comment = state.comment(issue.number, JSON.parse(init.body).body, { association: 'NONE', bot: true });
      return reply(201, comment);
    }
    if (part === 'labels' && method === 'POST') {
      issue.labels.push(...JSON.parse(init.body).labels);
      touch(issue);
      return reply(200, issue.labels.map(name => ({ name })));
    }
    return reply(404, {});
  };
  return state;
}
