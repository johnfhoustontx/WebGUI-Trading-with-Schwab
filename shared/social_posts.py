"""The X post and the Facebook / Instagram caption for a social card.

The same posts ``x-poster`` opens by itself for a new item (``x-poster/src/feeds.js``
and ``tags.js``), so a card's buttons and the watcher prepare one wording. The two
are kept in step by ``shared/tests/test_social_posts.py``, whose expected posts were
written by the Node.js code.

Tier 2 only: ``blog_svc`` and ``options_svc`` put the finished texts on each card row,
and the page just opens them. Pure text in, text out.
"""
import datetime as _dt
import re

from shared.x_text import BRAND, LIMIT, branded, weighted_len

X_TAGS = 4
# Instagram's limits. Facebook's are far higher, and both get the same text.
META_LIMIT = 2200
META_TAGS = 5

_CASHTAG = re.compile(r"\$([A-Za-z]{1,6}(?:[._][A-Za-z]{1,2})?)")
_LINK = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_DOMAIN = re.compile(r"\b([a-z0-9-]+)\.(?:com|co|net|org|io|ai)\b(?:/\S*)?", re.IGNORECASE | re.ASCII)
ON_PICTURE = "on our website. The address is on the picture."
# Words that never make a useful tag, whatever their case.
_STOP = frozenset("""a about after again all also am an and any are as at be because been
before being below between both but by can could day days did do does doing down during each
every few first for from get gets getting go going got had has have having he her here hers
him his how i if in into is it its just last like made make many may me more most much my new
next no nor not now of off on once one only or other our out over own people read really same
see she should since so some still such than that the their them then there these they thing
things this those through time to today together tomorrow too two under until up us use used
using very via want was way we week well were what when where which while who why will with
would year yesterday yet you your monday tuesday wednesday thursday friday saturday
sunday""".split())


def _tag(raw):
    """``open source`` -> ``#OpenSource``, ``$spy`` -> ``$SPY``, unusable -> None."""
    s = str(raw or "").strip()
    if s.startswith("$"):
        found = _CASHTAG.fullmatch(s)
        return f"${found.group(1).upper()}" if found else None
    words = [w for w in re.split(r"[\s-]+", s.lstrip("#")) if w]
    joined = "".join(w[0].upper() + w[1:] for w in words) if len(words) > 1 else "".join(words)
    # X does not link a tag that is only digits.
    ok = re.fullmatch(r"\w+", joined) and re.search(r"[^\W\d_]", joined)
    return f"#{joined}" if ok else None


def names_in(text):
    """Tags for the names and acronyms in ``text``, best first. A capital that only
    starts a sentence is not evidence of a name; a word the text repeats ranks higher."""
    prose = re.sub(r"[@#$]\w+", " . ", _LINK.sub(" . ", str(text or "")))
    scores, counts = {}, {}

    def add(words, score):
        tag = _tag(" ".join(words))
        if tag:
            entry = scores.setdefault(tag.lower(), [tag, 0])
            entry[1] += score

    for sentence in re.split(r"[.!?:;]+(?=\s|$)|\n+", prose):
        # In a shouted sentence a capital says nothing about names.
        shouted = not any(c.islower() for c in sentence) and len(sentence.split()) > 2
        # Punctuation inside a sentence ends a name: "Paris, London" is two.
        for clause in re.split(r"[,()\"“”—–/]+", sentence):
            run = []
            for word in re.findall(r"[^\W_][\w'’-]*", clause) + [None]:
                if word is not None:
                    usable = (len(word) > 1 and word.lower() not in _STOP
                              and not re.search(r"['’]", word) and any(c.isalpha() for c in word))
                    if usable and len(word) > 3:
                        counts[word.lower()] = counts.get(word.lower(), 0) + 1
                    starts = sentence.lstrip().startswith(word) and not run
                    acronym = word.isalnum() and sum(c.isupper() for c in word) > 1
                    if usable and not shouted and (acronym or (word[0].isupper() and not starts)):
                        run.append(word)
                        continue
                if len(run) in (2, 3):
                    add(run, 5)
                elif len(run) == 1:
                    add(run, 3)
                run = []
    for word, n in counts.items():
        if n > 1:
            add([word], n)
    ranked = sorted(scores.values(), key=lambda e: -e[1])
    return [tag for tag, _ in ranked if tag[1].isupper()]


