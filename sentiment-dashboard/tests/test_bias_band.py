"""The Bias word the screens show (``bias_band``) and the bridge's words
(``signal_band``) are two ladders over ONE set of bands.

``bias_band`` took over the screens on 2026-11-30 with five words of its own.
``signal_band`` stays for the bridge file alone: ``regime_filter`` reads the
bridge's ``bias`` ("long" / "short") as a vote, and bridge fields are never
renamed. If the two ladders ever cut at different totals, the size on the
screen and the size in the bridge would disagree for the same score.
"""
import live_composite as lc


def _totals():
    return [x / 100 for x in range(0, 1001)]


def test_the_five_words_one_per_band():
    assert lc.bias_band(9.5) == ("1.25x", "Bullish")
    assert lc.bias_band(9.0) == ("1.25x", "Bullish")
    assert lc.bias_band(8.99) == ("1.10x", "Leans Bullish")
    assert lc.bias_band(7.0) == ("1.10x", "Leans Bullish")
    assert lc.bias_band(6.99) == ("1.00x", "Neutral")
    assert lc.bias_band(5.0) == ("1.00x", "Neutral")
    assert lc.bias_band(4.99) == ("0.85x", "Leans Bearish")
    assert lc.bias_band(3.0) == ("0.85x", "Leans Bearish")
    assert lc.bias_band(2.99) == ("0.70x", "Bearish")
    assert {lc.bias_band(t)[1] for t in _totals()} == {
        "Bullish", "Leans Bullish", "Neutral", "Leans Bearish", "Bearish"}


def test_both_ladders_cut_at_the_same_totals_and_set_the_same_size():
    pairs = set()
    for t in _totals():
        size, word = lc.bias_band(t)
        bridge_size, _bias, strength = lc.signal_band(t)
        assert size == bridge_size, t
        pairs.add((word, strength))
    # One Bias word per band of the bridge's five-band ladder, never two.
    assert pairs == {("Bullish", "Strong Bull"), ("Leans Bullish", "Bullish"),
                     ("Neutral", "Neutral"), ("Leans Bearish", "Bearish"),
                     ("Bearish", "Strong Bear")}


def test_the_bridge_keeps_the_words_regime_filter_votes_on():
    """``regime_filter._sentiment_vote`` tests ``bias == "long"`` / ``"short"``."""
    def bridge(total):
        snap = {"date": "2026-11-30",
                "composite": {"total_score": f"{total:.2f}",
                              "aggregate_confidence": 0.9}}
        return lc.build_bridge_payload(snap, [], [], "2026-11-30T21:00:00+00:00")
    assert bridge(9.5)["bias"] == "long"
    assert bridge(7.5)["bias"] == "long"
    assert bridge(6.0)["bias"] == "neutral"
    assert bridge(4.0)["bias"] == "cautious"
    assert bridge(1.0)["bias"] == "short"
    assert bridge(1.0)["contrarian_signal"] == "Strong Bear"


def test_the_live_snapshot_carries_the_screen_word(monkeypatch):
    """``compute_live`` writes ``composite.bias`` for the pills: the screen's
    word, not the bridge's."""
    import inspect
    src = inspect.getsource(lc.compute_live)
    assert "bias_band(composite)" in src
    assert "signal_band(composite)" not in src
