// Acting as the "Atelier Reports" GitHub App: sign a JWT with the app's private key, exchange
// it for an installation token, then call the REST API. Nothing here logs a key or a token.

const API = 'https://api.github.com';
let cachedKey = null; // { pem, key }
let cachedToken = null; // { token, expires }

const b64url = bytes => btoa(String.fromCharCode(...new Uint8Array(bytes)))
  .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
const textB64url = text => b64url(new TextEncoder().encode(text));

function derLength(n) {
  if (n < 0x80) return [n];
  const bytes = [];
  while (n > 0) { bytes.unshift(n & 0xff); n >>= 8; }
  return [0x80 | bytes.length, ...bytes];
}

const der = (tag, body) => new Uint8Array([tag, ...derLength(body.length), ...body]);

// GitHub hands out PKCS#1 keys ("BEGIN RSA PRIVATE KEY"); Web Crypto imports only PKCS#8.
// PKCS#8 wraps the same key: SEQUENCE { INTEGER 0, SEQUENCE { rsaEncryption, NULL }, OCTET STRING key }.
export function pkcs1ToPkcs8(pkcs1) {
  const version = [0x02, 0x01, 0x00];
  const algorithm = [0x30, 0x0d, 0x06, 0x09, 0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d, 0x01, 0x01, 0x01, 0x05, 0x00];
  const octets = der(0x04, pkcs1);
  return der(0x30, new Uint8Array([...version, ...algorithm, ...octets]));
}

export function pemToPkcs8(pem) {
  const match = /-----BEGIN (RSA )?PRIVATE KEY-----([\s\S]+?)-----END (RSA )?PRIVATE KEY-----/.exec(pem || '');
  if (!match) throw new Error('GITHUB_APP_PRIVATE_KEY is not a PEM private key');
  const bytes = Uint8Array.from(atob(match[2].replace(/\s+/g, '')), c => c.charCodeAt(0));
  return match[1] ? pkcs1ToPkcs8(bytes) : bytes;
}

async function signingKey(pem) {
  if (cachedKey?.pem === pem) return cachedKey.key;
  const key = await crypto.subtle.importKey('pkcs8', pemToPkcs8(pem),
    { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' }, false, ['sign']);
  cachedKey = { pem, key };
  return key;
}

export async function appJwt(env, now = Date.now()) {
  const seconds = Math.floor(now / 1000);
  // Backdated a minute for clock drift; GitHub allows at most ten minutes.
  const payload = { iat: seconds - 60, exp: seconds + 540, iss: String(env.GITHUB_APP_ID) };
  const unsigned = `${textB64url(JSON.stringify({ alg: 'RS256', typ: 'JWT' }))}.${textB64url(JSON.stringify(payload))}`;
  const signature = await crypto.subtle.sign('RSASSA-PKCS1-v1_5', await signingKey(env.GITHUB_APP_PRIVATE_KEY),
    new TextEncoder().encode(unsigned));
  return `${unsigned}.${b64url(signature)}`;
}

export class GitHubError extends Error {
  constructor(status, where) {
    super(`GitHub answered ${status} to ${where}`);
    this.status = status;
  }
}

async function call(env, method, path, auth, body) {
  const response = await fetch(`${env.GITHUB_API || API}${path}`, {
    method,
    headers: {
      Accept: 'application/vnd.github+json',
      Authorization: `Bearer ${auth}`,
      'User-Agent': 'atelier-reports',
      'X-GitHub-Api-Version': '2022-11-28',
      ...(body ? { 'Content-Type': 'application/json' } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) throw new GitHubError(response.status, `${method} ${path.split('?')[0]}`);
  return response.status === 204 ? null : response.json();
}

export async function installationToken(env, now = Date.now()) {
  if (cachedToken && cachedToken.expires - now > 5 * 60_000) return cachedToken.token;
  const jwt = await appJwt(env, now);
  const installation = await call(env, 'GET', `/repos/${env.GITHUB_REPO}/installation`, jwt);
  const result = await call(env, 'POST', `/app/installations/${installation.id}/access_tokens`, jwt,
    { repositories: [env.GITHUB_REPO.split('/')[1]], permissions: { issues: 'write' } });
  cachedToken = { token: result.token, expires: Date.parse(result.expires_at) || now + 3_000_000 };
  return cachedToken.token;
}

export async function createIssue(env, issue) {
  const token = await installationToken(env);
  const path = `/repos/${env.GITHUB_REPO}/issues`;
  try {
    return await call(env, 'POST', path, token, issue);
  } catch (error) {
    // A label the repo can't take shouldn't lose the report: file it without labels.
    if (error instanceof GitHubError && error.status === 422 && issue.labels?.length) {
      return call(env, 'POST', path, token, { ...issue, labels: [] });
    }
    throw error;
  }
}

export function resetCaches() {
  cachedKey = null;
  cachedToken = null;
}
