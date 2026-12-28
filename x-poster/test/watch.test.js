import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import { Browser } from '../src/browser.js';
import { loadConfig } from '../src/config.js';
import { Feeds, fit, ogTitle } from '../src/feeds.js';
import { weightedLength } from '../src/text.js';
import { INSTALL, UNINSTALL, ask, claim, fileLog } from '../src/background.js';
import { Cos } from '../src/cos.js';
import { Seen, Watcher } from '../src/watch.js';
import { PNG, setup } from './helpers.js';

const SITE = 'https://site.example.com';
const NOW = Date.parse('2026-12-28T15:00:00Z');
const ago = (min) => new Date(NOW - min * 60_000).toISOString();
const idea = (n, min, extra) => ({
  symbol: 'SPY', alt: `Trade idea ${n}`, jpg: `ideas/2026-12-28/${n}-SPY.jpg`, page: `t/2026-12-28-${n}-SPY/`,
  posted: ago(min), expiration: '2027-01-15', ...extra,
});

/** A stand-in for the public site, and a browser that only records what it was asked to open. */
async function rig(t, watch = {}) {
  const { dir, make } = await setup(t, { mode: 'browser', imageHosts: ['site.example.com'] });
  const site = { ideas: [], blog: [], reports: {}, down: false, images: true };
  const fetch = async (raw, { headers } = {}) => {
    const { pathname: p } = new URL(raw);
    if (site.down) throw new TypeError('offline');
    if (p.endsWith('.jpg')) return site.images ? new Response(PNG) : new Response('', { status: 404 });
    if (p === '/ideas.json') return Response.json({ days: [{ ideas: site.ideas }] });
    if (p === '/blog.json') return Response.json({ entries: site.blog });
    if (p === '/r/sitemap.txt') {
      if (headers['if-none-match'] === site.tag && site.tag) return new Response(null, { status: 304 });
      return new Response(Object.keys(site.reports).map((id) => `${SITE}/r/${id}/\n`).join(''), { headers: site.tag ? { etag: site.tag } : {} });
    }
    const r = site.reports[p.split('/')[2]];
    return new Response(`<meta property="og:title"       content="General">\n<meta property="og:title" content="${r.title}">`,
      { headers: { 'last-modified': new Date(Date.parse(r.at)).toUTCString() } });
  };
  const opened = [];
  const state = { now: NOW, fail: false };
  const browser = new Browser(dir, { platform: 'win32', run: async (e) => {
    if (state.fail) throw new Error('locked');
    opened.push({ text: new URL(e.X_POSTER_URL).searchParams.get('text'), images: e.X_POSTER_IMAGES });
  } });
  const start = () => new Watcher({
    watch: { kinds: ['idea', 'report', 'blog'], gapSec: 120, maxAgeMin: 45, blogMaxAgeMin: 1440, ...watch },
    feeds: new Feeds(SITE, { fetch }), poster: make({ browser, fetch }), seen: new Seen(dir), now: () => state.now, log: () => {},
  });
  return { site, opened, state, start, dir };
}

test('the first look opens nothing; each new item then opens once, with its image', async (t) => {
  const { site, opened, state, start } = await rig(t, { gapSec: 0 });
  site.ideas = [idea('0840', 5)];
  site.reports['2026-12-28-1-premarket'] = { title: 'Old', at: ago(5) };
  const w = start();
  await w.tick();
  assert.equal(opened.length, 0);

  site.ideas.unshift(idea('0910', 1));
  site.reports['2026-12-28-2-open'] = { title: 'Market open: A &amp; B&#x27;s day', at: ago(2) };
  site.blog = [{ slug: 'new-one', title: 'A New One', summary: 'What Nvidia did is worth owning, and worth a look.', published: ago(3), card: true }];
  for (let i = 0; i < 5; i++) { await w.tick(); state.now += 1000; }
  assert.equal(opened.length, 3);
  assert.equal(opened[0].text, `A New One\n\nWhat Nvidia did is worth owning, and worth a look.\n\n${SITE}/blog/new-one/\n#Nvidia #stocks #investing #neuralstrike`);
  assert.equal(opened[1].text, `Market open: A & B's day\n\n${SITE}/r/2026-12-28-2-open/\n$SPY $QQQ #stocks #StockMarket #neuralstrike`);
  assert.equal(opened[2].text, `Trade idea 0910\n\n${SITE}/t/2026-12-28-0910-SPY/\n$SPY #options #optionstrading #trading #neuralstrike`);
  assert.ok(opened.every((o) => o.images));

  await start().tick(); // a restart
  assert.equal(opened.length, 3);
});

test('one window at a time: the next waits for the gap', async (t) => {
  const { site, opened, state, start } = await rig(t);
  const w = start();
  await w.tick();
  site.ideas = [idea('0911', 1), idea('0910', 2)];
  await w.tick();
  await w.tick();
  assert.deepEqual(opened.map((o) => o.text.split('\n')[0]), ['Trade idea 0910']);
  state.now += 120_000;
  await w.tick();
  assert.equal(opened.length, 2);
});

test('what was published while the PC was off is skipped when it is old', async (t) => {
  const { site, opened, start } = await rig(t, { gapSec: 0 });
  await start().tick();
  site.ideas = [idea('0840', 46)];
  site.reports['2026-12-28-1-premarket'] = { title: 'Old', at: ago(60) };
  site.blog = [{ slug: 'a', title: 'A', published: ago(600), card: false }];
  const w = start();
  for (let i = 0; i < 3; i++) await w.tick();
  assert.equal(opened.length, 1);
  assert.equal(opened[0].images, '');
});

