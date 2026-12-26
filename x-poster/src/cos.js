const TIMEOUT_MS = 10_000;

/**
 * The watcher's check-in with the Chief of Staff hub. The hub watches the site too,
 * and rings the phone when something is published and no check-in follows.
 */
export class Cos {
  #failing = false;

  constructor({ url, token }, { fetch = globalThis.fetch, log = console.log } = {}) {
    Object.assign(this, { url, token, fetch, log });
  }

  get on() { return Boolean(this.token); }

  async #send(method, body) {
    const res = await this.fetch(new URL('/v1/x-watcher', this.url), {
      method,
      headers: { authorization: `Bearer ${this.token}`, 'content-type': 'application/json' },
      ...(body && { body: JSON.stringify(body) }),
      redirect: 'error', signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
  }

  /** Never throws: the hub being away must not stop a post window. */
  async beat(problem) {
    if (!this.on) return false;
    try {
      await this.#send('POST', { problem: problem?.slice(0, 300) ?? null });
      if (this.#failing) this.log('Chief of Staff: checking in again');
      this.#failing = false;
      return true;
    } catch (err) {
      if (!this.#failing) this.log(`Chief of Staff: check-in failed (${err.message}); still trying`);
      this.#failing = true;
      return false;
    }
  }

  /** Tells the hub to stop expecting check-ins. */
  async off() {
    if (this.on) await this.#send('DELETE');
  }
}
