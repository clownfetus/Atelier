import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, describe, it } from 'node:test';

import worker, { daily } from '../src/index.js';
import { areaLabel, errorFingerprint, normaliseError } from '../src/fingerprint.js';
import { resetCaches } from '../src/github.js';
import { STATUS_LABELS, experimentLink } from '../src/issues.js';
import { LIMITS, RETENTION, day } from '../src/limits.js';
import { FakeBucket, appKey, fakeGitHub } from './fakes.js';

const KEY = appKey();
const BASE = 'https://atelier-reports.clownfetus.workers.dev';
const INSTALL = '0f6c1a52-3b7e-4d0a-9b55-2c8e1f4a7d90';
const DAY_MS = 86400_000;
const RELEASE = 'https://github.com/clownfetus/Atelier/releases/tag/v1.4.0-exp.2';
const realFetch = globalThis.fetch;

let env;
let github;

function setup(options = {}, extra = {}) {
  resetCaches();
  github = fakeGitHub(KEY.publicKey, options);
  globalThis.fetch = github.fetch;
  env = {
    BUCKET: new FakeBucket(),
    GITHUB_REPO: 'clownfetus/atelier-reports',
    GITHUB_APP_ID: '6486296',
    PUBLIC_URL: BASE,
    GITHUB_APP_PRIVATE_KEY: KEY.pkcs1,
    FILE_LINK_KEY: 'test-link-key-0123456789abcdef',
    ...extra,
  };
}

const call = (method, path, { body, headers = {} } = {}) => worker.fetch(new Request(BASE + path, {
  method, body, headers: { ...(typeof body === 'string' ? { 'Content-Type': 'application/json' } : {}), ...headers },
  ...(body && typeof body !== 'string' ? { duplex: 'half' } : {}),
}), env);
const bearer = secret => ({ Authorization: `Bearer ${secret}` });
const bytes = text => new TextEncoder().encode(text);

const report = (context = {}) => ({
  schema: 1, kind: 'problem', created: '2026-12-31T12:00:00+00:00', what_happened: 'Export failed', name: 'Tester',
  context: { screen: 'library', error: 'TypeError: boom at C:\\Users\\sam\\mod.blend line 12', job: 'export', ...context },
  system: { atelier_version: '1.3.0', install_type: 'Windows app' },
});

// A report filed as an issue, with one attachment.
async function filed(context, files = [{ name: 'report.zip', bytes: 3 }]) {
  const started = await call('POST', '/v1/reports', {
    body: JSON.stringify({ report: report(context), files }), headers: { 'X-Atelier-Install': INSTALL },
  });
  const data = await started.json();
  for (const f of files) {
    await call('PUT', `/v1/reports/${data.id}/files/${f.name}`, {
      body: new Uint8Array(f.bytes), headers: { ...bearer(data.secret), 'Content-Length': String(f.bytes) },
    });
  }
  assert.equal((await call('POST', `/v1/reports/${data.id}/submit`, { headers: bearer(data.secret) })).status, 200);
  const ticket = await env.BUCKET.read(`tickets/${data.id}.json`);
  return { ...data, issue: ticket.issue };
}

async function status(...reports) {
  const response = await call('POST', '/v1/reports/status', {
    body: JSON.stringify({ reports: reports.map(r => ({ id: r.id, secret: r.secret })) }),
  });
  assert.equal(response.status, 200);
  return (await response.json()).reports;
}
const one = async r => (await status(r))[0];

// Forget when each cached issue was read, as if ten minutes had passed.
function expireCache() {
  for (const key of env.BUCKET.keys('cache/')) {
    const object = env.BUCKET.objects.get(key);
    const entry = JSON.parse(new TextDecoder().decode(object.body));
    entry.fetched = 0;
    env.BUCKET.objects.set(key, { ...object, body: bytes(JSON.stringify(entry)) });
  }
}

