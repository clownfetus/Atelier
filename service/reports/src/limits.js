// Limits that keep the service inside Cloudflare's free plan and the first 10 GB of R2.
// Counters live in R2 next to the reports; updates use the object's etag so two requests
// can't both take the last place.

const MB = 1024 ** 2;
const GB = 1024 ** 3;

export const LIMITS = {
  maxFileBytes: 90 * MB,        // Cloudflare's free plan accepts 100 MB per request.
  maxReportBytes: 90 * MB,
  maxFiles: 8,
  maxJsonBytes: 256 * 1024,
  installReportsPerDay: 5,
  installBytesPerDay: 200 * MB,
  reportsPerDay: 300,
  bytesPerDay: 3 * GB,
  storageCapBytes: 8 * GB,      // Well under R2's free 10 GB.
  followupsPerReportPerDay: 20,
  messageChars: 5000,
  statusBatch: 50,              // Reports one status call can ask about.
};

// How long attachments are kept once a report is filed. The report text and the ticket stay.
export const RETENTION = {
  afterCloseDays: 30,           // After the issue is closed.
  unansweredDays: 90,           // After filing, while the issue is open with no /reply.
};

// GitHub is read on demand, never through a webhook. Each issue's summary is cached in the
// bucket this long, and one request or daily run makes at most this many GitHub calls
// (Cloudflare's free plan allows 50 outside requests per invocation).
export const GITHUB = {
  cacheMs: 10 * 60_000,
  statusCalls: 30,
  dailyCalls: 40,
};

export async function readJson(bucket, key) {
  const object = await bucket.get(key);
  return object ? { value: await object.json(), etag: object.etag } : null;
}

export async function writeJson(bucket, key, value, options = {}) {
  return bucket.put(key, JSON.stringify(value), {
    httpMetadata: { contentType: 'application/json' }, ...options,
  });
}

// Apply `change` to the JSON at `key`. `change` returns the new value, or throws to refuse.
// Retries when another request changed the object in between.
export async function updateJson(bucket, key, fallback, change, attempts = 6) {
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    const current = await readJson(bucket, key);
    const next = change(current ? current.value : structuredClone(fallback));
    const written = current
      ? await writeJson(bucket, key, next, { onlyIf: { etagMatches: current.etag } })
      : await writeJson(bucket, key, next);
    if (written) return next;
  }
  throw new LimitError(503, 'The report service is busy. Try again in a minute.');
}

export class LimitError extends Error {
  constructor(status, message, retryAfter) {
    super(message);
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

export const day = (now = Date.now()) => new Date(now).toISOString().slice(0, 10);

export function secondsToMidnight(now) {
  const next = new Date(now);
  next.setUTCHours(24, 0, 0, 0);
  return Math.max(60, Math.ceil((next - now) / 1000));
}

// Take one report of `bytes` from today's allowances and the storage cap, or refuse. A follow-up
// passes reports = 0: its files count against the same bytes, but not against the report count.
export async function reserve(bucket, installHash, bytes, now = Date.now(), reports = 1) {
  const today = day(now);
  const wait = secondsToMidnight(now);
  await updateJson(bucket, 'stats/storage.json', { bytes: 0 }, stats => {
    if (stats.bytes + bytes > LIMITS.storageCapBytes) {
      throw new LimitError(503, 'The report service is full for now. Save the report as a ZIP and send it to us another way.');
    }
    return { ...stats, bytes: stats.bytes + bytes };
  });
  try {
    await updateJson(bucket, `limits/${today}/all.json`, { reports: 0, bytes: 0 }, used => {
      if (used.reports + reports > LIMITS.reportsPerDay || used.bytes + bytes > LIMITS.bytesPerDay) {
        throw new LimitError(429, 'The report service has had a lot of reports today. Try again tomorrow, or save the report as a ZIP.', wait);
      }
      return { reports: used.reports + reports, bytes: used.bytes + bytes };
    });
    try {
      await updateJson(bucket, `limits/${today}/install-${installHash}.json`, { reports: 0, bytes: 0 }, used => {
        if (reports && used.reports + reports > LIMITS.installReportsPerDay) {
          throw new LimitError(429, `You can send ${LIMITS.installReportsPerDay} reports a day. Try again tomorrow.`, wait);
        }
        if (used.bytes + bytes > LIMITS.installBytesPerDay) {
          throw new LimitError(429, 'You have sent a lot of attachments today. Send this report without them, or try again tomorrow.', wait);
        }
        return { reports: used.reports + reports, bytes: used.bytes + bytes };
      });
    } catch (error) {
      await release(bucket, `limits/${today}/all.json`, reports, bytes);
      throw error;
    }
  } catch (error) {
    await adjustStorage(bucket, -bytes);
    throw error;
  }
}

async function release(bucket, key, reports, bytes) {
  await updateJson(bucket, key, { reports: 0, bytes: 0 }, used => ({
    reports: Math.max(0, used.reports - reports), bytes: Math.max(0, used.bytes - bytes),
  })).catch(() => {});
}

export async function adjustStorage(bucket, delta) {
  await updateJson(bucket, 'stats/storage.json', { bytes: 0 },
    stats => ({ ...stats, bytes: Math.max(0, stats.bytes + delta) })).catch(() => {});
}

// Recount stored bytes from the bucket itself, correcting any drift in the counter.
export async function recountStorage(bucket, now = Date.now()) {
  let bytes = 0;
  let cursor;
  do {
    const page = await bucket.list({ prefix: 'files/', cursor });
    for (const object of page.objects) bytes += object.size;
    cursor = page.truncated ? page.cursor : undefined;
  } while (cursor);
  // Reports and follow-ups still uploading have reserved space for files that aren't there yet.
  let reserved = 0;
  cursor = undefined;
  do {
    const page = await bucket.list({ prefix: 'tickets/', cursor });
    for (const object of page.objects) {
      const ticket = (await readJson(bucket, object.key))?.value;
      if (ticket?.state === 'uploading') {
        reserved += ticket.files.filter(f => !f.uploaded).reduce((sum, f) => sum + f.bytes, 0);
      }
      for (const message of ticket?.messages || []) {
        if (message.state === 'uploading') {
          reserved += message.files.filter(f => !f.uploaded).reduce((sum, f) => sum + f.bytes, 0);
        }
      }
    }
    cursor = page.truncated ? page.cursor : undefined;
  } while (cursor);
  await writeJson(bucket, 'stats/storage.json', { bytes: bytes + reserved, counted: new Date(now).toISOString() });
  return bytes + reserved;
}
