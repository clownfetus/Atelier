// Helpers shared by the routes: JSON answers, hashing, signed attachment links, request
// bodies, the burst limit and the report secret check.

import { LIMITS, LimitError, readJson } from './limits.js';

export const FILE_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/;
// Follow-up files are stored as _<message id>_<name>. A report's own files start with a letter
// or digit, so the two can never clash.
export const STORED_NAME = /^(?:_[a-f0-9]{12}_)?[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/;
export const TICKET_ID = /^[a-f0-9]{20}$/;
export const MESSAGE_ID = /^[a-f0-9]{12}$/;

export const json = (status, value, headers = {}) => new Response(JSON.stringify(value), {
  status, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store', ...headers },
});
export const fail = (status, error, headers) => json(status, { ok: false, error }, headers);

export const hex = bytes => [...new Uint8Array(bytes)].map(b => b.toString(16).padStart(2, '0')).join('');
export const sha256 = async text => hex(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text)));
export const randomHex = n => hex(crypto.getRandomValues(new Uint8Array(n)));
export const randomSecret = () => btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(32))))
  .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');

async function linkKey(env) {
  return crypto.subtle.importKey('raw', new TextEncoder().encode(env.FILE_LINK_KEY), { name: 'HMAC', hash: 'SHA-256' },
    false, ['sign', 'verify']);
}

export async function fileLink(env, id, name) {
  const sig = await crypto.subtle.sign('HMAC', await linkKey(env), new TextEncoder().encode(`${id}/${name}`));
  return `${env.PUBLIC_URL}/v1/files/${id}/${encodeURIComponent(name)}?sig=${hex(sig)}`;
}

export async function linkValid(env, id, name, sig) {
  if (!/^[a-f0-9]{64}$/.test(sig || '')) return false;
  const bytes = new Uint8Array(sig.match(/../g).map(h => parseInt(h, 16)));
  return crypto.subtle.verify('HMAC', await linkKey(env), bytes, new TextEncoder().encode(`${id}/${name}`));
}

export const clip = (value, limit) => (typeof value === 'string' ? value.replace(/\r\n?/g, '\n').trim().slice(0, limit) : '');

// The list of files a report or a follow-up will upload: names, sizes, count and total.
export function validateFiles(files) {
  files = Array.isArray(files) ? files : [];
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
  return { files: clean, total };
}

export async function readBody(request, limit) {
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

export async function burst(env, request) {
  if (!env.BURST) return;
  const key = request.headers.get('CF-Connecting-IP') || 'unknown';
  const { success } = await env.BURST.limit({ key });
  if (!success) throw new LimitError(429, 'Too many requests. Wait a minute and try again.', 60);
}

// The ticket, if `secret` is its report secret. Null for a missing report and a wrong secret
// alike, so neither can be told from the other.
export async function ticketFor(env, id, secret) {
  if (typeof id !== 'string' || !TICKET_ID.test(id)) return null;
  if (typeof secret !== 'string' || !/^\S{20,200}$/.test(secret)) return null;
  const found = await readJson(env.BUCKET, `tickets/${id}.json`);
  if (!found || (await sha256(secret)) !== found.value.secret_hash) return null;
  return found.value;
}

export async function authorised(env, request, id) {
  const secret = /^Bearer (\S{20,200})$/.exec(request.headers.get('Authorization') || '')?.[1];
  const ticket = await ticketFor(env, id, secret);
  if (!ticket) throw new LimitError(404, 'That report was not found.');
  return ticket;
}

// Stream one upload into R2 at `key`, checking it arrived at exactly `bytes`.
export async function storeUpload(env, request, key, bytes, name) {
  const length = Number(request.headers.get('Content-Length'));
  if (!Number.isInteger(length) || length !== bytes || !request.body) {
    throw new LimitError(400, `Upload ${name} with its exact size.`);
  }
  const stored = await env.BUCKET.put(key, request.body, { httpMetadata: { contentType: 'application/octet-stream' } });
  if (!stored || stored.size !== bytes) {
    await env.BUCKET.delete(key);
    throw new LimitError(400, `${name} did not arrive whole. Try again.`);
  }
}
