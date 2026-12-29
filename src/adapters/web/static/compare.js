// Two to four trainings side by side (#compare=... on the Trainings page): their numbers, the graphs over
// each other, how far one was in front of the other, strokes, power curves, zones and 500 m splits.
// app.js loads the trainings and calls PiRowFloCompare.draw(). One of them, the base, is what the others
// are compared with. Older trainings have less: without their seconds the 500 m splits have to do.
(function (root) {
  "use strict";
  var Feel = root.PiRowFloFeel;
  var MINUS = "\u2212", DASH = "\u2013", MOST = 4;
  function $(id) { return document.getElementById(id); }
  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return "&#" + c.charCodeAt(0) + ";"; }); }
  function thousands(n) { return String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, "."); }
  function clock(s) {
    s = Math.max(0, Math.round(s));
    var h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60);
    return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(s % 60).padStart(2, "0");
  }
  function tenths(s) { s = Math.round(s * 10) / 10; var r = s % 60; return Math.floor(s / 60) + ":" + (r < 9.95 ? "0" : "") + r.toFixed(1); }
  function mark(i) { return '<i class="sw c' + (i + 1) + '"></i>'; }
  function h(text) { return '<div class="bar"><h3>' + text + "</h3></div>"; }
  // "+12 W", or "same" when nothing of the difference is left in the text
  function signed(d, text) { var t = text(Math.abs(d)); return /[1-9]/.test(t.replace(/\/500 m/, "")) ? (d < 0 ? MINUS : "+") + t : "same"; }
  function fixed(n, unit) { return function (v) { return v.toFixed(n) + (unit || ""); }; }
  function ratio(v) { return "1 : " + v.toFixed(1); }
  function litres(v) { return Math.round(v * 10) / 10 + " L"; }
  function most(list) { return Math.max.apply(null, list); }
  function least(list) { return Math.min.apply(null, list); }

  var set = [], base = null, over = "distance", shown = [], sameM = false, sameS = false;

  // ---- one training ----
  // x: {d: the saved training, g: its values over time or null (/graphs), what, kind, day, hour, rower}
  function read(x) {
    var d = x.d, r = d.rowing || {}, e = d.extras || {}, ld = d.load || {}, force = r.force && r.force.avg, hr = d.avg_hr || null;
    var t = {
      what: x.what, kind: x.kind, type: x.type, day: x.day, hour: x.hour, rower: x.rower, sr: ["sr", "pmusb", "pmble"].indexOf(d.interface) >= 0, who: d.athlete ? d.athlete.name : "Guest", g: x.g,
      start: d.start, m: d.distance_m, s: Math.round(d.duration_s), pace: d.pace_s || null, w: d.avg_watts || null, hr: hr, spm: d.avg_spm || null, maxw: d.max_watts || null, maxhr: d.max_hr || null,
      kg: +wattsPerKg(d) || null, beat: +wattsPerBeat(d) || null, strokes: d.strokes || null, dps: d.strokes ? d.distance_m / d.strokes : null, kcal: d.kcal || null, water: d.water_l || null,
      pull: e.drive_s || null, rec: e.recovery_s || null, ratio: e.drive_s && e.recovery_s ? e.recovery_s / e.drive_s : null, rhythm: x.g && x.g.rhythm || [], np: ld.np || null, tss: ld.tss == null ? null : ld.tss, force: force, fmean: e.stroke_length_cm ? e.work_j / e.stroke_length_cm * 100 : null,
      curve: x.g && x.g.curve && x.g.curve.length > 1 ? x.g.curve : null, laps: d.splits || []
    };
    t.hz = ld.hr_zones ? ld.hr_zones.time_s.slice() : null;
    if (t.hz && t.hz.length === 6) { t.hz[1] += t.hz[0]; t.hz.shift(); }          // below zone 1 counts as zone 1
    t.pz = ld.power_zones ? ld.power_zones.time_s : null;
    [["hz"], ["pz"]].forEach(function (k) { if (t[k] && !t[k].some(Boolean)) t[k] = null; });
    // the way: [seconds, metres] from the start to the end
    var pts = [[0, 0]];
    if (x.g && x.g.metres) x.g.metres.forEach(function (m, i) { pts.push([Math.min(x.g.seconds, (i + 1) * x.g.step), m]); });
    else t.laps.forEach(function (l) { pts.push([l.total_s, l.distance_m]); });
    t.way = pts.filter(function (p, i) { return !i || p[0] < t.s && p[1] < t.m; }).concat([[t.s, t.m]]);
    return t;
  }
  function along(pts, x, from, to) {      // the value at x on a line through these points
    var lo = 1, hi = pts.length - 1;
    while (lo < hi) { var mid = (lo + hi) >> 1; if (pts[mid][from] < x) lo = mid + 1; else hi = mid; }
    var a = pts[lo - 1], b = pts[lo], wide = b[from] - a[from];
    return wide > 0 ? a[to] + (b[to] - a[to]) * Math.max(0, Math.min(1, (x - a[from]) / wide)) : b[to];
  }
  function timeAt(t, m) { return along(t.way, m, 1, 0); }
  function metresAt(t, s) { return along(t.way, s, 0, 1); }

  function name(t) {      // short enough for a column: the day, and what else it takes to tell them apart
    var out = t.date, two = set.filter(function (x) { return x.date === t.date; }).length > 1;
    if (two) out += " " + t.hour;
    return out + (set.some(function (x) { return x.who !== t.who; }) ? ", " + t.who : "");
  }

  // ---- the numbers. better: 1 = more is better, -1 = less, 0 = just different ----
  function numbers() {
    return [
      { name: "Distance", unit: "m", get: "m", show: thousands, diff: function (v) { return thousands(v) + " m"; }, better: sameS ? 1 : 0 },
      { name: "Time", unit: "", get: "s", show: clock, diff: function (v) { return v < 59.5 ? Math.round(v) + " s" : clock(v); }, better: sameM ? -1 : 0 },
      { name: "Pace", unit: "/500 m", get: "pace", show: tenths, diff: fixed(1, " s"), better: -1 },
      { name: "Power", unit: "W", get: "w", show: Math.round, diff: fixed(0, " W"), better: 1 },
      { name: "Power per kg", unit: "W/kg", get: "kg", show: fixed(2), diff: fixed(2), better: 1 },
      { name: "Heart rate", unit: "bpm", get: "hr", show: Math.round, diff: fixed(0, " bpm"), better: 0 },
      { name: "Stroke rate", unit: "spm", get: "spm", show: fixed(1), diff: fixed(1, " spm"), better: 0 },
      { name: "Watts per beat", unit: "", get: "beat", show: fixed(2), diff: fixed(2), better: 1 },
      { name: "Max power", more: 1, unit: "W", get: "maxw", show: Math.round, diff: fixed(0, " W"), better: 1 },
      { name: "Max heart rate", more: 1, unit: "bpm", get: "maxhr", show: Math.round, diff: fixed(0, " bpm"), better: 0 },
      { name: "Strokes", more: 1, unit: "", get: "strokes", show: thousands, diff: thousands, better: 0 },
      { name: "Distance per stroke", more: 1, unit: "m", get: "dps", show: fixed(2), diff: fixed(2, " m"), better: 1 },
      { name: "Average pull", more: 1, unit: "s", get: "pull", show: fixed(1), diff: fixed(1, " s"), better: 0 },
      { name: "Average recovery", more: 1, unit: "s", get: "rec", show: fixed(1), diff: fixed(1, " s"), better: 0 },
      { name: "Average pull to recovery", more: 1, unit: "", get: "ratio", show: ratio, diff: fixed(1), better: 0 },
      { name: "Calories", more: 1, unit: "kcal", get: "kcal", show: Math.round, diff: fixed(0, " kcal"), better: 0 },
      { name: "Normalized power (NP)", more: 1, unit: "W", get: "np", show: Math.round, diff: fixed(0, " W"), better: 1 },
      { name: "Training load (TSS)", more: 1, unit: "", get: "tss", show: Math.round, diff: fixed(0), better: 0 },
      { name: "Water level", more: 1, unit: "L", get: "water", show: String, diff: litres, better: 0 }
    ].filter(function (n) { return set.some(function (t) { return t[n.get] != null; }); });
  }
  function shownOf(n, t) {       // as it is shown, so that the difference fits the numbers beside it
    var v = t[n.get];
    return v == null ? null : n.get === "pace" || n.get === "spm" || n.get === "pull" || n.get === "rec" || n.get === "ratio" ? Math.round(v * 10) / 10 : n.get === "dps" ? Math.round(v * 100) / 100 : n.get === "kg" || n.get === "beat" || n.get === "water" ? v : Math.round(v);
  }
  function difference(a, b, text, better, tag) {
    if (a == null || b == null) return "<" + tag + "></" + tag + ">";
    var out = signed(a - b, text);
    return "<" + tag + ' class="d' + (out !== "same" && (a - b) * better > 0 ? " better" : "") + '">' + out + "</" + tag + ">";
  }
  function diffOf(n, t, tag) { return difference(shownOf(n, t), shownOf(n, base), n.diff, n.better, tag); }

  function head(first) {
    return "<thead><tr><th>" + first + "</th>" + set.map(function (t, i) { return "<th>" + mark(i) + esc(name(t)) + "</th>"; }).join("") + (set.length === 2 && first ? "<th>Difference</th>" : "") + "</tr></thead>";
  }
  function table(first, rows) {      // rows: [name, [text or null, ...], the cell with the difference]
    return '<table class="ctab wide n' + set.length + '">' + head(first) + "<tbody>" + rows.map(function (r) {
      return "<tr><td>" + r[0] + "</td>" + r[1].map(function (v) { return "<td>" + (v == null ? DASH : v) + "</td>"; }).join("") + (set.length === 2 ? r[2] || "<td></td>" : "") + "</tr>";
    }).join("") + "</tbody></table>";
  }
  function other() { return set[0] === base ? set[1] : set[0]; }      // the newest one that is not the base

  function drawTop() {
    var ns = numbers(), main = ns.filter(function (n) { return !n.more; }), alike = set.every(function (t) { return t.what === set[0].what; });
    $("c-title").textContent = alike ? set.length + " × " + set[0].kind : set.length + " trainings";
    $("c-verdict").textContent = verdict();
    $("c-water").innerHTML = water();
    $("c-water").hidden = !$("c-water").innerHTML;
    var val = function (n, t) { return t[n.get] == null ? DASH : n.show(t[n.get]) + (n.unit && n.get !== "pace" && n.get !== "kg" ? "<i> " + n.unit + "</i>" : ""); };
    var title = function (n) { return n.name + (n.get === "pace" ? " /500 m" : ""); };
    $("c-rows").className = "krows k" + main.length;
    $("c-rows").innerHTML = '<div class="krow names"><span></span>' + main.map(function (n) { return "<span>" + title(n) + "</span>"; }).join("") + "</div>" + set.map(function (t, i) {
      var kind = alike ? "" : esc(t.kind);
      return '<div class="krow"><div class="who"><b>' + mark(i) + esc(name(t)) + "</b>" + (t === base ? "<small>" + (kind && kind + ", ") + "compared with this</small>" : set.length > 2 ? '<button type="button" data-base="' + i + '">' + (kind && kind + ", ") + "compare with this</button>" : "<small>" + kind + "</small>") + "</div>" +
        main.map(function (n) { return '<div><span class="num">' + val(n, t) + "</span>" + (t === base ? "<small></small>" : diffOf(n, t, "small")) + "</div>"; }).join("") + "</div>";
    }).join("");
    var pair = set.length === 2 && other();        // two trainings: the difference stands under the name, so both numbers are on one line
    $("c-table").className = "ctab ktab n" + set.length;
    $("c-table").innerHTML = head("") + "<tbody>" + (alike ? "" : "<tr><td>Training</td>" + set.map(function (t) { return "<td>" + esc(t.kind) + "</td>"; }).join("") + "</tr>") +
      main.map(function (n) { return "<tr><td>" + title(n) + (pair ? diffOf(n, pair, "small") : "") + "</td>" + set.map(function (t) { return '<td><span class="num">' + val(n, t) + "</span>" + (pair || t === base ? "" : diffOf(n, t, "small")) + "</td>"; }).join("") + "</tr>"; }).join("") + "</tbody>";
    $("c-legend").innerHTML = set.map(function (t, i) { return "<span>" + mark(i) + esc(name(t)) + (alike ? "" : ", " + esc(t.kind)) + "</span>"; }).join("");
    $("c-over").querySelectorAll("button").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.v === over)); });
    return ns;
  }

  // More water makes a stroke heavier, so it belongs to the result (water rowers with a level under Maintenance)
  function water() {
    var known = set.filter(function (t) { return t.water; });
    if (!known.length) return "";
    if (known.length === set.length && known.every(function (t) { return t.water === known[0].water; })) return "Water level: " + litres(known[0].water) + (set.length === 2 ? " both times" : " every time");
    return "<span>Water level:</span>" + set.map(function (t, i) { return "<span>" + mark(i) + esc(name(t)) + " " + (t.water ? "<b>" + litres(t.water) + "</b>" : "not saved") + "</span>"; }).join("");
  }
  function verdict() {      // one sentence, for the newest against the base
    var t = other(), a = name(t), b = name(base), out, bits = [], ds = Math.round(t.s) - Math.round(base.s), dm = Math.round(t.m) - Math.round(base.m);
    var dw = t.w && base.w ? t.w - base.w : 0, dh = t.hr && base.hr ? t.hr - base.hr : null;
    if (sameM) out = !ds ? a + " took the same time as " + b : a + " was " + (Math.abs(ds) < 60 ? Math.abs(ds) + " s " : clock(Math.abs(ds)) + " min ") + (ds < 0 ? "faster" : "slower") + " than " + b;
    else if (sameS) out = a + " went " + thousands(Math.abs(dm)) + " m " + (dm > 0 ? "further" : "less far") + " than " + b;
    else if (t.pace && base.pace) out = t.pace.toFixed(1) === base.pace.toFixed(1) ? a + " had the same pace as " + b : a + " was " + Math.abs(t.pace - base.pace).toFixed(1) + " s per 500 m " + (t.pace < base.pace ? "faster" : "slower") + " than " + b;
    else return "";
    if (dw) bits.push(Math.abs(dw) + " W " + (dw > 0 ? "more" : "less"));
    if (dh != null) bits.push(dh ? "a heart rate " + Math.abs(dh) + " bpm " + (dh > 0 ? "higher" : "lower") : "the same heart rate");
    return out + (bits.length ? ", with " + bits.join(" and ") : "") + ".";
  }

  // ---- the graphs over each other ----
  function end() { return most(set.map(function (t) { return over === "distance" ? t.m : t.s; })); }
  function gapPoints(t) {      // in front of the base: seconds at each distance, or metres at each moment
    var last = over === "distance" ? (sameM ? base.m : Math.min(t.m, base.m)) : Math.min(t.s, base.s), out = [], i, x;
    for (i = 0; i <= 200; i++) { x = last * i / 200; out.push([x, over === "distance" ? timeAt(base, x) - timeAt(t, x) : metresAt(t, x) - metresAt(base, x)]); }
    return out;
  }
  function gapWords(v) {
    v = Math.round(v);
    return v ? (over === "time" ? thousands(Math.abs(v)) + " m" : Math.abs(v) > 59 ? clock(Math.abs(v)) + " min" : Math.abs(v) + " s") + (v > 0 ? " in front" : " behind") : "level";
  }
  function place(x) { return over === "distance" ? thousands(x) + " m" : clock(x); }
  function gapSays() {      // the gap in words: early on, where they were level, and at the end
    if (set.length > 2) return "As if all had started together. The line at 0 is " + name(base) + ".";
    var t = other(), g = gapPoints(t), last = g[200], soon = over === "distance" ? 500 : 300, words = [], from = 0;
    if (last[0] >= soon * 2) {
      var early = g[Math.round(soon / last[0] * 200)];
      words.push(gapWords(early[1]) + " at " + place(soon));
      g.forEach(function (p, i) { if (p[1] * last[1] <= 0) from = i; });
      if (Math.round(early[1]) * Math.round(last[1]) < 0) words.push("level at " + place(over === "distance" ? Math.round(g[from][0] / 50) * 50 : g[from][0]));
    }
    return "If both had started together, " + name(t) + " was " + words.concat([gapWords(last[1]) + " " + gapEnd(t)]).join(", ") + ".";
  }
  function gapEnd(t) { var a = over === "distance" ? [t.m, base.m] : [t.s, base.s]; return over === "distance" && sameM || Math.abs(a[0] - a[1]) < 1.5 ? "at the end" : "at " + place(least(a)); }

  function series(t, key, split) {      // [[x from, x to, value or null], ...] over distance or time
    var out = [], from = 0;
    if (!t.g) {                         // one step for every 500 m
      if (!split) return null;
      t.laps.forEach(function (l) { var to = over === "distance" ? l.distance_m : l.total_s; out.push([from, to, split(l) || null]); from = to; });
    } else {
      var v = t.g[key] || [], wide = Math.max(1, Math.round(v.length / 200)), i, j, n, sum;
      for (i = 0; i < v.length; i++) {      // a little smoothed, so that lines over each other stay readable
        var s = Math.min(t.s, (i + 1) * t.g.step), to = over === "distance" ? metresAt(t, s) : s;
        for (sum = n = 0, j = i - wide; j <= i + wide; j++) if (v[j] != null) { sum += v[j]; n++; }
        if (to > from || over === "time") out.push([from, to, v[i] == null ? null : sum / n]);
        from = to;
      }
    }
    return out.some(function (p) { return p[2] > 0; }) ? out : null;
  }
  function drawGraphs() {
    var gap = { name: "Gap to " + name(base), lead: true, unit: "", text: gapWords, least: over === "distance" ? 1 : 5, say: gapSays(), under: "At the end",
      pts: set.map(function (t) { return t === base ? null : gapPoints(t).map(function (p, i, a) { return [p[0], (a[i + 1] || p)[0], p[1]]; }); }) };
    gap.avg = gap.pts.map(function (p) { return p && p[200][2]; });
    if (set.length === 2) gap.under = gapEnd(other()).replace("at", "At");
    function one(title, unit, key, avg, text, least, split, down) {
      return { name: title, unit: unit, text: text, least: least, down: down, under: "Average", avg: set.map(function (t) { return t[avg]; }), pts: set.map(function (t) { return series(t, key, split); }) };
    }
    shown = [gap,
      one("Pace", "/500 m", "pace_s", "pace", clock, 5, function (l) { return l.pace_s; }, true),
      one("Power", "W", "watts", "w", Math.round, 10, function (l) { return l.watts; }),
      one("Heart rate", "bpm", "hr", "hr", Math.round, 10, function (l) { return l.hr; }),
      one("Stroke rate", "spm", "spm", "spm", fixed(1), 5, function (l) { return l.spm; }),
      one("Force", "N", "force", "fmean", Math.round, 10),
      one("Distance per stroke", "m", "stroke_m", "dps", fixed(2), 1)
    ].filter(function (g) { return g.pts.some(Boolean); });
    $("c-graphs").innerHTML = shown.map(graph).join("");
  }

  function graph(g) {
    var v = [], max = end();
    g.pts.forEach(function (p) { (p || []).forEach(function (q) { if (q[2] != null) v.push(q[2]); }); });
    v.sort(function (a, b) { return a - b; });
    var at = function (q) { return v[Math.round((v.length - 1) * q)]; }, lo = g.lead ? Math.min(0, at(0)) : at(0.01), hi = g.lead ? Math.max(0, at(1)) : at(0.995);      // the odd first stroke doesn't squeeze the rest
    var step = (g.down ? [1, 2, 5, 10, 15, 30, 60, 120, 300, 600] : [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000]).filter(function (n) { return n >= g.least && Math.ceil(hi / n) - Math.floor(lo / n) <= 5; })[0] || 2000;
    lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step; if (hi === lo) hi += step;
    var X = function (x) { return (x / max * 1000).toFixed(1); }, Y = function (n) { var s = Math.max(0, Math.min(1, (n - lo) / (hi - lo))); return ((g.down ? s : 1 - s) * 100).toFixed(1); };
    var grid = "", names = "", ticks = "", n, every = (over === "distance" ? [20, 50, 100, 200, 500, 1000, 2000, 5000, 10000] : [5, 10, 20, 30, 60, 120, 300, 600, 900, 1800, 3600]).filter(function (e) { return max / e <= 6; })[0] || 20000;
    for (n = lo; n <= hi + 1e-6; n += step) {
      grid += "M0 " + Y(n) + "H1000";
      names += '<span style="top: ' + Y(n) + '%">' + (g.down ? clock(n) : g.lead && n ? thousands(Math.abs(n)) + (over === "distance" ? " s" : " m") : thousands(n)) + "</span>";
    }
    for (n = 0; n < max * 0.96; n += every) ticks += '<span style="left: ' + (n / max * 100).toFixed(2) + '%">' + (over === "distance" ? thousands(n) + (n ? "" : " m") : clock(n)) + "</span>";
    var lines = "";
    g.pts.forEach(function (p, i) {
      if (!p) return;
      var d = "", up = false, flat = !set[i].g && !g.lead;
      p.forEach(function (q) {
        if (q[2] == null) { up = false; return; }
        d += (up ? "L" : "M") + (flat ? X(q[0]) + " " + Y(q[2]) + "H" + X(q[1]) : X(g.lead ? q[0] : (q[0] + q[1]) / 2) + " " + Y(q[2]));
        up = true;
      });
      var fill = g.lead && set.length === 2 ? '<path class="gfill c' + (i + 1) + '" d="M0 ' + Y(0) + "L" + d.slice(1) + "V" + Y(0) + 'Z"/>' : "";
      lines = fill + '<path class="l c' + (i + 1) + '" d="' + d + '"/>' + lines;      // the first one on top
    });
    var sides = g.lead ? (hi > 0 ? '<b class="gside up">In front of ' + esc(name(base)) + "</b>" : "") + (lo < 0 ? '<b class="gside down">Behind ' + esc(name(base)) + "</b>" : "") : "";
    var avgs = set.map(function (t, i) { return g.lead && t === base ? null : [i, g.avg[i] == null || !g.avg[i] && !g.lead ? DASH : g.text(g.avg[i])]; }).filter(Boolean), few = set.length < 3 && g.unit;
    var none = set.filter(function (t, i) { return !g.pts[i] && !(g.lead && t === base); });
    return '<section class="graph cmpg n' + set.length + (g.lead ? " lead" : "") + '"><div class="bar"><h3>' + esc(g.name) + '</h3><span class="gnow"></span><span class="gavg">' + avgs.map(function (a) { return "<span>" + mark(a[0]) + a[1] + "</span>"; }).join("") + "</span></div>" + (g.say ? '<p class="gsay">' + esc(g.say) + "</p>" : "") +
      '<div class="gbox"><div class="gy" aria-hidden="true">' + names + '</div><div class="gplot"><svg viewBox="0 0 1000 100" preserveAspectRatio="none" role="img" aria-label="' + esc(g.name + ". " + avgs.map(function (a) { return name(set[a[0]]) + ": " + a[1] + " " + g.unit; }).join(", ")) + '"><path class="ggrid" d="' + grid + '"/>' +
      (g.lead ? '<path class="zero" d="M0 ' + Y(0) + 'H1000"/>' : "") + lines + "</svg>" + sides + '<i class="gcur" hidden></i></div><div class="gbig" aria-hidden="true">' + avgs.map(function (a) { return "<div>" + mark(a[0]) + '<b class="num">' + a[1] + (few ? "<i> " + g.unit + "</i>" : "") + "</b></div>"; }).join("") +
      "<p>" + g.under + (few || !g.unit ? "" : ", " + g.unit) + '</p></div></div><div class="gx" aria-hidden="true">' + ticks + "</div>" + (none.length ? '<p class="note">' + esc(none.map(function (t) { return name(t) + ": " + missing(t, g.name); }).join(" ")) + "</p>" : "") + "</section>";
  }
  function missing(t, what) {
    return what === "Force" && !t.sr ? "no force, it needs a SmartRow or a PM5." : what === "Heart rate" && !t.hr ? "no heart rate." : "not saved for this older training.";
  }

  function point(e) {      // the cursor: the values at one place, in every graph
    var box = e.target.closest(".cmpg"), r = box && box.querySelector(".gplot").getBoundingClientRect(), s = r && (e.clientX - r.left) / r.width;
    if (!r || s < 0 || s > 1) { unpoint(); return; }
    var x = s * end();
    $("c-graphs").querySelectorAll(".cmpg").forEach(function (el, k) {
      var g = shown[k], c = el.querySelector(".gcur");
      c.hidden = false; c.style.left = s * 100 + "%";
      el.querySelector(".gnow").innerHTML = "<span>" + place(x) + "</span>" + set.map(function (t, i) {
        if (!g.pts[i]) return "";
        var p = g.pts[i].filter(function (q) { return x >= q[0] && x <= q[1]; })[0];
        return "<span>" + mark(i) + (p && p[2] != null ? g.text(p[2]) : DASH) + "</span>";
      }).join("");
    });
  }
  function unpoint() {
    $("c-graphs").querySelectorAll(".gcur").forEach(function (c) { c.hidden = true; });
    $("c-graphs").querySelectorAll(".gnow").forEach(function (c) { c.innerHTML = ""; });
  }

  // ---- strokes, power curves, zones, splits ----
  var W = 436, H = 248, F = 15;
  function frame(top, marks, word) {      // the axes of a curve; marks: [share of the width, text]
    var l = F * 2.8, r = W - F * 1.2, t0 = F * 0.8, b = H - F * 2.8, step = [20, 50, 100, 200, 500].filter(function (x) { return top / x <= 5; })[0] || 1000, high = Math.ceil(top / step) * step || step, out = "", n;
    var Y = function (v) { return b - v / high * (b - t0); }, X = function (s) { return l + s * (r - l); };
    var text = function (x, y, anchor, s) { return '<text x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '" text-anchor="' + anchor + '" font-size="' + F + '" fill="var(--muted)">' + s + "</text>"; };
    var rule = function (d) { return '<path d="' + d + '" stroke="var(--line)"/>'; };
    for (n = 0; n <= high; n += step) out += rule("M" + l + " " + Y(n).toFixed(1) + "H" + r) + text(l - 7, Y(n) + 5, "end", n);
    marks.forEach(function (m) { out += rule("M" + X(m[0]).toFixed(1) + " " + t0 + "V" + b) + text(Math.min(X(m[0]), W - F * 1.4), b + F * 1.35, "middle", m[1]); });
    return { svg: out + text((l + r) / 2, H - 4, "middle", word), X: X, Y: Y, axes: { l: l, r: r, t: t0, b: b, high: high } };
  }
  // across: what the width stands for, for the cursor (curveAxes in shared.js)
  function curves(label, f, path, across) {
    return '<p class="gnow"></p><svg class="paces big" ' + curveAxes(f.axes, across) + ' viewBox="0 0 ' + W + " " + H + '" width="100%" role="img" aria-label="' + label + '; the numbers are in the table below">' + f.svg + set.map(function (t, i) { var d = path(t); return d ? '<path class="f c' + (i + 1) + '" d="' + d + '" data-i="' + i + '"/>' : ""; }).reverse().join("") + "</svg>";
  }
  function row(title, get, text, better, diff) {      // a line of a table, with the difference between two
    return [title, set.map(function (t) { var v = get(t); return v == null ? null : text(v); }), set.length === 2 ? difference(get(other()), get(base), diff || text, better, "td") : ""];
  }
  function forces() {
    var some = set.filter(function (t) { return t.force; }), none = set.filter(function (t) { return !t.force; });
    if (!some.length) return "";
    var long = Math.max(CURVE_M, most(some.map(function (t) { return t.force.len; }))), marks = [];
    for (var cm = 0; cm <= long * 100 + 0.5; cm += 50) marks.push([cm / 100 / long, cm]);
    var f = frame(most(some.map(function (t) { return t.force.peak; })), marks, "Handle travel in cm");
    function part(key, by) { return function (t) { return t.force ? Math.round(t.force[key] * (by || 1)) : null; }; }
    return "<section>" + h("Average force curve in newtons") + curves("Average force curves", f, function (t) { return t.force && strokePath(t.force, function (m) { return f.X(m / long); }, f.Y); }, { cm: long * 100 }) +
      table("Stroke", [row("Peak force", part("peak"), fixed(0, " N"), 1), row("Peak comes at", part("at"), fixed(0, " %"), 0), row("Stroke length", part("len", 100), fixed(0, " cm"), 1), row("Work per stroke", part("work"), fixed(0, " J"), 1)]) +
      (none.length ? '<p class="hint">' + esc(none.map(function (t) { return name(t) + ": no force curve, " + (t.sr ? "its strokes were not saved." : "it needs a SmartRow or a PM5."); }).join(" ")) + "</p>" : "") + "</section>";
  }
  function powers() {
    var some = set.filter(function (t) { return t.curve; });
    if (!some.length) return "";
    var from = least(some.map(function (t) { return t.curve[0][0]; })), to = most(some.map(function (t) { return t.curve[t.curve.length - 1][0]; }));
    if (to <= from) return "";
    var S = function (s) { return Math.log(s / from) / Math.log(to / from); };
    var marks = [[5, "5 s"], [20, "20 s"], [60, "1 min"], [300, "5 min"], [1200, "20 min"], [3600, "1 h"]].filter(function (m) { return m[0] >= from && m[0] <= to; });
    var f = frame(most(some.map(function (t) { return t.curve[0][1]; })), marks.map(function (m) { return [S(m[0]), m[1]]; }), "Best average over this time");
    return "<section>" + h("Power curve, best average in watts") + curves("Power curves", f, function (t) { return t.curve && "M" + t.curve.map(function (p) { return f.X(S(p[0])).toFixed(1) + " " + f.Y(p[1]).toFixed(1); }).join("L"); }, { from: from, to: to }) +
      table("Power", [[10, "10 s"], [60, "1 min"], [300, "5 min"], [1200, "20 min"], [3600, "1 h"]].filter(function (m) { return m[0] >= from && m[0] <= to; }).map(function (m) {
        return row("Best " + m[1], function (t) { return t.curve && m[0] <= t.curve[t.curve.length - 1][0] ? Math.round(along(t.curve, m[0], 0, 1)) : null; }, fixed(0, " W"), 1);
      })) + "</section>";
  }
  // How long the pull and the recovery took: one bar for every training, and the ratio of every 500 m
  function pulls() {
    var some = set.filter(function (t) { return t.ratio; }), none = set.filter(function (t) { return !t.ratio; });
    if (!some.length) return "";
    var long = most(some.map(function (t) { return t.pull + t.rec; })), rows = [], i;
    function part(s, c) { return '<b class="' + c + '" style="width: ' + (s / long * 100).toFixed(1) + '%">' + s.toFixed(1) + " s</b>"; }
    function at(i) { return function (t) { var r = t.rhythm[i]; return r && r[0] === (i + 1) * 500 ? Math.round(r[2] / r[1] * 10) / 10 : null; }; }
    for (i = 0; i < most(some.map(function (t) { return t.rhythm.length; })); i++) if (some.some(at(i))) rows.push(row(thousands((i + 1) * 500) + "&nbsp;m", at(i), ratio, 0, fixed(1)));
    return '<section class="pulls">' + h("Pull and recovery, average").replace("</h3>", '</h3><span class="gkey"><i class="sw" style="background: var(--accent)"></i>Pull<i class="sw" style="background: var(--part-next)"></i>Recovery, in seconds</span>') + some.map(function (t) {
      return "<div><span>" + mark(set.indexOf(t)) + " " + esc(name(t)) + '</span><span class="pbar">' + part(t.pull, "pull") + part(t.rec, "rec") + '</span><b class="num">' + ratio(t.ratio) + "</b><span>" + (t.spm ? t.spm.toFixed(1) + " spm" : "") + "</span></div>";
    }).join("") + (none.length ? '<p class="hint">' + esc(none.map(name).join(", ")) + ": pull and recovery were not saved.</p>" : "") + "</section>" +
      (rows.length ? "<section>" + h("Pull to recovery for every 500 m") + table("Ratio", rows) + "</section>" : "");
  }
  function zones(title, key, colour, why) {
    var some = set.filter(function (t) { return t[key]; });
    if (!some.length) return "";
    return "<section>" + h(title) + '<div class="zcmp">' + set.map(function (t, i) {
      var z = t[key], sum = z && z.reduce(function (a, b) { return a + b; }, 0);
      return "<span>" + mark(i) + esc(name(t)) + "</span>" + (z ? '<div class="zstack" role="img" aria-label="' + z.map(function (s, k) { return "Zone " + (k + 1) + ": " + clock(s); }).join(", ") + '">' + z.map(function (s, k) {
        var share = Math.round(100 * s / sum);
        return s ? '<i class="' + colour + (k + 1) + '" style="flex: ' + s + ' 1 0">' + (share >= 12 ? share + " %" : "") + "</i>" : "";
      }).join("") + "</div>" : '<span class="hint">' + why + "</span>");
    }).join("") + '</div><div class="zkey">' + some[0][key].map(function (_, k) { return '<span><i class="' + colour + (k + 1) + '"></i>Zone ' + (k + 1) + "</span>"; }).join("") + "</div></section>";
  }
  function splits() {
    var full = set.map(function (t) { return t.laps.filter(function (l) { return l.full && l.pace_s > 0; }); }), rows = most(full.map(function (l) { return l.length; })), two = set.length === 2, b = set.indexOf(base), o = b ? 0 : 1, out = "", i;
    if (!rows) return "";
    function gap(i, k) { return full[k][i] && full[b][i] ? full[k][i].pace_s - full[b][i].pace_s : null; }
    var widest = 0.1;
    if (two) for (i = 0; i < rows; i++) widest = Math.max(widest, Math.abs(gap(i, o) || 0));
    for (i = 0; i < rows; i++) {
      out += "<tr><td>" + thousands((i + 1) * 500) + " m</td>" + set.map(function (t, k) {
        var l = full[k][i], d = gap(i, k);
        return "<td>" + (l ? tenths(l.pace_s) : DASH) + (two ? "" : k === b || d == null ? "<small>&nbsp;</small>" : difference(d, 0, fixed(1), -1, "small")) + "</td>";
      }).join("");
      if (two) {      // the bar points to the faster one's column
        var d = gap(i, o), fast = d < 0 ? o : b;
        out += '<td class="barc">' + (d ? '<span class="dbar c' + (fast + 1) + '"><i style="width: ' + (Math.abs(d) / widest * 50).toFixed(1) + "%; " + (fast ? "left" : "right") + ': 50%"></i></span>' : "") + "</td>" + (d == null ? "<td></td>" : difference(d, 0, fixed(1, " s"), -1, "td"));
      }
      out += "</tr>";
    }
    return "<section>" + h("500 m splits") + '<table class="ctab wide n' + set.length + '">' + head("Split").replace("<th>Difference", '<th class="barc mid">Who was faster</th><th>Difference') + "<tbody>" + out + "</tbody></table></section>";
  }
  function drawRest(ns) {
    $("c-curves").innerHTML = forces() + powers();
    $("c-pulls").innerHTML = pulls();
    $("c-zones").innerHTML = zones("Time in heart rate zones", "hz", "hz", "No heart rate zones") + zones("Time in power zones", "pz", "pz", "No power zones");
    $("c-numbers").innerHTML = splits() + "<section>" + h("All numbers") + table("Value", ns.map(function (n) {
      return [n.name, set.map(function (t) { return t[n.get] == null ? null : n.show(t[n.get]) + (n.unit && n.get !== "pace" ? " " + n.unit : ""); }), set.length === 2 ? diffOf(n, other(), "td") : ""];
    }).concat([["Rowed with", set.map(function (t) { return esc(t.rower); })]])) + "</section>";
    ["c-curves", "c-pulls", "c-zones"].forEach(function (id) { $(id).hidden = !$(id).innerHTML; });
  }

  function drawAll() { var ns = drawTop(); drawGraphs(); drawRest(ns); }

  $("c-over").addEventListener("click", function (e) { var b = e.target.closest("[data-v]"); if (b) { over = b.dataset.v; drawTop(); drawGraphs(); Feel.compared("over"); } });
  $("c-rows").addEventListener("click", function (e) { var b = e.target.closest("[data-base]"); if (b) { base = set[b.dataset.base]; drawAll(); Feel.compared("base"); } });
  $("c-graphs").addEventListener("pointermove", point);
  $("c-graphs").addEventListener("pointerdown", point);
  $("c-graphs").addEventListener("pointerleave", function (e) { if (e.pointerType === "mouse") unpoint(); });     // on a tablet the values stay after a tap

  curveCursor($("c-curves"), mark);

  root.PiRowFloCompare = {
    MOST: MOST,
    mark: mark,
    draw: function (list) {      // newest first
      set = list.map(read);
      set.forEach(function (t) { t.date = root.PiRowFloDates.day(new Date(t.start * 1000)).replace(" ", "\u00a0"); });      // only the year may go to the next line
      base = set[set.length - 1];
      function alike(key) { var v = set.map(function (t) { return t[key]; }); return most(v) - least(v) <= most(v) * 0.003; }      // the same set distance or time, give or take the last stroke
      sameM = alike("m"); sameS = !sameM && alike("s");
      // for the gap the same distance is exactly the same, so that it ends with the difference in time
      if (sameM) set.forEach(function (t) { t.way = t.way.map(function (p) { return [p[0], p[1] * base.m / t.m]; }); });
      over = sameM || !sameS && set.every(function (t) { return t.type === "distance"; }) ? "distance" : "time";
      drawAll(); Feel.compared("all");
    }
  };
}(window));
