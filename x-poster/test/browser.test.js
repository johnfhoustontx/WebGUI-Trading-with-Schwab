import assert from 'node:assert/strict';
import { existsSync, mkdirSync, readFileSync, utimesSync } from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import { Browser, SCRIPT, composeUrl } from '../src/browser.js';
import { loadConfig } from '../src/config.js';
import { Store } from '../src/store.js';
import { PNG, setup } from './helpers.js';

const base64 = PNG.toString('base64');

async function windows(t, { fail, ...overrides } = {}) {
  const s = await setup(t, { mode: 'browser', ...overrides });
  const opened = [];
  const browser = new Browser(s.dir, { platform: 'win32', run: async (env) => { if (fail) throw new Error('no desktop'); opened.push(env); } });
  return { ...s, opened, poster: s.make({ browser }) };
}

test('the compose window gets the text and tags, and X is never called', async (t) => {
  const { x, dir, opened, poster } = await windows(t);
  const text = 'Up 5% & rising? "Yes" 🚀\n$AAPL and $MSFT';
  const out = await poster.post({ text, tags: ['ai'], autoTags: false, images: [{ base64, alt: 'A chart' }], madeWithAi: true });
  assert.equal(out.status, 'prepared');
  const url = new URL(opened[0].X_POSTER_URL);
  assert.equal(url.origin + url.pathname, 'https://x.com/intent/tweet');
  assert.deepEqual([...url.searchParams], [['text', `${text}\n\n#ai #neuralstrike`]]);
  assert.deepEqual(readFileSync(opened[0].X_POSTER_IMAGES), PNG);
  assert.equal(out.next.length, 4);
  assert.match(out.next[1], /A chart/);
  assert.equal(x.calls.length, 0);
  assert.equal(new Store(dir).entries()[0].status, 'prepared');
});

test('several images are handed over together, and old ones are cleared', async (t) => {
  const { dir, opened, poster } = await windows(t);
  const old = path.join(dir, 'outbox', 'old');
  mkdirSync(old, { recursive: true });
  utimesSync(old, 1, 1);
  await poster.post({ images: [{ base64 }, { base64 }] });
  assert.equal(opened[0].X_POSTER_IMAGES.split('|').filter(existsSync).length, 2);
  assert.equal(opened[0].X_POSTER_URL, composeUrl('#neuralstrike'));
  assert.equal(existsSync(old), false);
});

test('the same key opens one window, and the daily cap holds', async (t) => {
  const { opened, poster } = await windows(t, { dailyCap: 1 });
  await poster.post({ text: 'one', idempotencyKey: 'k' });
  assert.equal((await poster.post({ text: 'one', idempotencyKey: 'k' })).status, 'duplicate');
  await assert.rejects(poster.post({ text: 'two' }), { code: 'daily_cap' });
  assert.equal(opened.length, 1);
});

test('a window that did not open is not logged; a dry run opens none', async (t) => {
  const { dir, poster } = await windows(t, { fail: true });
  await assert.rejects(poster.post({ text: 'a' }), { code: 'browser_failed' });
  assert.equal((await poster.post({ text: 'a', dryRun: true })).status, 'dry_run');
  assert.equal(new Store(dir).entries().length, 0);
});

test('Edge is used unless another browser is chosen', async (t) => {
  const { dir } = await setup(t);
  const program = async (options) => {
    let env;
    await new Browser(dir, { platform: 'win32', run: async (e) => { env = e; }, ...options }).open({ text: 'a', images: [] });
    return env.X_POSTER_BROWSER;
  };
  assert.equal(await program({}), 'msedge');
  assert.equal(await program({ browser: loadConfig({}).browser }), 'msedge');
  assert.equal(await program({ browser: loadConfig({ X_BROWSER: 'Chrome' }).browser }), 'chrome');
  assert.equal(await program({ browser: 'default' }), '');
  assert.throws(() => loadConfig({ X_BROWSER: 'opera' }), /X_BROWSER/);
});

test('other systems are refused, and the script holds no double quotes', async (t) => {
  const { dir } = await setup(t);
  await assert.rejects(new Browser(dir, { platform: 'linux' }).open({ text: 'a', images: [] }), { code: 'unsupported' });
  assert.ok(!SCRIPT.includes('"'));
});
