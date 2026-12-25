import assert from 'node:assert/strict';
import { test } from 'node:test';
import { authorizationHeader } from '../src/oauth.js';
import { buildTags, extractTags, normalizeTag } from '../src/tags.js';
import { weightedLength } from '../src/text.js';

test('OAuth signature matches the worked example in X\'s documentation', () => {
  const header = authorizationHeader('POST', 'https://api.twitter.com/1.1/statuses/update.json', {
    apiKey: 'xvz1evFS4wEEPTGEFPHBog',
    apiSecret: 'kAcSOqF21Fu85e7zjz7ZN2U4ZRhfV3WpwPAoE3Z7kBw',
    accessToken: '370773112-GmHxMAgYyLbNEtIKZeRNFsMKPR9EyMZeS9weJAEb',
    accessSecret: 'LswwdoUaIvS8ltyTt5jkRh4J50vUPVVHtR2YPi5kE',
  }, {
    params: { status: 'Hello Ladies + Gentlemen, a signed OAuth request!', include_entities: 'true' },
    nonce: 'kYjzVBB8Y0ZFabxSWbWovY3uYSQ2pTgmZeNu2VS4cg',
    timestamp: 1318622958,
  });
  assert.match(header, /oauth_signature="hCtSmYh%2BiHYCEqBWrE7C7hYmtUk%3D"/);
});

test('length follows X\'s weighting', () => {
  for (const [text, n] of [
    ['hello', 5], ['日本', 4], ['👍', 2], ['👨‍👩‍👧‍👦', 2], ['👍🏽', 2], ['🇺🇸', 2], ['1️⃣', 2], ['©', 1], ['e\u0301', 1],
    ['https://example.com/a/very/long/path/that/goes/on/and/on', 23], ['see example.com.', 28], ['end. Next', 9],
  ]) assert.equal(weightedLength(text), n, text);
});

test('tags are cleaned up, and unusable ones refused', () => {
  for (const [raw, tag] of [
    ['open source', '#OpenSource'], ['##NodeJS', '#NodeJS'], ['$aapl', '$AAPL'], ['$brk.b', '$BRK.B'],
    ['machine-learning', '#MachineLearning'], ['café', '#café'], ['2026', null], ['a!b', null], ['$', null], ['', null], ['$AAPL x', null],
  ]) assert.equal(normalizeTag(raw), tag, raw);
});

test('tags are read from the text', () => {
  assert.deepEqual(extractTags('Today we shipped support for Claude Code on NVIDIA hardware.'), ['#ClaudeCode', '#NVIDIA']);
  assert.deepEqual(extractTags('Flights to Paris, London and back'), ['#Paris', '#London']);
  assert.deepEqual(extractTags('Shipping is hard. Everything takes longer.'), [], 'a sentence start is not a name');
  assert.deepEqual(extractTags('the scheduler broke, so we rewrote the scheduler'), ['#scheduler']);
  assert.deepEqual(extractTags('SHIP IT NOW! BIG NEWS FOR EVERYONE'), [], 'shouting is not a name');
  assert.deepEqual(extractTags('see https://Example.com/Foo by @SomeUser #Tagged'), []);
});

test('order is caller, rules, text, defaults; repeats and extra cashtags are skipped', () => {
  const rules = [{ match: ['c++'], tags: ['#cpp'] }, { match: ['put'], tags: ['#wrong'] }];
  const tags = (text, o) => buildTags(text, { rules, defaults: ['#dev'], max: 9, ...o });
  assert.deepEqual(tags('We compute in C++ at CERN', { explicit: ['Science'] }), ['#Science', '#cpp', '#CERN', '#dev']);
  assert.deepEqual(tags('We love #DEV', {}), []);
  assert.deepEqual(tags('Up: $AAPL', { explicit: ['$MSFT', '$aapl'], auto: false }), []);
  assert.deepEqual(tags('Up', { explicit: ['$MSFT', '$AAPL'], auto: false }), ['$MSFT']);
  assert.deepEqual(tags('We compute in C++ at CERN', { max: 1 }), ['#cpp']);
});
