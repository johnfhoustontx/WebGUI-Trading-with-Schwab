# x-poster

Prepares posts for X with text, images and generated tags, from the command line or a
webhook. X's own compose window opens in Microsoft Edge with the post filled in, and
**you press Post**. Plain Node.js 22 or later, with no packages to install.

It is separate from the trading stack, which posts to X through
`shared/notify/x_post.py`. The two do not share a daily cap or a log.

## Set up (Windows)

1. Install Node.js 22 or later from [nodejs.org](https://nodejs.org).
2. Sign in to X in Microsoft Edge. To use another browser, set `X_BROWSER` in `.env`
   (see `.env.example`).
3. Open PowerShell in this folder and run:

   ```powershell
   node src/cli.js --text 'New npm release' --image C:\path\to\chart.png
   ```

4. In the window that opens, click in the post, press **Ctrl+V** to add the image, and
   press **Post**.

Use single quotes around the text: in double quotes PowerShell replaces `$AAPL`
with nothing.

Good to know:

- The post opens in a new Edge window. Edge is started if it is closed.
- X's compose link cannot carry an image, so the image goes on your clipboard. It
  replaces what was there, and a second post replaces the first one's image: finish
  one post before you prepare the next.
- If pasting fails, attach the files listed under `files` by hand. They are kept for a day.
- x-poster cannot see whether you pressed Post. Its log says `prepared`, and a prepared
  post counts toward `DAILY_CAP`.

## Open a post for everything the site publishes

The watcher looks at [neuralstrike.co](https://neuralstrike.co) once a minute. When a new
trade idea, market report or blog entry appears, it opens X's post window with the text
filled in and the card on your clipboard. You press Ctrl+V and **Post**.

```powershell
node src/watch.js --test report   # open the newest report now, to try it
node src/watch.js --install       # run in the background from now on, with no window
node src/watch.js --status        # is it running, and where is its log?
node src/watch.js --uninstall     # stop it, and stop starting it
```

`--install` makes a Windows scheduled task, "x-poster watcher", for your user. It starts
the watcher after you sign in and starts it again within two minutes if it ever stops.
Run `--install` again after updating these files or editing `.env`.

- It reads only public pages, so it needs no login, and the app need not be open.
- The first run only learns what is already on the site. It opens nothing old.
- Two new items open two minutes apart, because the clipboard holds one image. Finish
  one post before the next window opens.
- It replaces whatever is on your clipboard when a window opens.
- After the PC was off or asleep, ideas and reports older than 45 minutes and blog
  entries older than a day are skipped.
- The `WATCH_*` lines in `.env.example` change all of this, such as which kinds to open.

## Facebook and Instagram

For each new item the watcher also opens [Meta Business Suite](https://business.facebook.com)
with one post for both networks. The text **and the image** are filled in; you press
**Publish**. No Meta API or key is used.

Business Suite takes no text from a link and ignores a pasted image, so a small Edge
add-on (`edge-extension/`) fills the page in. Set it up once:

1. In Edge, sign in at business.facebook.com. Facebook and Instagram must both be
   ticked under **Post to**.
2. Open `edge://extensions`, turn on **Developer mode**, press **Load unpacked** and
   choose the `edge-extension` folder. Edge uses that folder from then on, so leave it there.
3. Try it: `node src/watch.js --test idea meta`

- A green note says the post is ready. A red one says what is missing. Without an image
  Business Suite publishes to Facebook only.
- An empty post with **no note at all** means the add-on is not loaded in this Edge profile. Load
  it, close the window and open the post again.
- The add-on works only on business.facebook.com, takes images only from neuralstrike.co,
  never writes over a draft, and has no code that presses Publish.
- It finds the page's parts by their English names. If Meta changes the page, the note
  turns red or does not appear, and the post can be made by hand.
- The caption holds no link, because Meta limits how many posts with links a Page may publish
  in a month. The add-on puts neuralstrike.co in a strip under the picture instead, on the
  picture for Meta only. Update the add-on together with the app: an older one adds no strip.
- The caption uses hashtags, never `$` tags, and at most five: Instagram's limit. `#neuralstrike`
  is always the last of them, as it is on every X post (`BRAND` in `src/tags.js`).
- The post window for X opens last and in front, because its image is on the clipboard.
- After an update of these files, press the reload arrow on the add-on's card.
- **Post to Meta** on the app's Social Cards page uses the same add-on. The wording there is
  `shared/social_posts.py`, a copy of `src/feeds.js`: change both together.
- `WATCH_NETWORKS=x` in `.env` turns this off.
- The app can also post to both through Meta's API (`shared/notify/meta_post.py`). Use one
  or the other, or everything is posted twice.

## An alert when the watcher is down

The Chief of Staff hub on the server reads the same public lists. The watcher checks in with
it once a minute. When something is published and no check-in follows within five
minutes, the hub adds a follow-up due at once: it rings on the phone and shows as a card
on the PC. While the watcher stays down, further items are gathered into one alert an
hour. The watcher also reports an item it could not open five times.

1. On the server, add the check to the hub, restart it and make a token:

   ```bash
   python3 x-poster/cos-hub/install.py ~/cos-hub && systemctl --user restart cos-hub
   cd ~/cos-hub && .venv/bin/python -m cos_hub --config ~/cos-hub add-device x-poster --role phone
   ```

2. Put the token in `.env` on the PC as `COS_TOKEN=...`, and run
   `node src/watch.js --install` again.
3. Run `install.py` on the Chief of Staff repository too, or its next deploy to the
   server takes the check out again.

The hub also sends the phone a notification for each new blog entry, from the moment it is
installed. It already did so for trade ideas and market reports.

Watcher-down alerts start with the first check-in. `--uninstall` stops them; closing the PC does not.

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

`data/posts.jsonl` holds every post prepared or sent to X, and `data/meta/posts.jsonl` those for Facebook and Instagram. The daily cap and the
`idempotencyKey` check read it, so keep it.

Run the tests with `npm test`. They use stand-ins for X and the browser.
