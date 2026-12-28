import { findUrls } from './text.js';

/** On every post, after the other tags and never dropped to make room for them. */
export const BRAND = '#neuralstrike';
export const branded = (tags) => [...tags.filter((t) => t.toLowerCase() !== BRAND), BRAND];

const HASHTAG = /(?<![\p{L}\p{N}_&])#([\p{L}\p{N}_]*\p{L}[\p{L}\p{N}_]*)/gu;
const CASHTAG = /(?<![\p{L}\p{N}_$])\$([A-Za-z]{1,6}(?:[._][A-Za-z]{1,2})?)(?![\p{L}\p{N}_])/gu;

// Words that never make a useful tag, whatever their case.
const STOP = new Set(`a about after again all also am an and any are as at be because been before being below
between both but by can could day days did do does doing down during each every few first for from get gets getting
go going got had has have having he her here hers him his how i if in into is it its just last like made make many
may me more most much my new next no nor not now of off on once one only or other our out over own people read
really same see she should since so some still such than that the their them then there these they thing things
this those through time to today together tomorrow too two under until up us use used using very via want was way we
week well were what when where which while who why will with would year yesterday yet you your
monday tuesday wednesday thursday friday saturday sunday`.split(/\s+/));

export function cashtagsIn(text) {
  return [...text.matchAll(CASHTAG)].map((m) => `$${m[1].toUpperCase()}`);
}

function hashtagsIn(text) {
  return [...text.matchAll(HASHTAG)].map((m) => `#${m[1]}`);
}

/** "#OpenSource" / "open source" -> "#OpenSource"; "$aapl" -> "$AAPL"; unusable -> null. */
export function normalizeTag(raw) {
  const s = raw.trim();
  if (s.startsWith('$')) {
    const found = cashtagsIn(s);
    return found.length === 1 && found[0].length === s.length ? found[0] : null;
  }
  const words = s.replace(/^#+/, '').split(/[\s-]+/).filter(Boolean);
  const joined = words.length > 1
    ? words.map((w) => w[0].toUpperCase() + w.slice(1)).join('')
    : words[0] ?? '';
  // X does not link a tag that is only digits.
  return /^[\p{L}\p{N}_]+$/u.test(joined) && /\p{L}/u.test(joined) ? `#${joined}` : null;
}

const escapeRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

function ruleTags(text, rules) {
  return rules
    .filter(({ match }) => match.some((term) => term.trim()
      && new RegExp(`(?<![\\p{L}\\p{N}])${escapeRe(term.trim())}(?![\\p{L}\\p{N}])`, 'iu').test(text)))
    .flatMap(({ tags }) => tags);
}

/**
 * Tags read out of the text itself, best first: names of two or three words, then
 * capitalised names and acronyms, then words the text repeats. A capital that only
 * starts a sentence is not evidence of a name.
 */
export function extractTags(text) {
  let prose = text;
  for (const { start, end } of findUrls(text).reverse()) prose = `${prose.slice(0, start)} . ${prose.slice(end)}`;
  prose = prose.replace(/[@#$][\p{L}\p{N}_]+/gu, ' . ');

  const scores = new Map();
  const add = (words, score) => {
    const tag = normalizeTag(words.join(' '));
    if (!tag) return;
    const key = tag.toLowerCase();
    const entry = scores.get(key) ?? { tag, score: 0 };
    entry.score += score;
    scores.set(key, entry);
  };

  const counts = new Map();
  for (const sentence of prose.split(/[.!?:;]+(?=\s|$)|\n+/u)) {
    // In a shouted sentence a capital says nothing about names.
    const shouted = !/\p{Ll}/u.test(sentence) && sentence.trim().split(/\s+/).length > 2;
    let run = [];
    const flush = () => {
      if (run.length === 2 || run.length === 3) add(run, 5);
      else if (run.length === 1) add(run, 3);
      run = [];
    };
    // Punctuation inside a sentence ends a name: "Paris, London" is two.
    for (const clause of sentence.split(/[,()"“”—–/]+/u)) {
      for (const word of clause.match(/[\p{L}\p{N}][\p{L}\p{N}_'’-]*/gu) ?? []) {
        const lower = word.toLowerCase();
        const usable = word.length > 1 && !STOP.has(lower) && !/['’]/u.test(word) && /\p{L}/u.test(word);
        if (usable && word.length > 3) counts.set(lower, (counts.get(lower) ?? 0) + 1);
        const starts = sentence.trimStart().startsWith(word) && run.length === 0;
        const acronym = /^(?=.*\p{Lu}.*\p{Lu})[\p{L}\p{N}]{2,}$/u.test(word);
        const capital = /^\p{Lu}/u.test(word);
        if (usable && !shouted && (acronym || (capital && !starts))) run.push(word);
        else flush();
      }
      flush();
    }
  }
  for (const [word, n] of counts) if (n > 1) add([word], n);
  return [...scores.values()].sort((a, b) => b.score - a.score).map((e) => e.tag);
}

/**
 * The tags to append, best first: the caller's, then tags.json rules, then ones
 * read from the text, then the defaults. Skips tags already in the text, and never
 * lets the post hold a second cashtag, which X rejects for self-serve API apps.
 */
export function buildTags(text, { explicit = [], auto = true, rules = [], defaults = [], max = 3 }) {
  const candidates = [
    ...explicit,
    ...(auto ? [...ruleTags(text, rules), ...extractTags(text), ...defaults] : []),
  ];
  const seen = new Set([...hashtagsIn(text), ...cashtagsIn(text)].map((t) => t.toLowerCase()));
  let hasCashtag = cashtagsIn(text).length > 0;
  const out = [];
  for (const raw of candidates) {
    if (out.length >= max) break;
    const tag = normalizeTag(raw);
    if (!tag || seen.has(tag.toLowerCase())) continue;
    if (tag.startsWith('$')) {
      if (hasCashtag) continue;
      hasCashtag = true;
    }
    seen.add(tag.toLowerCase());
    out.push(tag);
  }
  return out;
}
