#!/usr/bin/env node
import { text as readAll } from 'node:stream/consumers';
import { parseArgs } from 'node:util';
import { Browser } from './browser.js';
import { loadConfig } from './config.js';
import { PostError } from './errors.js';
import { Poster } from './poster.js';
import { Store } from './store.js';
import { XClient } from './xClient.js';

const USAGE = `Usage:
  x-poster --text "..." [--image file.png --alt "..."]... [--tag "#Tag"]...
  x-poster --stdin < request.json      the same JSON the webhook takes

  --no-auto-tags   only use the tags given with --tag
  --ai             label the images as made with AI
  --key <id>       never post twice for the same id
  --dry-run        show what would be posted
`;

try {
  const { values: v } = parseArgs({
    options: {
      text: { type: 'string' },
      image: { type: 'string', multiple: true, default: [] },
      alt: { type: 'string', multiple: true, default: [] },
      tag: { type: 'string', multiple: true, default: [] },
      key: { type: 'string' },
      stdin: { type: 'boolean' },
      'no-auto-tags': { type: 'boolean' },
      ai: { type: 'boolean' },
      'dry-run': { type: 'boolean' },
      help: { type: 'boolean', short: 'h' },
    },
  });
  if (v.help || (!v.stdin && v.text === undefined && !v.image.length)) {
    process.stdout.write(USAGE);
    process.exit(v.help ? 0 : 2);
  }
  if (v.alt.length > v.image.length) throw new Error('there are more --alt than --image');
  const request = v.stdin ? JSON.parse(await readAll(process.stdin)) : {
    text: v.text ?? '',
    // The first --alt describes the first --image, and so on.
    images: v.image.map((path, i) => ({ path, ...(v.alt[i] && { alt: v.alt[i] }) })),
    tags: v.tag,
    autoTags: !v['no-auto-tags'],
    madeWithAi: Boolean(v.ai),
    ...(v.key && { idempotencyKey: v.key }),
  };
  if (v['dry-run']) request.dryRun = true;
  const config = loadConfig();
  const poster = new Poster({ config, client: new XClient(config.credentials), browser: new Browser(config.dataDir, { browser: config.browser }), store: new Store(config.dataDir) });
  console.log(JSON.stringify(await poster.post(request, { allowPaths: true }), null, 2));
} catch (err) {
  console.error(err instanceof PostError ? `${err.code}: ${err.message}` : err.message);
  process.exit(1);
}
