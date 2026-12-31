// Atelier reports service.
//
//   POST /v1/reports                      start a report: its text and the files to come
//   PUT  /v1/reports/<id>/files/<name>    upload one file (Authorization: Bearer <report secret>)
//   POST /v1/reports/<id>/submit          file the issue once every file is in
//   GET  /v1/files/<id>/<name>?sig=...    an attachment, for links in the private issue
//   GET  /v1/health
//
// Atelier's own backend calls this, not a browser, so there are no CORS headers. Each report
// gets a random secret that only the reporter's PC holds; the bucket keeps its SHA-256.
// Install IDs are stored hashed too, and IP addresses never.

import { createIssue } from './github.js';
import { issueBody, issueLabels, issueTitle } from './format.js';
import { LIMITS, LimitError, day, readJson, recountStorage, reserve, updateJson, writeJson } from './limits.js';

const FILE_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/;
const TICKET_ID = /^[a-f0-9]{20}$/;
const INSTALL_ID = /^[A-Za-z0-9-]{16,64}$/;
const TEXT = { what_happened: 5000, trying_to_do: 5000, name: 80 };
const CONTEXT = { screen: 80, error: 2000, job: 200 };
const STALE_UPLOAD_MS = 24 * 3600_000;
const RETRY_FILING_MS = 10 * 60_000;

const json = (status, value, headers = {}) => new Response(JSON.stringify(value), {
  status, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store', ...headers },
});
const fail = (status, error, headers) => json(status, { ok: false, error }, headers);

const hex = bytes => [...new Uint8Array(bytes)].map(b => b.toString(16).padStart(2, '0')).join('');
const sha256 = async text => hex(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text)));
const randomHex = n => hex(crypto.getRandomValues(new Uint8Array(n)));
const randomSecret = () => btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(32))))
  .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');

async function linkKey(env) {
  return crypto.subtle.importKey('raw', new TextEncoder().encode(env.FILE_LINK_KEY), { name: 'HMAC', hash: 'SHA-256' },
    false, ['sign', 'verify']);
}

export async function fileLink(env, id, name) {
  const sig = await crypto.subtle.sign('HMAC', await linkKey(env), new TextEncoder().encode(`${id}/${name}`));
  return `${env.PUBLIC_URL}/v1/files/${id}/${encodeURIComponent(name)}?sig=${hex(sig)}`;
}

async function linkValid(env, id, name, sig) {
  if (!/^[a-f0-9]{64}$/.test(sig || '')) return false;
  const bytes = new Uint8Array(sig.match(/../g).map(h => parseInt(h, 16)));
  return crypto.subtle.verify('HMAC', await linkKey(env), bytes, new TextEncoder().encode(`${id}/${name}`));
}

const clip = (value, limit) => (typeof value === 'string' ? value.replace(/\r\n?/g, '\n').trim().slice(0, limit) : '');

function plain(value, depth = 0) {
  // Keep report data to JSON values of a sensible size: no deep nesting, long strings or big lists.
  if (value === null || typeof value === 'boolean') return value;
  if (typeof value === 'number') return Number.isFinite(value) ? value : null;
  if (typeof value === 'string') return value.slice(0, 500);
  if (depth >= 3) return null;
  if (Array.isArray(value)) return value.slice(0, 20).map(item => plain(item, depth + 1));
  if (typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).slice(0, 40).map(([k, v]) => [k.slice(0, 60), plain(v, depth + 1)]));
  }
  return null;
}

export function validateStart(body) {
  if (!body || typeof body !== 'object') throw new LimitError(400, 'The report is empty.');
  const source = body.report;
  if (!source || typeof source !== 'object') throw new LimitError(400, 'The report is missing.');
  const kind = source.kind === 'idea' ? 'idea' : source.kind === 'problem' ? 'problem' : null;
  if (!kind) throw new LimitError(400, 'Unknown report type.');
  const report = { schema: Number(source.schema) || 1, kind, created: clip(source.created, 40) };
  for (const [name, limit] of Object.entries(TEXT)) report[name] = clip(source[name], limit);
  if (!report.what_happened) throw new LimitError(400, kind === 'idea' ? 'Describe your idea.' : 'Say what happened.');
  const context = source.context && typeof source.context === 'object' ? source.context : {};
  report.context = Object.fromEntries(Object.entries(CONTEXT).map(([name, limit]) => [name, clip(context[name], limit)]));
  for (const name of ['system', 'facts', 'attachments']) report[name] = plain(source[name] ?? {});

  const files = Array.isArray(body.files) ? body.files : [];
  if (files.length > LIMITS.maxFiles) throw new LimitError(413, `A report can have at most ${LIMITS.maxFiles} files.`);
  const seen = new Set();
  let total = 0;
  const clean = files.map(file => {
    const name = file?.name;
    const bytes = file?.bytes;
    if (typeof name !== 'string' || !FILE_NAME.test(name) || seen.has(name)) throw new LimitError(400, 'A file name is not allowed.');
    if (!Number.isInteger(bytes) || bytes < 1) throw new LimitError(400, 'A file size is missing.');
    if (bytes > LIMITS.maxFileBytes) throw new LimitError(413, 'A file is over 90 MB. Leave out a project or some logs.');
    seen.add(name);
    total += bytes;
    return { name, bytes, uploaded: false };
  });
  if (total > LIMITS.maxReportBytes) throw new LimitError(413, 'The attachments come to more than 90 MB. Leave out a project or some logs.');
  return { report, files: clean, total };
}

