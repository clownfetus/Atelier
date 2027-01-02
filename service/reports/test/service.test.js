import assert from 'node:assert/strict';
import { afterEach, beforeEach, describe, it } from 'node:test';

import worker, { daily, validateStart } from '../src/index.js';
import { fence, issueTitle } from '../src/format.js';
import { pemToPkcs8, resetCaches } from '../src/github.js';
import { LIMITS, day } from '../src/limits.js';
import { FakeBucket, appKey, fakeGitHub } from './fakes.js';

const KEY = appKey();
const BASE = 'https://atelier-reports.clownfetus.workers.dev';
const INSTALL = '0f6c1a52-3b7e-4d0a-9b55-2c8e1f4a7d90';
const realFetch = globalThis.fetch;

let env;
let github;

function setup(options = {}, pem = KEY.pkcs1) {
  resetCaches();
  github = fakeGitHub(KEY.publicKey, options);
  globalThis.fetch = github.fetch;
  env = {
    BUCKET: new FakeBucket(),
    GITHUB_REPO: 'clownfetus/atelier-reports',
    GITHUB_APP_ID: '6486296',
    PUBLIC_URL: BASE,
    GITHUB_APP_PRIVATE_KEY: pem,
    FILE_LINK_KEY: 'test-link-key-0123456789abcdef',
  };
}

const call = (method, path, { body, headers = {} } = {}) => worker.fetch(new Request(BASE + path, {
  method, body, headers: { ...(typeof body === 'string' ? { 'Content-Type': 'application/json' } : {}), ...headers },
  ...(body && typeof body !== 'string' ? { duplex: 'half' } : {}),
}), env);

const report = (extra = {}) => ({
  schema: 1, kind: 'problem', created: '2026-12-31T12:00:00+00:00',
  what_happened: 'Export failed with an error', trying_to_do: 'Export my mod', name: 'Tester',
  context: { screen: 'library', error: 'TypeError: boom', job: 'export' },
  system: { atelier_version: '1.3.0', install_type: 'Windows app' }, facts: { username: { length: 8 } },
  attachments: { log_days: 3 }, ...extra,
});

async function start(body = {}, headers = { 'X-Atelier-Install': INSTALL }) {
  const response = await call('POST', '/v1/reports', {
    body: JSON.stringify({ report: report(), files: [{ name: 'report.zip', bytes: 11 }], ...body }), headers,
  });
  return { response, data: await response.json() };
}

const put = (data, name, bytes, secret = data.secret) => call('PUT', `/v1/reports/${data.id}/files/${name}`, {
  body: new Uint8Array(bytes), headers: { Authorization: `Bearer ${secret}`, 'Content-Length': String(bytes.length) },
});
const submit = (data, secret = data.secret) => call('POST', `/v1/reports/${data.id}/submit`, {
  headers: { Authorization: `Bearer ${secret}` },
});
const ZIP = [...new TextEncoder().encode('zip-content')];