const message = (r, body) => call('POST', `/v1/reports/${r.id}/messages`, { body: JSON.stringify(body), headers: bearer(r.secret) });
const putMessageFile = (r, id, name, content) => call('PUT', `/v1/reports/${r.id}/messages/${id}/files/${name}`, {
  body: bytes(content), headers: { ...bearer(r.secret), 'Content-Length': String(bytes(content).length) },
});
const submitMessage = (r, id) => call('POST', `/v1/reports/${r.id}/messages/${id}/submit`, { headers: bearer(r.secret) });

describe('status for My reports', () => {
  beforeEach(() => setup());
  afterEach(() => { globalThis.fetch = realFetch; });

  it('answers queued, then sent, and the same not_found for a wrong secret or a missing report', async () => {
    const started = await call('POST', '/v1/reports', {
      body: JSON.stringify({ report: report(), files: [{ name: 'a.zip', bytes: 1 }] }), headers: { 'X-Atelier-Install': INSTALL },
    });
    const pending = await started.json();
    const r = await filed();
    const answer = await status(pending, r, { id: r.id, secret: 'x'.repeat(43) }, { id: 'b'.repeat(20), secret: r.secret },
      { id: 12, secret: null });
    assert.equal(answer[0].state, 'uploading');
    assert.equal(answer[0].status, 'queued');
    assert.deepEqual(answer[0].messages, []);
    assert.deepEqual(Object.keys(answer[1]).sort(),
      ['closed_at', 'experiment', 'fixed_in', 'id', 'messages', 'state', 'status', 'updated']);
    assert.equal(answer[1].state, 'filed');
    assert.equal(answer[1].status, 'sent');
    assert.ok(answer[1].updated);
    assert.deepEqual(answer[2], { id: r.id, state: 'not_found' });
    assert.deepEqual(answer[3], { id: 'b'.repeat(20), state: 'not_found' });
    assert.deepEqual(answer[4], { id: null, state: 'not_found' });
  });

  it('refuses more than 50 reports and a missing list', async () => {
    const many = Array.from({ length: LIMITS.statusBatch + 1 }, () => ({ id: 'a'.repeat(20), secret: 'x'.repeat(30) }));
    assert.equal((await call('POST', '/v1/reports/status', { body: JSON.stringify({ reports: many }) })).status, 413);
    assert.equal((await call('POST', '/v1/reports/status', { body: '{}' })).status, 400);
  });

  it('passes on maintainer /reply comments only', async () => {
    const r = await filed();
    github.comment(r.issue, 'Internal note: probably the exporter.');
    github.comment(r.issue, '  /reply  Thanks, we can see it.  ');
    github.comment(r.issue, '/reply from a stranger', { association: 'NONE' });
    github.comment(r.issue, '/reply from a contributor', { association: 'CONTRIBUTOR' });
    github.comment(r.issue, '/reply posted by the Worker', { bot: true, association: 'OWNER' });
    github.comment(r.issue, '/replying is not a command');
    github.comment(r.issue, `/reply\n${'z'.repeat(6000)}`, { association: 'COLLABORATOR' });
    const answer = await one(r);
    assert.equal(answer.status, 'looking');
    assert.equal(answer.messages.length, 2);
    assert.equal(answer.messages[0].text, 'Thanks, we can see it.');
    assert.equal(answer.messages[1].text.length, 5000);
    assert.deepEqual(Object.keys(answer.messages[0]).sort(), ['at', 'id', 'text']);
    assert.equal(answer.updated, answer.messages[1].at);
  });

  it('maps labels and closing to the status the person sees', async () => {
    const r = await filed();
    const check = async (change, expected, fixedIn = null) => {
      change();
      expireCache();
      const answer = await one(r);
      assert.equal(answer.status, expected);
      assert.equal(answer.fixed_in, fixedIn);
      return answer;
    };
    await check(() => github.set(r.issue, { assignees: ['maintainer'] }), 'looking');
    await check(() => github.label(r.issue, 'needs-info'), 'need_info');
    await check(() => github.set(r.issue, { labels: ['bug', 'accepted'], assignees: [] }), 'looking');
    const fixed = await check(() => { github.set(r.issue, { milestone: '1.4.0' }); github.close(r.issue); }, 'fixed', '1.4.0');
    assert.ok(fixed.closed_at);
    await check(() => github.label(r.issue, 'fixed-in:1.4.1'), 'fixed', '1.4.1');
    await check(() => github.set(r.issue, { state_reason: 'not_planned' }), 'not_planned');
    await check(() => github.set(r.issue, { state: 'open', state_reason: 'reopened', closed_at: null, labels: ['not-planned'] }),
      'not_planned');
  });

  it('caches each issue for about ten minutes', async () => {
    const r = await filed();
    github.comment(r.issue, '/reply First');
    await one(r);
    const reads = github.count('GET /repos/clownfetus/atelier-reports/issues/');
    github.comment(r.issue, '/reply Second');
    assert.equal((await one(r)).messages.length, 1);
    assert.equal(github.count('GET /repos/clownfetus/atelier-reports/issues/'), reads);
    expireCache();
    assert.equal((await one(r)).messages.length, 2);
    // Unchanged since the last read: the issue is read again, its comments aren't.
    expireCache();
    const comments = github.count('GET /repos/clownfetus/atelier-reports/issues/1/comments');
    await one(r);
    assert.equal(github.count('GET /repos/clownfetus/atelier-reports/issues/1/comments'), comments);
  });

  it('keeps the last summary when GitHub cannot be read', async () => {
    const r = await filed();
    github.comment(r.issue, '/reply Seen');
    assert.equal((await one(r)).status, 'looking');
    expireCache();
    globalThis.fetch = async () => new Response('{}', { status: 502 });
    const answer = await one(r);
    assert.equal(answer.status, 'looking');
    assert.equal(answer.messages.length, 1);
  });

  it('offers an experiment only from a release of the public Atelier repo', async () => {
    const r = await filed();
    github.comment(r.issue, `/experiment ${RELEASE} Softer shadows`);
    github.comment(r.issue, '/experiment https://evil.example/clownfetus/Atelier/releases/x Fake', { association: 'OWNER' });
    github.comment(r.issue, `/experiment ${RELEASE} Stranger`, { association: 'NONE' });
    const answer = await one(r);
    assert.deepEqual(answer.experiment, { url: RELEASE, name: 'Softer shadows' });
    assert.equal(answer.messages.length, 0);

    assert.deepEqual(experimentLink(` ${RELEASE}`), { url: RELEASE, name: null });
    for (const url of [
      'http://github.com/clownfetus/Atelier/releases/tag/v1',
      'https://github.com/someone/Atelier/releases/tag/v1',
      'https://github.com.evil.example/clownfetus/Atelier/releases/tag/v1',
      'https://github.com/clownfetus/Atelier/releases/../../../someone/x',
      'https://user@github.com/clownfetus/Atelier/releases/tag/v1',
      'https://github.com/clownfetus/Atelier/releases/',
      'https://github.com/clownfetus/Atelier/issues/1',
      'javascript:alert(1)',
    ]) assert.equal(experimentLink(url), null, url);
    assert.equal(experimentLink(`${RELEASE}?x=1#y`).url, RELEASE);
  });
});

