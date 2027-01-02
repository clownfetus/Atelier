// Follow-ups from the person on a filed report: text, files or both, posted by the Worker as
// one comment on their issue. The same secret as the report; the same file limits, and their
// files count against the same daily allowances.
//
//   POST /v1/reports/<id>/messages                              { text, files: [{ name, bytes }] }
//   PUT  /v1/reports/<id>/messages/<message id>/files/<name>    exact Content-Length
//   POST /v1/reports/<id>/messages/<message id>/submit

import { addComment } from './github.js';
import { followupBody } from './format.js';
import { authorised, burst, fileLink, json, randomHex, readBody, storeUpload, validateFiles } from './common.js';
import { LIMITS, LimitError, day, readJson, reserve, secondsToMidnight, updateJson, writeJson } from './limits.js';

const CLAIM_MS = 10 * 60_000;

const withMessage = (ticket, id, change) => ({
  ...ticket, messages: (ticket.messages || []).map(m => (m.id === id ? { ...m, ...change(m) } : m)),
});

function findMessage(ticket, id) {
  const message = (ticket.messages || []).find(m => m.id === id);
  if (!message) throw new LimitError(404, 'That message was not found.');
  return message;
}

const notFiled = () => new LimitError(409, 'This report has not reached the team yet. Try again later.');

export async function startMessage(env, request, id, now) {
  await burst(env, request);
  const ticket = await authorised(env, request, id);
  if (ticket.state !== 'filed') throw notFiled();
  const body = await readBody(request, LIMITS.maxJsonBytes);
  const text = typeof body?.text === 'string' ? body.text.replace(/\r\n?/g, '\n').trim() : '';
  if (text.length > LIMITS.messageChars) throw new LimitError(413, `A message can be at most ${LIMITS.messageChars} characters.`);
  const { files, total } = validateFiles(body?.files);
  if (!text && !files.length) throw new LimitError(400, 'Write a message or add a file.');

  const counter = `limits/${day(now)}/followups-${id}.json`;
  await updateJson(env.BUCKET, counter, { messages: 0 }, used => {
    if (used.messages + 1 > LIMITS.followupsPerReportPerDay) {
      throw new LimitError(429, `You can add ${LIMITS.followupsPerReportPerDay} messages to a report a day. Try again tomorrow.`,
        secondsToMidnight(now));
    }
    return { messages: used.messages + 1 };
  });
  if (total) {
    try {
      await reserve(env.BUCKET, ticket.install, total, now, 0);
    } catch (error) {
      await updateJson(env.BUCKET, counter, { messages: 0 }, used => ({ messages: Math.max(0, used.messages - 1) })).catch(() => {});
      throw error;
    }
  }
  const messageId = randomHex(6);
  const message = {
    id: messageId, state: 'uploading', created: new Date(now).toISOString(), reserved: total,
    files: files.map(f => ({ ...f, stored: `_${messageId}_${f.name}` })),
  };
  await writeJson(env.BUCKET, `messages/${id}/${messageId}.json`, { text });
  await updateJson(env.BUCKET, `tickets/${id}.json`, ticket, current => ({
    ...current, messages: [...(current.messages || []), message],
  }));
  return json(201, {
    ok: true, message_id: messageId,
    upload: files.map(f => ({
      name: f.name, bytes: f.bytes,
      path: `/v1/reports/${id}/messages/${messageId}/files/${encodeURIComponent(f.name)}`,
    })),
  });
}

export async function uploadMessageFile(env, request, id, messageId, name) {
  await burst(env, request);
  const ticket = await authorised(env, request, id);
  const message = findMessage(ticket, messageId);
  if (message.state !== 'uploading') throw new LimitError(409, 'This message has already been sent.');
  const file = message.files.find(f => f.name === name);
  if (!file) throw new LimitError(404, 'That file is not part of this message.');
  await storeUpload(env, request, `files/${id}/${file.stored}`, file.bytes, name);
  await updateJson(env.BUCKET, `tickets/${id}.json`, ticket, current => withMessage(current, messageId, m => ({
    files: m.files.map(f => (f.name === name ? { ...f, uploaded: true } : f)),
  })));
  return json(200, { ok: true });
}

// Post a submitted follow-up as a comment. 'posted', or 'posting' while another request posts it.
export async function postMessage(env, ticket, messageId, now = Date.now()) {
  const key = `tickets/${ticket.id}.json`;
  let claimed = false;
  const current = await updateJson(env.BUCKET, key, ticket, value => {
    const message = (value.messages || []).find(m => m.id === messageId);
    claimed = Boolean(message) && (message.state === 'uploaded' ||
      (message.state === 'posting' && now - Date.parse(message.posting_at) > CLAIM_MS));
    return claimed ? withMessage(value, messageId, () => ({ state: 'posting', posting_at: new Date(now).toISOString() })) : value;
  });
  const message = current.messages.find(m => m.id === messageId);
  if (!claimed) return message.state;
  try {
    const text = (await readJson(env.BUCKET, `messages/${ticket.id}/${messageId}.json`))?.value?.text || '';
    const links = [];
    for (const f of message.files) links.push({ name: f.name, bytes: f.bytes, url: await fileLink(env, ticket.id, f.stored) });
    const comment = await addComment(env, current.issue, followupBody(current, message, text, links));
    await updateJson(env.BUCKET, key, ticket, value => withMessage(value, messageId, () => ({
      state: 'posted', posted: new Date(now).toISOString(), comment: comment.id, posting_at: undefined,
    })));
    return 'posted';
  } catch (error) {
    await updateJson(env.BUCKET, key, ticket, value => withMessage(value, messageId, () => ({
      state: 'uploaded', posting_at: undefined,
    }))).catch(() => {});
    throw error;
  }
}

export async function submitMessage(env, request, id, messageId, now) {
  await burst(env, request);
  let ticket = await authorised(env, request, id);
  const message = findMessage(ticket, messageId);
  if (message.state === 'posted') return json(200, { ok: true, state: 'posted' });
  if (ticket.state !== 'filed') throw notFiled();
  const missing = message.files.filter(f => !f.uploaded).map(f => f.name);
  if (missing.length) throw new LimitError(409, `Still waiting for ${missing.join(', ')}.`);
  if (message.state === 'uploading') {
    ticket = await updateJson(env.BUCKET, `tickets/${id}.json`, ticket, current => withMessage(current, messageId, m => (
      m.state === 'uploading' ? { state: 'uploaded', uploaded_at: new Date(now).toISOString() } : {}
    )));
  }
  let state;
  try {
    state = await postMessage(env, ticket, messageId, now);
  } catch (error) {
    // The message is safe in the bucket; the daily run posts it if GitHub is down now.
    console.error('posting follow-up failed', id, error.status || error.message);
    return json(202, { ok: true, state: 'queued' });
  }
  return state === 'posted' ? json(200, { ok: true, state: 'posted' }) : json(202, { ok: true, state: 'queued' });
}
