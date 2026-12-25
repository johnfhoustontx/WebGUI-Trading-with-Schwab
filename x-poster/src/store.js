import { mkdirSync, openSync, writeSync, fsyncSync, closeSync, readFileSync, statSync, unlinkSync } from 'node:fs';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import { PostError } from './errors.js';

const STALE_MS = 15 * 60_000; // longer than any post's timeouts added up
const WAIT_MS = 60_000;

const localDay = (d) => `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`;

function alive(pid) {
  try { process.kill(pid, 0); return true; } catch (err) { return err.code === 'EPERM'; }
}

/**
 * An append-only log, one JSON line per change of state. A post is written as
 * `sending` BEFORE the call to X, so a crash in between leaves evidence that it
 * may be live. The newest line for an id is its state.
 */
export class Store {
  constructor(dir) {
    mkdirSync(dir, { recursive: true, mode: 0o700 });
    this.file = path.join(dir, 'posts.jsonl');
    this.lockFile = path.join(dir, 'lock');
  }

  append(entry) {
    const fd = openSync(this.file, 'a', 0o600);
    try {
      // The leading newline closes off a line that a crash cut short.
      writeSync(fd, `\n${JSON.stringify({ at: new Date().toISOString(), ...entry })}`);
      fsyncSync(fd);
    } finally {
      closeSync(fd);
    }
  }

  entries() {
    let raw;
    try { raw = readFileSync(this.file, 'utf8'); } catch (err) {
      if (err.code === 'ENOENT') return [];
      throw err;
    }
    const byId = new Map();
    for (const line of raw.split('\n')) {
      if (!line) continue;
      try {
        const e = JSON.parse(line);
        byId.set(e.id, { ...byId.get(e.id), ...e });
      } catch { /* a line cut short by a crash */ }
    }
    return [...byId.values()];
  }

  /** Everything that is, or may be, live. A refusal never counts. */
  live() {
    return this.entries().filter((e) => e.status !== 'failed');
  }

  countToday(now = new Date()) {
    return this.live().filter((e) => localDay(new Date(e.at)) === localDay(now)).length;
  }

  findKey(key) {
    return this.live().find((e) => e.key === key);
  }

  /** One post at a time, across the server and the command line. */
  async locked(fn) {
    const deadline = Date.now() + WAIT_MS;
    for (;;) {
      try {
        const fd = openSync(this.lockFile, 'wx', 0o600);
        writeSync(fd, String(process.pid));
        closeSync(fd);
        break;
      } catch (err) {
        if (err.code !== 'EEXIST') throw err;
      }
      try {
        const age = Date.now() - statSync(this.lockFile).mtimeMs;
        const pid = Number(readFileSync(this.lockFile, 'utf8'));
        if (age > STALE_MS || (pid && !alive(pid))) { unlinkSync(this.lockFile); continue; }
      } catch (err) {
        if (err.code !== 'ENOENT') throw err;
        continue;
      }
      if (Date.now() > deadline) throw new PostError('busy', 'Another post is still being sent; try again', 503);
      await sleep(50);
    }
    try {
      return await fn();
    } finally {
      try { unlinkSync(this.lockFile); } catch { /* already gone */ }
    }
  }
}
