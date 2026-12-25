import { readFile, stat } from 'node:fs/promises';
import { invalid } from './errors.js';

export const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
const TIMEOUT_MS = 20_000;

/** Judged by the bytes, never by a file name or a Content-Type header. */
export function imageType(data) {
  if (data.subarray(0, 8).equals(Buffer.from('\x89PNG\r\n\x1a\n', 'latin1'))) return 'png';
  if (data.subarray(0, 3).equals(Buffer.from([0xff, 0xd8, 0xff]))) return 'jpeg';
  if (data.toString('latin1', 0, 4) === 'RIFF' && data.toString('latin1', 8, 12) === 'WEBP') return 'webp';
  return null;
}

async function download(raw, { imageHosts, fetch }) {
  let url;
  try { url = new URL(raw); } catch { throw invalid('image url is not a valid URL'); }
  // The allow-list stops a caller using this server to read private addresses.
  if (url.protocol !== 'https:' || url.port || !imageHosts.includes(url.hostname)) {
    throw invalid(`image url must be https on a host listed in IMAGE_HOSTS (got ${url.protocol}//${url.host})`);
  }
  let res;
  const chunks = [];
  let size = 0;
  try {
    // A redirect could leave the allow-list, so it is refused.
    res = await fetch(url, { redirect: 'error', signal: AbortSignal.timeout(TIMEOUT_MS) });
    if (res.ok) {
      for await (const chunk of res.body) {
        size += chunk.length;
        if (size > MAX_IMAGE_BYTES) break;
        chunks.push(chunk);
      }
    }
  } catch (err) {
    throw invalid(`image could not be downloaded from ${url.host} (${err.name})`);
  }
  if (!res.ok) throw invalid(`image could not be downloaded from ${url.host} (HTTP ${res.status})`);
  if (size > MAX_IMAGE_BYTES) throw invalid('image is over 5 MB');
  return Buffer.concat(chunks);
}

function decode(raw) {
  const b64 = raw.replace(/^data:[^,]*;base64,/, '').replace(/\s+/g, '');
  if (!b64 || !/^[A-Za-z0-9+/]+={0,2}$/.test(b64)) throw invalid('image base64 is not valid');
  return Buffer.from(b64, 'base64');
}

async function readLocal(file) {
  try {
    if ((await stat(file)).size > MAX_IMAGE_BYTES) throw invalid(`${file} is over 5 MB`);
    return await readFile(file);
  } catch (err) {
    if (err.code === 'invalid') throw err;
    throw invalid(`cannot read ${file} (${err.code})`);
  }
}

/** `path` is for the command line only: over HTTP it would let a caller read this disk. */
export async function loadImage(image, { imageHosts = [], fetch = globalThis.fetch, allowPaths = false } = {}) {
  let data;
  if (image.base64 !== undefined) data = decode(image.base64);
  else if (image.url !== undefined) data = await download(image.url, { imageHosts, fetch });
  else if (allowPaths) data = await readLocal(image.path);
  else throw invalid('image path is only accepted from the command line');
  if (data.length > MAX_IMAGE_BYTES) throw invalid('image is over 5 MB');
  if (!imageType(data)) throw invalid('image must be a PNG, JPEG or WEBP');
  return { data, alt: image.alt?.trim() || '' };
}
