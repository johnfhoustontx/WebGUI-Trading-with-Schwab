import copy

import pytest

SOURCE = ("Chip stocks fell 4.74% on Tuesday. The S&P 500 lost 0.42% and the Nasdaq-100 1.33%. "
          "We see a 60% chance that chips lag again on Wednesday.")
PLAN = {
    "main_point": "Chips led the market down", "palette": "red", "topic": "Chips",
    "headline": "Chip stocks lead the fall",
    "hero": {"value": "-4.74%", "caption": "Chip stocks, Tuesday"},
    "verdict": "60%: chips lag again",
    "left": {"kind": "object", "name": "chip", "title": "Chips lost the most"},
    "right": {"kind": "bars", "title": "Tuesday's change", "bars": [
        {"label": "Chips", "value": "-4.74%"}, {"label": "Nasdaq-100", "value": "-1.33%"},
        {"label": "S&P 500", "value": "-0.42%"}]},
    "background": {"symbol": "SMH", "name": "Chip stocks", "period": "3 months"},
}


@pytest.fixture
def raw():
    return copy.deepcopy(PLAN)


@pytest.fixture
def bars():
    """Forty daily bars, the shape ``bars.fetch`` answers with."""
    rows = [[100 + i, 103 + i, 98 + i, 101 + i] for i in range(40)]
    return {"rows": rows, "label": "Oct 1 to Nov 20"}