describe('reports service', () => {
  beforeEach(() => setup());
  afterEach(() => { globalThis.fetch = realFetch; });

  it('takes a report from start to a filed issue with a working attachment link', async () => {
    const { response, data } = await start();
    assert.equal(response.status, 201);
    assert.match(data.id, /^[a-f0-9]{20}$/);
    assert.deepEqual(data.upload, [{ name: 'report.zip', bytes: 11, path: `/v1/reports/${data.id}/files/report.zip` }]);

    assert.equal((await put(data, 'report.zip', ZIP)).status, 200);
    const filed = await submit(data);
    assert.deepEqual(await filed.json(), { ok: true, state: 'filed' });

    assert.equal(github.jwt.iss, '6486296');
    assert.ok(github.jwt.exp - github.jwt.iat <= 600);
    const [issue] = github.issues;
    assert.equal(issue.title, 'Problem: Export failed with an error');
    assert.deepEqual(issue.labels, ['bug', 'from-app', 'area:library']);
    assert.match(issue.body, /Atelier 1\.3\.0 \(Windows app\)/);
    const link = /\[report\.zip\]\((\S+)\) \(1 KB\)/.exec(issue.body)[1];
    assert.ok(link.startsWith(`${BASE}/v1/files/${data.id}/report.zip?sig=`));

    const download = await worker.fetch(new Request(link), env);
    assert.equal(download.status, 200);
    assert.equal(await download.text(), 'zip-content');
    assert.equal(download.headers.get('Content-Security-Policy'), 'sandbox');
    assert.match(download.headers.get('Content-Disposition'), /^attachment/);
    const tampered = link.replace(/sig=./, m => (m.endsWith('0') ? 'sig=1' : 'sig=0'));
    assert.equal((await worker.fetch(new Request(tampered), env)).status, 404);

    const ticket = await env.BUCKET.read(`tickets/${data.id}.json`);
    assert.equal(ticket.state, 'filed');
    assert.equal(ticket.issue, 1);
    // The bucket never holds the report secret or the install ID as given.
    assert.ok(!env.BUCKET.allText().includes(data.secret));
    assert.ok(!env.BUCKET.allText().includes(INSTALL));

    // Submitting again does not file a second issue.
    assert.equal((await submit(data)).status, 200);
    assert.equal(github.issues.length, 1);
  });

  it('accepts a PKCS#8 key as well as the PKCS#1 key GitHub downloads', async () => {
    setup({}, KEY.pkcs8);
    const { data } = await start({ files: [] });
    assert.equal((await submit(data)).status, 200);
    assert.equal(github.issues.length, 1);
    assert.deepEqual(pemToPkcs8(KEY.pkcs1), pemToPkcs8(KEY.pkcs8));
  });

  it('answers a wrong secret or unknown report the same way', async () => {
    const { data } = await start();
    const wrong = await put(data, 'report.zip', ZIP, 'x'.repeat(43));
    assert.equal(wrong.status, 404);
    assert.equal((await submit({ id: 'a'.repeat(20), secret: data.secret })).status, 404);
    assert.equal((await submit({ id: '../tickets', secret: data.secret })).status, 404);
    const unsigned = await call('PUT', `/v1/reports/${data.id}/files/report.zip`, { body: 'x', headers: {} });
    assert.equal(unsigned.status, 404);
  });

  it('checks uploads against what the report declared', async () => {
    const { data } = await start({ files: [{ name: 'report.zip', bytes: 11 }, { name: 'shot.png', bytes: 3 }] });
    assert.equal((await put(data, 'report.zip', [1, 2, 3])).status, 400);
    assert.equal((await put(data, 'other.zip', ZIP)).status, 404);
    assert.equal((await put(data, 'report.zip', ZIP)).status, 200);
    const early = await submit(data);
    assert.equal(early.status, 409);
    assert.match((await early.json()).error, /shot\.png/);
    assert.equal((await put(data, 'shot.png', [1, 2, 3])).status, 200);
    assert.equal((await submit(data)).status, 200);
    assert.equal((await put(data, 'shot.png', [1, 2, 3])).status, 409);
  });

  it('refuses malformed reports with a message', async () => {
    const cases = [
      [{ report: report({ what_happened: '  ' }) }, 400, /Say what happened/],
      [{ report: report({ kind: 'idea', what_happened: '' }) }, 400, /Describe your idea/],
      [{ report: report({ kind: 'spam' }) }, 400, /Unknown report type/],
      [{ files: [{ name: '../x', bytes: 1 }] }, 400, /name/],
      [{ files: [{ name: 'a.zip', bytes: 1 }, { name: 'a.zip', bytes: 1 }] }, 400, /name/],
      [{ files: [{ name: 'a.zip', bytes: LIMITS.maxFileBytes + 1 }] }, 413, /90 MB/],
      [{ files: [{ name: 'a.zip', bytes: 50 * 1024 ** 2 }, { name: 'b.zip', bytes: 50 * 1024 ** 2 }] }, 413, /more than 90 MB/],
      [{ files: Array.from({ length: 9 }, (_, i) => ({ name: `f${i}`, bytes: 1 })) }, 413, /at most 8/],
    ];
    for (const [body, status, message] of cases) {
      const { response, data } = await start(body);
      assert.equal(response.status, status, JSON.stringify(body));
      assert.match(data.error, message);
    }
    const anonymous = await start({}, {});
    assert.equal(anonymous.response.status, 400);
    const huge = await call('POST', '/v1/reports', {
      body: JSON.stringify({ report: report({ what_happened: 'x'.repeat(LIMITS.maxJsonBytes) }) }),
      headers: { 'X-Atelier-Install': INSTALL },
    });
    assert.equal(huge.status, 413);
    // Nothing was reserved by refused reports.
    assert.equal(env.BUCKET.keys('tickets/').length, 0);
  });

  it('keeps report data to plain values and clips long text', async () => {
    const { report: clean } = validateStart({
      report: report({ what_happened: 'y'.repeat(9000), system: { deep: { a: { b: { c: 1 } } }, list: Array(50).fill(1) } }),
    });
    assert.equal(clean.what_happened.length, 5000);
    assert.equal(clean.system.deep.a.b, null);
    assert.equal(clean.system.list.length, 20);
  });

  it('limits reports per install and says when to try again', async () => {
    for (let i = 0; i < LIMITS.installReportsPerDay; i += 1) assert.equal((await start()).response.status, 201);
    const { response, data } = await start();
    assert.equal(response.status, 429);
    assert.ok(Number(response.headers.get('Retry-After')) >= 60);
    assert.match(data.error, /5 reports a day/);
    // Another install is unaffected, and the refused report didn't use up the daily total.
    assert.equal((await start({}, { 'X-Atelier-Install': 'another-install-id-1234' })).response.status, 201);
    const total = await env.BUCKET.read(`limits/${day()}/all.json`);
    assert.equal(total.reports, LIMITS.installReportsPerDay + 1);
  });

  it('stops at the daily total and the storage cap', async () => {
    await env.BUCKET.put(`limits/${day()}/all.json`, JSON.stringify({ reports: LIMITS.reportsPerDay, bytes: 0 }));
    assert.equal((await start()).response.status, 429);
    await env.BUCKET.put(`limits/${day()}/all.json`, JSON.stringify({ reports: 0, bytes: 0 }));
    await env.BUCKET.put('stats/storage.json', JSON.stringify({ bytes: LIMITS.storageCapBytes - 5 }));
    const { response, data } = await start();
    assert.equal(response.status, 503);
    assert.match(data.error, /full/);
    assert.equal((await env.BUCKET.read('stats/storage.json')).bytes, LIMITS.storageCapBytes - 5);
    assert.equal((await env.BUCKET.read(`limits/${day()}/all.json`)).reports, 0);
  });

  it('counts correctly when another request writes a counter in between', async () => {
    let interfered = false;
    env.BUCKET.beforePut = key => {
      if (key === 'stats/storage.json' && !interfered) {
        interfered = true;
        const current = env.BUCKET.objects.get(key);
        if (current) env.BUCKET.objects.set(key, { ...current, etag: 'changed-elsewhere' });
      }
    };
    await env.BUCKET.put('stats/storage.json', JSON.stringify({ bytes: 100 }));
    interfered = false;
    assert.equal((await start()).response.status, 201);
    assert.equal((await env.BUCKET.read('stats/storage.json')).bytes, 111);
  });

  it('queues a report when GitHub is down and files it on the daily run', async () => {
    setup({ failIssues: 1 });
    const { data } = await start();
    await put(data, 'report.zip', ZIP);
    const queued = await submit(data);
    assert.equal(queued.status, 202);
    assert.deepEqual(await queued.json(), { ok: true, state: 'queued' });
    assert.equal(github.issues.length, 0);
    const later = Date.now() + 11 * 60_000;
    const result = await daily(env, later);
    assert.equal(result.filed, 1);
    assert.equal(github.issues.length, 1);
    assert.equal((await env.BUCKET.read(`tickets/${data.id}.json`)).state, 'filed');
  });

  it('files without labels if the repo refuses them', async () => {
    setup({ rejectLabels: true });
    const { data } = await start({ files: [] });
    assert.equal((await submit(data)).status, 200);
    assert.deepEqual(github.issues[0].labels, []);
  });

  it('daily run removes unfinished uploads and old counters, then recounts storage', async () => {
    const { data } = await start({ files: [{ name: 'report.zip', bytes: 11 }, { name: 'big.zip', bytes: 1000 }] });
    await put(data, 'report.zip', ZIP);
    await env.BUCKET.put('limits/2026-01-01/all.json', '{}');
    assert.equal((await daily(env)).storage, 1011);
    const result = await daily(env, Date.now() + 25 * 3600_000);
    assert.equal(result.removed, 1);
    assert.deepEqual(env.BUCKET.keys('files/'), []);
    assert.deepEqual(env.BUCKET.keys('tickets/'), []);
    assert.deepEqual(env.BUCKET.keys('limits/2026-01-01'), []);
    assert.equal(result.storage, 0);
  });

  it('answers unknown paths and odd encodings with 404', async () => {
    assert.equal((await call('GET', '/')).status, 404);
    assert.equal((await call('GET', '/v1/files/%E0%A4%A/x')).status, 404);
    assert.equal((await call('GET', '/v1/health')).status, 200);
  });
});