async function readBody(request, limit) {
  const length = Number(request.headers.get('Content-Length') || 0);
  if (length > limit) throw new LimitError(413, 'The report text is too long.');
  const text = await request.text();
  if (text.length > limit) throw new LimitError(413, 'The report text is too long.');
  try {
    return JSON.parse(text);
  } catch {
    throw new LimitError(400, 'The report could not be read.');
  }
}

async function burst(env, request) {
  if (!env.BURST) return;
  const key = request.headers.get('CF-Connecting-IP') || 'unknown';
  const { success } = await env.BURST.limit({ key });
  if (!success) throw new LimitError(429, 'Too many requests. Wait a minute and try again.', 60);
}

async function authorised(env, request, id) {
  if (!TICKET_ID.test(id)) throw new LimitError(404, 'That report was not found.');
  const found = await readJson(env.BUCKET, `tickets/${id}.json`);
  const secret = /^Bearer (\S{20,200})$/.exec(request.headers.get('Authorization') || '')?.[1];
  // The same answer for a missing report and a wrong secret, so neither can be probed.
  if (!found || !secret || (await sha256(secret)) !== found.value.secret_hash) {
    throw new LimitError(404, 'That report was not found.');
  }
  return found.value;
}

async function start(env, request, now) {
  await burst(env, request);
  const install = request.headers.get('X-Atelier-Install') || '';
  if (!INSTALL_ID.test(install)) throw new LimitError(400, 'This copy of Atelier did not identify itself.');
  const { report, files, total } = validateStart(await readBody(request, LIMITS.maxJsonBytes));
  const installHash = await sha256(`atelier-install:${install}`);
  await reserve(env.BUCKET, installHash.slice(0, 32), total, now);
  const id = randomHex(10);
  const secret = randomSecret();
  const ticket = {
    id, state: 'uploading', kind: report.kind, created: new Date(now).toISOString(),
    install: installHash.slice(0, 32), secret_hash: await sha256(secret), files, reserved: total,
  };
  await writeJson(env.BUCKET, `tickets/${id}.json`, ticket);
  await writeJson(env.BUCKET, `reports/${id}.json`, report);
  return json(201, {
    ok: true, id, secret,
    upload: files.map(f => ({ name: f.name, bytes: f.bytes, path: `/v1/reports/${id}/files/${encodeURIComponent(f.name)}` })),
  });
}

async function upload(env, request, id, name) {
  await burst(env, request);
  const ticket = await authorised(env, request, id);
  if (ticket.state !== 'uploading') throw new LimitError(409, 'This report has already been sent.');
  const file = ticket.files.find(f => f.name === name);
  if (!file) throw new LimitError(404, 'That file is not part of this report.');
  const length = Number(request.headers.get('Content-Length'));
  if (!Number.isInteger(length) || length !== file.bytes || !request.body) {
    throw new LimitError(400, `Upload ${name} with its exact size.`);
  }
  const stored = await env.BUCKET.put(`files/${id}/${name}`, request.body, {
    httpMetadata: { contentType: 'application/octet-stream' },
  });
  if (!stored || stored.size !== file.bytes) {
    await env.BUCKET.delete(`files/${id}/${name}`);
    throw new LimitError(400, `${name} did not arrive whole. Try again.`);
  }
  await updateJson(env.BUCKET, `tickets/${id}.json`, ticket, current => ({
    ...current, files: current.files.map(f => (f.name === name ? { ...f, uploaded: true } : f)),
  }));
  return json(200, { ok: true });
}

async function file(env, ticket) {
  const report = (await readJson(env.BUCKET, `reports/${ticket.id}.json`))?.value;
  if (!report) throw new Error('report text missing');
  const links = [];
  for (const f of ticket.files) links.push({ name: f.name, bytes: f.bytes, url: await fileLink(env, ticket.id, f.name) });
  const issue = await createIssue(env, { title: issueTitle(report), body: issueBody(ticket, report, links), labels: issueLabels(report) });
  return updateJson(env.BUCKET, `tickets/${ticket.id}.json`, ticket, current => ({
    ...current, state: 'filed', issue: issue.number, filed: new Date().toISOString(),
  }));
}

