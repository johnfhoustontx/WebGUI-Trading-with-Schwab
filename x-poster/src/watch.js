#!/usr/bin/env node
import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { ask, claim, fileLog, install, uninstall } from './background.js';
import { Browser } from './browser.js';
import { NETWORKS, loadConfig } from './config.js';
import { Cos } from './cos.js';
import { Feeds, KINDS } from './feeds.js';
import { MetaPoster } from './meta.js';
import { Poster } from './poster.js';
import { Store } from './store.js';

const KEEP = 1000;
const IMAGE_TRIES = 3;
const REPORT_TRIES = 5;
const MINUTE = 60_000;

/** Which items have been dealt with. Kept on disk, so a restart opens nothing twice. */
export class Seen {
  constructor(dir) {
    mkdirSync(dir, { recursive: true, mode: 0o700 });
    this.file = path.join(dir, 'watch.json');
    let saved = {};
    try { saved = JSON.parse(readFileSync(this.file, 'utf8')) ?? {}; } catch { /* first run, or a damaged file: start again */ }
    this.kinds = new Set(Array.isArray(saved.kinds) ? saved.kinds : []);
    this.keys = new Set(Array.isArray(saved.keys) ? saved.keys : []);
  }

  save() {
    this.keys = new Set([...this.keys].slice(-KEEP));
    writeFileSync(`${this.file}.tmp`, JSON.stringify({ kinds: [...this.kinds], keys: [...this.keys] }));
    renameSync(`${this.file}.tmp`, this.file);
  }
}

/** Opens the site's new items on ONE network. Each network has its own, so one failing never holds up or repeats the other. */
export class Watcher {
  #tries = new Map();
  #failing = new Set();
  #openedAt = -Infinity;

  constructor({ network = 'x', watch, feeds, poster, seen, now = Date.now, log = console.log }) {
    Object.assign(this, { network, watch, feeds, poster, seen, now, log });
  }

