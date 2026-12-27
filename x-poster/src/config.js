import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { BROWSERS } from './browser.js';
import { KINDS } from './feeds.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function whole(env, name, fallback) {
  const raw = env[name]?.trim();
  if (!raw) return fallback;
  if (!/^\d+$/.test(raw)) throw new Error(`${name} must be a whole number, got "${raw}"`);
  return Number(raw);
}

function choices(env, name, allowed) {
  const picked = (env[name]?.trim() || allowed.join(',')).split(',').map((k) => k.trim().toLowerCase()).filter(Boolean);
  const unknown = picked.find((k) => !allowed.includes(k));
  if (unknown) throw new Error(`${name} takes ${allowed.join(', ')}; got "${unknown}"`);
  return picked;
}

export function loadTagRules(file) {
  if (!existsSync(file)) return { rules: [], defaults: [] };
  let parsed;
  try {
    parsed = JSON.parse(readFileSync(file, 'utf8'));
  } catch (err) {
    throw new Error(`${file} is not valid JSON: ${err.message}`);
  }
  const strings = (v) => Array.isArray(v) && v.every((s) => typeof s === 'string');
  const { rules = [], defaults = [] } = parsed ?? {};
  if (!Array.isArray(rules) || !rules.every((r) => strings(r?.match) && strings(r?.tags)) || !strings(defaults)) {
    throw new Error(`${file}: expected {"rules": [{"match": [..], "tags": [..]}], "defaults": [..]}`);
  }
  return { rules, defaults };
}

/** Where the watcher opens a post for each new item. Meta is Facebook and Instagram together. */
export const NETWORKS = ['x', 'meta'];

function watchSettings(env) {
  const site = env.WATCH_SITE?.trim() || 'https://neuralstrike.co';
  if (!URL.canParse(site) || new URL(site).protocol !== 'https:') throw new Error(`WATCH_SITE must be an https address, got "${site}"`);
  const kinds = choices(env, 'WATCH_KINDS', KINDS);
  const networks = choices(env, 'WATCH_NETWORKS', NETWORKS);
  return {
    site,
    kinds,
    networks,
    everySec: Math.max(15, whole(env, 'WATCH_EVERY_SEC', 60)),
    gapSec: whole(env, 'WATCH_GAP_SEC', 120),
    maxAgeMin: whole(env, 'WATCH_MAX_AGE_MIN', 45),
    blogMaxAgeMin: whole(env, 'WATCH_BLOG_MAX_AGE_MIN', 1440),
  };
}

function cosSettings(env) {
  const url = env.COS_URL?.trim() || 'https://cos.neuralstrike.co';
  // The token travels with every check-in, so never over plain http.
  if (!URL.canParse(url) || new URL(url).protocol !== 'https:') throw new Error(`COS_URL must be an https address, got "${url}"`);
  return { url, token: env.COS_TOKEN?.trim() ?? '' };
}

/** Reads .env (real environment variables win), then validates. A bad value stops the start. */
export function loadConfig(env = process.env) {
  if (env === process.env) {
    const file = path.join(ROOT, '.env');
    if (existsSync(file)) process.loadEnvFile(file);
  }
  const credentials = {
    apiKey: env.X_API_KEY?.trim() ?? '',
    apiSecret: env.X_API_SECRET?.trim() ?? '',
    accessToken: env.X_ACCESS_TOKEN?.trim() ?? '',
    accessSecret: env.X_ACCESS_SECRET?.trim() ?? '',
  };
  const mode = env.MODE?.trim().toLowerCase() || 'browser';
  if (!['browser', 'api'].includes(mode)) throw new Error(`MODE must be browser or api, got "${env.MODE}"`);
  const browser = env.X_BROWSER?.trim().toLowerCase() || 'edge';
  if (!Object.hasOwn(BROWSERS, browser)) throw new Error(`X_BROWSER must be ${Object.keys(BROWSERS).join(', ')}, got "${env.X_BROWSER}"`);
  const dry = env.DRY_RUN?.trim().toLowerCase();
  // The API posts for real, so it needs an explicit "false". In browser mode a person presses Post.
  const dryRun = mode === 'api' ? dry !== 'false' : Boolean(dry) && dry !== 'false';
  if (mode === 'api' && !dryRun && !Object.values(credentials).every(Boolean)) {
    throw new Error('DRY_RUN is false, but one of the four X_* credentials is empty');
  }
  return {
    mode,
    browser,
    credentials,
    dryRun,
    hookSecret: env.HOOK_SECRET?.trim() ?? '',
    dailyCap: whole(env, 'DAILY_CAP', mode === 'browser' ? 40 : 15),
    maxTags: whole(env, 'MAX_TAGS', 3),
    maxImages: whole(env, 'MAX_IMAGES', 4),
    host: env.HOST?.trim() || '127.0.0.1',
    port: whole(env, 'PORT', 8787),
    imageHosts: (env.IMAGE_HOSTS ?? '').split(',').map((h) => h.trim().toLowerCase()).filter(Boolean),
    dataDir: path.resolve(ROOT, env.DATA_DIR?.trim() || 'data'),
    watch: watchSettings(env),
    cos: cosSettings(env),
    tags: loadTagRules(path.resolve(ROOT, env.TAGS_FILE?.trim() || 'tags.json')),
  };
}
