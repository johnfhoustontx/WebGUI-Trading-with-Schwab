import { createHmac, randomBytes } from 'node:crypto';

/** RFC 3986 encoding: stricter than encodeURIComponent. */
const enc = (s) =>
  encodeURIComponent(s).replace(/[!'()*]/g, (c) => `%${c.charCodeAt(0).toString(16).toUpperCase()}`);

/**
 * The OAuth 1.0a Authorization header (HMAC-SHA1). A JSON body is not part of
 * the signature; `params` is for query-string or form-encoded parameters only.
 */
export function authorizationHeader(method, url, credentials, {
  params = {},
  nonce = randomBytes(16).toString('hex'),
  timestamp = Math.floor(Date.now() / 1000),
} = {}) {
  const oauth = {
    oauth_consumer_key: credentials.apiKey,
    oauth_nonce: nonce,
    oauth_signature_method: 'HMAC-SHA1',
    oauth_timestamp: String(timestamp),
    oauth_token: credentials.accessToken,
    oauth_version: '1.0',
  };
  const pairs = Object.entries({ ...params, ...oauth })
    .map(([k, v]) => `${enc(k)}=${enc(v)}`)
    .sort()
    .join('&');
  const base = [method.toUpperCase(), enc(url), enc(pairs)].join('&');
  const key = `${enc(credentials.apiSecret)}&${enc(credentials.accessSecret)}`;
  oauth.oauth_signature = createHmac('sha1', key).update(base).digest('base64');
  return `OAuth ${Object.entries(oauth).map(([k, v]) => `${enc(k)}="${enc(v)}"`).join(', ')}`;
}