describe('follow-ups from the person', () => {
  beforeEach(() => setup());
  afterEach(() => { globalThis.fetch = realFetch; });

  it('posts text and files as one comment from the Worker, with working links', async () => {
    const r = await filed();
    const started = await message(r, { text: 'It happens with @everyone #3 too ```', files: [{ name: 'report.zip', bytes: 5 }] });
    assert.equal(started.status, 201);
    const data = await started.json();
    assert.match(data.message_id, /^[a-f0-9]{12}$/);
    const path = `/v1/reports/${r.id}/messages/${data.message_id}/files/report.zip`;
    assert.deepEqual(data, { ok: true, message_id: data.message_id, upload: [{ name: 'report.zip', bytes: 5, path }] });

    const early = await submitMessage(r, data.message_id);
    assert.equal(early.status, 409);
    assert.equal((await putMessageFile(r, data.message_id, 'report.zip', 'abc')).status, 400);
    assert.equal((await putMessageFile(r, data.message_id, 'other.zip', 'hello')).status, 404);
    assert.equal((await putMessageFile(r, data.message_id, 'report.zip', 'hello')).status, 200);
    const posted = await submitMessage(r, data.message_id);
    assert.deepEqual(await posted.json(), { ok: true, state: 'posted' });
    assert.equal((await submitMessage(r, data.message_id)).status, 200);
    assert.equal((await putMessageFile(r, data.message_id, 'report.zip', 'hello')).status, 409);

    const thread = github.thread(r.issue);
    assert.equal(thread.length, 1);
    const body = thread[0].body;
    assert.match(body, /Follow-up from the person who sent this report/);
    const outside = body.replace(/(`{3,})text\n[\s\S]*?\n\1/g, '');
    assert.ok(!outside.includes('@everyone') && !outside.includes('#3'));
    // Its file is stored apart from the report's own report.zip, and both still download.
    assert.deepEqual(env.BUCKET.keys(`files/${r.id}/`), [`files/${r.id}/_${data.message_id}_report.zip`, `files/${r.id}/report.zip`]);
    const link = /\[report\.zip\]\((\S+)\)/.exec(body)[1];
    const download = await worker.fetch(new Request(link), env);
    assert.equal(await download.text(), 'hello');
    assert.match(download.headers.get('Content-Disposition'), /filename="report\.zip"/);
    // The Worker's own comment is never a reply to the person.
    assert.deepEqual((await one(r)).messages, []);
  });

  it('takes text alone, checks its length and needs something to send', async () => {
    const r = await filed(undefined, []);
    const ok = await message(r, { text: 'More detail' });
    const { message_id: id, upload } = await ok.json();
    assert.deepEqual(upload, []);
    assert.equal((await submitMessage(r, id)).status, 200);
    assert.equal((await message(r, { text: 'x'.repeat(LIMITS.messageChars + 1) })).status, 413);
    assert.equal((await message(r, { text: '   ' })).status, 400);
    assert.equal((await message(r, { text: 'x', files: [{ name: '../x', bytes: 1 }] })).status, 400);
    assert.equal((await message(r, { text: 'x', files: [{ name: 'a', bytes: LIMITS.maxFileBytes + 1 }] })).status, 413);
    assert.equal((await message({ id: r.id, secret: 'y'.repeat(43) }, { text: 'x' })).status, 404);
    assert.equal((await submitMessage(r, 'f'.repeat(12))).status, 404);
    assert.equal((await submitMessage(r, 'not-an-id')).status, 404);
  });

  it('is refused until the report is filed', async () => {
    setup({ failIssues: 1 });
    const started = await call('POST', '/v1/reports', {
      body: JSON.stringify({ report: report(), files: [] }), headers: { 'X-Atelier-Install': INSTALL },
    });
    const r = await started.json();
    assert.equal((await call('POST', `/v1/reports/${r.id}/submit`, { headers: bearer(r.secret) })).status, 202);
    const refused = await message(r, { text: 'Any news?' });
    assert.equal(refused.status, 409);
    assert.match((await refused.json()).error, /not reached the team yet/);
  });

  it('counts files against the install and daily bytes, but not the report count', async () => {
    const r = await filed(undefined, []);
    const before = await env.BUCKET.read(`limits/${day()}/all.json`);
    await message(r, { text: 'logs', files: [{ name: 'logs.zip', bytes: 100 }] });
    const after = await env.BUCKET.read(`limits/${day()}/all.json`);
    assert.equal(after.reports, before.reports);
    assert.equal(after.bytes, before.bytes + 100);
    const install = env.BUCKET.keys(`limits/${day()}/install-`)[0];
    assert.equal((await env.BUCKET.read(install)).bytes, 100);
    assert.equal((await env.BUCKET.read('stats/storage.json')).bytes, 100);

    await env.BUCKET.put(install, JSON.stringify({ reports: 1, bytes: LIMITS.installBytesPerDay }));
    const refused = await message(r, { text: 'more', files: [{ name: 'more.zip', bytes: 1 }] });
    assert.equal(refused.status, 429);
    assert.match((await refused.json()).error, /a lot of attachments/);
    // The refused one didn't use up a follow-up.
    assert.equal((await env.BUCKET.read(`limits/${day()}/followups-${r.id}.json`)).messages, 1);
  });

  it('allows 20 follow-ups per report a day', async () => {
    const r = await filed(undefined, []);
    for (let i = 0; i < LIMITS.followupsPerReportPerDay; i += 1) assert.equal((await message(r, { text: `n${i}` })).status, 201);
    const refused = await message(r, { text: 'one more' });
    assert.equal(refused.status, 429);
    assert.ok(Number(refused.headers.get('Retry-After')) >= 60);
    assert.match((await refused.json()).error, /20 messages to a report a day/);
  });

  it('queues a follow-up when GitHub is down and posts it on the daily run', async () => {
    setup({ failComments: 1 });
    const r = await filed(undefined, []);
    const { message_id: id } = await (await message(r, { text: 'Still broken' })).json();
    const queued = await submitMessage(r, id);
    assert.equal(queued.status, 202);
    assert.deepEqual(await queued.json(), { ok: true, state: 'queued' });
    assert.equal(github.thread(r.issue).length, 0);
    const result = await daily(env, Date.now() + 11 * 60_000);
    assert.equal(result.messages_posted, 1);
    assert.equal(github.thread(r.issue).length, 1);
    assert.equal((await submitMessage(r, id)).status, 200);
  });

  it('removes follow-ups never submitted after a day', async () => {
    const r = await filed(undefined, []);
    const { message_id: id } = await (await message(r, { text: 'x', files: [{ name: 'a.zip', bytes: 5 }] })).json();
    await putMessageFile(r, id, 'a.zip', 'hello');
    const waiting = await daily(env);
    assert.equal(waiting.storage, 5);
    const result = await daily(env, Date.now() + 25 * 3600_000);
    assert.equal(result.messages_removed, 1);
    assert.deepEqual(env.BUCKET.keys(`files/${r.id}/`), []);
    assert.deepEqual(env.BUCKET.keys(`messages/${r.id}/`), []);
    assert.deepEqual((await env.BUCKET.read(`tickets/${r.id}.json`)).messages, []);
    assert.equal(result.storage, 0);
  });
});

describe('automation on filing', () => {
  beforeEach(() => setup());
  afterEach(() => { globalThis.fetch = realFetch; });

  it('normalises errors so only what matters decides the fingerprint', async () => {
    assert.equal(
      normaliseError('TypeError:  Cannot read "abc" at http://127.0.0.1:5000/gui/app.js:12:5 in C:\\Users\\sam\\x.blend id 4f3a9c2e1b'),
      'typeerror: cannot read <str> at <url> in <path> id <id>');
    assert.equal(normaliseError("can't open 'mesh_01' in /home/alice/mods/x.py, job 0xFF after 12.5s"),
      "can't open <str> in <path> job <id> after <n>s");
    const a = await errorFingerprint({ kind: 'problem', context: { screen: 'library', error: 'Failed /home/a/x.blend after 3 tries' } });
    const b = await errorFingerprint({ kind: 'problem', context: { screen: 'library', error: 'failed  C:\\Users\\b\\y.blend after 9 tries' } });
    const c = await errorFingerprint({ kind: 'problem', context: { screen: 'viewer', error: 'Failed /home/a/x.blend after 3 tries' } });
    const d = await errorFingerprint({ kind: 'idea', context: { screen: 'library', error: 'Failed /home/a/x.blend after 3 tries' } });
    assert.match(a, /^[a-f0-9]{16}$/);
    assert.equal(a, b);
    assert.notEqual(a, c);
    assert.notEqual(a, d);
    assert.equal(await errorFingerprint({ kind: 'problem', context: { screen: 'library', error: '' } }), null);
  });

  it('derives area labels from the screen', () => {
    assert.equal(areaLabel('Library View!'), 'area:library-view');
    assert.equal(areaLabel(' ✨ '), null);
    assert.equal(areaLabel(`${'a'.repeat(29)}-b`), `area:${'a'.repeat(29)}`);
  });

  it('records fingerprints and links later issues to earlier ones by number only', async () => {
    const first = await filed({ error: 'RuntimeError: export 12 failed at /home/a/mod.blend' });
    const other = await filed({ error: 'Something else entirely' });
    const second = await filed({ error: 'RuntimeError: export 99 failed at D:\\mods\\other.blend' });
    const [one, two, three] = github.issues;
    const fp = (await env.BUCKET.read(`tickets/${first.id}.json`)).fingerprint;
    assert.match(fp, /^[a-f0-9]{16}$/);
    assert.ok(one.body.split('\n')[0].includes(`fingerprint=${fp}`));
    assert.match(one.body, new RegExp(`"fingerprint": "${fp}"`));
    assert.deepEqual(one.labels, ['bug', 'from-app', 'area:library']);
    assert.ok(!two.labels.includes('possible-duplicate'));
    assert.deepEqual(three.labels, ['bug', 'from-app', 'area:library', 'possible-duplicate']);
    assert.deepEqual(await env.BUCKET.read(`fingerprints/${fp}.json`).then(x => x.issues), [first.issue, second.issue]);
    const comments = github.thread(second.issue);
    assert.equal(comments.length, 1);
    assert.equal(comments[0].body, `Possible duplicate: the same error fingerprint is on #${first.issue}.`);
    assert.equal(github.thread(other.issue).length, 0);
  });

  it('lists every label the service reads or sets', () => {
    const { labels } = JSON.parse(readFileSync(new URL('../scripts/labels.json', import.meta.url)));
    const names = labels.map(l => l.name);
    for (const name of ['bug', 'idea', 'from-app', 'possible-duplicate', 'agent-ready', 'experiment', ...STATUS_LABELS]) {
      assert.ok(names.includes(name), name);
    }
    for (const label of labels) {
      assert.match(label.color, /^[0-9a-f]{6}$/);
      assert.ok(label.description.length > 0 && label.description.length <= 100, label.name);
    }
  });
});

describe('attachment retention', () => {
  beforeEach(() => setup());
  afterEach(() => { globalThis.fetch = realFetch; });

  it('deletes attachments 30 days after the issue closes, keeping the report', async () => {
    const r = await filed();
    const link = /\[report\.zip\]\((\S+)\)/.exec(github.issues[0].body)[1];
    github.close(r.issue);
    const early = await daily(env, Date.now() + (RETENTION.afterCloseDays - 1) * DAY_MS);
    assert.equal(early.files_deleted, 0);
    assert.deepEqual(env.BUCKET.keys(`files/${r.id}/`), [`files/${r.id}/report.zip`]);

    const result = await daily(env, Date.now() + (RETENTION.afterCloseDays + 1) * DAY_MS);
    assert.equal(result.files_deleted, 1);
    assert.equal(result.storage, 0);
    assert.deepEqual(env.BUCKET.keys(`files/${r.id}/`), []);
    const ticket = await env.BUCKET.read(`tickets/${r.id}.json`);
    assert.ok(ticket.files_deleted_at);
    assert.deepEqual(ticket.files.map(f => [f.name, f.bytes, f.deleted]), [['report.zip', 3, true]]);
    assert.ok(await env.BUCKET.read(`reports/${r.id}.json`));
    const gone = await worker.fetch(new Request(link), env);
    assert.equal(gone.status, 410);
    assert.equal((await gone.json()).error, 'This attachment has been deleted.');
    // Nothing left to delete, so the issue isn't read again.
    const reads = github.count('GET /repos/clownfetus/atelier-reports/issues/');
    await daily(env, Date.now() + (RETENTION.afterCloseDays + 2) * DAY_MS);
    assert.equal(github.count('GET /repos/clownfetus/atelier-reports/issues/'), reads);
  });

  it('deletes them 90 days after filing when still open with no /reply, and keeps them once answered', async () => {
    const quiet = await filed();
    const answered = await filed({ error: 'another' });
    github.comment(answered.issue, '/reply We are on it');
    github.comment(quiet.issue, 'internal only');
    const result = await daily(env, Date.now() + (RETENTION.unansweredDays + 1) * DAY_MS);
    assert.equal(result.files_deleted, 1);
    assert.deepEqual(env.BUCKET.keys(`files/${quiet.id}/`), []);
    assert.deepEqual(env.BUCKET.keys(`files/${answered.id}/`), [`files/${answered.id}/report.zip`]);
  });

  it('keeps a follow-up’s files for the full window after it was sent', async () => {
    const r = await filed();
    const { message_id: id } = await (await message(r, { text: 'logs', files: [{ name: 'logs.zip', bytes: 4 }] })).json();
    await putMessageFile(r, id, 'logs.zip', 'logs');
    await submitMessage(r, id);
    github.close(r.issue, 'completed', Date.now() - 40 * DAY_MS);
    assert.equal((await daily(env)).files_deleted, 0);
    const later = await daily(env, Date.now() + (RETENTION.afterCloseDays + 1) * DAY_MS);
    assert.equal(later.files_deleted, 2);
    const ticket = await env.BUCKET.read(`tickets/${r.id}.json`);
    assert.equal(ticket.messages[0].files[0].deleted, true);
  });
});

describe('public copy of accepted issues', () => {
  afterEach(() => { globalThis.fetch = realFetch; });

  it('is off unless PUBLIC_REPO is set', async () => {
    setup();
    const r = await filed();
    github.label(r.issue, 'accepted');
    github.comment(r.issue, '/public Export fails\nExports stop on large mods.');
    await one(r);
    await daily(env, Date.now() + 11 * 60_000);
    assert.equal(github.public.length, 0);
    assert.ok(!github.tokens.some(t => t.repositories.includes('Atelier')));
  });

  it('copies only the /public text, once, with a token for the public repo', async () => {
    setup({}, { PUBLIC_REPO: 'clownfetus/Atelier' });
    const r = await filed();
    github.label(r.issue, 'accepted');
    await one(r);
    assert.equal(github.public.length, 0);

    github.comment(r.issue, '/public\nLarge mods fail to export\n\nExporting a mod over 2 GB stops partway.');
    github.comment(r.issue, '/public from a stranger', { association: 'NONE' });
    expireCache();
    await one(r);
    assert.equal(github.public.length, 1);
    const [copy] = github.public;
    assert.equal(copy.title, 'Large mods fail to export');
    assert.equal(copy.body,
      'Large mods fail to export\n\nExporting a mod over 2 GB stops partway.\n\n_This issue came from a report sent in Atelier._');
    assert.deepEqual(copy.labels, []);
    assert.ok(!copy.body.includes('Export failed'));
    assert.deepEqual(github.tokens.map(t => t.repositories), [['atelier-reports'], ['Atelier']]);
    const ticket = await env.BUCKET.read(`tickets/${r.id}.json`);
    assert.deepEqual([ticket.public_issue.repo, ticket.public_issue.number], ['clownfetus/Atelier', 1]);
    assert.equal(ticket.public_claim, undefined);
    assert.equal(github.thread(r.issue).at(-1).body, 'Public copy: clownfetus/Atelier#1');

    expireCache();
    await one(r);
    await daily(env, Date.now() + 11 * 60_000);
    assert.equal(github.public.length, 1);
  });

  it('is made by the daily run too, and waits when the app is not on the public repo', async () => {
    setup({ installed: ['clownfetus/atelier-reports'] }, { PUBLIC_REPO: 'clownfetus/Atelier' });
    const r = await filed();
    github.label(r.issue, 'accepted');
    github.comment(r.issue, '/public Dark mode for the viewer');
    assert.equal((await daily(env, Date.now() + 11 * 60_000)).published, 0);
    assert.equal((await env.BUCKET.read(`tickets/${r.id}.json`)).public_claim, undefined);
    resetCaches();
    github = fakeGitHub(KEY.publicKey);
    globalThis.fetch = github.fetch;
    // A fresh fake has the same issue again, accepted with its /public comment.
    github.issues.push({
      title: 'x', body: '', labels: ['bug', 'accepted'], number: 1, state: 'open', state_reason: null, closed_at: null,
      updated_at: new Date().toISOString(), assignees: [], milestone: null, thread: [],
    });
    github.comment(1, '/public Dark mode for the viewer');
    assert.equal((await daily(env, Date.now() + 22 * 60_000)).published, 1);
    assert.equal(github.public[0].title, 'Dark mode for the viewer');
  });
});
