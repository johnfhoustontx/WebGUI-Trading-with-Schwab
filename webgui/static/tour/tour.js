/* Narrated page tours (webgui/tours.py is the content; this is the player).
 *
 * A tour ONLY POINTS: it dims the page, moves a spotlight onto one
 * [data-tour] mark at a time, shows the words and plays the pre-recorded clip.
 * It never clicks, types or changes anything on the page, and it starts only
 * from the Play tour button or a ?tour=1 link (which asks first, because a
 * browser will not play sound before the visitor has clicked something).
 *
 * The only things it fetches are manifest.json and the clips beside it.
 */
(function () {
  "use strict";
  if (window.NSTour) return;

  var BASE = "/static/tour/";
  var GAP_AFTER_CLIP_MS = 700;
  var HEADER_ROOM = 72;          // the fixed app header a target must clear   // breath between one step and the next
  var WORDS_PER_SEC = 2.6;       // muted: how long a caption stays up
  var manifest = null;

  var st = null;                 // the running tour, or null

  function loadManifest() {
    if (manifest) return Promise.resolve(manifest);
    return fetch(BASE + "manifest.json", { cache: "no-cache" })
      .then(function (r) { return r.json(); })
      .then(function (m) { manifest = m; return m; });
  }

  function visible(el) {
    if (!el || !el.getClientRects().length) return false;
    var r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return false;
    var cs = getComputedStyle(el);
    return cs.visibility !== "hidden" && cs.display !== "none";
  }

  function target(key) {
    var all = document.querySelectorAll('[data-tour="' + key + '"]');
    for (var i = 0; i < all.length; i++) if (visible(all[i])) return all[i];
    return null;
  }

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function button(cls, label, title, fn) {
    var b = el("button", "ns-tour-btn " + cls, label);
    b.type = "button";
    if (title) { b.title = title; b.setAttribute("aria-label", title); }
    b.addEventListener("click", function (ev) { ev.stopPropagation(); fn(); });
    return b;
  }

  function build() {
    var root = el("div", "ns-tour");
    root.setAttribute("role", "dialog");
    root.setAttribute("aria-label", "Page tour");
    var shade = el("div", "ns-tour-shade");          // blocks clicks on the page
    var spot = el("div", "ns-tour-spot");
    var card = el("div", "ns-tour-card");
    var text = el("div", "ns-tour-text");
    text.setAttribute("aria-live", "polite");
    var bar = el("div", "ns-tour-bar");
    var count = el("span", "ns-tour-count");
    var back = button("", "\u25C0 Back", "Previous step", function () { go(st.i - 1); });
    var play = button("ns-tour-main", "\u275A\u275A Pause", "Pause or play", toggle);
    var next = button("", "Next \u25B6", "Next step", function () { go(st.i + 1); });
    var mute = button("ns-tour-icon", "\uD83D\uDD0A", "Sound on or off", toggleMute);
    var close = button("ns-tour-icon", "\u2715", "Close the tour", stop);
    bar.append(count, back, play, next, mute, close);
    card.append(text, bar);
    root.append(shade, spot, card);
    document.body.appendChild(root);
    return { root: root, spot: spot, card: card, text: text, count: count,
             back: back, play: play, next: next, mute: mute };
  }

  /* The part of the page actually on screen. A page wider than a phone makes
   * the browser zoom out or pan, and position:fixed is laid out against the
   * LAYOUT viewport, so every coordinate here is in visual-viewport terms and
   * shifted by its offset when written. */
  function vp() {
    var v = window.visualViewport;
    return v ? { x: v.offsetLeft, y: v.offsetTop, w: v.width, h: v.height }
             : { x: 0, y: 0, w: window.innerWidth, h: window.innerHeight };
  }

  function put(node, x, y, V, width) {
    node.style.cssText = "top:" + (y + V.y) + "px;left:" + (x + V.x) + "px" +
      (width ? ";width:" + width + "px" : "");
  }

  function place() {
    if (!st) return;
    var ui = st.ui, step = st.steps[st.i];
    var t = step && target(step.key);
    var V = vp(), vw = V.w, vh = V.h, pad = 8;
    var narrow = vw < 700;
    var cardW = Math.min(460, vw - (narrow ? 24 : 32));
    ui.card.style.width = cardW + "px";
    var ch = ui.card.offsetHeight, cw = cardW;
    if (narrow) {                                  // phone: docked at the bottom
      put(ui.card, 12, vh - ch - 12, V, vw - 24);
    }
    if (!t) {
      ui.spot.classList.add("ns-tour-nospot");
      if (!narrow) put(ui.card, (vw - cw) / 2, (vh - ch) / 2, V, cw);
      return;
    }
    var r = t.getBoundingClientRect();
    var top = Math.max(r.top - V.y - pad, 4), left = Math.max(r.left - V.x - pad, 4);
    var bottom = Math.min(r.bottom - V.y + pad, vh - 4);
    var right = Math.min(r.right - V.x + pad, vw - 4);
    ui.spot.classList.remove("ns-tour-nospot");
    ui.spot.style.cssText = "top:" + (top + V.y) + "px;left:" + (left + V.x) +
      "px;width:" + Math.max(right - left, 0) + "px;height:" + Math.max(bottom - top, 0) + "px";
    if (narrow) return;
    var tall = (bottom - top) > vh * 0.6 && (right - left) < vw * 0.4;
    var cx, cy;
    var clampY = function (y) { return Math.min(Math.max(y, 16), vh - ch - 16); };
    var alignX = function () {
      var x = Math.min(Math.max(left, 16), vw - cw - 16);
      return (right - left < 400 && left > vw / 2) ? Math.max(right - cw, 16) : x;
    };
    if (tall && vw - right > cw + 28) {            // a tall strip: beside it
      cx = right + 14; cy = clampY((top + bottom - ch) / 2);
    } else if (bottom + 14 + ch < vh) {            // below
      cy = bottom + 14; cx = alignX();
    } else if (top - 14 - ch > 0) {                // above
      cy = top - 14 - ch; cx = alignX();
    } else if (vw - right > cw + 28) {             // beside, right
      cx = right + 14; cy = clampY((top + bottom - ch) / 2);
    } else if (left > cw + 28) {                   // beside, left
      cx = left - 14 - cw; cy = clampY((top + bottom - ch) / 2);
    } else {                                       // taller than the screen
      cx = vw - cw - 16; cy = vh - ch - 16;
    }
    put(ui.card, cx, cy, V, cw);
  }

  var raf = 0;
  function replace() { cancelAnimationFrame(raf); raf = requestAnimationFrame(place); }

  function clearTimers() {
    clearTimeout(st.timer); st.timer = 0;
  }

  function setPlaying(on) {
    st.playing = on;
    st.ui.play.textContent = on ? "\u275A\u275A Pause" : "\u25B6 Play";
  }

  function advanceLater(ms) {
    clearTimers();
    st.timer = setTimeout(function () { if (st && st.playing) go(st.i + 1); }, ms);
  }

  function speak(step) {
    var a = st.audio;
    a.pause();
    if (st.muted) {
      if (st.playing) {
        var words = step.text.split(/\s+/).length;
        advanceLater(Math.max(3000, words / WORDS_PER_SEC * 1000));
      }
      return;
    }
    a.src = BASE + "audio/" + step.clip;
    if (!st.playing) return;
    var p = a.play();
    if (p && p.catch) p.catch(function () { if (st) setPlaying(false); });
  }

  function go(i) {
    if (!st) return;
    var n = st.steps.length;
    var dir = i < st.i ? -1 : 1;
    // Skip a step whose part of the page is not showing (an empty table, a
    // panel this origin does not draw). The closing step always has a target.
    while (i >= 0 && i < n && !target(st.steps[i].key)) i += dir;
    if (i >= n) { stop(); return; }
    if (i < 0) i = st.i;
    clearTimers();
    st.i = i;
    var step = st.steps[i], ui = st.ui;
    ui.text.textContent = step.text;
    ui.count.textContent = (i + 1) + " of " + n;
    ui.back.disabled = i === 0;
    ui.next.textContent = i === n - 1 ? "Finish" : "Next \u25B6";
    var t = target(step.key);
    if (t && getComputedStyle(t).position !== "fixed") {
      var r = t.getBoundingClientRect(), V = vp(), vh = V.h;
      var top = r.top - V.y, bottom = r.bottom - V.y;
      var left = r.left - V.x, right = r.right - V.x;
      // On a phone the card covers the bottom of the screen; elsewhere it
      // wants room below the part it describes.
      var cardH = ui.card.offsetHeight + 30;
      var room = r.height + cardH + 10 < vh - HEADER_ROOM;
      var offX = right < 40 || left > V.w - 40 || (r.width <= V.w && (left < 0 || right > V.w));
      if (top < HEADER_ROOM || bottom > vh - 16 || (room && bottom + cardH > vh) || offX) {
        t.style.scrollMarginTop = HEADER_ROOM + "px";
        t.style.scrollMarginLeft = "12px";
        t.scrollIntoView({ block: "start", inline: r.width > V.w ? "start" : "nearest",
                           behavior: "smooth" });
      }
    }
    ui.root.classList.add("ns-tour-moving");   // glide between steps only
    clearTimeout(st.glide);
    st.glide = setTimeout(function () { if (st) st.ui.root.classList.remove("ns-tour-moving"); }, 900);
    place();
    speak(step);
  }

  function toggle() {
    if (!st) return;
    setPlaying(!st.playing);
    if (st.playing) {
      if (st.muted) speak(st.steps[st.i]);
      else if (st.audio.ended) go(st.i + 1);
      else {
        var p = st.audio.play();
        if (p && p.catch) p.catch(function () { if (st) setPlaying(false); });
      }
    } else {
      st.audio.pause(); clearTimers();
    }
  }

  function toggleMute() {
    if (!st) return;
    st.muted = !st.muted;
    try { localStorage.setItem("nsTourMuted", st.muted ? "1" : ""); } catch (e) {}
    st.ui.mute.textContent = st.muted ? "\uD83D\uDD07" : "\uD83D\uDD0A";
    speak(st.steps[st.i]);
  }

  function onKey(ev) {
    if (!st) return;
    if (ev.key === "Escape") stop();
    else if (ev.key === "ArrowRight") go(st.i + 1);
    else if (ev.key === "ArrowLeft") go(st.i - 1);
    else if (ev.key === " ") toggle();
    else return;
    ev.preventDefault();
  }

  function stop() {
    if (!st) return;
    clearTimers();
    st.audio.pause();
    st.ui.root.remove();
    window.removeEventListener("resize", replace);
    window.removeEventListener("scroll", replace, true);
    if (window.visualViewport) {
      visualViewport.removeEventListener("resize", replace);
      visualViewport.removeEventListener("scroll", replace);
    }
    document.removeEventListener("keydown", onKey, true);
    st = null;
  }

  function begin(route, steps) {
    if (st) stop();
    var muted = false;
    try { muted = localStorage.getItem("nsTourMuted") === "1"; } catch (e) {}
    st = { route: route, steps: steps, i: 0, ui: build(), audio: new Audio(),
           playing: true, muted: muted, timer: 0 };
    st.ui.mute.textContent = muted ? "\uD83D\uDD07" : "\uD83D\uDD0A";
    st.audio.preload = "auto";
    st.audio.addEventListener("ended", function () {
      if (st && st.playing) advanceLater(GAP_AFTER_CLIP_MS);
    });
    window.addEventListener("resize", replace);
    window.addEventListener("scroll", replace, true);
    if (window.visualViewport) {
      visualViewport.addEventListener("resize", replace);
      visualViewport.addEventListener("scroll", replace);
    }
    document.addEventListener("keydown", onKey, true);
    go(0);
  }

  /* Start straight away (from a click, so sound is allowed). A page that
   * shows its parts only once it has an input (a symbol) is reloaded with the
   * tour's sample input first; it then offers the tour, as a guide link does. */
  function start(route) {
    return loadManifest().then(function (m) {
      var steps = m.tours && m.tours[route];
      if (!(steps && steps.length)) return;
      var sample = m.query && m.query[route];
      if (sample) {
        var have = new URLSearchParams(window.location.search);
        var want = new URLSearchParams(sample);
        var missing = false;
        want.forEach(function (v, k) { if (!have.get(k)) missing = true; });
        if (missing) {
          want.set("tour", "1");
          window.location.assign(window.location.pathname + "?" + want.toString());
          return;
        }
      }
      begin(route, steps);
    });
  }

  /* From a ?tour=1 link: ask first, since sound needs a click. */
  function offer(route) {
    loadManifest().then(function (m) {
      if (!(m.tours && m.tours[route])) return;
      var root = el("div", "ns-tour");
      var shade = el("div", "ns-tour-shade");
      var card = el("div", "ns-tour-card ns-tour-offer");
      card.append(el("div", "ns-tour-title", "Guided tour"),
                  el("div", "ns-tour-text",
                     "A narrator will walk you through each part of this page. " +
                     "Turn your sound on, then press Start."));
      var bar = el("div", "ns-tour-bar");
      bar.append(button("ns-tour-main", "\u25B6 Start", "Start the tour", function () {
                   root.remove(); begin(route, m.tours[route]);
                 }),
                 button("", "Not now", "Close", function () { root.remove(); }));
      card.append(bar);
      root.append(shade, card);
      document.body.appendChild(root);
      var V = vp(), w = Math.min(460, V.w - 24);
      card.style.width = w + "px";
      put(card, (V.w - w) / 2, Math.max((V.h - card.offsetHeight) / 2, 12), V, w);
    });
  }

  /* Called once per page by the shared layout. */
  function boot(route) {
    var q = new URLSearchParams(window.location.search);
    if (q.get("tour") !== "1") return;
    var go = function () { setTimeout(function () { offer(route); }, 900); };
    if (document.readyState === "complete") go();
    else window.addEventListener("load", go);
  }

  window.NSTour = { start: start, offer: offer, boot: boot, stop: stop };
})();
