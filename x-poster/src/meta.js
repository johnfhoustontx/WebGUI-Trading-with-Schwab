import { randomUUID } from 'node:crypto';
import { PostError } from './errors.js';
import { loadImage } from './images.js';

const COMPOSER = 'https://business.facebook.com/latest/composer';

/**
 * Business Suite takes nothing from its address and ignores a pasted image, so the
 * post travels after the `#`, which a browser never sends to the server. The add-on
 * in edge-extension/ reads it and fills the page in.
 */
export const composerUrl = (post) => `${COMPOSER}#x-poster=${encodeURIComponent(JSON.stringify(post))}`;

/** Opens Business Suite's composer for Facebook and Instagram. The person presses Publish. */
export class MetaPoster {
  constructor({ config, browser, store, fetch = globalThis.fetch }) {
    Object.assign(this, { config, browser, store, fetch });
  }

  async post({ text, images = [], idempotencyKey }) {
    const [image] = images;
    // The add-on downloads the image itself. This only proves it is there yet.
    if (image) await loadImage(image, { imageHosts: this.config.imageHosts, fetch: this.fetch });
    if (this.config.dryRun) return { status: 'dry_run', text, images: images.length };
    return this.store.locked(async () => {
      if (idempotencyKey && this.store.findKey(idempotencyKey)) return { status: 'duplicate', earlier: 'prepared', text };
      if (this.config.dailyCap && this.store.countToday() >= this.config.dailyCap) {
        throw new PostError('daily_cap', `the daily cap of ${this.config.dailyCap} posts is reached`, 429);
      }
      await this.browser.open({ url: composerUrl({ text, image: image?.url ?? null }), images: [] });
      try {
        this.store.append({ id: randomUUID(), status: 'prepared', key: idempotencyKey, text, images: images.length });
      } catch (err) {
        console.error(`post log write failed: ${err.message}`);
      }
      const next = [image ? 'Check the post, then press Publish' : 'There is no image, so this goes to Facebook only. Add one for Instagram, then press Publish'];
      return { status: 'prepared', text, images: images.length, next };
    });
  }
}
