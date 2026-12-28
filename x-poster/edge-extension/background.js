import { fill } from './fill.js';
import { addStrip, stripLabel } from './strip.js';

const SITE = 'https://neuralstrike.co';
const KEEP_MS = 30 * 60_000;
const MAX_TEXT = 2200;
const MAX_IMAGE = 5 * 1024 * 1024;

/** Any web page could open such a link, so only our own site's images are taken. */
export function checked(post) {
  if (typeof post?.text !== 'string' || !post.text || post.text.length > MAX_TEXT) return null;
  if (post.image === null || post.image === undefined) return { text: post.text, image: null };
  if (typeof post.image !== 'string' || !URL.canParse(post.image) || new URL(post.image).origin !== SITE) return null;
  return { text: post.text, image: post.image };
}

async function download(url) {
  const res = await fetch(url, { redirect: 'error', signal: AbortSignal.timeout(20_000) });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const bytes = new Uint8Array(await res.arrayBuffer());
  if (bytes.length > MAX_IMAGE || bytes[0] !== 0xff || bytes[1] !== 0xd8) throw new Error('not a JPEG under 5 MB');
  return bytes;
}

function base64(bytes) {
  let s = '';
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

async function handle(message, tabId) {
  const key = `tab${tabId}`;
  if (message.done) return chrome.storage.session.remove(key);
  if (message.keep) {
    const post = checked(message.keep);
    if (post) await chrome.storage.session.set({ [key]: { ...post, at: Date.now() } });
    return undefined;
  }
  if (!message.fill) return undefined;
  const { [key]: post } = await chrome.storage.session.get(key);
  if (!post) return undefined;
  if (Date.now() - post.at > KEEP_MS) return chrome.storage.session.remove(key);
  let jpeg = null;
  if (post.image) try { jpeg = base64(await addStrip(await download(post.image), stripLabel(post.image))); } catch (err) { console.warn(`image: ${err.message}`); }
  // The page's own world: only there can its file picker be answered.
  return chrome.scripting.executeScript({ target: { tabId }, world: 'MAIN', func: fill, args: [post.text, jpeg, post.image] });
}

globalThis.chrome?.runtime?.onMessage.addListener((message, sender, reply) => {
  if (!sender.tab) return false;
  handle(message, sender.tab.id).catch((err) => console.warn(err.message)).finally(() => reply());
  return true;
});