  /**
   * One look at the site. Opens at most ONE window: the clipboard holds one image,
   * so the next item waits `gapSec` for the person to finish with this one.
   * Returns what a person should be told (once per item), or null.
   */
  async tick() {
    const fresh = [];
    for (const kind of this.watch.kinds) {
      let items;
      try {
        items = await this.feeds.list(kind);
        if (this.#failing.delete(kind)) this.log(`${kind}: reading the site again`);
      } catch (err) {
        if (!this.#failing.has(kind)) this.log(`${kind}: could not read the site (${err.message}); still trying`);
        this.#failing.add(kind);
        continue;
      }
      if (!this.seen.kinds.has(kind)) {
        // The first look only learns what is already there.
        for (const { key } of items) this.seen.keys.add(key);
        this.seen.kinds.add(kind);
        this.seen.save();
        continue;
      }
      for (const item of items) {
        if (this.seen.keys.has(item.key)) continue;
        let at;
        try { at = typeof item.at === 'function' ? await item.at() : item.at; } catch { continue; }
        const maxAge = (kind === 'blog' ? this.watch.blogMaxAgeMin : this.watch.maxAgeMin) * MINUTE;
        if (this.now() - at > maxAge) {
          this.#done(item.key);
          this.log(`${item.key}: skipped, published more than ${maxAge / MINUTE} minutes ago`);
        } else fresh.push({ ...item, at: Number.isFinite(at) ? at : this.now() });
      }
    }
    if (!fresh.length || this.now() - this.#openedAt < this.watch.gapSec * 1000) return null;
    return this.#open(fresh.sort((a, b) => a.at - b.at)[0]);
  }

  #done(key) {
    this.seen.keys.add(key);
    this.seen.save();
    this.#tries.delete(key);
  }

  async #open(item) {
    const tries = (this.#tries.get(item.key) ?? 0) + 1;
    this.#tries.set(item.key, tries);
    try {
      const result = await this.open(item, { withImage: tries <= IMAGE_TRIES, idempotencyKey: item.key });
      this.#done(item.key);
      if (result.status === 'prepared') this.#openedAt = this.now();
      this.log(`${item.key}: ${result.status}${result.next ? `. ${result.next.join('. ')}` : ''}\u0007`);
      return null;
    } catch (err) {
      // Not marked as seen: it is tried again until it is too old.
      if (err.code === 'daily_cap') this.#done(item.key);
      this.log(`${item.key}: not opened (${err.message})`);
      return err.code === 'daily_cap' || tries === REPORT_TRIES ? `${item.key} was not opened: ${err.message}` : null;
    }
  }

  async open(item, { withImage = true, idempotencyKey } = {}) {
    const { text, image } = await item[this.network]();
    return this.poster.post({
      text, ...(this.network === 'x' && { autoTags: false }), images: withImage && image ? [{ url: image }] : [], ...(idempotencyKey && { idempotencyKey }),
    });
  }
}

const USAGE = `Usage:
  node src/watch.js --install      run in the background from now on, with no window
  node src/watch.js --status       is it running?
  node src/watch.js --uninstall    stop it, and stop starting it
  node src/watch.js --test [kind] [x|meta]
                                   open the newest idea, report or blog entry once, now
  node src/watch.js                watch in this window instead
`;

async function main([flag, kind = 'idea', only]) {
  if (flag && !['--install', '--uninstall', '--status', '--test', '--background'].includes(flag)) {
    process.stdout.write(USAGE);
    process.exitCode = flag === '--help' ? 0 : 2;
    return;
  }
  const config = loadConfig();
  const background = flag === '--background';
  const logFile = path.join(config.dataDir, 'watch.log');
  const log = background ? fileLog(logFile) : (line) => console.log(`${new Date().toLocaleTimeString()}  ${line}`);
  const cos = new Cos(config.cos, { log });

  if (flag === '--status') {
    console.log(await ask('status') ?? 'The watcher is NOT running.');
    console.log(`Log: ${logFile}`);
    return;
  }
  if (flag === '--uninstall') {
    await uninstall();
    console.log('Stopped, and it will not start again.');
    try { await cos.off(); } catch (err) { console.log(`Chief of Staff was not told (${err.message}): it will report the watcher as down.`); }
    return;
  }
  if (config.mode !== 'browser') throw new Error('the watcher needs MODE=browser: a person presses Post');
  if (flag === '--install') {
    if (cos.on && !await cos.beat()) throw new Error('nothing was changed: fix the Chief of Staff check-in first (COS_TOKEN in .env)');
    await install(fileURLToPath(import.meta.url));
    for (let i = 0; i < 20 && !await ask('status'); i++) await sleep(500);
    const status = await ask('status');
    if (!status) throw new Error(`the task was created, but the watcher did not start. Look in ${logFile}`);
    console.log(`Installed. ${status}`);
    if (!cos.on) console.log('Chief of Staff alerts are off: COS_TOKEN is not set in .env.');
    return;
  }

  config.imageHosts.push(new URL(config.watch.site).hostname);
  const feeds = new Feeds(config.watch.site);
  const browser = new Browser(config.dataDir, { browser: config.browser });
  const make = {
    // Its own log and daily cap, beside X's.
    meta: () => {
      const dir = path.join(config.dataDir, 'meta');
      return new Watcher({ network: 'meta', watch: config.watch, feeds, seen: new Seen(dir),
        poster: new MetaPoster({ config, browser, store: new Store(dir) }), log: (line) => log(`Meta: ${line}`) });
    },
    x: () => new Watcher({ watch: config.watch, feeds, seen: new Seen(config.dataDir),
      poster: new Poster({ config, browser, store: new Store(config.dataDir) }), log }),
  };
  // X opens last, so its window is in front while its image is on the clipboard.
  const watchers = ['meta', 'x'].filter((n) => (only ? n === only : config.watch.networks.includes(n))).map((n) => make[n]());
  if (flag === '--test') {
    if (!KINDS.includes(kind)) throw new Error(`--test takes one of ${KINDS.join(', ')}`);
    if (only && !NETWORKS.includes(only)) throw new Error(`--test takes one of ${NETWORKS.join(', ')} after the kind`);
    const items = await feeds.list(kind);
    if (!items.length) throw new Error(`the site has no ${kind} yet`);
    // Reports are listed newest first and carry no time in the list.
    const newest = kind === 'report' ? items[0] : items.reduce((a, b) => (b.at > a.at ? b : a));
    for (const watcher of watchers) console.log(JSON.stringify(await watcher.open(newest), null, 2));
    return;
  }

  let checked = 'not yet';
  const held = await claim({
    status: () => `The watcher is running${background ? ' in the background' : ' in a window'}. It last looked at the site at ${checked}.`,
    stop: () => process.exit(0),
  });
  if (!held) { if (!background) console.log('The watcher is already running.'); return; }
  log(`Watching ${config.watch.site} for: ${config.watch.kinds.join(', ')}. Opening on: ${config.watch.networks.join(', ')}. Chief of Staff alerts: ${cos.on ? 'on' : 'off'}.`);
  if (!background) console.log('Keep this window open; press Ctrl+C to stop.');
  for (;;) {
    let problem = null;
    try {
      for (const watcher of watchers) problem = await watcher.tick() ?? problem;
      checked = new Date().toLocaleTimeString();
    } catch (err) {
      problem = `unexpected: ${err.message}`;
      log(`${problem}; still watching`);
    }
    await cos.beat(problem);
    await sleep(config.watch.everySec * 1000);
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2)).catch((err) => { console.error(err.message); process.exitCode = 1; });
}
