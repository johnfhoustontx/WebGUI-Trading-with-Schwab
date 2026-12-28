import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import { checked } from '../edge-extension/background.js';
import { stripLabel } from '../edge-extension/strip.js';
import { Browser } from '../src/browser.js';
import { loadConfig } from '../src/config.js';
import { Feeds, caption } from '../src/feeds.js';
import { MetaPoster, composerUrl } from '../src/meta.js';
import { Store } from '../src/store.js';
import { Seen, Watcher } from '../src/watch.js';
import { PNG, setup } from './helpers.js';

const SITE = 'https://neuralstrike.co';
const NOW = Date.parse('2026-12-28T15:00:00Z');
const read = (url) => JSON.parse(decodeURIComponent(new URL(url).hash.slice('#x-poster='.length)));

async function rig(t, settings = {}) {
  const { dir } = await setup(t);
  const site = { ideas: [], images: true };
  const fetch = async (raw) => (String(raw).endsWith('.jpg')
    ? new Response(site.images ? PNG : '', { status: site.images ? 200 : 404 })
    : Response.json({ days: [{ ideas: site.ideas }] }));
  const opened = [];
  const browser = new Browser(dir, { platform: 'win32', run: async (e) => { opened.push(e); } });
  const config = { imageHosts: ['neuralstrike.co'], dailyCap: 40, dryRun: false, ...settings };
  const poster = new MetaPoster({ config, browser, store: new Store(path.join(dir, 'meta')), fetch });
  const logs = [];
  const watcher = new Watcher({
    network: 'meta', watch: { kinds: ['idea'], gapSec: 0, maxAgeMin: 45, blogMaxAgeMin: 1440 },
    feeds: new Feeds(SITE, { fetch }), poster, seen: new Seen(path.join(dir, 'meta')), now: () => NOW, log: (l) => logs.push(l),
  });
  return { site, opened, poster, watcher, logs };
}

const idea = { symbol: '$SPX', alt: 'Trade idea: SPX · Risk $46', jpg: 'ideas/2026-12-28/0910-SPX.jpg', page: 't/2026-12-28-0910-SPX/',
  posted: new Date(NOW - 60_000).toISOString(), expiration: '2027-01-15' };

test('a new idea opens the composer with caption and image, and leaves the clipboard alone', async (t) => {
  const { site, opened, watcher, logs } = await rig(t);
  await watcher.tick();
  site.ideas = [idea];
  await watcher.tick();
  await watcher.tick();
  assert.equal(opened.length, 1);
  const { X_POSTER_URL: url, X_POSTER_IMAGES: clipboard, X_POSTER_BROWSER: program } = opened[0];
  assert.equal(new URL(url).origin + new URL(url).pathname, 'https://business.facebook.com/latest/composer');
  assert.equal(new URL(url).search, '');
  assert.equal(clipboard, '');
  assert.equal(program, 'msedge');
  const post = read(url);
  assert.deepEqual(post, {
    text: `Trade idea: SPX · Risk $46\n\nFull trade on our website. The address is on the picture.\n\n#SPX #optionstrading #stockmarket #trading #neuralstrike`,
    image: `${SITE}/ideas/2026-12-28/0910-SPX.jpg`,
  });
  assert.deepEqual(checked(post), post); // the add-on takes what x-poster sends
  assert.match(logs.at(-1), /press Publish/);
});

test('an image that never appears: opened without one, and the log says Facebook only', async (t) => {
  const { site, opened, watcher, logs } = await rig(t);
  await watcher.tick();
  site.ideas = [idea];
  site.images = false;
  for (let i = 0; i < 3; i++) await watcher.tick();
  assert.equal(opened.length, 0);
  await watcher.tick();
  assert.equal(read(opened[0].X_POSTER_URL).image, null);
  assert.match(logs.at(-1), /Facebook only/);
});

test('the same key opens once, and the daily cap and a dry run hold', async (t) => {
  const { opened, poster } = await rig(t, { dailyCap: 1 });
  assert.equal((await poster.post({ text: 'a', idempotencyKey: 'k' })).status, 'prepared');
  assert.equal((await poster.post({ text: 'a', idempotencyKey: 'k' })).status, 'duplicate');
  await assert.rejects(poster.post({ text: 'b' }), { code: 'daily_cap' });
  assert.equal(opened.length, 1);
  const dry = await rig(t, { dryRun: true });
  assert.equal((await dry.poster.post({ text: 'a' })).status, 'dry_run');
  assert.equal(dry.opened.length, 0);
});

test('captions keep to the limits: five tags, no repeat, 2,200 characters, the link whole', () => {
  assert.equal(caption('Body', 'Read it: L', ['$BRK/B', '#stocks', '#Stocks', '#a', '#b', '#c', '#d']).split('\n').at(-1), '#BRKB #Stocks #a #b #neuralstrike');
  const long = caption('😀'.repeat(3000), 'Read it: L', ['#a']);
  assert.ok(long.length <= 2200 && long.isWellFormed() && long.endsWith('…\n\nRead it: L\n\n#a #neuralstrike'));
});

test('the add-on refuses images from anywhere but the site', () => {
  for (const image of ['https://evil.example/a.jpg', 'http://neuralstrike.co/a.jpg', 'https://neuralstrike.co.evil.example/a.jpg', 'file:///c:/a.jpg', 7]) {
    assert.equal(checked({ text: 'a', image }), null);
  }
  for (const text of ['', undefined, 'x'.repeat(2201)]) assert.equal(checked({ text, image: null }), null);
});

test('nothing in the add-on can press Publish', () => {
  const source = readFileSync(new URL('../edge-extension/fill.js', import.meta.url), 'utf8');
  assert.deepEqual(source.match(/\w+(?:\.\w+)*\.click\(\)/g), ['add.click()']);
});

test('WATCH_NETWORKS defaults to both and is checked', () => {
  assert.deepEqual(loadConfig({}).watch.networks, ['x', 'meta']);
  assert.deepEqual(loadConfig({ WATCH_NETWORKS: 'x' }).watch.networks, ['x']);
  assert.throws(() => loadConfig({ WATCH_NETWORKS: 'tiktok' }), /WATCH_NETWORKS/);
  assert.ok(composerUrl({ text: `${'é'.repeat(2200)}`, image: null }).length < 32_000);
});

test('the caption holds no link, and the picture names the page', () => {
  assert.equal(caption('See https://a.b/c now, or www.x.com. Amazon.com and C3.ai rose 1.5%. ', 'W', ['#a']), 'See now, or Amazon and C3 rose 1.5%.\n\nW\n\n#a #neuralstrike');
  assert.equal(stripLabel(`${SITE}/r/2026-12-24-5-close/card.jpg`), 'Read the full report at');
  assert.equal(stripLabel(`${SITE}/ideas/2026-12-28/0910-SPX.jpg`), 'See the full trade at');
  assert.equal(stripLabel(`${SITE}/blog/x/card.jpg`), 'Read the full article at');
  assert.equal(stripLabel(`${SITE}/other.jpg`), 'Read more at');
});
