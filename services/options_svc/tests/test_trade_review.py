"""The Review button's Claude review: code-written facts, one forced answer,
and a check that every figure Claude writes is one the app gave it."""
import datetime as _dt
from types import SimpleNamespace

import pytest

from services.options_svc import trade_review as tr

TODAY = _dt.date(2026, 12, 2)
SPEC = {"symbol": "NVDA", "strategy": "PCS", "short_strike": 170.0,
        "long_strike": 165.0, "expiration": "2026-12-18", "quantity": 2,
        "entry_credit": 1.00,
        "title": "NVDA Put Credit Spread 170.00 / 165.00 · 2026-12-18",
        "verdict": "On track", "verdict_detail": "Now 0.30.\nTarget 0.50."}
ADV = {"symbol": "NVDA", "strategy": "PCS", "state": "ok",
       "mark": {"underlying": 186.2, "current_value": 0.30, "unrealized_pnl": 140.0},
       "hold": {"worst": -860.0, "best": 200.0, "chance_profit": 0.83},
       "candidates": [
           {"action": "close", "label": "Close now and keep the gain",
            "net_cash": -62.6, "new_max_loss": 0.0,
            "outcome": {"locked": 137.4}, "rationale": ["Banks it."]},
           {"action": "roll_out", "label": "Roll out 30 days", "net_cash": 41.2,
            "new_max_loss": 718.8, "rationale": [], "warnings": ["Longer."]}]}
GAIN = [{"action": "roll_in", "label": "Roll up 1 width for more credit",
         "net_cash": 77.4, "new_max_loss": 720.0, "rationale": ["Sells 175.00/170.00."]}]
DOSSIER = {"spot": 186.2, "flip": 180.0, "put_wall": 175.0, "call_wall": 195.0,
           "net_gex": 1.2e9, "current_iv": 44.3, "iv_rank": 38.0, "hv_current": 40.1,
           "earnings_status": "none_scheduled", "earnings_date": None}
SETTINGS = {"model": "claude-sonnet-5", "max_picks": 2}


class _Client:
    def __init__(self, answer=None, error=None, stop="tool_use"):
        self.answer, self.error, self.stop, self.sent = answer, error, stop, []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.sent.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(stop_reason=self.stop, content=[
            SimpleNamespace(type="tool_use", name=tr.TOOL_NAME, input=self.answer)])


def _review(client, adv=ADV, gains=GAIN):
    return tr.review(SPEC, adv, gains, DOSSIER, ["Nvidia wins a contract"], "bullish",
                     client=client, settings=SETTINGS, request_id="r1",
                     today=TODAY, at="2026-12-02T10:00:00")


def test_the_facts_are_code_written_sentences_with_each_move_named():
    lines = tr.facts(SPEC, ADV, tr.menu(ADV, GAIN), DOSSIER, ["Nvidia wins"], "bullish", TODAY)
    assert lines[0] == ("The trade: NVDA Put Credit Spread 170.00 / 165.00 · 2026-12-18, "
                        "2 contracts, 16 days to expiry.")
    assert "Opened for a credit of 1.00 a share." in lines
    assert "It costs 0.30 a share to close now." in lines
    assert "Open profit 140.00 dollars, before the commission to close." in lines
    assert "Progress: On track. Now 0.30. Target 0.50." in lines
    assert not any("market is closed" in f for f in lines)    # open by default
    assert ("Dealer positioning: gamma flip 180.00, put wall 175.00, call wall 195.00, "
            "net dealer gamma positive.") in lines
    assert ("Volatility: implied volatility 44.3 percent, volatility rank 38 of 100, "
            "realized volatility 40.1 percent.") in lines
    assert "No earnings report is scheduled." in lines
    assert "Market regime: bullish." in lines
    assert "Headline: Nvidia wins" in lines
    assert lines[-3].startswith("M1: Roll up 1 width for more credit. Cash in 77.40")
    assert lines[-2].startswith("M2: Close now and keep the gain. Cash out 62.60")
    assert "Whole trade after it: locks in 137.40." in lines[-2]
    assert "Caution: Longer." in lines[-1]


def test_numbers_are_compared_without_commas_or_trailing_zeros():
    assert tr.numbers_in("$1,250.00, 42% and 0.50; M3 is a move") == {"1250", "42", "0.5"}


def test_a_figure_the_facts_hold_passes_and_one_they_do_not_is_named():
    facts = ["Open profit 140.00 dollars.", "M1: Roll up."]
    ok, bad = tr.check({"read": "Up 140 so far.", "watch": "The flip.",
                        "picks": [{"move": "m1", "why": "More credit."}]}, facts, ["M1"], 3)
    assert bad == [] and ok["picks"] == [{"move": "M1", "why": "More credit."}]
    _ok, bad = tr.check({"read": "Sell it at 2.35.", "watch": "", "picks": []},
                        facts, ["M1"], 3)
    assert bad == ["2.35"]


def test_unknown_and_repeated_picks_are_dropped_and_capped():
    reply = {"read": "r", "watch": "w", "picks": [
        {"move": "M9", "why": "x"}, {"move": "M2", "why": "a"},
        {"move": "M2", "why": "again"}, {"move": "M1", "why": ""},
        {"move": "M3", "why": "c"}, {"move": "M1", "why": "d"}]}
    cleaned, _bad = tr.check(reply, [], ["M1", "M2", "M3"], 2)
    assert [p["move"] for p in cleaned["picks"]] == ["M2", "M3"]


