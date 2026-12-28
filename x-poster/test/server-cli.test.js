import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { once } from 'node:events';
import { writeFileSync } from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { loadConfig } from '../src/config.js';
import { createHookServer } from '../src/server.js';
import { PNG, SECRET, setup } from './helpers.js';

async function hook(t, overrides) {
  const s = await setup(t, overrides);
  const server = createHookServer(s);
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => { server.closeAllConnections(); server.close(); });
  const base = `http://127.0.0.1:${server.address().port}`;
  const send = (body, headers = { authorization: `Bearer ${SECRET}` }) =>
    fetch(`${base}/hook`, { method: 'POST', headers, body: typeof body === 'string' ? body : JSON.stringify(body) });
  return { ...s, base, send };
}

test('the webhook posts for a caller with the secret, and only then', async (t) => {
  t.mock.method(console, 'log', () => {});
  const { x, send, base } = await hook(t);
  assert.equal((await send({ text: 'hi' }, {})).status, 401);
  assert.equal((await send({ text: 'hi' }, { authorization: 'Bearer nope' })).status, 401);
  assert.equal(x.calls.length, 0);
  const res = await send({ text: 'hi', images: [{ base64: PNG.toString('base64') }] });
  assert.equal(res.status, 201);
  assert.equal((await res.json()).ok, true);
  assert.equal((await send('{nope')).status, 400);
  assert.equal((await fetch(`${base}/hook`)).status, 405);
  assert.equal((await fetch(`${base}/other`)).status, 404);
  assert.deepEqual(await (await fetch(`${base}/health`)).json(), { up: true, mode: 'api', dryRun: false });
});

test('an oversized body is refused', async (t) => {
  t.mock.method(console, 'log', () => {});
  const { send, x } = await hook(t, { maxImages: 0 });
  const res = await send({ text: 'a'.repeat(200_000) }).catch(() => null);
  if (res) assert.equal(res.status, 413);
  assert.equal(x.calls.length, 0);
});

test('a short or missing secret stops the server from starting', async (t) => {
  const s = await setup(t, { hookSecret: '' });
  assert.throws(() => createHookServer(s), /HOOK_SECRET/);
});

test('the API is a dry run unless told otherwise, and bad settings are rejected', () => {
  assert.equal(loadConfig({ MODE: 'api' }).dryRun, true);
  assert.equal(loadConfig({ MODE: 'api', DRY_RUN: 'no' }).dryRun, true);
  assert.throws(() => loadConfig({ MODE: 'api', DRY_RUN: 'false' }), /credentials/);
  assert.throws(() => loadConfig({ MODE: 'apj' }), /MODE/);
  assert.equal(loadConfig({}).mode, 'browser');
  assert.equal(loadConfig({}).dryRun, false);
  assert.equal(loadConfig({ DRY_RUN: 'true' }).dryRun, true);
  assert.throws(() => loadConfig({ DAILY_CAP: 'lots' }), /DAILY_CAP/);
});

test('the command line posts a local image, and takes JSON on stdin', async (t) => {
  const { dir } = await setup(t);
  const file = path.join(dir, 'a.png');
  writeFileSync(file, PNG);
  const cli = fileURLToPath(new URL('../src/cli.js', import.meta.url));
  const run = (args, input = '') => new Promise((resolve) => {
    const child = execFile(process.execPath, [cli, ...args], { env: { ...process.env, DATA_DIR: dir, DRY_RUN: 'true' } },
      (err, stdout, stderr) => resolve({ code: err?.code ?? 0, stdout, stderr }));
    child.stdin.end(input);
  });
  const one = await run(['--text', 'New npm release', '--image', file, '--alt', 'Logo', '--tag', 'release']);
  assert.equal(one.code, 0, one.stderr);
  const out = JSON.parse(one.stdout);
  assert.equal(out.status, 'dry_run');
  assert.equal(out.images, 1);
  assert.deepEqual(out.tags, ['#release', '#NodeJS', '#neuralstrike']);
  assert.equal(JSON.parse((await run(['--stdin'], '{"text":"hello"}')).stdout).text, 'hello\n\n#neuralstrike');
  assert.equal((await run(['--image', '/no/such.png'])).code, 1);
  assert.equal((await run([])).code, 2);
});
