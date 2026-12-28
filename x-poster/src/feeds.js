import { BRAND, branded, buildTags, extractTags, normalizeTag } from './tags.js';
import { LIMIT, weightedLength } from './text.js';

export const KINDS = ['idea', 'report', 'blog'];
const MAX_TAGS = 4;
// Instagram's limits. Facebook's are far higher, and both get the same text.
const META_LIMIT = 2200;
const META_TAGS = 5;
const MAX_REPORTS = 20;
const TIMEOUT_MS = 20_000;
const HOUR = 3600_000;

/** body, link and tags in the app's own layout, BRAND always among them. The other tags go first to make room, then the body is cut. */
export function fit(body, link, tags) {
  const join = (b, t) => [b, [link, t.join(' ')].filter(Boolean).join('\n')].filter(Boolean).join('\n\n');
  const fits = (s) => weightedLength(s) <= LIMIT;
  const kept = branded(tags);
  while (kept.length > 1 && !fits(join(body, kept))) kept.splice(-2, 1);
  if (fits(join(body, kept))) return join(body, kept);
  const words = body.split(' ');
  while (words.length > 1 && !fits(join(`${words.join(' ')}…`, kept))) words.pop();
  return join(`${words.join(' ')}…`, kept);
}

// Meta limits a Page's posts with links, and turns a bare "name.com" into one too.
const LINK = /(?:https?:\/\/|www\.)\S+/gi;
const DOMAIN = /\b([a-z0-9-]+)\.(?:com|co|net|org|io|ai)\b(?:\/\S*)?/gi;
const noLinks = (s) => s.replace(LINK, '').replace(DOMAIN, '$1').replace(/ {2,}/g, ' ').trim();
const ON_PICTURE = 'on our website. The address is on the picture.';

/** The Facebook and Instagram caption. It never holds a link: the Edge add-on puts the
 *  site's address on the picture. Neither network has cashtags, so $SPY becomes #SPY. */
export function caption(body, where, tags) {
  body = noLinks(body);
  const own = new Map(tags.map((t) => t.replace(/^\$/, '#').replace(/[^#\p{L}\p{N}_]/gu, '')).map((t) => [t.toLowerCase(), t]));
  own.delete(BRAND);
  const tail = `\n\n${where}\n\n${[...[...own.values()].slice(0, META_TAGS - 1), BRAND].join(' ')}`;
  const room = META_LIMIT - tail.length;
  return (body.length > room ? `${body.slice(0, room - 1).toWellFormed().trimEnd()}…` : body) + tail;
}

const ENTITIES = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'" };
const unescape = (s) => s.replace(/&(?:#x([\da-f]+)|#(\d+)|(\w+));/gi, (all, hex, dec, name) => (
  hex || dec ? String.fromCodePoint(parseInt(hex ?? dec, hex ? 16 : 10)) : ENTITIES[name] ?? all));

/** A report page carries the site's general tags first and its own after them. */
export function ogTitle(html) {
  const found = [...html.matchAll(/<meta property="og:title"\s+content="([^"]*)"/g)].at(-1);
  return found ? unescape(found[1]).trim() : '';
}

/** What the public site has published, newest or not: `{key, at, x(), meta()}` per item. */
export class Feeds {
  #cache = new Map();

  constructor(site, { fetch = globalThis.fetch } = {}) {
    this.site = new URL(site);
    this.fetch = fetch;
  }

  #url(path) {
    const url = new URL(path, this.site);
    if (url.origin !== this.site.origin) throw new Error(`unexpected address ${url.origin}`);
    return url.href;
  }

  /** A list that has not changed answers 304, and the copy in hand is used. */
  async #get(url) {
    const had = this.#cache.get(url);
    const res = await this.fetch(url, {
      headers: had?.etag ? { 'if-none-match': had.etag } : {},
      redirect: 'error', signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (res.status === 304 && had) return had;
    if (!res.ok) throw new Error(`HTTP ${res.status} for ${url}`);
    const got = { body: await res.text(), etag: res.headers.get('etag'), modified: res.headers.get('last-modified') };
    this.#cache.set(url, got);
    return got;
  }

  async list(kind) {
    return this[kind]();
  }

  async idea() {
    const { days } = JSON.parse((await this.#get(this.#url('ideas.json'))).body);
    return days.flatMap(({ ideas }) => ideas).filter((i) => i.jpg && i.alt && i.posted).map((i) => ({
      key: `idea:${i.jpg.split('/').slice(1).join('-').replace(/\.jpg$/, '')}`,
      at: Date.parse(i.posted),
      meta: async () => ({
        text: caption(i.alt, `Full trade ${ON_PICTURE}`,
          [`$${i.symbol}`, '#optionstrading', '#stockmarket', '#trading', '#options']),
        image: this.#url(i.jpg),
      }),
      x: async () => {
        const tags = [`$${i.symbol.replace(/^\$/, '')}`];
        if (Date.parse(i.expiration) - Date.parse(i.posted.slice(0, 10)) <= 24 * HOUR) tags.push('#0DTE');
        tags.push('#options', '#optionstrading', '#trading');
        return { text: fit(i.alt, this.#url(i.page ?? 'ideas.html'), tags.slice(0, MAX_TAGS)), image: this.#url(i.jpg) };
      },
    }));
  }

  async report() {
    const { body } = await this.#get(this.#url('r/sitemap.txt'));
    const pages = body.split('\n').map((l) => l.trim()).filter(Boolean).slice(0, MAX_REPORTS);
    return pages.map((page) => {
      const link = this.#url(page);
      const id = new URL(link).pathname.split('/').filter(Boolean).at(-1);
      const title = async () => {
        const found = ogTitle((await this.#get(link)).body);
        if (!found) throw new Error(`no headline on ${link}`);
        return found;
      };
      return {
        key: `report:${id}`,
        at: async () => Date.parse((await this.#get(link)).modified),
        meta: async () => ({
          text: caption(await title(), `Full report ${ON_PICTURE}`, ['#stockmarket', '#trading', '#stocks', '#investing', '#SPY']),
          image: `${link}card.jpg`,
        }),
        x: async () => ({ text: fit(await title(), link, ['$SPY', '$QQQ', '#stocks', '#StockMarket']), image: `${link}card.jpg` }),
      };
    });
  }

  async blog() {
    const { entries } = JSON.parse((await this.#get(this.#url('blog.json'))).body);
    return entries.map((e) => {
      const link = this.#url(`blog/${encodeURIComponent(e.slug)}/`);
      const image = e.card ? `${link}card.jpg` : null;
      const body = [e.title, e.summary].filter(Boolean).join('\n\n');
      // Names and acronyms in the summary. Not the title, where every word is
      // capitalised, and not a word the summary merely repeats.
      const names = extractTags(e.summary ?? '').filter((tag) => /^#\p{Lu}/u.test(tag));
      const own = (e.tags ?? []).filter(normalizeTag);
      const tags = (max, ...more) => buildTags('', { explicit: [...own, ...names, ...more], auto: false, max });
      return {
        key: `blog:${e.slug}`,
        at: Date.parse(e.published),
        meta: async () => ({ text: caption(body, image ? `Read it ${ON_PICTURE}` : 'Read it on our website.', tags(META_TAGS, '#stocks', '#investing', '#stockmarket')), image }),
        x: async () => ({ text: fit(body, link, tags(MAX_TAGS, '#stocks', '#investing')), image }),
      };
    });
  }
}
