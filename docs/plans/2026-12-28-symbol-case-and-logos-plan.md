# Symbol Snapshot: the nightly case and the logos (build plan)

**Spec:** [the Symbol Snapshot design](2026-12-27-symbol-snapshot-design.md),
sections *The nightly case*, *The tile grid* and *The board*. This plan builds
the two parts the first plan left out.

## The nightly case

| Piece | Where | What |
|---|---|---|
| Store | `services/trade_svc/symbol_profile_store.py` | a `cases` table (symbol, day, three bull lines, three bear lines, verdict, reason, the facts given). `get()` carries `case` without the facts. |
| Builder | `services/trade_svc/symbol_case.py` | `facts` (code-written sentences from the stored figures and the options read), `headlines` and `posts` (the PUBLIC news and X views only), `prompt`, `check`, `run`. |
| Claude | `services/pictures/ask.ask` | the subscription CLI with no tool and no paid fall back. Model tier from config (`sonnet`). One call per symbol. |
| Check | `symbol_case.check` | three lines a side, each inside its length, no link, the verdict one of three words, and every number in a line one of the numbers supplied. A refused answer is asked once more, then not stored: the board keeps the last good case with its date. |
| Schedule | `services/trade_svc/scheduler.py` `case_step` | trading days at `[case] at`, once a day (the store's `last_case_day`), on a thread of its own so the loop keeps ticking. |
| Views | `symbol_profile.publish` | `trade:symbol_profile:<SYM>` gains `case`; `trade:symbol_tiles` rows gain `verdict` (bull / bear only). |
| Board | `webgui/pages/snapshot_facts.py`, `snapshot_doc.py` | the lines, the check on the winning card, the reason under it, the other card dimmed; Mixed has no check and the reason on both. Each card carries the case's date and "A model's read, not advice". |
| Tiles | `webgui/pages/snapshot_tiles.py`, `symbol.py` | a check with the word Bull or Bear. |

Headlines and posts are text from outside: they go to Claude as quoted
material, Claude has no tool, the answer is shaped by a schema, and code checks
it. Only the public views are read, because the case is shown on the website.

## Logos

`services/pictures/logos.logo` already finds a company's logo (Wikidata, same
ticker, a public domain file). `trade_svc` asks it for each held stock after
the daily refresh, on the same background thread as the case, shrinks the
picture to `[logos] px` and publishes it as `cache:trade:symbol_logo:<SYM>`.
Tier 1 cannot import the pictures package and the public process may not read
another service's folder, so the picture travels through Redis and is served by
a plain route, `{base}/logo?symbol=`, beside the board's two. A tile and the
board's top bar show it; with none, they show the ticker's letters as before.

## Configuration (`config/symbol_snapshot.toml`, each in `config_schema.py`)

`[case]` enabled, at, model, kinds, retries, line_chars, reason_chars,
headlines, headline_hours, posts, timeout_sec. `[logos]` enabled, px.

## Review focus

1. A headline or post that tells the model what to do: the answer still passes
   only through `check`, and nothing but the three lines, the word and the
   reason is stored.
2. A number the code did not supply in a line: the answer is refused.
3. Claude not set up, or refused: no case is stored and nothing else fails.
4. A `?symbol=` on the logo route that is not a ticker: 404, no key read.
5. A symbol with no logo: letters, never a broken picture.
