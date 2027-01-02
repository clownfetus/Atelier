// Atelier reports service.
//
//   POST /v1/reports                      start a report: its text and the files to come
//   PUT  /v1/reports/<id>/files/<name>    upload one file (Authorization: Bearer <report secret>)
//   POST /v1/reports/<id>/submit          file the issue once every file is in
//   POST /v1/reports/status               status, replies and experiments for My reports
//   POST /v1/reports/<id>/messages        a follow-up from the person (see messages.js)
//   PUT  /v1/reports/<id>/messages/<message id>/files/<name>
//   POST /v1/reports/<id>/messages/<message id>/submit
//   GET  /v1/files/<id>/<name>?sig=...    an attachment, for links in the private issue
//   GET  /v1/health
//
// Atelier's own backend calls this, not a browser, so there are no CORS headers. Each report
// gets a random secret that only the reporter's PC holds; the bucket keeps its SHA-256.
// Install IDs are stored hashed too, and IP addresses never.

import { addComment, addLabels, createIssue } from './github.js';
import { duplicateComment, issueBody, issueLabels, issueTitle } from './format.js';
import { errorFingerprint } from './fingerprint.js';
import {
  Budget, deleteFiles, issueSummary, maybePublish, retentionCandidate, retentionDue, statusEntry, wasDeleted,
} from './issues.js';
import { postMessage, startMessage, submitMessage, uploadMessageFile } from './messages.js';
import {
  MESSAGE_ID, STORED_NAME, TICKET_ID, authorised, burst, clip, fail, fileLink, json, linkValid, randomHex, randomSecret,
  readBody, sha256, storeUpload, ticketFor, validateFiles,
} from './common.js';
import { GITHUB, LIMITS, LimitError, day, readJson, recountStorage, reserve, updateJson, writeJson } from './limits.js';

export { fileLink };

const INSTALL_ID = /^[A-Za-z0-9-]{16,64}$/;
const TEXT = { what_happened: 5000, trying_to_do: 5000, name: 80 };
const CONTEXT = { screen: 80, error: 2000, job: 200 };
const STALE_UPLOAD_MS = 24 * 3600_000;
const RETRY_FILING_MS = 10 * 60_000;
const KEEP_FINGERPRINT_ISSUES = 50;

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

  const { files, total } = validateFiles(body.files);
  return { report, files, total };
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
  await storeUpload(env, request, `files/${id}/${name}`, file.bytes, name);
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
  const fingerprint = await errorFingerprint(report);
  const record = fingerprint ? `fingerprints/${fingerprint}.json` : null;
  const earlier = record ? (await readJson(env.BUCKET, record))?.value?.issues || [] : [];
  const labels = issueLabels(report);
  if (earlier.length) labels.push('possible-duplicate');
  const issue = await createIssue(env, {
    title: issueTitle(report), body: issueBody(ticket, report, links, fingerprint), labels,
  });
  const filed = await updateJson(env.BUCKET, `tickets/${ticket.id}.json`, ticket, current => ({
    ...current, state: 'filed', issue: issue.number, filed: new Date().toISOString(), fingerprint,
  }));
  // The issue is filed; linking it to earlier ones is a bonus that mustn't file it twice.
  if (record) {
    try {
      const { issues } = await updateJson(env.BUCKET, record, { issues: [] }, current => ({
        issues: [...current.issues.filter(n => n !== issue.number), issue.number].slice(-KEEP_FINGERPRINT_ISSUES),
        updated: new Date().toISOString(),
      }));
      const before = issues.filter(n => n !== issue.number);
      if (before.length) {
        if (!earlier.length) await addLabels(env, issue.number, ['possible-duplicate']);
        await addComment(env, issue.number, duplicateComment(before));
      }
    } catch (error) {
      console.error('linking duplicates failed', ticket.id, error.status || error.message);
    }
  }
  return filed;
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

async function status(env, request, now) {
  await burst(env, request);
  const body = await readBody(request, LIMITS.maxJsonBytes);
  const list = body?.reports;
  if (!Array.isArray(list)) throw new LimitError(400, 'List the reports to check.');
  if (list.length > LIMITS.statusBatch) throw new LimitError(413, `Check at most ${LIMITS.statusBatch} reports at a time.`);
  const budget = new Budget(GITHUB.statusCalls);
  const reports = [];
  for (const item of list) {
    const ticket = await ticketFor(env, item?.id, item?.secret);
    if (!ticket) {
      // The same answer for a missing report and a wrong secret.
      reports.push({ id: typeof item?.id === 'string' ? item.id.slice(0, 40) : null, state: 'not_found' });
      continue;
    }
    let entry = null;
    if (ticket.state === 'filed') {
      entry = await issueSummary(env, ticket.issue, { budget, now });
      await maybePublish(env, ticket, entry, budget, now);
    }
    reports.push(statusEntry(ticket, entry));
  }
  return json(200, { ok: true, reports });
}

