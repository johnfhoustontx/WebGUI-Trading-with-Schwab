import { mkdtempSync, rmSync } from 'node:fs';
import { createServer } from 'node:http';
import { once } from 'node:events';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { Poster } from '../src/poster.js';
import { Store } from '../src/store.js';
import { XClient } from '../src/xClient.js';

export const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64');
export const CREDS = { apiKey: 'k', apiSecret: 's', accessToken: 't', accessSecret: 'ts' };
export const SECRET = 'x'.repeat(40);

/** A real HTTP server standing in for api.x.com. `answers[path]` overrides a reply. */
export async function fakeX(t) {
  const calls = [];
  const answers = {};
  let n = 0;
  const server = createServer(async (req, res) => {
    let raw = '';
    for await (const c of req) raw += c;
    calls.push({ path: req.url, auth: req.headers.authorization, body: JSON.parse(raw) });
    const answer = answers[req.url];
    if (answer === 'drop') return req.socket.destroy();
    const [status, body, headers = {}] = answer ?? [req.url === '/tweets' ? 201 : 200, { data: { id: String(1000 + n++) } }];
    res.writeHead(status, { 'content-type': 'application/json', ...headers });
    res.end(typeof body === 'string' ? body : JSON.stringify(body));
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => { server.closeAllConnections(); server.close(); });
  return { calls, answers, baseUrl: `http://127.0.0.1:${server.address().port}`, paths: () => calls.map((c) => c.path) };
}

export async function setup(t, overrides = {}) {
  const x = await fakeX(t);
  const dir = mkdtempSync(path.join(tmpdir(), 'x-poster-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const config = {
    mode: 'api', dryRun: false, hookSecret: SECRET, dailyCap: 15, maxTags: 3, maxImages: 4,
    imageHosts: ['img.example.com'], tags: { rules: [], defaults: [] }, ...overrides,
  };
  const make = (extra = {}) => new Poster({ config, store: new Store(dir), client: new XClient(CREDS, { baseUrl: x.baseUrl }), ...extra });
  return { x, dir, config, make, poster: make() };
}
