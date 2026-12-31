/* Trade ideas: the home page's strip and ideas.html, drawn from ideas.json.
 *
 * ideas.json and the cards under ideas/<day>/ are GENERATED on the serving box by
 * services/options_svc/site_ideas.py each time the hourly trade idea posts, and are
 * gitignored (a tracked file would dirty prod's tree). So on a fresh deploy, or
 * before the first post, there is nothing to draw: the strip ships `hidden` and
 * stays hidden, and the page says no idea has been posted yet.
 *
 * Three rules:
 *  - The manifest is DATA, never markup: every node is built with createElement
 *    and textContent, and a card's image paths must match the shape site_ideas
 *    writes, or the card is dropped.
 *  - Always revalidated (cache: "no-cache"). The Caddy rule that says the same is
 *    installed by hand, and a stale manifest would show yesterday's trades as
 *    today's.
 *  - "Today" means today in Central time, the clock the posts run on. Otherwise a
 *    day is named for itself, so an old card is never called today's.
 */
(function () {
  "use strict";

  var TZ = "America/Chicago";
  var STRIP_COUNT = 3;
  var DAY = /^\d{4}-\d{2}-\d{2}$/;
  var REF = /^ideas\/\d{4}-\d{2}-\d{2}\/[A-Za-z0-9-]+\.(png|webp)$/;
  // A trade's own page (services/options_svc/trade_pages.py): its folder, and
  // the images in it. ideas/<day>/ is pruned after keep_days; t/<id>/ never is.
  var PAGE_LINK = /^t\/\d{4}-\d{2}-\d{2}-\d{4}-[A-Za-z0-9-]+\/$/;
  var PAGE_REF = /^t\/\d{4}-\d{2}-\d{2}-\d{4}-[A-Za-z0-9-]+\/card\.(jpg|webp)$/;

  function todayCT() {
    // en-CA formats as YYYY-MM-DD.
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit"
    }).format(new Date());
  }

  function asDate(day) {
    return new Date(day + "T12:00:00Z");   // noon UTC: the same date everywhere
  }

  function weekday(day) {
    return new Intl.DateTimeFormat("en-US", { weekday: "long", timeZone: "UTC" })
      .format(asDate(day));
  }

  function shortDate(day) {
    return new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" })
      .format(asDate(day));
  }

  function dayTitle(day) {
    return (day === todayCT() ? "Today" : weekday(day)) + ", " + shortDate(day);
  }

  function stripHeading(day) {
    return (day === todayCT() ? "Today’s" : weekday(day) + "’s") + " trade ideas";
  }

  function str(v) {
    return typeof v === "string" ? v : "";
  }

  function clean(manifest) {
    var days = manifest && Array.isArray(manifest.days) ? manifest.days : [];
    var out = [];
    days.forEach(function (d) {
      if (!d || !DAY.test(str(d.date)) || !Array.isArray(d.ideas)) return;
      var ideas = d.ideas.filter(function (i) {
        return i && REF.test(str(i.img)) && REF.test(str(i.full));
      });
      if (ideas.length) out.push({ date: d.date, ideas: ideas });
    });
    return out;
  }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text) n.textContent = text;
    return n;
  }

  // ── How the idea did (site_ideas.refresh) ──────────────────────────────────
  // An idea booked into the Paper Ledger (basis "ledger") shows that row exactly:
  // its status, its P&L per contract, closed at its target, its stop, its
  // trailing stop ("trail") or by hand ("closed"), or settled at expiry - so the site and the Ledger agree. On a
  // single-option idea the P&L is that option's price, so while the site's quotes
  // switch is off the result is "withheld": status and exit, no dollar figure, and
  // never in the dollar total.
  // Any other idea follows the app's own exit rules (config/trade_mgmt.toml) with
  // the option MODELLED from the stock price at the implied volatility of its
  // entry price, so the line says "modelled" and an open figure is an estimate.
  // Without a model (no entry stock price yet) the open line falls back to the
  // expiry payoff at today's price, labelled "At the close of today" (operator
  // wording).
  function num(v) {
    return typeof v === "number" && isFinite(v) ? v : null;
  }

  function money(v) {
    var whole = Math.round(Math.abs(v)).toLocaleString("en-US");
    return (v > 0 ? "+" : v < 0 ? "−" : "") + "$" + whole;
  }

  function signedPct(v) {
    return (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(1) + "%";
  }

  function price(v) {
    return "$" + v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function asOf(iso) {
    var d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    var day = new Intl.DateTimeFormat("en-CA", {
      timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit"
    }).format(d);
    var time = new Intl.DateTimeFormat("en-US", {
      timeZone: TZ, hour: "numeric", minute: "2-digit"
    }).format(d);
    return "as of " + (day === todayCT() ? "" : shortDate(day) + ", ") + time + " CT";
  }

  function closedAt(iso) {
    var d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    var day = new Intl.DateTimeFormat("en-CA", {
      timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit"
    }).format(d);
    var time = new Intl.DateTimeFormat("en-US", {
      timeZone: TZ, hour: "numeric", minute: "2-digit"
    }).format(d);
    return shortDate(day) + ", " + time + " CT";
  }

  function resultOf(idea) {
    var r = idea && idea.result;
    if (!r) return null;
    if (r.basis === "ledger") return num(r.pnl) !== null || r.withheld === true ? r : null;
    if (num(r.pnl) === null || num(r.spot) === null) return null;
    return r;
  }

  var EXIT_WORDS = {
    target: "Closed at its profit target",
    stop: "Stopped out",
    trail: "Closed on its trailing stop",
    closed: "Closed by hand"
  };

  function resultBlock(idea) {
    var r = resultOf(idea);
    if (!r) return null;
    var ledger = r.basis === "ledger";
    var shown = num(r.pnl) !== null;
    var tone = !shown ? "" : r.pnl > 0 ? " is-up" : r.pnl < 0 ? " is-down" : "";
    var box = el("span", "ns-idea-result" + tone);
    var pct = num(r.pnl_pct) === null ? "" : " (" + signedPct(r.pnl_pct) + " of risk)";
    var move = num(r.spot) === null ? ""
      : num(idea.spot) !== null
        ? str(idea.symbol) + " " + price(idea.spot) + " → " + price(r.spot)
          + (num(r.move_pct) === null ? "" : " (" + signedPct(r.move_pct) + ")")
        : str(idea.symbol) + " " + price(r.spot);
    var modelled = !ledger
      && (r.status === "target" || r.status === "stop" || r.basis === "model");
    if (EXIT_WORDS[r.status] && str(r.closed_at)) {
      var when = closedAt(r.closed_at);
      box.appendChild(el("span", "ns-idea-state", EXIT_WORDS[r.status]
        + (when ? " · " + when : "")));
      if (shown) box.appendChild(el("span", "ns-idea-pnl", "Result " + money(r.pnl) + pct));
    } else if (r.status === "expired" && DAY.test(str(r.settled))) {
      box.appendChild(el("span", "ns-idea-state", "Expired " + shortDate(r.settled)
        + (num(r.spot) === null ? "" : " at " + price(r.spot))));
      if (shown) box.appendChild(el("span", "ns-idea-pnl", "Result " + money(r.pnl) + pct));
    } else if (ledger) {
      if (move) box.appendChild(el("span", "ns-idea-state", move));
      if (shown) {
        box.appendChild(el("span", "ns-idea-pnl", "Open P&L " + money(r.pnl) + pct
          + (num(r.target) === null ? "" : " · target " + money(r.target))));
      }
    } else if (r.basis === "model") {
      box.appendChild(el("span", "ns-idea-state", move));
      box.appendChild(el("span", "ns-idea-pnl", "Est. value now " + money(r.pnl) + pct
        + (num(r.target) === null ? "" : " · target " + money(r.target))));
    } else {
      box.appendChild(el("span", "ns-idea-state", move));
      box.appendChild(el("span", "ns-idea-pnl", "At the close of today: " + money(r.pnl) + pct));
    }
    var note = [];
    if (r.status === "open") note.push(asOf(r.as_of));
    if (modelled) note.push("modelled");
    if (ledger) note.push("Paper Ledger");
    if (r.withheld) note.push("single-option result not published");
    if (idea.approx) note.push("approx. entry");
    note = note.filter(Boolean);
    if (note.length) box.appendChild(el("span", "ns-idea-note", note.join(" · ")));
    return box;
  }

  function tally(ideas) {
    var up = 0, down = 0;
    ideas.forEach(function (i) {
      var r = resultOf(i);
      if (!r || num(r.pnl) === null) return;
      if (r.pnl > 0) up += 1;
      else if (r.pnl < 0) down += 1;
    });
    return up + down ? " · " + up + " ahead, " + down + " behind" : "";
  }

  // The record over every idea the site keeps: how the feed has done, as counts
  // plus the dollar result of the ideas that have CLOSED. Open ideas are counted,
  // never added to the total - their figure still moves. A withheld result (no
  // dollar figure) is counted and adds nothing.
  function record(days) {
    var out = { days: days.length, ideas: 0, hit: 0, stopped: 0, trailed: 0,
                expired: 0, byHand: 0, open: 0, closed: 0, net: 0 };
    days.forEach(function (d) {
      d.ideas.forEach(function (i) {
        out.ideas += 1;
        var r = resultOf(i);
        if (!r) return;
        if (r.status === "target") out.hit += 1;
        else if (r.status === "stop") out.stopped += 1;
        else if (r.status === "trail") out.trailed += 1;
        else if (r.status === "expired") out.expired += 1;
        else if (r.status === "closed") out.byHand += 1;
        else { out.open += 1; return; }
        if (num(r.pnl) === null) return;
        out.closed += 1;
        out.net += r.pnl;
      });
    });
    return out;
  }

  function renderRecord(box, days) {
    var r = record(days);
    if (!r.ideas) return;                           // stays hidden
    while (box.firstChild) box.removeChild(box.firstChild);
    var parts = [r.hit + " hit target", r.stopped + " stopped out"];
    if (r.trailed) parts.push(r.trailed + " closed on a trailing stop");
    if (r.expired) parts.push(r.expired + " expired");
    if (r.byHand) parts.push(r.byHand + " closed by hand");
    parts.push(r.open + " open");
    box.appendChild(el("span", "ns-ideas-record-counts",
      "Last " + r.days + (r.days === 1 ? " trading day" : " trading days") + " · "
      + r.ideas + (r.ideas === 1 ? " idea: " : " ideas: ") + parts.join(" · ")));
    if (r.closed) {
      var tone = r.net > 0 ? " is-up" : r.net < 0 ? " is-down" : "";
      box.appendChild(el("span", "ns-ideas-record-net" + tone,
        "Closed so far: " + money(r.net)));
    }
    box.hidden = false;
  }

  // ── The performance tile (ideas.html) ──────────────────────────────────────
  // The manifest's `performance`: the closed ideas' realized P/L by period, as
  // the Paper Ledger booked them. The figures ARE the app's End of Day report's:
  // it sends its Trade ideas rows each time it is generated, and `as_of` is that
  // report's day. So they print as the report prints them.
  var PERIODS = [["daily", "Daily"], ["weekly", "Weekly (WTD)"], ["mtd", "MTD"],
                 ["ytd", "YTD"]];

  function dollars(v) {
    return (v < 0 ? "-" : "") + "$" + Math.abs(v).toLocaleString("en-US",
      { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function count(v) {
    var n = num(v);
    return n === null || n < 0 ? 0 : Math.round(n);
  }

  function renderPerformance(perf) {
    var box = document.querySelector("[data-ideas-performance]");
    var body = box && box.querySelector("[data-ideas-performance-rows]");
    var periods = perf && perf.periods;
    if (!body || !periods || typeof periods !== "object") return;   // stays as it is
    var rows = [];
    PERIODS.forEach(function (p) {
      var b = periods[p[0]];
      if (!b || num(b.realized) === null) return;
      var tr = el("tr");
      var th = el("th", "", p[1]);
      th.scope = "row";
      tr.appendChild(th);
      tr.appendChild(el("td", b.realized > 0 ? "is-up" : b.realized < 0 ? "is-down" : "",
        dollars(b.realized)));
      tr.appendChild(el("td", "", count(b.closed) + " (" + count(b.wins) + "-"
        + count(b.losses) + ")"));
      tr.appendChild(el("td", "", num(b.win_rate) === null ? "—"
        : (b.win_rate * 100).toFixed(2) + "%"));
      rows.push(tr);
    });
    if (!rows.length) return;
    while (body.firstChild) body.removeChild(body.firstChild);
    rows.forEach(function (tr) { body.appendChild(tr); });
    var asof = box.querySelector("[data-ideas-performance-asof]");
    if (asof) {
      asof.textContent = DAY.test(str(perf.as_of))
        ? "From the End of Day report of " + shortDate(perf.as_of) + "." : "";
    }
    box.hidden = false;
  }

  // ── Open or closed, as an icon on each card ─────────────────────────────────
  // Open = the result is still live ("open"); closed = it reached its target,
  // stop or trailing stop, was closed by hand in the Paper Ledger, or settled at
  // expiry - the FINAL
  // states (site_ideas._FINAL). No result yet means no badge: the page does not
  // guess.
  var SVG_NS = "http://www.w3.org/2000/svg";
  var LOCK_SHACKLE = {
    open: "M8 11V7a4 4 0 0 1 7.75-1.4",     // swung up and away: unlocked
    closed: "M8 11V7a4 4 0 0 1 8 0v4"        // seated in the body: locked
  };

  function stateOf(idea) {
    var r = resultOf(idea);
    if (!r) return null;
    if (r.status === "open") return "open";
    if (r.status === "target" || r.status === "stop" || r.status === "trail"
        || r.status === "expired" || r.status === "closed") return "closed";
    return null;
  }

  function lockIcon(state) {
    var svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    var body = document.createElementNS(SVG_NS, "rect");
    body.setAttribute("x", "5");
    body.setAttribute("y", "11");
    body.setAttribute("width", "14");
    body.setAttribute("height", "10");
    body.setAttribute("rx", "2");
    var shackle = document.createElementNS(SVG_NS, "path");
    shackle.setAttribute("d", LOCK_SHACKLE[state]);
    svg.appendChild(body);
    svg.appendChild(shackle);
    return svg;
  }

  function stateBadge(idea) {
    var state = stateOf(idea);
    if (!state) return null;
    var word = state === "open" ? "Open" : "Closed";
    var badge = el("span", "ns-idea-status is-" + state);
    badge.title = state === "open" ? "This trade is still open" : "This trade is closed";
    badge.appendChild(lockIcon(state));
    badge.appendChild(el("span", "ns-idea-status-word", word));
    return badge;
  }

  function card(idea, eager) {
    var a = el("a", "ns-idea-card");
    a.dataset.full = str(idea.full);      // how a live re-read finds this card again
    if (PAGE_LINK.test(str(idea.page)) && !onPage) {
      a.href = "/" + idea.page;           // the trade's own page, same tab
    } else {
      a.href = idea.full;
      a.target = "_blank";
      a.rel = "noopener";
    }

    var img = el("img");
    img.src = idea.img;
    img.alt = str(idea.alt) || str(idea.symbol) + " trade idea";
    img.width = 1200;
    // A card drawn at 1200x630 says so; one from before the redraw keeps 1200x675.
    if (idea.shape === "wide") {
      img.height = 630;
      img.className = "ns-card-wide";
    } else {
      img.height = 675;
    }
    img.loading = eager ? "eager" : "lazy";
    img.decoding = "async";

    var meta = el("span", "ns-idea-meta");
    meta.appendChild(el("span", "ns-idea-time", str(idea.time) + " CT"));
    var bits = [str(idea.symbol), str(idea.label)];
    if (str(idea.grade)) bits.push(str(idea.grade));
    meta.appendChild(el("span", "ns-idea-what", bits.filter(Boolean).join(" · ")));
    var badge = stateBadge(idea);
    if (badge) meta.appendChild(badge);

    a.appendChild(img);
    a.appendChild(meta);
    var result = resultBlock(idea);
    if (result) a.appendChild(result);
    return a;
  }

  function fill(grid, ideas, eagerCount) {
    while (grid.firstChild) grid.removeChild(grid.firstChild);
    ideas.forEach(function (idea, n) {
      grid.appendChild(card(idea, n < eagerCount));
    });
  }

  function renderStrip(root, days) {
    if (!days.length) return;                       // stays hidden
    var day = days[0];
    var heading = root.querySelector("[data-ideas-heading]");
    var more = root.querySelector("[data-ideas-more]");
    var grid = root.querySelector("[data-ideas-grid]");
    if (!heading || !more || !grid) return;
    heading.textContent = stripHeading(day.date);
    more.href = "ideas.html?day=" + day.date;
    more.textContent = day.ideas.length > STRIP_COUNT
      ? "See all " + day.ideas.length + " →"
      : "Every trade idea →";
    fill(grid, day.ideas.slice(0, STRIP_COUNT), 0);
    var recordBox = root.querySelector("[data-ideas-record]");
    if (recordBox) renderRecord(recordBox, days);
    root.hidden = false;
  }

  function renderPage(root, days) {
    var picker = root.querySelector("[data-ideas-days]");
    var heading = root.querySelector("[data-ideas-heading]");
    var grid = root.querySelector("[data-ideas-grid]");
    var empty = root.querySelector("[data-ideas-empty]");
    if (!picker || !heading || !grid || !empty) return;
    if (!days.length) {
      empty.hidden = false;
      return;
    }

    var buttons = [];
    var shown = null;
    function dayOf(date) {
      var list = live.days || days;          // a live re-read replaces the days
      return list.filter(function (d) { return d.date === date; })[0] || list[0];
    }
    function retitle() {
      var day = dayOf(shown);
      var n = day.ideas.length;
      heading.textContent = dayTitle(day.date) + " · " + n + (n === 1 ? " idea" : " ideas")
        + tally(day.ideas);
    }
    function show(date) {
      var day = dayOf(date);
      shown = day.date;
      buttons.forEach(function (b) {
        b.setAttribute("aria-pressed", b.dataset.day === day.date ? "true" : "false");
      });
      retitle();
      fill(grid, day.ideas, 2);
      return day.date;
    }
    live.retitle = retitle;

    days.forEach(function (d) {
      var b = el("button", "ns-day", dayTitle(d.date));
      b.type = "button";
      b.dataset.day = d.date;
      b.addEventListener("click", function () {
        var shown = show(d.date);
        try { history.replaceState(null, "", "?day=" + shown); } catch (e) { /* file:// */ }
      });
      buttons.push(b);
      picker.appendChild(b);
    });
    picker.hidden = false;

    var want = null;
    try { want = new URLSearchParams(location.search).get("day"); } catch (e) { /* old browser */ }
    show(want);
  }

  // ── Open trades, kept up to date ───────────────────────────────────────────
  // In the regular session the service brings each open idea's P&L up to the
  // Paper Ledger's live figure every [site] live_sec (config/notify.toml) and
  // stamps that cadence on the manifest (live_sec) and on each trade.json. While
  // a trade on the page is open the page re-reads the file at that cadence and
  // swaps each card's result line and badge in place: the image is never
  // rebuilt, and a card that is not on the page is left for the next load. A
  // hidden tab does not re-read; no open trade, or live_sec 0, stops it.
  var live = { days: null, retitle: null };
  var LIVE_MIN_SEC = 15;                   // a hand-edited 1 must not hammer the site

  function liveDelay(sec) {
    return typeof sec === "number" && isFinite(sec) && sec > 0
      ? Math.max(LIVE_MIN_SEC, sec) * 1000 : 0;
  }

  function anyOpen(ideas) {
    return ideas.some(function (i) { return stateOf(i) === "open"; });
  }

  function patchCard(a, idea) {
    var old = a.querySelector(".ns-idea-result");
    var fresh = resultBlock(idea);
    if (old && fresh) a.replaceChild(fresh, old);
    else if (old) a.removeChild(old);
    else if (fresh) a.appendChild(fresh);
    var meta = a.querySelector(".ns-idea-meta");
    if (!meta) return;
    var oldBadge = meta.querySelector(".ns-idea-status");
    var badge = stateBadge(idea);
    if (oldBadge && badge) meta.replaceChild(badge, oldBadge);
    else if (oldBadge) meta.removeChild(oldBadge);
    else if (badge) meta.appendChild(badge);
  }

  function patchAll(ideas) {
    var byFull = {};
    ideas.forEach(function (i) { byFull[str(i.full)] = i; });
    var cards = document.querySelectorAll(".ns-idea-card");
    Array.prototype.forEach.call(cards, function (a) {
      var idea = byFull[a.dataset.full || ""];
      if (idea) patchCard(a, idea);
    });
  }

  function every(url, sec, apply) {
    var delay = liveDelay(sec);
    if (!delay) return;
    setTimeout(function tick() {
      if (document.hidden) { setTimeout(tick, delay); return; }
      fetch(url, { cache: "no-cache" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) {
          var next = data ? apply(data) : delay;
          if (next) setTimeout(tick, next);
        }, function () { setTimeout(tick, delay); });
    }, delay);
  }

  // ONE trade, on its own page: the row from the page's trade.json, drawn by
  // the same card() and resultBlock() the list uses, so the words agree.
  var onPage = false;
  function renderOne(root, idea) {
    if (!idea || !PAGE_REF.test(str(idea.img)) || !PAGE_REF.test(str(idea.full))) return;
    onPage = true;
    while (root.firstChild) root.removeChild(root.firstChild);
    root.appendChild(card(idea, true));
  }

  function allIdeas(days) {
    return days.reduce(function (out, d) { return out.concat(d.ideas); }, []);
  }

  function start(manifest) {
    var days = clean(manifest);
    var strip = document.querySelector("[data-ideas-strip]");
    var page = document.querySelector("[data-ideas-page]");
    if (strip) renderStrip(strip, days);
    if (page) renderPage(page, days);
    if (page && manifest) renderPerformance(manifest.performance);
    if (!(strip || page) || !anyOpen(allIdeas(days))) return;
    every("ideas.json", manifest.live_sec, function (fresh) {
      var next = clean(fresh);
      if (!next.length) return liveDelay(fresh.live_sec);
      live.days = next;
      patchAll(allIdeas(next));
      if (live.retitle) live.retitle();
      var recordBox = document.querySelector("[data-ideas-record]");
      if (recordBox) renderRecord(recordBox, next);
      renderPerformance(fresh.performance);
      return anyOpen(allIdeas(next)) ? liveDelay(fresh.live_sec) : 0;
    });
  }

  var single = document.querySelector("[data-idea-page]");
  if (single) {
    var src = str(single.dataset.src);
    if (/^\/t\/\d{4}-\d{2}-\d{2}-\d{4}-[A-Za-z0-9-]+\/trade\.json$/.test(src)) {
      fetch(src, { cache: "no-cache" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (idea) {
          renderOne(single, idea);
          if (!onPage || stateOf(idea) !== "open") return;
          every(src, idea.live_sec, function (fresh) {
            if (str(fresh.full) !== str(idea.full)) return liveDelay(fresh.live_sec);
            var a = single.querySelector(".ns-idea-card");
            if (a) patchCard(a, fresh);
            return stateOf(fresh) === "open" ? liveDelay(fresh.live_sec) : 0;
          });
        }, function () { /* noscript text stays */ });
    }
  }
  fetch("ideas.json", { cache: "no-cache" })
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(start, function () { start(null); });
})();
