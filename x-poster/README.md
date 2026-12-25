# x-poster

Prepares posts for X with text, images and generated tags, from the command line or a
webhook. X's own compose window opens in your browser with the post filled in, and
**you press Post**. Plain Node.js 22 or later, with no packages to install.

It is separate from the trading stack, which posts to X through
`shared/notify/x_post.py`. The two do not share a daily cap or a log.

## Set up (Windows)

1. Install Node.js 22 or later from [nodejs.org](https://nodejs.org).
2. Sign in to X in your default browser.
3. Open PowerShell in this folder and run:

   ```powershell
   node src/cli.js --text 'New npm release' --image C:\path\to\chart.png
   ```

4. In the window that opens, click in the post, press **Ctrl+V** to add the image, and
   press **Post**.

Use single quotes around the text: in double quotes PowerShell replaces `$AAPL`
with nothing.

Good to know:

- X's compose link cannot carry an image, so the image goes on your clipboard. It
  replaces what was there, and a second post replaces the first one's image: finish
  one post before you prepare the next.
- If pasting fails, attach the files listed under `files` by hand. They are kept for a day.
- x-poster cannot see whether you pressed Post. Its log says `prepared`, and a prepared
  post counts toward `DAILY_CAP`.

## The webhook

1. Copy `.env.example` to `.env` and set `HOOK_SECRET`.
2. Start it with `npm start`. It listens on `http://127.0.0.1:8787/hook`, for programs
   on the same PC. Start it from your own desktop, not as a Windows service: a service
   has no desktop to open a browser on.

```powershell
$body = '{"text": "We now support Claude Code", "tags": ["release"], "idempotencyKey": "release-42"}'
Invoke-RestMethod http://127.0.0.1:8787/hook -Method Post -Headers @{ Authorization = 'Bearer YOUR_HOOK_SECRET' } -Body $body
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
| 202 | The compose window is open; `next` lists what is left for you | |
| 201 | Posted (API mode); `url` is the post | |
| 200 | A dry run, or this key was already used | |
| 400, 401, 413 | The request is wrong; `message` says why | After fixing it |
| 429 | Your daily cap, or X's rate limit (`retryAt`) | Later |
| 502 | X refused it or could not be reached; nothing was posted | Yes |
| 500 `browser_failed` | The window did not open | Yes |
| 501 | Not running on Windows | No |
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

## Posting through the API instead

`MODE=api` posts without you, using the four `X_*` keys in `.env`. It stays a dry run
until `DRY_RUN=false`. It signs in with OAuth 1.0a, which X has turned off for new apps
and ends for all apps on March 31, 2027, so it works only with an app you already have.
From X's documentation in December 2026:

- A post costs $0.015, or **$0.20 if it contains a link**. Alt text costs $0.005 an
  image. Every answer has `hasUrl`, so you can check first.
  ([pricing](https://docs.x.com/x-api/getting-started/pricing))
- A self-serve app may use one cashtag (`$TICKER`) per post; x-poster refuses text with two.
  ([source](https://docs.x.com/x-api/posts/manage-tweets/integrate))
- Not supported: video, GIFs, threads, polls and scheduling.

## Records

`data/posts.jsonl` holds every post prepared or sent to X. The daily cap and the
`idempotencyKey` check read it, so keep it.

Run the tests with `npm test`. They use stand-ins for X and the browser.
