# Trade idea risk cap — plan

**Spec:** [the design](2026-12-15-trade-idea-risk-cap-design.md).

## Review focus

- An idea with `max_loss` exactly at the cap posts (≤, not <).
- A cap of 0 (or a bad config value read as default) never blocks everything.
- The same-stock swap must not pick a trade already posted today.
- `hourly_next_key` must predict the capped pick, or the shadow skips the wrong trade.

## Tasks

1. **Picker** — `services/options_svc/trade_idea.py`:
   `DEFAULT_MAX_RISK = 1500.0`; `within_risk(idea, max_risk) -> bool`;
   `pick_within_risk(ideas, posted=None, *, grades, max_risk) -> (idea | None, passed_over | None)`.
   Tests in `tests/test_trade_idea.py`: same-stock swap, other-stock fallback,
   nothing under cap, cap off, at-cap posts, posted-today not swapped in.
2. **Setting** — `config/notify.toml [trade_idea] max_risk`,
   `switches.trade_idea_settings()`, `webgui/config_schema.py` field; test in
   `shared/notify/tests`.
3. **Wiring** — `handlers.run_trade_idea` (reason + `swapped_from`),
   `idea_shadow.decide` / `hourly_next_key` (`max_risk=` keyword), tests in the
   existing handler / shadow test files.
4. **Docs** — `webgui/page_help.py` / User Guide / Technical Reference where they
   describe the trade idea's selection; CHANGELOG entry.