test('a site that is down, or a window that will not open, is tried again', async (t) => {
  const { site, opened, state, start } = await rig(t);
  site.down = true;
  const w = start();
  await w.tick();
  site.down = false;
  site.ideas = [idea('0840', 5)];
  await w.tick(); // only now the first look
  assert.equal(opened.length, 0);
  site.ideas.unshift(idea('0910', 1));
  state.fail = true;
  await w.tick();
  state.fail = false;
  await w.tick();
  assert.equal(opened.length, 1);
});

test('a missing image is tried three times, then the post opens without it', async (t) => {
  const { site, opened, start } = await rig(t);
  const w = start();
  await w.tick();
  site.images = false;
  site.ideas = [idea('0910', 1)];
  for (let i = 0; i < 3; i++) await w.tick();
  assert.equal(opened.length, 0);
  await w.tick();
  assert.equal(opened[0].images, '');
});

test('an unchanged list is not read twice, and a damaged state file opens nothing', async (t) => {
  const { site, opened, start, dir } = await rig(t, { kinds: ['report'], gapSec: 0 });
  site.tag = '"1"';
  site.reports.a = { title: 'A', at: ago(1) };
  const w = start();
  await w.tick();
  site.reports.b = { title: 'B', at: ago(1) }; // not visible while the tag stands
  await w.tick();
  assert.equal(opened.length, 0);
  site.tag = '"2"';
  writeFileSync(path.join(dir, 'watch.json'), '{"kin');
  await start().tick();
  assert.equal(opened.length, 0);
  await w.tick();
  assert.equal(opened.length, 1);
});

test('a same-day expiry adds #0DTE', async (t) => {
  const { site, start } = await rig(t);
  site.ideas = [idea('0910', 1, { expiration: '2026-12-28' })];
  const [item] = await start().feeds.idea();
  assert.match((await item.x()).text, /\$SPY #0DTE #options #optionstrading #neuralstrike$/);
});

test('a long body gives up tags first, then words; the link stays', () => {
  const link = `${SITE}/blog/x/`;
  const out = fit('word '.repeat(80).trim(), link, ['#a']);
  assert.ok(weightedLength(out) <= 280 && out.endsWith(`…\n\n${link}\n#neuralstrike`));
  assert.equal(fit('w'.repeat(240), link, ['#a']), `${'w'.repeat(240)}\n\n${link}\n#neuralstrike`);
  assert.equal(ogTitle('<title>x</title>'), '');
});

test('watch settings are checked, and the task script holds no double quotes', () => {
  assert.equal(loadConfig({}).dailyCap, 40);
  assert.equal(loadConfig({ MODE: 'api' }).dailyCap, 15);
  assert.deepEqual(loadConfig({ WATCH_KINDS: 'blog, Report' }).watch.kinds, ['blog', 'report']);
  assert.throws(() => loadConfig({ WATCH_KINDS: 'tweets' }), /WATCH_KINDS/);
  assert.throws(() => loadConfig({ WATCH_SITE: 'http://a.com' }), /WATCH_SITE/);
  assert.throws(() => loadConfig({ COS_URL: 'http://cos.example.com' }), /COS_URL/);
  assert.ok(!INSTALL.includes('"') && !UNINSTALL.includes('"'));
});

test('an item that keeps failing is reported once', async (t) => {
  const { site, state, start } = await rig(t);
  const w = start();
  await w.tick();
  state.fail = true;
  site.ideas = [idea('0910', 1)];
  const said = [];
  for (let i = 0; i < 8; i++) said.push(await w.tick());
  assert.equal(said.filter(Boolean).length, 1);
  assert.match(said[4], /0910-SPY was not opened: .*locked/);
});

test('only one watcher runs, and it can be asked for its state and to stop', async (t) => {
  const pipe = `${process.platform === 'win32' ? '\\\\.\\pipe\\' : '\0'}x-poster-test-${process.pid}`;
  assert.equal(await ask('status', pipe), null);
  let stopped = false;
  const server = await claim({ status: () => 'fine', stop: () => { stopped = true; }, pipe });
  t.after(() => server.close());
  assert.equal(await claim({ status: () => '', stop: () => {}, pipe }), false);
  assert.equal(await ask('status', pipe), 'fine');
  assert.equal(await ask('stop', pipe), 'stopping');
  assert.equal(stopped, true);
});

test('the check-in carries the token, and a hub that is away stops nothing', async () => {
  const calls = [];
  const lines = [];
  let status = 204;
  const cos = new Cos({ url: 'https://cos.example.com', token: 'secret' }, {
    fetch: async (url, o) => { calls.push([o.method, url.href, o.headers.authorization, o.body]); return new Response(null, { status }); },
    log: (l) => lines.push(l),
  });
  assert.equal(await cos.beat(), true);
  assert.equal(await cos.beat('x'.repeat(999)), true);
  assert.deepEqual(calls[0], ['POST', 'https://cos.example.com/v1/x-watcher', 'Bearer secret', '{"problem":null}']);
  assert.equal(JSON.parse(calls[1][3]).problem.length, 300);
  status = 500;
  assert.equal(await cos.beat(), false);
  await cos.beat();
  assert.equal(lines.length, 1);
  assert.ok(!lines[0].includes('secret'));
  await assert.rejects(cos.off());
  assert.equal(await new Cos({ url: 'https://cos.example.com', token: '' }, { fetch: () => assert.fail() }).beat(), false);
});

test('the log starts again when it is large', async (t) => {
  const { dir } = await setup(t);
  const file = path.join(dir, 'watch.log');
  writeFileSync(file, 'x'.repeat(1_000_001));
  fileLog(file)('hello\u0007');
  assert.match(readFileSync(file, 'utf8'), /  hello\n$/);
  assert.equal(readFileSync(`${file}.old`, 'utf8').length, 1_000_001);
});
