import { randomUUID } from 'node:crypto';
import { PostError, invalid } from './errors.js';
import { loadImage } from './images.js';
import { BRAND, buildTags, cashtagsIn, normalizeTag } from './tags.js';
import { LIMIT, findUrls, weightedLength, withTags } from './text.js';

const FIELDS = new Set(['text', 'images', 'tags', 'autoTags', 'madeWithAi', 'dryRun', 'idempotencyKey']);
const IMAGE_FIELDS = new Set(['base64', 'url', 'path', 'alt']);
const MAX_ALT = 1000;
const isObject = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);

function validate(request, maxImages) {
  if (!isObject(request)) throw invalid('the request must be a JSON object');
  for (const key of Object.keys(request)) if (!FIELDS.has(key)) throw invalid(`unknown field "${key}"`);
  const { text = '', images = [], tags = [], autoTags = true, madeWithAi = false, dryRun = false, idempotencyKey } = request;
  if (typeof text !== 'string' || !text.isWellFormed()) throw invalid('text must be a string of valid characters');
  for (const [name, value] of Object.entries({ autoTags, madeWithAi, dryRun })) {
    if (typeof value !== 'boolean') throw invalid(`${name} must be true or false`);
  }
  if (!Array.isArray(tags)) throw invalid('tags must be a list');
  for (const tag of tags) {
    if (typeof tag !== 'string' || !normalizeTag(tag)) throw invalid(`"${tag}" cannot be a tag`);
  }
  if (idempotencyKey !== undefined && (typeof idempotencyKey !== 'string' || !/^[!-~]{1,255}$/.test(idempotencyKey))) {
    throw invalid('idempotencyKey must be 1 to 255 printable characters without spaces');
  }
  if (!Array.isArray(images)) throw invalid('images must be a list');
  if (images.length > maxImages) throw invalid(`at most ${maxImages} images per post`);
  for (const image of images) {
    if (!isObject(image)) throw invalid('each image must be an object');
    for (const [key, value] of Object.entries(image)) {
      if (!IMAGE_FIELDS.has(key)) throw invalid(`unknown image field "${key}"`);
      if (typeof value !== 'string') throw invalid(`image ${key} must be a string`);
    }
    if (['base64', 'url', 'path'].filter((k) => k in image).length !== 1) {
      throw invalid('each image needs exactly one of base64 or url');
    }
    if (image.alt?.length > MAX_ALT) throw invalid(`image alt is over ${MAX_ALT} characters`);
  }
  if (!text.trim() && !images.length) throw invalid('a post needs text or an image');
  return { text: text.trim().normalize('NFC'), images, tags, autoTags, madeWithAi, dryRun, idempotencyKey };
}

export class Poster {
  constructor({ config, client, browser, store, fetch = globalThis.fetch }) {
    Object.assign(this, { config, client, browser, store, fetch });
  }

  /** The text that would be posted, with as many tags as fit. The text itself is never cut. */
  compose({ text, tags, autoTags }) {
    const { maxTags, tags: { rules, defaults } } = this.config;
    const length = weightedLength(text);
    if (length > LIMIT) throw invalid(`text is ${length} characters by X's count; the limit is ${LIMIT}`);
    if (this.config.mode === 'api' && new Set(cashtagsIn(text)).size > 1) throw invalid('X allows one cashtag ($TICKER) per API post');
    const chosen = buildTags(text, { explicit: tags, auto: autoTags, rules, defaults, max: maxTags })
      .filter((t) => t.toLowerCase() !== BRAND);
    // BRAND is the last to go. A post that already holds it gets no second one.
    chosen.push(...buildTags(text, { explicit: [BRAND], auto: false }));
    while (chosen.length && weightedLength(withTags(text, chosen)) > LIMIT) chosen.splice(-2, 1);
    const full = withTags(text, chosen);
    return { text: full, tags: chosen, length: weightedLength(full), hasUrl: findUrls(full).length > 0 };
  }

  async post(request, { allowPaths = false } = {}) {
    const r = validate(request, this.config.maxImages);
    const composed = this.compose(r);
    const images = [];
    for (const image of r.images) {
      images.push(await loadImage(image, { imageHosts: this.config.imageHosts, fetch: this.fetch, allowPaths }));
    }
    // A request can ask for a dry run; it can never switch the configured one off.
    if (this.config.dryRun || r.dryRun) {
      return { status: 'dry_run', ...composed, images: images.length };
    }
    return this.store.locked(() => this.#send(r, composed, images));
  }

  /** The person presses Post, so the log can say `prepared` and never `posted`. */
  async #prepare(r, composed, images) {
    const files = await this.browser.open({ text: composed.text, images });
    const next = [];
    if (files.length) next.push('Click in the post and press Ctrl+V to add the image');
    images.forEach(({ alt }, i) => { if (alt) next.push(`Add this description to image ${i + 1}: ${alt}`); });
    if (r.madeWithAi) next.push("Turn on X's label for AI-made media");
    next.push('Check the post, then press Post');
    const warnings = [];
    try {
      this.store.append({ id: randomUUID(), status: 'prepared', key: r.idempotencyKey, text: composed.text, images: files.length });
    } catch (err) {
      console.error(`post log write failed: ${err.message}`);
      warnings.push('the post log could not be written');
    }
    return { status: 'prepared', ...composed, images: files.length, files, next, ...(warnings.length && { warnings }) };
  }

  async #send(r, composed, images) {
    const { store, client, config } = this;
    if (r.idempotencyKey) {
      const earlier = store.findKey(r.idempotencyKey);
      if (earlier?.status === 'posted') {
        return { status: 'duplicate', postId: earlier.postId, url: earlier.url, text: earlier.text };
      }
      if (earlier?.status === 'prepared') return { status: 'duplicate', earlier: 'prepared', text: earlier.text };
      if (earlier) {
        throw new PostError('unconfirmed',
          'An earlier attempt with this idempotencyKey may be live. Check the account; to send it anyway, use a new key.', 409);
      }
    }
    if (config.dailyCap && store.countToday() >= config.dailyCap) {
      throw new PostError('daily_cap', `the daily cap of ${config.dailyCap} posts is reached`, 429);
    }

    if (config.mode === 'browser') return this.#prepare(r, composed, images);

    const warnings = [];
    const mediaIds = [];
    for (const image of images) {
      const mediaId = await client.uploadImage(image);
      mediaIds.push(mediaId);
      if (image.alt) {
        try { await client.setAltText(mediaId, image.alt); } catch (err) { warnings.push(`alt text not set: ${err.message}`); }
      }
    }

    const id = randomUUID();
    store.append({ id, status: 'sending', key: r.idempotencyKey, text: composed.text, images: images.length });
    const record = (entry) => {
      try { store.append({ id, ...entry }); } catch (err) {
        // The post's fate is already decided: a full disk must not change the answer.
        console.error(`post log write failed: ${err.message}`);
        warnings.push('the post log could not be written');
      }
    };
    let postId;
    try {
      postId = await client.createPost({ text: composed.text, mediaIds, madeWithAi: r.madeWithAi });
    } catch (err) {
      record({ status: err.code === 'x_refused' ? 'failed' : 'unconfirmed', error: err.message });
      throw err;
    }
    const url = `https://x.com/i/web/status/${postId}`;
    record({ status: 'posted', postId, url });
    return { status: 'posted', postId, url, ...composed, images: images.length, ...(warnings.length && { warnings }) };
  }
}
