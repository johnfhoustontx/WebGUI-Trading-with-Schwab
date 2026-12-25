import { authorizationHeader } from './oauth.js';
import { PostError } from './errors.js';

const API = 'https://api.x.com/2';
const TIMEOUT_MS = 30_000;

/** The start of X's own explanation, whichever of its error shapes it used. */
function reason(body) {
  const first = body?.errors?.[0];
  return String(body?.detail ?? first?.detail ?? first?.message ?? body?.title ?? body?.message ?? 'no detail given').slice(0, 300);
}

export class XClient {
  constructor(credentials, { fetch = globalThis.fetch, baseUrl = API } = {}) {
    this.credentials = credentials;
    this.fetch = fetch;
    this.baseUrl = baseUrl;
  }

  async #send(path, body) {
    const url = this.baseUrl + path;
    const res = await this.fetch(url, {
      method: 'POST',
      headers: {
        authorization: authorizationHeader('POST', url, this.credentials),
        'content-type': 'application/json',
      },
      body: JSON.stringify(body),
      redirect: 'error',
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    const text = await res.text();
    let json = null;
    try { json = JSON.parse(text); } catch { /* reported through the status */ }
    return { res, json };
  }

  #refusal(what, { res, json }) {
    const extra = { xStatus: res.status };
    if (res.status === 429) {
      const reset = Number(res.headers.get('x-rate-limit-reset'));
      if (reset) extra.retryAt = new Date(reset * 1000).toISOString();
    }
    return new PostError('x_refused', `X refused the ${what} (HTTP ${res.status}): ${reason(json)}`,
      res.status === 429 ? 429 : 502, extra);
  }

  /** Any failure here is safe to retry: nothing has been posted yet. */
  async #prepare(what, path, body) {
    let answer;
    try {
      answer = await this.#send(path, body);
    } catch (err) {
      throw new PostError('x_unreachable', `The ${what} did not reach X (${err.name})`, 502);
    }
    if (!answer.res.ok) throw this.#refusal(what, answer);
    return answer.json;
  }

  async uploadImage(image) {
    const json = await this.#prepare('image upload', '/media/upload', {
      media: image.data.toString('base64'),
      media_category: 'tweet_image',
    });
    const id = json?.data?.id;
    if (!id) throw new PostError('x_refused', 'X accepted the image but returned no media id', 502);
    return String(id);
  }

  async setAltText(mediaId, text) {
    await this.#prepare('alt text', '/media/metadata', { id: mediaId, metadata: { alt_text: { text } } });
  }

  /**
   * Creates the post. A 4xx is a definite refusal. A timeout, a dropped
   * connection, a 5xx or an unreadable success is `unconfirmed`: the post may be
   * live, so nothing here retries it.
   */
  async createPost({ text, mediaIds = [], madeWithAi = false }) {
    const body = {};
    if (text) body.text = text;
    if (mediaIds.length) body.media = { media_ids: mediaIds };
    if (madeWithAi) body.made_with_ai = true;

    const unconfirmed = (why) => new PostError('unconfirmed',
      `X did not confirm the post (${why}). It may be live: check the account before sending it again.`, 504);
    let answer;
    try {
      answer = await this.#send('/tweets', body);
    } catch (err) {
      throw unconfirmed(err.name);
    }
    if (answer.res.status >= 400 && answer.res.status < 500) throw this.#refusal('post', answer);
    const id = answer.json?.data?.id;
    if (!answer.res.ok || !id) throw unconfirmed(`HTTP ${answer.res.status}`);
    return String(id);
  }
}
