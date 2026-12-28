import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { Store } from '../src/store.js';
import { PNG, setup } from './helpers.js';

const code = (c) => (err) => { assert.equal(err.code, c, err.stack); return true; };
const base64 = PNG.toString('base64');

test('text, images, alt text and tags reach X', async (t) => {
  const { x, poster } = await setup(t);
  const out = await poster.post({ text: 'We now run on NVIDIA', tags: ['ai'], images: [{ base64, alt: 'A chart' }, { base64 }], madeWithAi: true });
  assert.deepEqual(x.paths(), ['/media/upload', '/media/metadata', '/media/upload', '/tweets']);
  assert.deepEqual(x.calls[0].body, { media: base64, media_category: 'tweet_image' });
  assert.deepEqual(x.calls[1].body, { id: '1000', metadata: { alt_text: { text: 'A chart' } } });
  assert.deepEqual(x.calls[3].body, { text: 'We now run on NVIDIA\n\n#ai #NVIDIA #neuralstrike', media: { media_ids: ['1000', '1002'] }, made_with_ai: true });
  assert.match(x.calls[3].auth, /^OAuth .*oauth_signature="/);
  assert.equal(out.status, 'posted');
  assert.equal(out.url, 'https://x.com/i/web/status/1003');
});

test('a dry run sends nothing, and a request cannot turn it off', async (t) => {
  const { x, poster } = await setup(t, { dryRun: true });
  assert.equal((await poster.post({ text: 'hi', dryRun: false })).status, 'dry_run');
  assert.equal(x.calls.length, 0);
});

test('tags are dropped to fit; the text is never cut', async (t) => {
  const { poster } = await setup(t);
  const text = 'a'.repeat(264);
  const out = await poster.post({ text, tags: ['short', 'toolongtofit'], dryRun: true });
  assert.equal(out.text, `${text}\n\n#neuralstrike`);
  await assert.rejects(poster.post({ text: 'a'.repeat(281) }), code('invalid'));
});

test('bad requests are refused before anything is sent', async (t) => {
  const { x, poster } = await setup(t);
  for (const bad of [
    null, [], {}, { text: '  ' }, { text: 5 }, { text: 'a', txet: 1 }, { text: 'a', tags: 'x' }, { text: 'a', tags: ['!'] },
    { text: 'a', dryRun: 'true' }, { text: '$AAPL and $MSFT' }, { text: 'a', idempotencyKey: 'a b' },
    { images: [{}] }, { images: [{ base64, url: 'https://img.example.com/a' }] }, { images: Array(5).fill({ base64 }) },
    { images: [{ base64: Buffer.from('GIF89a..').toString('base64') }] }, { images: [{ base64: '@@' }] },
    { images: [{ base64: Buffer.concat([PNG, Buffer.alloc(5 * 1024 * 1024)]).toString('base64') }] },
    { images: [{ path: '/etc/passwd' }] },
    { images: [{ url: 'https://169.254.169.254/' }] }, { images: [{ url: 'http://img.example.com/a.png' }] },
    { images: [{ url: 'https://img.example.com:8080/a.png' }] },
  ]) await assert.rejects(poster.post(bad), code('invalid'), JSON.stringify(bad)?.slice(0, 80));
  assert.equal(x.calls.length, 0);
});

test('an image is downloaded from an allowed host, without following redirects', async (t) => {
  const { make } = await setup(t);
  let options;
  const poster = make({ fetch: async (_url, o) => { options = o; return new Response(PNG); } });
  assert.equal((await poster.post({ images: [{ url: 'https://img.example.com/a.png' }], dryRun: true })).images, 1);
  assert.equal(options.redirect, 'error');
});

test('the same key posts once, even at the same moment and after a restart', async (t) => {
  const { x, poster, make } = await setup(t);
  const request = { text: 'once', idempotencyKey: 'k1' };
  const both = await Promise.all([poster.post(request), make().post(request)]);
  assert.deepEqual(both.map((r) => r.status).sort(), ['duplicate', 'posted']);
  assert.equal((await make().post(request)).status, 'duplicate');
  assert.equal(x.calls.length, 1);
});

for (const [name, answer] of Object.entries({ 'a dropped connection': 'drop', 'a 5xx': [503, {}], 'an unreadable success': [201, 'oops'] })) {
  test(`${name} is unconfirmed: counted, and its key is not sent again`, async (t) => {
    const { x, dir, poster } = await setup(t);
    x.answers['/tweets'] = answer;
    const request = { text: 'maybe', idempotencyKey: 'k' };
    await assert.rejects(poster.post(request), (e) => code('unconfirmed')(e) && e.httpStatus === 504);
    delete x.answers['/tweets'];
    await assert.rejects(poster.post(request), (e) => code('unconfirmed')(e) && e.httpStatus === 409);
    assert.equal(x.calls.length, 1);
    assert.equal(new Store(dir).countToday(), 1);
  });
}

test('a crash while sending is treated as maybe live, even with a cut-off log line', async (t) => {
  const { x, dir, poster } = await setup(t);
  const store = new Store(dir);
  store.append({ id: 'a', status: 'sending', key: 'k' });
  const { appendFileSync } = await import('node:fs');
  appendFileSync(store.file, '\n{"id":"a","sta');
  await assert.rejects(poster.post({ text: 'x', idempotencyKey: 'k' }), code('unconfirmed'));
  assert.equal((await poster.post({ text: 'y', idempotencyKey: 'k2' })).status, 'posted');
  assert.equal((await poster.post({ text: 'y', idempotencyKey: 'k2' })).status, 'duplicate');
  assert.equal(x.calls.length, 1);
});

test('a refusal is reported, not counted, and may be sent again', async (t) => {
  const { x, dir, poster } = await setup(t);
  x.answers['/tweets'] = [403, { detail: 'not allowed' }];
  const request = { text: 'x', idempotencyKey: 'k' };
  await assert.rejects(poster.post(request), (e) => code('x_refused')(e) && /403.*not allowed/.test(e.message));
  x.answers['/tweets'] = [429, { title: 'Too Many Requests' }, { 'x-rate-limit-reset': '1800000000' }];
  await assert.rejects(poster.post(request), (e) => e.httpStatus === 429 && e.extra.retryAt === '2027-01-15T08:00:00.000Z');
  assert.equal(new Store(dir).countToday(), 0);
  delete x.answers['/tweets'];
  assert.equal((await poster.post(request)).status, 'posted');
});

test('a failed upload posts nothing; failed alt text only warns', async (t) => {
  const { x, poster } = await setup(t);
  x.answers['/media/upload'] = [400, {}];
  await assert.rejects(poster.post({ images: [{ base64 }] }), code('x_refused'));
  assert.deepEqual(x.paths(), ['/media/upload']);
  delete x.answers['/media/upload'];
  x.answers['/media/metadata'] = [500, {}];
  const out = await poster.post({ images: [{ base64, alt: 'a' }] });
  assert.equal(out.status, 'posted');
  assert.match(out.warnings[0], /alt text/);
});

test('the daily cap holds under concurrent posts', async (t) => {
  const { x, poster } = await setup(t, { dailyCap: 2 });
  const results = await Promise.allSettled(['a', 'b', 'c', 'd'].map((text) => poster.post({ text })));
  assert.equal(results.filter((r) => r.status === 'fulfilled').length, 2);
  assert.ok(results.filter((r) => r.status === 'rejected').every((r) => r.reason.code === 'daily_cap'));
  assert.equal(x.calls.length, 2);
});

test('yesterday does not count toward today', async (t) => {
  const { dir } = await setup(t);
  const store = new Store(dir);
  store.append({ id: 'old', status: 'posted', at: new Date(Date.now() - 48 * 3600e3).toISOString() });
  assert.equal(store.countToday(), 0);
  assert.ok(readFileSync(store.file, 'utf8').includes('old'));
});