describe('issue text', () => {
  it('keeps report text inside a fence it cannot close', () => {
    const text = 'look ``` break\n```` out @someone #12';
    const block = fence(text);
    assert.ok(block.startsWith('`````text\n'));
    assert.ok(block.endsWith('\n`````'));
  });

  it('breaks mentions and issue links in titles and shortens them', () => {
    const title = issueTitle({ kind: 'problem', what_happened: `\n  Hi @team see #4 ${'x'.repeat(100)}` });
    assert.ok(title.startsWith('Problem: Hi @\u200bteam see #\u200b4'));
    assert.ok(title.length <= 'Problem: '.length + 84);
    assert.equal(issueTitle({ kind: 'idea', what_happened: 'Dark mode' }), 'Idea: Dark mode');
  });

  it('puts user text in the issue only inside fences', async () => {
    setup();
    const { data } = await start({ report: report({ what_happened: 'Crash @maintainer <img src=x>', name: '@someone' }), files: [] });
    await submit(data);
    const body = github.issues[0].body;
    const outside = body.replace(/(`{3,})(text|json)\n[\s\S]*?\n\1/g, '');
    assert.ok(!outside.includes('@maintainer') && !outside.includes('<img') && !outside.includes('@someone'));
    globalThis.fetch = realFetch;
  });
});
