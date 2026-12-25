import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function whole(env, name, fallback) {
  const raw = env[name]?.trim();
  if (!raw) return fallback;
  if (!/^\d+$/.test(raw)) throw new Error(`${name} must be a whole number, got "${raw}"`);
  return Number(raw);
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
  const dry = env.DRY_RUN?.trim().toLowerCase();
  // The API posts for real, so it needs an explicit "false". In browser mode a person presses Post.
  const dryRun = mode === 'api' ? dry !== 'false' : Boolean(dry) && dry !== 'false';
  if (mode === 'api' && !dryRun && !Object.values(credentials).every(Boolean)) {
    throw new Error('DRY_RUN is false, but one of the four X_* credentials is empty');
  }
  return {
    mode,
    credentials,
    dryRun,
    hookSecret: env.HOOK_SECRET?.trim() ?? '',
    dailyCap: whole(env, 'DAILY_CAP', 15),
    maxTags: whole(env, 'MAX_TAGS', 3),
    maxImages: whole(env, 'MAX_IMAGES', 4),
    host: env.HOST?.trim() || '127.0.0.1',
    port: whole(env, 'PORT', 8787),
    imageHosts: (env.IMAGE_HOSTS ?? '').split(',').map((h) => h.trim().toLowerCase()).filter(Boolean),
    dataDir: path.resolve(ROOT, env.DATA_DIR?.trim() || 'data'),
    tags: loadTagRules(path.resolve(ROOT, env.TAGS_FILE?.trim() || 'tags.json')),
  };
}