def _tags(raw, limit):
    """Usable tags in order, no repeats, one cashtag at most, ``limit`` of them."""
    out, cash = {}, False
    for tag in filter(None, map(_tag, raw)):
        if tag.lower() in out or (cash and tag.startswith("$")):
            continue
        cash = cash or tag.startswith("$")
        out[tag.lower()] = tag
    return list(out.values())[:limit]


def fit(body, link, tags):
    """Body, link and tags for X, ``BRAND`` always among them. The other tags go first
    to make room, then whole words."""
    def join(b, t):
        return f"{b}\n\n" + "\n".join(p for p in (link, " ".join(t)) if p)

    kept = branded(tags)
    while len(kept) > 1 and weighted_len(join(body, kept)) > LIMIT:
        kept.pop(-2)
    if weighted_len(join(body, kept)) <= LIMIT:
        return join(body, kept)
    words = body.split(" ")
    while len(words) > 1 and weighted_len(join(" ".join(words) + "…", kept)) > LIMIT:
        words.pop()
    return join(" ".join(words) + "…", kept)


def _no_links(text):
    """Meta limits a Page's posts with links, and turns a bare ``name.com`` into one too."""
    return re.sub(r" {2,}", " ", _DOMAIN.sub(r"\1", _LINK.sub("", text))).strip()


def caption(body, where, tags):
    """The Facebook and Instagram caption. It never holds a link: the Edge add-on puts
    the site's address on the picture. Neither network has cashtags, so $SPY becomes #SPY."""
    body = _no_links(body)
    own = {BRAND: None}
    for tag in tags:
        tag = re.sub(r"[^#\w]", "", re.sub(r"^\$", "#", tag))
        own.setdefault(tag.lower(), tag)
    tail = f"\n\n{where}\n\n{' '.join([*list(own.values())[1:META_TAGS], BRAND])}"
    room = META_LIMIT - len(tail)
    return (body if len(body) <= room else body[:room - 1].rstrip() + "…") + tail


def idea_posts(text, symbol, link, posted, expiration):
    """``{"x_text", "meta_text"}`` for one trade idea; ``text`` is its caption line."""
    cash = f"${str(symbol or '').lstrip('$')}"
    try:
        days = (_dt.date.fromisoformat(str(expiration)[:10])
                - _dt.date.fromisoformat(str(posted)[:10])).days
    except ValueError:
        days = None
    tags = [cash, *(["#0DTE"] if days is not None and days <= 1 else []),
            "#options", "#optionstrading", "#trading"]
    return {"x_text": fit(text, link, tags[:X_TAGS]),
            "meta_text": caption(text, f"Full trade {ON_PICTURE}",
                                 [cash, "#optionstrading", "#stockmarket", "#trading", "#options"])}


def blog_posts(title, summary, link, tags):
    """``{"x_text", "meta_text"}`` for one blog entry. Its own tags come first, then the
    names in the summary - not in the title, where every word is capitalised."""
    body = "\n\n".join(p for p in (title, summary) if p)
    own = [*(tags or []), *names_in(summary)]
    return {"x_text": fit(body, link, _tags([*own, "#stocks", "#investing"], X_TAGS)),
            "meta_text": caption(body, f"Read it {ON_PICTURE}",
                                 _tags([*own, "#stocks", "#investing", "#stockmarket"], META_TAGS))}


def report_posts(title, link):
    """``{"x_text", "meta_text"}`` for one market report; ``title`` is its page's."""
    return {"x_text": fit(title, link, ["$SPY", "$QQQ", "#stocks", "#StockMarket"]),
            "meta_text": caption(title, f"Full report {ON_PICTURE}",
                                 ["#stockmarket", "#trading", "#stocks", "#investing", "#SPY"])}