def test_a_review_that_passes_is_ok_and_names_its_moves():
    client = _Client({"read": "On track with 140.00 banked in the mark.",
                      "watch": "The put wall at 175.00.",
                      "picks": [{"move": "M1", "why": "Collects more above the wall."},
                                {"move": "M2", "why": "Banks it."}]})
    got = _review(client)
    assert got["ok"] is True and got["note"] is None
    assert [p["move"] for p in got["picks"]] == ["M1", "M2"]
    assert [m["id"] for m in got["moves"]] == ["M1", "M2", "M3"]
    assert got["request_id"] == "r1" and got["symbol"] == "NVDA"
    sent = client.sent[0]
    assert sent["model"] == "claude-sonnet-5"
    assert sent["tool_choice"] == {"type": "tool", "name": "submit_review"}
    assert "M1: Roll up 1 width" in sent["messages"][0]["content"]


def test_a_reply_with_a_figure_of_its_own_is_withheld():
    got = _review(_Client({"read": "Roll to the 172.50 strike.", "watch": "x",
                           "picks": [{"move": "M1", "why": "y"}]}))
    assert got["ok"] is False and got["picks"] == [] and got["read"] == ""
    assert "172.5" in got["note"] and got["moves"]


def test_no_client_or_a_failed_call_still_shows_the_moves():
    got = _review(None)
    assert (got["ok"], got["note"]) == (False, tr.NOTE_NO_CLAUDE)
    assert len(got["moves"]) == 3
    got = _review(_Client(error=RuntimeError("overloaded")))
    assert got["ok"] is False and "overloaded" in got["note"]
    got = _review(_Client({"read": "x"}, stop="max_tokens"))
    assert got["ok"] is False and "cut off" in got["note"]


def test_an_engine_error_with_no_moves_is_the_engines_sentence():
    got = _review(_Client({}), adv={"error": "no chain for NVDA"}, gains=[])
    assert (got["ok"], got["note"], got["moves"]) == (False, "no chain for NVDA", [])


def test_headlines_are_the_symbols_newest_within_the_window():
    now = _dt.datetime(2026, 12, 2, 10, tzinfo=_dt.timezone.utc)
    feed = {"items": [
        {"title": "Old NVDA story", "tickers": ["NVDA"], "published_at": "2026-11-20T10:00:00+00:00"},
        {"title": "AMD story", "tickers": ["AMD"], "published_at": "2026-12-02T09:00:00+00:00"},
        {"title": "NVDA first", "tickers": ["NVDA"], "published_at": "2026-12-01T09:00:00+00:00"},
        {"title": "NVDA newest", "tickers": ["NVDA", "AMD"], "published_at": "2026-12-02T08:00:00+00:00"},
        {"title": "NVDA no time", "tickers": ["NVDA"], "published_at": None}]}
    assert tr.headlines_for(feed, "nvda", 3, 5, now) == ["NVDA newest", "NVDA first"]
    assert tr.headlines_for(feed, "NVDA", 3, 1, now) == ["NVDA newest"]
    assert tr.headlines_for(feed, "NVDA", 3, 0, now) == []
    assert tr.headlines_for(None, "NVDA", 3, 5, now) == []


# ── what the first live review (NVDA, 2026-12-02 07:30 CT) showed ────────────

def test_a_closed_market_is_a_fact_and_a_note_on_the_answer():
    # It ran an hour before the open and said "close now" on yesterday's marks.
    lines = tr.facts(SPEC, ADV, [], DOSSIER, [], None, TODAY, market_open=False)
    assert lines[1] == tr.FACT_CLOSED
    assert "next open" in tr.FACT_CLOSED and "last close" in tr.FACT_CLOSED
    assert not tr.numbers_in(tr.FACT_CLOSED)             # it adds no figure
    client = _Client({"read": "Working.", "watch": "The wall.", "picks": []})
    out = tr.review(SPEC, ADV, GAIN, DOSSIER, [], None, client=client,
                    settings=SETTINGS, request_id="r1", today=TODAY, at="x",
                    market_open=False)
    assert out["ok"] is True and out["session_note"] == tr.NOTE_CLOSED
    assert tr.FACT_CLOSED in client.sent[0]["messages"][0]["content"]
    assert _review(_Client({"read": "x", "watch": "y", "picks": []}))["session_note"] is None


def test_the_prompt_says_a_close_names_its_own_figure_and_the_market_hours():
    assert "the move's own figure" in tr.SYSTEM
    assert "next open" in tr.SYSTEM


@pytest.mark.parametrize("status", ["none_scheduled", "upcoming"])
def test_the_holdings_earnings_line_gives_way_to_the_dossiers(status):
    # The Holdings line said "Earnings date not known." while the dossier said
    # none was scheduled: Claude was given both.
    spec = dict(SPEC, verdict_detail="Now 6.00 to sell.\nEarnings date not known.")
    dos = dict(DOSSIER, earnings_status=status, earnings_date="2027-02-25")
    lines = tr.facts(spec, ADV, [], dos, [], None, TODAY)
    assert "Progress: On track. Now 6.00 to sell." in lines
    assert not any("not known" in f for f in lines)


def test_the_holdings_earnings_line_stays_when_the_dossier_has_none():
    spec = dict(SPEC, verdict_detail="Now 6.00 to sell.\nEarnings date not known.")
    lines = tr.facts(spec, ADV, [], {}, [], None, TODAY)
    assert "Progress: On track. Now 6.00 to sell. Earnings date not known." in lines


@pytest.mark.parametrize("entry,expected", [(1.00, "It costs 0.30 a share to close now."),
                                            (-2.00, "It is worth 0.30 a share now.")])
def test_a_debit_trade_reads_as_worth_not_cost(entry, expected):
    lines = tr.facts(dict(SPEC, entry_credit=entry), ADV, [], {}, [], None, TODAY)
    assert expected in lines
