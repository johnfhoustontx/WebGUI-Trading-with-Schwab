/* The Symbol board's terrain stage, drawn in the browser so the viewer can turn
   it. The server sends the scene in world units (x across price, y into the
   floor, z up) with its camera (pages/snapshot_svg.stage_scene); this only
   projects it, so it holds no figure and no camera number of its own. Every
   text and colour it writes is escaped. */
(function () {
  var M, W, H, XH, YN, YF, TOP;                    // the scene's camera, set per draw
  var PITCH = [-0.22, 0.62];                       // how far a drag may tilt, in radians
  var TURN = 0.008, TILT = 0.005;                  // radians a pixel of drag
  var SHRINK = 0.36;                               // the floor seen end-on is drawn smaller, to fit
  var GAP = 150, CHAR = 7.2, ROWS = [40, 21, 59, 78];
  var NARROW = '(max-width:480px) and (orientation:portrait)';
  var views = new WeakMap();

  function esc(t) {
    return String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }
  function f(n) { return n.toFixed(1); }

  function camera(v) {
    var cy = Math.cos(v.yaw), sy = Math.sin(v.yaw), cp = Math.cos(v.pitch), sp = Math.sin(v.pitch);
    var k = 1 - SHRINK * Math.abs(sy);
    return function (x, y, z) {
      x *= k; y *= k; z *= k;
      var x1 = x * cy - y * sy, y1 = x * sy + y * cy;
      var y2 = y1 * cp - z * sp, z2 = y1 * sp + z * cp;
      var a = M[0][0] * x1 + M[0][1] * y2 + M[0][2] * z2 + M[0][3];
      var b = M[1][0] * x1 + M[1][1] * y2 + M[1][2] * z2 + M[1][3];
      var w = M[2][0] * x1 + M[2][1] * y2 + M[2][2] * z2 + M[2][3];
      return [(a / w + 1) * 0.5 * W, (1 - b / w) * 0.5 * H, w];
    };
  }
  function pts(P, list) { return list.map(function (p) { var q = P(p[0], p[1], p[2]); return f(q[0]) + ',' + f(q[1]); }).join(' '); }
  function line(a, b, stroke, extra) {
    return '<line x1="' + f(a[0]) + '" y1="' + f(a[1]) + '" x2="' + f(b[0]) + '" y2="' + f(b[1]) + '" stroke="' + stroke + '" ' + (extra || 'stroke-width="1"') + '/>';
  }
  function text(x, y, t, size, fill, anchor, weight) {
    return '<text x="' + f(x) + '" y="' + f(y) + '" font-size="' + size + '" fill="' + fill + '" text-anchor="' + (anchor || 'start') + '"' + (weight ? ' font-weight="' + weight + '"' : '') + '>' + esc(t) + '</text>';
  }

  function floor(P, s) {
    var out = ['<polygon points="' + pts(P, [[-XH, YN, 0], [XH, YN, 0], [XH, YF, 0], [-XH, YF, 0]]) + '" fill="url(#sn-floor)" stroke="rgba(255,255,255,0.16)" stroke-width="1"/>'];
    for (var i = 1; i < 6; i++) {
      var y = YN + (YF - YN) * i / 6;
      out.push(line(P(-XH, y, 0), P(XH, y, 0), 'rgba(255,255,255,0.06)'));
    }
    // The price figures sit on whichever long edge faces the viewer.
    var edge = P(0, YN, 0)[1] >= P(0, YF, 0)[1] ? YN : YF, off = edge === YN ? -0.2 : 0.2;
    s.ticks.forEach(function (t) {
      out.push(line(P(t.x, YN, 0), P(t.x, YF, 0), 'rgba(255,255,255,0.10)'));
      var q = P(t.x, edge + off, 0);
      out.push(text(q[0], q[1] + 12, t.t, 14, '#c3d0d7', 'middle'));
    });
    return out.join('');
  }

  function mesh(P, s) {
    var g = s.grid, xs = g.xs, ys = g.ys, z = g.z, op = s.opacity, n = op.length;
    var p = ys.map(function (y, j) { return xs.map(function (x, k) { return P(x, y, z[j][k]); }); });
    var paths = {}, zero = [];
    function seg(a, b) { return 'M' + f(a[0]) + ',' + f(a[1]) + 'L' + f(b[0]) + ',' + f(b[1]); }
    function add(j0, k0, j1, k1) {
      var v = (z[j0][k0] + z[j1][k1]) / 2, lvl = Math.min(n - 1, Math.floor(Math.abs(v) / g.top * n));
      var key = (v >= 0 ? 'p' : 'n') + lvl;
      (paths[key] = paths[key] || []).push(seg(p[j0][k0], p[j1][k1]));
    }
    for (var j = 0; j < ys.length; j++) {
      for (var k = 0; k < xs.length; k++) {
        if (k + 1 < xs.length) { add(j, k, j, k + 1); }
        if (j + 1 < ys.length) { add(j, k, j + 1, k); }
        if (k + 1 < xs.length && j + 1 < ys.length) {
          var c = [[j, k], [j, k + 1], [j + 1, k + 1], [j + 1, k]], cuts = [];
          for (var e = 0; e < 4; e++) {
            var a = c[e], b = c[(e + 1) % 4], za = z[a[0]][a[1]], zb = z[b[0]][b[1]];
            if ((za < 0) !== (zb < 0)) {
              var t = za / (za - zb);
              cuts.push(P(xs[a[1]] + (xs[b[1]] - xs[a[1]]) * t, ys[a[0]] + (ys[b[0]] - ys[a[0]]) * t, 0));
            }
          }
          if (cuts.length >= 2) { zero.push(seg(cuts[0], cuts[1])); }
        }
      }
    }
    var out = ['<g fill="none">'];
    Object.keys(paths).sort().forEach(function (key) {
      var real = key.slice(-1) === 'r', o = op[+key.slice(1, 2)];
      out.push('<path d="' + paths[key].join('') + '" stroke="' + esc(key[0] === 'p' ? s.pos : s.neg) + '" stroke-opacity="' + o + '" stroke-width="' + 0.8 + '"/>');
    });
    if (zero.length) { out.push('<path d="' + zero.join('') + '" stroke="#dbe5ea" stroke-opacity="0.75" stroke-width="1.2"/>'); }
    out.push('</g>');
    // What the depth is: the two ends, on the short edge that faces right.
    var side = P(XH, g.near, 0)[0] >= P(-XH, g.near, 0)[0] ? 1 : -1;
    // A label per real expiration, thinned where two would touch; the two ends stay.
    var marks = [];
    g.marks.forEach(function (m) { marks.push({ q: P(side * (XH + 0.3), m.y, 0), t: m.t, e: P(side * XH, m.y, 0) }); });
    var shown = [];
    marks.forEach(function (m, i) {
      var lastOne = i === marks.length - 1, prev = shown[shown.length - 1];
      if (prev && Math.abs(m.q[1] - prev.q[1]) < 15) { if (!lastOne) { return; } if (shown.length > 1) { shown.pop(); } else { return; } }
      shown.push(m);
    });
    shown.forEach(function (m) {
      out.push(line(m.e, m.q, '#c3d0d7', 'stroke-opacity="0.5" stroke-width="1"'));
      out.push(text(m.q[0] + side * 5, m.q[1] + 4, m.t, 12.5, '#c3d0d7', side > 0 ? 'start' : 'end'));
    });
    return out.join('');
  }

  function bar(P, b) {
    var z = 0.1, y = b.y, h = b.half;
    var a = P(b.x0, y, 0), c = P(b.x1, y, 0);
    var left = a[0] <= c[0] ? a : c, right = a[0] <= c[0] ? c : a, light = esc(b.light);
    var width = (String(b.label).length + String(b.value).length + 1) * CHAR;
    var fits = left[0] - 10 - width >= 8;
    var at = fits ? left : right;
    // The face toward the viewer is the long side nearer the screen's bottom.
    var front = P(0, y - h, 0)[1] >= P(0, y + h, 0)[1] ? y - h : y + h;
    return '<polygon points="' + pts(P, [[b.x0, front, 0], [b.x1, front, 0], [b.x1, front, z], [b.x0, front, z]]) + '" fill="' + esc(b.dark) + '"/>' +
      '<polygon points="' + pts(P, [[b.x0, y - h, z], [b.x1, y - h, z], [b.x1, y + h, z], [b.x0, y + h, z]]) + '" fill="' + light + '" fill-opacity="0.92"/>' +
      '<text x="' + f(at[0] + (fits ? -10 : 10)) + '" y="' + f(at[1] + 4) + '" fill="' + light + '" text-anchor="' + (fits ? 'end' : 'start') + '">' +
      '<tspan font-size="13">' + esc(b.label) + ' </tspan><tspan font-size="13.5" font-weight="600">' + esc(b.value) + '</tspan></text>';
  }

  function meteors(P, s) {
    var near = s.grid.near;
    var list = s.levels.map(function (l) {
      return { l: l, head: P(l.x, near, l.h), foot: P(l.x, near, 0), end: P(l.x, YN, 0), top: P(l.x, near, TOP) };
    }).sort(function (a, b) { return a.top[0] - b.top[0]; });
    var rows = ROWS, placed = [];
    list.forEach(function (m, i) {
      var x = Math.max(70, Math.min(W - 70, m.top[0])), pick = null;
      rows.forEach(function (y) {
        if (pick === null && placed.every(function (q) { return Math.abs(q[0] - x) >= GAP || q[1] !== y; })) { pick = y; }
      });
      m.at = [x, pick === null ? rows[i % rows.length] : pick];
      placed.push(m.at);
    });
    return list.map(function (m) {
      var l = m.l, id = 'sn-m-' + esc(l.key), c = esc(l.colour);
      return '<linearGradient id="' + id + '" gradientUnits="userSpaceOnUse" x1="' + f(m.at[0]) + '" y1="' + f(m.at[1] + 6) + '" x2="' + f(m.head[0]) + '" y2="' + f(m.head[1]) + '">' +
        '<stop offset="0" stop-color="' + c + '" stop-opacity="0.05"/><stop offset="0.6" stop-color="' + c + '" stop-opacity="0.5"/><stop offset="1" stop-color="' + c + '"/></linearGradient>' +
        line(m.foot, m.end, c, 'stroke-opacity="0.3" stroke-width="1"') +
        '<path d="M' + f(m.at[0]) + ',' + f(m.at[1] + 6) + 'L' + f(m.head[0]) + ',' + f(m.head[1]) + '" fill="none" stroke="url(#' + id + ')" stroke-width="2.2" stroke-linecap="round"/>' +
        '<circle cx="' + f(m.head[0]) + '" cy="' + f(m.head[1]) + '" r="9" fill="' + c + '" fill-opacity="0.22"/>' +
        '<circle cx="' + f(m.head[0]) + '" cy="' + f(m.head[1]) + '" r="4.5" fill="' + c + '"/>' +
        '<text x="' + f(m.at[0]) + '" y="' + f(m.at[1]) + '" fill="' + c + '" text-anchor="middle"><tspan font-size="14">' + esc(l.label) + ' </tspan><tspan font-size="18" font-weight="600">' + esc(l.price) + '</tspan></text>';
    }).join('');
  }

  function draw(host, s, v) {
    var c = s.cam;
    M = c.m; W = c.w; H = c.h; XH = c.xh; YN = c.yn; YF = c.yf; TOP = c.top;
    var P = camera(v), g = s.grid;
    // Far things first: the mesh and each bar, by how deep their middle is.
    var items = [{ w: P(0, (g.near + g.far) / 2, 0)[2], svg: mesh(P, s) }];
    s.bars.forEach(function (b) { items.push({ w: P((b.x0 + b.x1) / 2, b.y, 0)[2], svg: bar(P, b) }); });
    items.sort(function (a, b) { return b.w - a.w; });
    host.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + W + ' ' + H + '" width="100%" height="100%" preserveAspectRatio="xMidYMid meet">' +
      '<defs><linearGradient id="sn-floor" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1d2832"/><stop offset="1" stop-color="#0c1218"/></linearGradient></defs>' +
      floor(P, s) + items.map(function (i) { return i.svg; }).join('') + meteors(P, s) + '</svg>';
  }

  function mount(host, scene, onMove) {
    var st = views.get(host);
    if (!st) {
      st = { v: { yaw: 0, pitch: 0 }, scene: scene, queued: false };
      views.set(host, st);
      var last = null;
      var paint = function () {
        if (st.queued) { return; }
        st.queued = true;
        requestAnimationFrame(function () {
          st.queued = false;
          if (!st.scene) { return; }
          draw(host, st.scene, st.v);
          if (st.onMove) { st.onMove(st.v.yaw !== 0 || st.v.pitch !== 0); }
        });
      };
      st.paint = paint;
      st.home = function () { st.v.yaw = 0; st.v.pitch = 0; paint(); };
      host.addEventListener('pointerdown', function (e) {
        // On a narrow upright phone the stage scrolls sideways; a finger there scrolls, it does not turn.
        if (!st.scene || (e.pointerType === 'touch' && window.matchMedia(NARROW).matches)) { return; }
        last = [e.clientX, e.clientY]; host.setPointerCapture(e.pointerId); host.classList.add('turning');
      });
      host.addEventListener('pointermove', function (e) {
        if (!last) { return; }
        var dx = e.clientX - last[0], dy = e.clientY - last[1];
        last = [e.clientX, e.clientY];
        st.v.yaw -= dx * TURN;
        // A finger's up and down is the page's scroll; only a mouse tilts.
        if (e.pointerType !== 'touch') { st.v.pitch = Math.max(PITCH[0], Math.min(PITCH[1], st.v.pitch + dy * TILT)); }
        paint();
      });
      ['pointerup', 'pointercancel'].forEach(function (n) {
        host.addEventListener(n, function () { last = null; host.classList.remove('turning'); });
      });
      host.addEventListener('dblclick', st.home);
    }
    st.scene = scene; st.onMove = onMove;
    st.paint();
    return st;
  }
  // A board whose terrain went away shows the server's flat stage again.
  function unmount(host) { var st = views.get(host); if (st) { st.scene = null; } }
  window.snStage = { mount: mount, unmount: unmount };
})();
