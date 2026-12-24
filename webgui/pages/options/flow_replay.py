"""The replay, written once for both the Net Premium and the Flow script.

``COMMON_JS`` is the opening of each panel's script. It gives the panel its id
helpers, the money and percent wording, ``send`` (an event that stops a replay
first), the replay itself, and keyboard focus that survives a repaint. The panel
supplies ``begin()``, ``frame(p)`` (``p`` is 0..1 of the session) and ``rest()``
(back to the latest reading).

A replay runs in the browser on data the page already holds. The server hears
two words, ``on`` and ``off``, so it can hold repaints in between.
"""
import json

from . import flow_parts as _p
from . import flow_panels as _fx
from . import net_prem_config as _cfg

REPLAY_EVENT = "fx_replay"
PLAY_SEC = _cfg.value("replay", "play_sec")
REDUCED_STEP_MIN = 15
# A repaint already on its way when Replay is pressed lands under the replay.
# The new fragment carries on with one that is younger than this.
CATCH_SEC = 2
AXIS_PX = 60            # about the width of a chart's left labels

COMMON_JS = r"""
  var g=function(s){return document.getElementById(id+'-'+s);};
  var root=g('root');
  if(!root) return;
  // A repaint with the same markup keeps the old nodes, as a hover or a replay
  // left them, and their listeners. So the old script first puts its latest
  // reading back, and then a copy, which has no listeners, takes their place.
  if(root.__fxBound){ if(root.__fxHome) root.__fxHome(); var copy=root.cloneNode(true); root.replaceWith(copy); root=copy; }
  root.__fxBound=true;
  function put(s,v){ var e=g(s); if(e&&e.textContent!==v) e.textContent=v; }
  function set(s,o){ var e=g(s); if(e) for(var k in o) e.setAttribute(k,o[k]); }
  function show(s,on){ var e=g(s); if(e) e.style.display=on?'':'none'; }
  function none(v){ return v===null||v===undefined; }
  function money(v,signed){
    if(none(v)) return '—';
    var a=Math.abs(v), s=v<0?'−':(signed?'+':'');
    if(a<0.0005) return '$0';
    if(a>=999.5) return s+'$'+(a/1000).toFixed(2)+'B';
    if(a>=99.95) return s+'$'+a.toFixed(0)+'M';
    if(a>=0.9995) return s+'$'+a.toFixed(1)+'M';
    return s+'$'+(a*1000).toFixed(0)+'K';
  }
  function pct(v){
    return none(v) ? '—' : (v<0?'−':'+')+Math.abs(v).toFixed(1)+'%';
  }
  function tell(ev,v){ if(typeof emitEvent==='function') emitEvent(ev,v); }

  var run=null, runs=window.__fxRun=window.__fxRun||{};
  for(var other in runs) if(other!==id) delete runs[other];   // its panel has gone
  // On a phone the chart is wider than its box. It opens on the latest reading,
  // a repaint keeps the reader's own place, and a replay is followed.
  var side=g('side'), places=window.__fxSide=window.__fxSide||{};
  function place(){
    if(!side) return;
    // A few pixels too wide is no reason to cut the axis off on the left.
    var wide=side.scrollWidth-side.clientWidth;
    side.scrollLeft=none(places[id])?(wide>__AXIS__?wide:0):places[id];
  }
  function follow(x){
    if(side&&side.scrollWidth>side.clientWidth)
      side.scrollLeft=x*side.scrollWidth/__WIDE__-side.clientWidth*0.6;
  }
  if(side) side.addEventListener('scroll', function(){
    if(!run) places[id]=side.scrollLeft+side.clientWidth>=side.scrollWidth-4?null:side.scrollLeft;
  }, {passive:true});
  function words(on){
    put('word', on?__STOP__:__PLAY__);
    set('icon', {d: on?__STOP_ICON__:__PLAY_ICON__});
    show('edge', on); show('clock', on);
  }
  function halt(){ cancelAnimationFrame(run.raf); run=null; words(false); rest(); }
  function stop(){
    if(!run) return;
    halt(); delete runs[id]; place(); tell(__REPLAY__,'off');
  }
  root.__fxHome=function(){ if(run) halt(); else if(g('hit')) out(); };
  // Every other event goes through here, so a replay never outlives a click.
  function send(ev,v){ stop(); tell(ev,v); }
  function play(){ if(run) stop(); else start(performance.now()); }
  function start(t0){
    var still=window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches;
    var jumps=still ? Math.max(1,Math.ceil(D.span/__JUMP__)) : 0;
    run={t0:t0,p:-1,raf:0}; runs[id]={t0:t0,root:root,of:D.of};
    words(true); begin(); tell(__REPLAY__,'on');
    (function tick(now){
      if(!run) return;
      if(!document.body.contains(root)){
        run=null;                       // unless a new fragment has carried on
        if(runs[id]&&runs[id].root===root) tell(__REPLAY__,'off');
        return;
      }
      var p=Math.max(0,(now-run.t0)/(__SEC__*1000));
      if(p>=1){ stop(); return; }
      if(jumps) p=Math.floor(p*jumps)/jumps;
      if(p!==run.p){ run.p=p; frame(p); }
      run.raf=requestAnimationFrame(tick);
    })(run.t0);
  }
  // The moving edge and its time, which changes side near the right end.
  function edge(x,label,x0,x1){
    var flip=x>x0+(x1-x0)*0.86;
    set('edge',{x1:x.toFixed(1),x2:x.toFixed(1)});
    set('clock',{x:(flip?x-8:x+8).toFixed(1),'text-anchor':flip?'end':'start'});
    put('clock',label); follow(x);
  }
  if(g('play')) g('play').addEventListener('click', play);

  // A repaint replaces the whole fragment, so focus is put back by id.
  var kept=window.__fxFocus=window.__fxFocus||{};
  root.addEventListener('focusin', function(e){
    if(e.target.id) kept[id]={at:e.target.id,keys:e.target.matches(':focus-visible')};
  });
  root.addEventListener('focusout', function(){
    setTimeout(function(){
      if(document.body.contains(root)&&!root.contains(document.activeElement)) delete kept[id];
    },0);
  });
  function resume(){
    var last=runs[id]; delete runs[id];
    if(!last) return;
    if(g('play')&&last.of===D.of&&performance.now()-last.t0<__CATCH__*1000) start(last.t0);
    else tell(__REPLAY__,'off');
  }
  function refocus(){
    var k=kept[id], e=k&&document.getElementById(k.at);
    if(!e||document.activeElement!==document.body) return;
    var keys=k.keys;
    e.focus({preventScroll:true,focusVisible:keys});
    if(kept[id]) kept[id].keys=keys;
  }
"""


def _lit(value):
    """``value`` as a JavaScript literal that cannot close a script tag."""
    return json.dumps(value, separators=(",", ":")).replace("</", "<\\/")


def script(uid, payload, body):
    """``COMMON_JS`` and the panel's ``body`` with every value inlined as JSON."""
    out = ("(function(){\n  var id=__ID__, D=__DATA__;\n" + COMMON_JS + body
           + "\n  place(); refocus(); resume();\n})();")
    for name, value in (
            ("__STOP__", _p.STOP_LABEL), ("__PLAY__", _p.REPLAY_LABEL),
            ("__STOP_ICON__", _p.STOP_ICON), ("__PLAY_ICON__", _p.PLAY_ICON),
            ("__REPLAY__", REPLAY_EVENT), ("__JUMP__", REDUCED_STEP_MIN),
            ("__SEC__", PLAY_SEC), ("__CATCH__", CATCH_SEC),
            ("__AXIS__", AXIS_PX), ("__WIDE__", _p.CHART_WIDE), ("__ID__", _fx._id(uid)),
            # last, so nothing inside the data is ever read as a placeholder
            ("__DATA__", payload)):
        out = out.replace(name, _lit(value))
    return out
