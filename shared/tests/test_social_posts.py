"""shared.social_posts writes the post x-poster's watcher writes.

``social_posts_golden.json`` holds real site items (and one made up for the tag rules)
with the posts ``x-poster/src/feeds.js`` made from them. If the wording changes there,
change it here too and write the file again."""
import json
import pathlib

import pytest

from shared import social_posts as P
from shared.x_text import LIMIT, weighted_len

SITE = "https://neuralstrike.co/"
GOLDEN = json.loads(pathlib.Path(__file__).with_name("social_posts_golden.json")
                    .read_text(encoding="utf-8"))


@pytest.mark.parametrize("item", GOLDEN, ids=lambda i: i["src"].get("slug") or i["src"]["page"])
def test_the_posts_match_the_watchers(item):
    s = item["src"]
    if item["kind"] == "idea":
        got = P.idea_posts(s["alt"], s["symbol"], SITE + s["page"], s["posted"], s["expiration"])
    else:
        got = P.blog_posts(s["title"], s["summary"], f"{SITE}blog/{s['slug']}/", s["tags"])
    assert got == {"x_text": item["x"], "meta_text": item["meta"]}
    assert weighted_len(got["x_text"]) <= LIMIT


def test_an_idea_with_no_expiry_still_has_a_post():
    got = P.idea_posts("Trade idea: SPY", "SPY", SITE, None, None)
    assert "#0DTE" not in got["x_text"] and got["x_text"].endswith(
        "$SPY #options #optionstrading #trading #neuralstrike")


def test_a_very_long_caption_is_cut_and_keeps_its_last_lines():
    got = P.blog_posts("T", "word " * 900, SITE, [])["meta_text"]
    assert len(got) <= P.META_LIMIT and f"…\n\nRead it {P.ON_PICTURE}\n\n#" in got


def test_an_entry_with_no_summary_or_tags():
    got = P.blog_posts("A title", None, SITE, None)
    assert got["x_text"] == f"A title\n\n{SITE}\n#stocks #investing #neuralstrike"


def test_a_meta_caption_never_holds_a_link():
    got = P.caption("See https://a.b/c now, or www.x.com. Amazon.com and C3.ai rose 1.5%. ", "W", ["#a"])
    assert got == "See now, or Amazon and C3 rose 1.5%.\n\nW\n\n#a #neuralstrike"
    assert "neuralstrike.co" not in P.report_posts("Stocks rose", SITE)["meta_text"]
    assert SITE in P.report_posts("Stocks rose", SITE)["x_text"]