async function submit(env, request, id, now) {
  await burst(env, request);
  let ticket = await authorised(env, request, id);
  if (ticket.state === 'filed') return json(200, { ok: true, state: 'filed' });
  const missing = ticket.files.filter(f => !f.uploaded).map(f => f.name);
  if (missing.length) throw new LimitError(409, `Still waiting for ${missing.join(', ')}.`);
  if (ticket.state === 'uploading') {
    ticket = await updateJson(env.BUCKET, `tickets/${id}.json`, ticket, current => ({
      ...current, state: 'uploaded', uploaded_at: new Date(now).toISOString(),
    }));
  }
  try {
    await file(env, ticket);
  } catch (error) {
    // The report is safe in the bucket; the daily run files it if GitHub is down now.
    console.error('filing failed', id, error.status || error.message);
    return json(202, { ok: true, state: 'queued' });
  }
  return json(200, { ok: true, state: 'filed' });
}

async function download(env, request, id, name, url) {
  if (!TICKET_ID.test(id) || !FILE_NAME.test(name) || !(await linkValid(env, id, name, url.searchParams.get('sig')))) {
    return fail(404, 'Not found.');
  }
  const object = await env.BUCKET.get(`files/${id}/${name}`);
  if (!object) return fail(404, 'This attachment has been deleted.');
  return new Response(object.body, {
    headers: {
      'Content-Type': 'application/octet-stream',
      'Content-Disposition': `attachment; filename="${name}"`,
      'Content-Length': String(object.size),
      'Content-Security-Policy': 'sandbox',
      'X-Content-Type-Options': 'nosniff',
      'Cache-Control': 'private, no-store',
    },
  });
}

async function route(request, env, now) {
  const url = new URL(request.url);
  let parts;
  try {
    parts = url.pathname.split('/').filter(Boolean).map(decodeURIComponent);
  } catch {
    return fail(404, 'Not found.');
  }
  const { method } = request;
  if (method === 'GET' && url.pathname === '/v1/health') return json(200, { ok: true });
  if (method === 'POST' && url.pathname === '/v1/reports') return start(env, request, now);
  if (parts[0] === 'v1' && parts[1] === 'reports' && parts.length === 5 && parts[3] === 'files' && method === 'PUT') {
    return upload(env, request, parts[2], parts[4]);
  }
  if (parts[0] === 'v1' && parts[1] === 'reports' && parts.length === 4 && parts[3] === 'submit' && method === 'POST') {
    return submit(env, request, parts[2], now);
  }
  if (parts[0] === 'v1' && parts[1] === 'files' && parts.length === 4 && method === 'GET') {
    return download(env, request, parts[2], parts[3], url);
  }
  return fail(404, 'Not found.');
}

async function deleteTicket(env, ticket) {
  for (const f of ticket.files) await env.BUCKET.delete(`files/${ticket.id}/${f.name}`);
  await env.BUCKET.delete([`tickets/${ticket.id}.json`, `reports/${ticket.id}.json`]);
}

export async function daily(env, now = Date.now()) {
  const result = { removed: 0, filed: 0, failed: 0 };
  let cursor;
  do {
    const page = await env.BUCKET.list({ prefix: 'tickets/', cursor });
    for (const object of page.objects) {
      const ticket = (await readJson(env.BUCKET, object.key))?.value;
      if (!ticket) continue;
      const age = now - Date.parse(ticket.created);
      if (ticket.state === 'uploading' && age > STALE_UPLOAD_MS) {
        await deleteTicket(env, ticket);
        result.removed += 1;
      } else if (ticket.state === 'uploaded' && now - Date.parse(ticket.uploaded_at || ticket.created) > RETRY_FILING_MS) {
        try {
          await file(env, ticket);
          result.filed += 1;
        } catch (error) {
          console.error('filing retry failed', ticket.id, error.status || error.message);
          result.failed += 1;
        }
      }
    }
    cursor = page.truncated ? page.cursor : undefined;
  } while (cursor);
  // Day counters older than two days are no longer read.
  const keep = new Set([day(now), day(now - 86400_000), day(now - 2 * 86400_000)]);
  cursor = undefined;
  do {
    const page = await env.BUCKET.list({ prefix: 'limits/', cursor });
    const old = page.objects.map(o => o.key).filter(key => !keep.has(key.split('/')[1]));
    if (old.length) await env.BUCKET.delete(old);
    cursor = page.truncated ? page.cursor : undefined;
  } while (cursor);
  result.storage = await recountStorage(env.BUCKET, now);
  return result;
}

export default {
  async fetch(request, env) {
    try {
      return await route(request, env, Date.now());
    } catch (error) {
      if (error instanceof LimitError) {
        return fail(error.status, error.message, error.retryAfter ? { 'Retry-After': String(error.retryAfter) } : {});
      }
      console.error('unexpected', error?.message);
      return fail(500, 'The report service had a problem. Save the report as a ZIP and try again later.');
    }
  },
  async scheduled(_event, env, ctx) {
    ctx.waitUntil(daily(env));
  },
};

