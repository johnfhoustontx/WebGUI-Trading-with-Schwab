import { createHash, timingSafeEqual } from 'node:crypto';
import { createServer } from 'node:http';
import { pathToFileURL } from 'node:url';
import { Browser } from './browser.js';
import { loadConfig } from './config.js';
import { PostError, invalid } from './errors.js';
import { MAX_IMAGE_BYTES } from './images.js';
import { Poster } from './poster.js';
import { Store } from './store.js';
import { XClient } from './xClient.js';

const MIN_SECRET = 32;
const digest = (s) => createHash('sha256').update(s).digest();

function authorized(req, secret) {
  const [, token] = /^Bearer (.+)$/i.exec(req.headers.authorization ?? '') ?? [];
  return token !== undefined && timingSafeEqual(digest(token), digest(secret));
}

async function readJson(req, limit) {
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > limit) throw new PostError('too_large', 'the request body is too large', 413);
    chunks.push(chunk);
  }
  try { return JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch { throw invalid('the body is not valid JSON'); }
}

export function createHookServer({ config, poster }) {
  if (config.hookSecret.length < MIN_SECRET) {
    throw new Error(`HOOK_SECRET must be at least ${MIN_SECRET} characters`);
  }
  // Base64 is 4/3 the size of the file, plus room for the text.
  const bodyLimit = Math.ceil(config.maxImages * MAX_IMAGE_BYTES * 4 / 3) + 100_000;

  return createServer(async (req, res) => {
    const reply = (status, body) => {
      if (res.destroyed) return;
      // An unread body would otherwise be parsed as the next request.
      const headers = { 'content-type': 'application/json' };
      if (!req.complete) headers.connection = 'close';
      res.writeHead(status, headers).end(JSON.stringify(body));
    };
    const started = Date.now();
    let outcome;
    try {
      const path = req.url.split('?')[0];
      if (req.method === 'GET' && path === '/health') return reply(200, { up: true, mode: config.mode, dryRun: config.dryRun });
      if (path !== '/hook') throw new PostError('not_found', 'not found', 404);
      if (req.method !== 'POST') throw new PostError('method', 'use POST', 405);
      if (!authorized(req, config.hookSecret)) throw new PostError('unauthorized', 'missing or wrong bearer token', 401);
      const result = await poster.post(await readJson(req, bodyLimit));
      outcome = `${result.status} ${result.url ?? ''}`;
      reply({ posted: 201, prepared: 202 }[result.status] ?? 200, { ok: true, ...result });
    } catch (err) {
      const known = err instanceof PostError;
      outcome = known ? `${err.code}: ${err.message}` : 'internal error';
      if (!known) console.error(err);
      reply(known ? err.httpStatus : 500, {
        ok: false,
        error: known ? err.code : 'internal',
        message: known ? err.message : 'internal error',
        ...(known && err.extra),
      });
    }
    console.log(`${new Date().toISOString()} ${req.method} ${JSON.stringify(req.url)} ${outcome.trim()} (${Date.now() - started} ms)`);
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    const config = loadConfig();
    const poster = new Poster({ config, client: new XClient(config.credentials), browser: new Browser(config.dataDir, { browser: config.browser }), store: new Store(config.dataDir) });
    const server = createHookServer({ config, poster });
    server.on('error', (err) => { console.error(`cannot listen: ${err.message}`); process.exit(1); });
    server.listen(config.port, config.host, () => {
      console.log(`x-poster on http://${config.host}:${config.port}/hook (${config.dryRun ? 'DRY RUN: nothing is sent to X' : config.mode === 'browser' ? 'opens the browser; you press Post' : 'LIVE'})`);
    });
    // Let a post in flight finish, so its result is recorded.
    for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => { server.close(); server.closeIdleConnections(); });
  } catch (err) {
    console.error(err.message);
    process.exit(1);
  }
}
