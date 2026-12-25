/** X's counting rules: a link is 23, an emoji is 2, most Latin text is 1, CJK is 2. */
export const LIMIT = 280;
const URL_WEIGHT = 23;
// A scheme, or a bare domain on a common TLD: X turns both into links.
const URL_RE = /https?:\/\/[^\s]+|(?<![\w.@-])(?:[a-z0-9-]+\.)+(?:com|co|net|org|io|ai|app|dev|me|us|uk|xyz|info|biz)(?![\w-])(?:\/[^\s]*)?/giu;
const TRAILING = /[.,;:!?)\]'"]+$/;
const EMOJI = /\p{Extended_Pictographic}|\p{Regional_Indicator}|\u20e3/u;
const LIGHT = [[0, 4351], [8192, 8205], [8208, 8223], [8242, 8247]];
const graphemes = new Intl.Segmenter('en', { granularity: 'grapheme' });

export function findUrls(text) {
  return [...text.matchAll(URL_RE)].map((m) => {
    const url = m[0].replace(TRAILING, '');
    return { url, start: m.index, end: m.index + url.length };
  });
}

function plainWeight(text) {
  let n = 0;
  for (const { segment } of graphemes.segment(text)) {
    // © and ® are pictographic to Unicode but count as ordinary characters.
    if (EMOJI.test(segment) && !/^[©®]$/.test(segment)) { n += 2; continue; }
    for (const ch of segment) {
      const cp = ch.codePointAt(0);
      n += LIGHT.some(([lo, hi]) => cp >= lo && cp <= hi) ? 1 : 2;
    }
  }
  return n;
}

export function weightedLength(input) {
  const text = input.normalize('NFC');
  let n = 0;
  let pos = 0;
  for (const { start, end } of findUrls(text)) {
    n += plainWeight(text.slice(pos, start)) + URL_WEIGHT;
    pos = end;
  }
  return n + plainWeight(text.slice(pos));
}

export function withTags(text, tags) {
  return [text, tags.join(' ')].filter(Boolean).join('\n\n');
}
