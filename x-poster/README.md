# x-poster

Posts text, images and generated tags to X, from a webhook or the command line.
Plain Node.js 22 or later, with no packages to install.

It is separate from the trading stack, which posts to X through
`shared/notify/x_post.py`. The two do not share a daily cap or a log.

## Set up

1. In the [X developer portal](https://developer.x.com), create an app. Set its
   permission to **Read and write** first, then generate the access token and
   secret. A token made before the change stays read-only.
2. Copy `.env.example` to `.env`, and fill in the four `X_*` values and `HOOK_SECRET`.
3. Start it with `npm start`. It listens on `http://127.0.0.1:8787/hook`.
4. Send some test posts. When the answers look right, set `DRY_RUN=false` and restart.

To take calls from another machine, put it behind an HTTPS proxy such as Caddy
rather than changing `HOST`: the secret travels with every request.

## Post from the webhook

```bash
curl http://127.0.0.1:8787/hook \
  -H "Authorization: Bearer $HOOK_SECRET" \
  -d '{"text": "We now support Claude Code", "tags": ["release"], "idempotencyKey": "release-42"}'
```

| Field | Meaning |
|---|---|
| `text` | Up to 280 characters by X's count. Longer text is refused, never cut |
| `images` | Up to `MAX_IMAGES` of `{"base64": "..."}` or `{"url": "https://..."}`, each with an optional `alt`. PNG, JPEG or WEBP, up to 5 MB |
| `tags` | Tags you want, placed before the generated ones |
| `autoTags` | `false` turns generated tags off |
| `madeWithAi` | `true` shows X's label for AI-made media |
| `idempotencyKey` | Your id for this post. The same id is never posted twice |
| `dryRun` | `true` shows the result without posting |

An image `url` works only for hosts listed in `IMAGE_HOSTS`, so a caller cannot use
this server to reach private addresses.

| Status | Meaning | Send it again? |
|---|---|---|
| 201 | Posted; `url` is the post | |
| 200 | A dry run, or this key was already posted | |
| 400, 401, 413 | The request is wrong; `message` says why | After fixing it |
| 429 | Your daily cap, or X's rate limit (`retryAt`) | Later |
| 502 | X refused it or could not be reached; nothing was posted | Yes |
| 503 | Another post is still being sent | Yes |
| 504, 409 | X never confirmed. **The post may be live** | Only after checking the account, with a new key |

## Post from the command line

```bash
node src/cli.js --text "New npm release" --image chart.png --alt "Downloads by week" --tag release
```

`--stdin` reads the webhook's JSON instead, so any script can pipe a post in. The
exit code is 0 on success.

## How tags are chosen

At most `MAX_TAGS`, in this order:

1. Tags the caller sent.
2. Rules in `tags.json`: when the text has a `match` phrase, its `tags` are used.
3. Names, acronyms and repeated words found in the text ("Claude Code" gives `#ClaudeCode`).
4. The `defaults` in `tags.json`.

Tags already in the text are skipped, and the last ones are dropped if the post would
run over 280. Restart after editing `tags.json`.

## Limits and cost

From X's documentation in December 2026:

- A post costs $0.015, or **$0.20 if it contains a link**. Alt text costs $0.005 an
  image. Every answer has `hasUrl`, so you can check first.
  ([pricing](https://docs.x.com/x-api/getting-started/pricing))
- A self-serve app may use one cashtag (`$TICKER`) per post; x-poster refuses text with two.
  ([source](https://docs.x.com/x-api/posts/manage-tweets/integrate))
- Not supported: video, GIFs, threads, polls and scheduling.

## Records

`data/posts.jsonl` holds every attempt sent to X. The daily cap and the
`idempotencyKey` check read it, so keep it.

Run the tests with `npm test`. They use a stand-in for X and never contact it.
