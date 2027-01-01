// The rowing page's training logic, without any drawing: the plan as a list of parts, and the
// countdown that follows the live values. Also loaded by Node for the tests.
(function (root) {
  "use strict";

  var EASY_SPEED = 2.9;   // m/s assumed for pauses, warm-up and cool-down when estimating

  function dots(n) { return String(Math.round(n)).replace(/\B(?=(\d{3})+$)/g, "."); }
  function metres(n) { return dots(n) + " m"; }
  function clock(x) {
    x = Math.max(0, Math.round(x));
    var p = function (n) { return (n < 10 ? "0" : "") + n; };
    var h = Math.floor(x / 3600), m = Math.floor(x / 60) % 60;
    return h ? h + ":" + p(m) + ":" + p(x % 60) : m + ":" + p(x % 60);
  }
  function span(x) { return x < 60 ? x + " s" : x % 60 ? clock(x) + " min" : x / 60 + " min"; }
  // a difference between two times: "9 s", from a minute on "2:06"
  function gap(x) { x = Math.round(Math.abs(x)); return x < 60 ? x + " s" : clock(x); }
  function amount(p) { return p.s ? span(p.s) : metres(p.m); }

  var DEFAULTS = {
    free: {},
    distance: { m: 5000, pace: 130 },
    time: { min: 30, pace: 135 },
    pyramid: { unit: "time", lo: 60, hi: 240, rest: 60, rule: "half", warm: 5, cool: 5, pace: 125, own: {} },
    hiit: { hard: 40, easy: 20, rounds: 10, warm: 5, cool: 5, pace: 115, own: {} },
    // your own steps: each a time (s) or a distance (m), with a target in % of the FTP or a pace
    steps: { by: "power", list: [{ s: 600, pct: 60 }, { s: 1200, pct: 90 }, { s: 300, pct: 50 }, { s: 1200, pct: 90 }, { s: 300, pct: 45 }] }
  };

  // The training as a list of parts. Every part ends after s seconds or m metres; h is its height
  // in the drawing, est its estimated time, key names the parts that can be changed one by one.
  function build(type, c) {
    var out = [], own = c.own || {}, i;
    function add(k, name, size, h, key) {
      var change = (key && own[key]) || {};
      var s = size.s ? change.len || size.s : 0, m = size.m ? change.len || size.m : 0;
      var pace = k === "work" ? change.pace || c.pace : 0;
      out.push({ k: k, name: name, s: s, m: m, h: h, est: s || m / (pace ? 500 / pace : EASY_SPEED),
                 pace: pace, key: key || "", own: !!(key && own[key]) });
      return out[out.length - 1];
    }
    if (type === "distance") for (i = c.m; i > 0; i -= 500) add("work", "Row", { m: Math.min(500, i) }, 72);
    if (type === "time") for (i = c.min; i > 0; i -= 5) add("work", "Row", { s: Math.min(5, i) * 60 }, 72);
    if (type !== "pyramid" && type !== "hiit") return out;
    if (c.warm) add("warm", "Warm-up", { s: c.warm * 60 }, 34, "warm");
    if (type === "hiit") {
      for (i = 1; i <= c.rounds; i++) {
        add("work", "Hard " + i + " of " + c.rounds, { s: c.hard }, 100, "w" + i);
        if (i < c.rounds && c.easy) add("rest", "Pause", { s: c.easy }, 18, "p" + i);
      }
    } else {
      var up = [];
      for (i = c.lo; i <= c.hi; i += c.lo) up.push(i);
      var steps = up.concat(up.slice(0, -1).reverse());
      steps.forEach(function (x, j) {
        var step = add("work", "Step " + (j + 1) + " of " + steps.length, c.unit === "dist" ? { m: x } : { s: x },
                       30 + 70 * x / c.hi, "w" + (j + 1));
        var pause = c.rule === "fixed" ? c.rest :
          Math.max(10, Math.round(step.est * (c.rule === "half" ? 0.5 : 1) / 5) * 5);
        if (j < steps.length - 1 && pause) add("rest", "Pause", { s: pause }, 14, "p" + (j + 1));
      });
    }
    if (c.cool) add("cool", "Cool-down", { s: c.cool * 60 }, 34, "cool");
    return out;
  }
  function planSeconds(parts) { return parts.reduce(function (a, p) { return a + p.est; }, 0); }
  function planMetres(parts) {
    return parts.reduce(function (a, p) { return a + (p.m || p.s * (p.pace ? 500 / p.pace : EASY_SPEED)); }, 0);
  }

  // --- the running training ---------------------------------------------------------------
  // A plain object, so it can be kept in localStorage and picked up again after a reload.
  // record: seconds (distance) or metres (time) to beat, 0 without one.
  function newRun(type, parts, record, planTime) {
    return { type: type, parts: parts, record: record || 0, planTime: planTime, i: 0, partT: 0, partD: 0,
             base: null, last: null, t0: 0, t: 0, d: 0, started: false, fin: null, marks: [], hrs: [],
             split: 0, splitT: 0, strokes: [], peak: 0, seen: 0, ended: false };
  }
  function whole(run) { return run.type === "distance" || run.type === "time"; }

  function endPart(run, t, d) {
    run.marks.push([Math.round(t * 10) / 10, Math.round(d * 10) / 10]);
    run.i++; run.partT = t; run.partD = d;
    if (run.i >= run.parts.length) run.fin = { t: t, d: d };
  }

  // New live values ({distance_m, strokes, kcal, ...}) at time now (ms). true if a part ended.
  // ago: seconds since the Pi saw this session start, when the page was away at that moment.
  function feed(run, v, now, ago) {
    if (!v || run.ended) return false;
    var prev = run.last, ends = run.i;
    if (!run.started) {
      // wait for the first stroke; the rower's totals are where this training starts from
      if (!run.base || v.distance_m <= run.base.distance_m && v.strokes <= run.base.strokes) {
        run.base = run.last = { distance_m: v.distance_m, strokes: v.strokes, kcal: v.kcal };
        run.seen = now;
        return false;
      }
      run.started = true;
      run.t0 = now - 1000 - (ago > 3 ? ago * 1000 : 0);     // the values are up to a second old
      run.hrs = []; prev = run.base;
    }
    if (v.distance_m < run.last.distance_m - 10) {       // the monitor was reset: carry on from here
      run.base = { distance_m: v.distance_m - run.d, strokes: v.strokes, kcal: v.kcal - (run.last.kcal - run.base.kcal) };
    }
    var d0 = run.d, t0 = run.seenT || 0;
    var d = Math.max(run.d, v.distance_m - run.base.distance_m), t = (now - run.t0) / 1000;
    advance(run, t0, d0, t, d);
    // time of the last full 500 m
    var mark = Math.floor(d / 500) * 500;
    if (mark > Math.floor(d0 / 500) * 500) {
      var at = t0 + (t - t0) * (mark - d0) / (d - d0);
      run.split = at - run.splitT; run.splitT = at;
    }
    run.t = t; run.d = d;
    if (d > d0) run.seenT = t;       // distances come in steps: measure from the last step
    run.last = { distance_m: v.distance_m, strokes: v.strokes, kcal: v.kcal };
    if (v.heart_rate > 0) {
      var h = run.hrs[run.hrs.length - 1];
      if (!h || t - h[0] >= 2) run.hrs.push([Math.round(t), v.heart_rate]);
    }
    if (v.ratio) run.ratio = true;       // this rower tells it: its place stays, also in a rest
    addStroke(run, v);
    setBehind(run);
    return run.i !== ends;
  }

  // The clock moves on between two values. true if a part ended.
  function tick(run, now) {
    if (!run.started || run.ended) return false;
    var ends = run.i;
    run.t = Math.max(run.t, (now - run.t0) / 1000);
    advance(run, run.t, run.d, run.t, run.d);
    setBehind(run);
    return run.i !== ends;
  }

  // Closes every part that ended on the way from (t0, d0) to (t, d), at the moment it ended.
  function advance(run, t0, d0, t, d) {
    for (var p = run.parts[run.i]; p; p = run.parts[run.i]) {
      if (p.s) {
        var te = run.partT + p.s;
        if (t < te) return;
        endPart(run, te, t > t0 ? Math.max(run.partD, d0 + (d - d0) * Math.max(0, te - t0) / (t - t0)) : d);
      } else {
        var de = run.partD + p.m;
        if (d < de) return;
        endPart(run, d > d0 ? Math.max(run.partT, t0 + (t - t0) * (de - d0) / (d - d0)) : t, de);
      }
    }
  }

  // --- the race against the target pace ------------------------------------------------------
  // The target is a second boat that rows at exactly the target pace, or at the average pace of your best
  // row at this distance or time (run.best; the parts then have that pace). In a distance or time training
  // it starts with you, in the others with every hard block. null without a target.
  // lead: metres you are ahead (below 0: behind), secs: the same in seconds at the target pace.
  function ahead(run) {
    var p = run.parts[run.i];
    if (run.alone || !p || !p.pace || p.norace || !run.started) return null;
    // Your distance comes in steps, about once a second: compare at the last step, or the other boat
    // would always look a bit too far ahead. When you stop, it rows on.
    var at = Math.max(run.seenT || 0, run.t - 1.5), all = whole(run), speed = 500 / p.pace;
    var lead = run.d - (all ? 0 : run.partD) - speed * Math.max(0, at - (all ? 0 : run.partT));
    return { lead: lead, secs: lead / speed };
  }
  // Red once you are half a second behind, green again when level: no flicker around the target
  function setBehind(run) { var a = ahead(run); run.behind = !!a && a.secs < (run.behind ? 0 : -0.5); }

  // Was a finished part rowed at the target pace or faster? In whole seconds, as the paces are shown.
  function kept(run, i) {
    var p = run.parts[i], m = run.marks[i], from = i ? run.marks[i - 1] : [0, 0];
    return !!p.pace && !!m && m[1] > from[1] && Math.round((m[0] - from[0]) / (m[1] - from[1]) * 500) <= Math.round(p.pace);
  }

  // For the bar: how full every part is with you (me) and with the other boat (boat), 0 to 1.
  // won: true or false once a part with a target is finished. null without a race
  // (run.alone: it is switched off).
  function race(run) {
    if (run.alone || !run.parts.some(function (p) { return p.pace; })) return null;
    var a = ahead(run), all = whole(run), from = 0;
    var share = function (x, size) { return Math.min(1, Math.max(0, x / size)); };
    return { ahead: a, behind: !!run.behind, parts: run.parts.map(function (p, i) {
      var size = p.m || p.s, start = all ? from : p.m ? run.partD : run.partT, me = p.m ? run.d : run.t;
      from += size;
      var here = all || i === run.i;
      return { pace: p.norace ? 0 : p.pace, won: i < run.i && p.pace && !p.norace ? kept(run, i) : null,
        me: i < run.i ? 1 : i > run.i ? 0 : share(me - start, size),
        boat: a && here ? share(me - (p.m ? a.lead : a.secs) - start, size) : i < run.i ? 1 : 0 };
    }) };
  }

  function skip(run) { if (run.started && run.parts[run.i] && !whole(run)) endPart(run, run.t, run.d); }

  // The last strokes with a force curve: the curve changes with every stroke.
  function addStroke(run, v) {
    var f = v.force_curve;
    if (!f || !f.length || !v.stroke_length_cm) return;
    var last = run.strokes[run.strokes.length - 1];
    var same = last && last.f.join() === f.join();
    var st = { f: f, len: v.stroke_length_cm / 100, work: v.work_j, spm: v.spm, peak: Math.max.apply(null, f) };
    run.peak = Math.max(run.peak || 0, st.peak);          // the strongest of the whole session sets the force axis
    if (same) run.strokes[run.strokes.length - 1] = st;   // length and work can arrive a moment later
    else { run.strokes = run.strokes.slice(-5).concat([st]); run.n = (run.n || 0) + 1; }
  }

  // Seconds until so many metres are rowed. The distance comes in steps, about once a second: what was
  // rowed since the last one counts too, but not more than a second of it (the rower may have stopped).
  function secondsFor(run, m, speed) { return speed > 0 ? m / speed - Math.min(1, run.t - (run.seenT || 0)) : 99; }

  // 3, 2, 1 before the end of a training: the moment to stop the watch, so its time is right.
  function toTheEnd(run, o, secs) {
    o.three = run.started && secs <= 3; o.count = Math.max(0, Math.ceil(secs));
    o.countName = o.count ? "Stop watch in" : "Stop watch now";
  }

  // The average power of the last 10 s: the power zone would jump with every stroke. 0 without power
  function steadyPower(run, watts) {
    var list = run.power = (run.power || []).filter(function (x) { return x[0] > run.t - 10 && x[0] <= run.t; });
    if (!(watts > 0)) return 0;
    if (!list.length || run.t - list[list.length - 1][0] >= 0.5) list.push([run.t, watts]);
    return list.reduce(function (a, x) { return a + x[1]; }, 0) / list.length;
  }

  function sum(parts, key) { return parts.reduce(function (a, p) { return a + (p[key] || 0); }, 0); }

  // What the band at the top says. speed: m/s now, for the time left of a part in metres.
  function band(run, speed) {
    var p = run.parts[run.i], next = run.parts[run.i + 1], has = run.parts.length > 0;
    var isD = run.type === "distance", all = whole(run), rec = run.record;
    var o = { hard: !!p && p.k === "work" && !p.low, parts: has && !all && !!p, three: false, side: clock(Math.floor(run.t)),
              sideName: "Time", head: "", big: "", line: "", line2: "", totalLeft: "", part: 0 };
    if (!has) { o.head = "Distance"; o.big = metres(Math.floor(run.d)); return o; }
    var doneT = run.t - run.partT, doneD = run.d - run.partD;
    if (p) o.part = Math.min(1, p.s ? doneT / p.s : doneD / p.m);
    if (all) {
      var total = isD ? sum(run.parts, "m") : sum(run.parts, "s");
      if (run.fin) {
        var f = run.fin, better = rec ? (isD ? rec - f.t : f.d - rec) : 0;
        var by = isD ? gap(better) : metres(Math.abs(better));
        o.hard = !run.apart && (!rec || better > 0);
        o.head = o.hard ? "New record" : "Finished";
        o.big = isD ? clock(f.t) : metres(f.d);
        o.line = run.apart ? "Not counted for your records" : !rec ? "Your first one at this " + run.type : better > 0 ? by + " better than before" : by + " short of your record";
        o.line2 = "Saving your session…";
        if (isD) { o.sideName = "Average pace"; o.side = clock(f.t / f.d * 500); }
        return o;
      }
      var left = Math.max(0, total - (isD ? run.d : run.t)), share = (isD ? run.d : run.t) / total;
      var last = left <= (isD ? 500 : 120);
      o.head = "To go"; o.hard = last;
      o.big = isD ? metres(Math.ceil(left)) : clock(Math.ceil(left));
      if (!run.started) return o;
      toTheEnd(run, o, isD ? secondsFor(run, left, speed) : left);
      var v = run.t > 20 && run.d > 0 ? run.d / run.t : speed;
      if (v > 0) {
        var end = isD ? run.t + left / v : run.d + left * v;
        var lead = !rec ? 0 : isD ? rec * share - run.t : run.d - rec * share, L = Math.round(Math.abs(lead));
        o.line = "Finish " + (isD ? "in " + clock(end) : "at " + metres(end)) +
          (!rec || run.best ? "" : L < 1 ? ", level with your record" : ", " + (isD ? gap(L) : metres(L)) + (lead > 0 ? " ahead of" : " behind") + " your record");
      }
      if (left <= (isD ? 1000 : 300) && total > (isD ? 1000 : 300)) o.line2 = isD ? "Last 1.000 m, start to push" : "Last 5 minutes, start to push";
      if (last && left <= (isD ? 100 : 20)) o.line2 = "Everything you have left!";
      else if (last && total > (isD ? 500 : 120)) o.line2 = isD ? "Last 500 m, empty the tank!" : "Last 2 minutes, empty the tank!";
      var boat = ahead(run);
      if (boat) {
        var g = Math.round(Math.abs(isD ? boat.secs : boat.lead)), other = run.best ? "your record" : "the target";
        o.gap = !g ? "level with " + other : (isD ? gap(g) : metres(g)) + (boat.lead > 0 ? " ahead of" : " behind") + " " + other;
        // beside the push message, without its "Last 500 m": there is no room for both
        o.line2 = o.line2.replace(/^Last .*?, /, "").replace(/!?$/, o.line2 ? ", " : "") + o.gap;
        o.line2 = o.line2[0].toUpperCase() + o.line2.slice(1);
      }
      return o;
    }
    if (!p) { o.head = "Training done"; o.big = metres(Math.floor(run.d)); o.line = "Saving your session…"; return o; }
    o.head = p.name + (p.pct ? ", " + p.pct + " %" : "");
    var secs = p.s ? p.s - doneT : next ? (speed > 0 ? (p.m - doneD) / speed : 99) : secondsFor(run, p.m - doneD, speed);
    o.big = p.s ? clock(Math.ceil(secs)) : metres(Math.ceil(p.m - doneD));
    o.line = next ? "Next: " + next.name.toLowerCase() + (next.k === "work" ? ", " : " ") + amount(next) + (next.pct ? " at " + next.pct + " %" : "") : "Last part";
    o.count = Math.max(1, Math.ceil(secs));
    o.three = run.started && secs <= 3;
    o.countName = next && next.k === "work" ? "Get ready" : "Next in";
    if (!next) toTheEnd(run, o, secs);
    o.totalLeft = clock(Math.max(0, planSeconds(run.parts.slice(run.i)) - o.part * p.est)) + " left in total";
    return o;
  }

  root.RowingEngine = { dots: dots, metres: metres, clock: clock, span: span, gap: gap, amount: amount, DEFAULTS: DEFAULTS,
    build: build, planSeconds: planSeconds, planMetres: planMetres, newRun: newRun, whole: whole, feed: feed, tick: tick,
    skip: skip, steadyPower: steadyPower, band: band, race: race };
  if (typeof module !== "undefined") module.exports = root.RowingEngine;
})(typeof window !== "undefined" ? window : globalThis);