async function download(env, request, id, name, url) {
  if (!TICKET_ID.test(id) || !STORED_NAME.test(name) || !(await linkValid(env, id, name, url.searchParams.get('sig')))) {
    return fail(404, 'Not found.');
  }
  const object = await env.BUCKET.get(`files/${id}/${name}`);
  if (!object) {
    const ticket = (await readJson(env.BUCKET, `tickets/${id}.json`))?.value;
    return ticket && wasDeleted(ticket, name) ? fail(410, 'This attachment has been deleted.') : fail(404, 'Not found.');
  }
  const shown = name.replace(/^_[a-f0-9]{12}_/, '');
  return new Response(object.body, {
    headers: {
      'Content-Type': 'application/octet-stream',
      'Content-Disposition': `attachment; filename="${shown}"`,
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
  if (method === 'POST' && url.pathname === '/v1/reports/status') return status(env, request, now);
  const reports = parts[0] === 'v1' && parts[1] === 'reports';
  if (reports && parts.length === 5 && parts[3] === 'files' && method === 'PUT') {
    return upload(env, request, parts[2], parts[4]);
  }
  if (reports && parts.length === 4 && parts[3] === 'submit' && method === 'POST') {
    return submit(env, request, parts[2], now);
  }
  if (reports && parts.length >= 4 && parts[3] === 'messages') {
    if (parts.length === 4 && method === 'POST') return startMessage(env, request, parts[2], now);
    if (parts.length > 4 && !MESSAGE_ID.test(parts[4])) return fail(404, 'Not found.');
    if (parts.length === 7 && parts[5] === 'files' && method === 'PUT') {
      return uploadMessageFile(env, request, parts[2], parts[4], parts[6]);
    }
    if (parts.length === 6 && parts[5] === 'submit' && method === 'POST') {
      return submitMessage(env, request, parts[2], parts[4], now);
    }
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

// Follow-ups never submitted within a day are removed; submitted ones GitHub refused are posted again.
async function tidyMessages(env, ticket, now, budget, result) {
  const key = `tickets/${ticket.id}.json`;
  let current = ticket;
  for (const message of ticket.messages || []) {
    const waiting = message.state === 'uploaded' || message.state === 'posting';
    const since = Date.parse(message.posting_at || message.uploaded_at || message.created);
    if (message.state === 'uploading' && now - Date.parse(message.created) > STALE_UPLOAD_MS) {
      await env.BUCKET.delete([...message.files.map(f => `files/${ticket.id}/${f.stored}`), `messages/${ticket.id}/${message.id}.json`]);
      current = await updateJson(env.BUCKET, key, current, value => ({
        ...value, messages: (value.messages || []).filter(m => m.id !== message.id),
      }));
      result.messages_removed += 1;
    } else if (waiting && now - since > RETRY_FILING_MS && budget.spend(1)) {
      try {
        if ((await postMessage(env, current, message.id, now)) === 'posted') result.messages_posted += 1;
      } catch (error) {
        console.error('follow-up retry failed', ticket.id, error.status || error.message);
        result.failed += 1;
      }
      current = (await readJson(env.BUCKET, key))?.value || current;
    }
  }
  return current;
}

export async function daily(env, now = Date.now()) {
  const result = {
    removed: 0, filed: 0, failed: 0, messages_removed: 0, messages_posted: 0, checked: 0, files_deleted: 0, published: 0,
  };
  const budget = new Budget(GITHUB.dailyCalls);
  const candidates = [];
  let cursor;
  do {
    const page = await env.BUCKET.list({ prefix: 'tickets/', cursor });
    for (const object of page.objects) {
      let ticket = (await readJson(env.BUCKET, object.key))?.value;
      if (!ticket) continue;
      const age = now - Date.parse(ticket.created);
      if (ticket.state === 'uploading' && age > STALE_UPLOAD_MS) {
        await deleteTicket(env, ticket);
        result.removed += 1;
      } else if (ticket.state === 'uploaded' && now - Date.parse(ticket.uploaded_at || ticket.created) > RETRY_FILING_MS) {
        if (!budget.spend(3)) continue;
        try {
          await file(env, ticket);
          result.filed += 1;
        } catch (error) {
          console.error('filing retry failed', ticket.id, error.status || error.message);
          result.failed += 1;
        }
      } else if (ticket.state === 'filed') {
        if (ticket.messages?.length) ticket = await tidyMessages(env, ticket, now, budget, result);
        if (retentionCandidate(ticket, now) || (env.PUBLIC_REPO && !ticket.public_issue)) candidates.push(ticket);
      }
    }
    cursor = page.truncated ? page.cursor : undefined;
  } while (cursor);

  // Read the issues that may need something done, least recently read first, within the budget.
  // Attachments are deleted and public copies made only on a summary read just now.
  const queue = [];
  for (const ticket of candidates) {
    const cached = (await readJson(env.BUCKET, `cache/issues/${ticket.issue}.json`))?.value;
    const settled = cached?.summary.state === 'closed' && !cached.summary.labels.includes('accepted');
    if (!retentionCandidate(ticket, now) && settled) continue;
    queue.push({ ticket, fetched: cached?.fetched || 0 });
  }
  queue.sort((a, b) => a.fetched - b.fetched);
  for (const { ticket } of queue) {
    if (budget.left < 1) break;
    const entry = await issueSummary(env, ticket.issue, { budget, now });
    if (!entry || entry.stale) continue;
    result.checked += 1;
    if (retentionDue(ticket, entry.summary, now)) result.files_deleted += await deleteFiles(env, ticket, now);
    if (await maybePublish(env, ticket, entry, budget, now)) result.published += 1;
  }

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

