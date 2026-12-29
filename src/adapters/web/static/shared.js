// What the Rowing and Trainings pages both need for their charts.
(function (root) {
  "use strict";
  var STEP_M = 0.0625;
  root.CURVE_M = 2;                     // every force curve is drawn over at least 200 cm of handle travel
  // Where Garmin's power zones 1 to 6 end, in % of the FTP: POWER_ZONE_PCT of athletes.py
  root.POWER_ZONES = [49, 68, 82, 94, 108, 135];
  // The power zone, 0 for zone 1 to 6 for zone 7. watts and ftp in W, the limits in whole watts as athletes.py has them
  root.powerZone = function (watts, ftp) {
    for (var z = 0; z < 6 && watts > Math.floor(ftp * root.POWER_ZONES[z] / 100 + 0.5); z++);
    return z;
  };
  // Their names from Garmin's cycling guide (https://www.garmin.com/en-GB/blog/?p=7845), without "Active", "Lactate",
  // "Capacity" and "Power": there is little room on a phone
  root.POWER_NAMES = ["Recovery", "Endurance", "Tempo", "Threshold", "VO2 Max", "Anaerobic", "Neuromuscular"];
  // Where the VO2max comes from: vo2max() of adapters/trainings/rowing.py has one formula for men and one for women.
  // sex: "m" or "f" names the one that was used, anything else both
  root.vo2Source = function (sex) {
    var link = function (name, url) { return '<a href="' + url + '" target="_blank" rel="noopener noreferrer" style="color: var(--accent)">' + name + "</a>"; };
    var men = "formula for men, " + link("Jensen 2021", "https://doi.org/10.1123/ijspp.2019-0932");
    var women = "formula for women, " + link("Klusiewicz and Faff 2003", "https://www.researchgate.net/publication/47619695_Indirect_methods_of_estimating_maximal_oxygen_uptake_on_the_rowing_ergometer");
    return "* Source: " + (sex === "m" ? men : sex === "f" ? women : men + "; " + women);
  };
  // The heart rate zones 1 to 5, as Garmin's guide to them calls them
  root.HR_NAMES = ["Warm up", "Easy", "Aerobic", "Threshold", "Maximum"];
  // Where a value is inside its zone (0 for zone 1): how much of the zone is used, in %, and the room up to the next.
  // lows: where each zone starts, end: where the last one ends, 0 for no end
  root.zoneRoom = function (value, zone, lows, end, unit) {
    value = Math.round(value);
    var top = zone === lows.length - 1, next = top ? end : lows[zone + 1], used = next ? (value - lows[zone]) / (next - lows[zone]) * 100 : 100;
    return { zone: zone, used: Math.max(0, Math.min(100, used)), room: !next ? "top zone" : top && value >= next ? "at your max" :
      next - value + " " + unit + (top ? " to max" : " to zone " + (zone + 2)) };
  };
  function n1(x) { return Number(x).toFixed(1); }

  // The lines of a force axis: 0, 200, 400, ... newtons, wider apart for a high peak.
  // most: how many lines above 0 have room
  root.forceTicks = function (top, most) {
    var step = [200, 500, 1000].filter(function (s) { return top / s <= (most || 6); })[0] || 2000, out = [], n;
    for (n = 0; n <= top; n += step) out.push(n);
    return out;
  };

  // The outline of one stroke as an SVG path: force (st.f, a value every 6.25 cm) over the handle's
  // way (st.len in metres), as a smooth line. X and Y turn metres and newtons into places in the
  // drawing.
  root.strokePath = function (st, X, Y) {
    var pts = [], y0 = Y(0), i;
    for (i = 0; i < st.f.length && i * STEP_M < st.len; i++) pts.push([X(i * STEP_M), Y(st.f[i])]);
    pts.push([X(st.len), y0]);
    var d = "M" + n1(pts[0][0]) + "," + n1(pts[0][1]);
    for (i = 0; i < pts.length - 1; i++) {
      var a = pts[Math.max(0, i - 1)], b = pts[i], c = pts[i + 1], e = pts[Math.min(pts.length - 1, i + 2)];
      d += "C" + [b[0] + (c[0] - a[0]) / 6, Math.min(y0, b[1] + (c[1] - a[1]) / 6),
                  c[0] - (e[0] - b[0]) / 6, Math.min(y0, c[1] - (e[1] - b[1]) / 6), c[0], c[1]].map(n1).join(",");
    }
    return d;
  };

  // Average power of a training per kg of body weight and per heartbeat a minute, as text; "" when the
  // weight or the heart rate is missing. The summary's averages where there are some.
  function per(watts, by) { return watts && by ? (watts / by).toFixed(2) : ""; }
  // What the trainer's verdict takes from the athletes: it has to be asked for again when one of them changes
  root.athleteSizes = function (status) {
    return (((status || {}).athletes || {}).athletes || []).map(function (a) { return a.id + ":" + a.height_cm + ":" + a.sex; }).join();
  };
  root.wattsPerKg = function (d) { return per((d.rowing || {}).watts || d.avg_watts, d.weight_kg); };
  root.wattsPerBeat = function (d) { return per((d.rowing || {}).watts || d.avg_watts, (d.rowing || {}).hr || d.avg_hr); };

  // The points of the power curve, [[seconds, best average power, name], ...], from the summary of a
  // training. A short row has a value for every second in its line, so the best 5, 20 and 30 s come from there.
  var NAMES = { 5: "5 s", 10: "10 s", 20: "20 s", 30: "30 s", 60: "1 min", 300: "5 min", 600: "10 min", 1200: "20 min", 3600: "1 h" };
  root.bestPowers = function (r) {
    var line = r.watts_line || [], best = r.best_watts || [];
    if (line.length < 90 && line.length > 1 && line[0][0] === 1) best = [5, 10, 20, 30, 60].filter(function (s) { return s <= line.length; }).map(function (s) {
      var most = 0;
      for (var i = s; i <= line.length; i++) most = Math.max(most, line.slice(i - s, i).reduce(function (a, p) { return a + p[1]; }, 0) / s);
      return [s, Math.round(most)];
    });
    return best.map(function (b) { return [b[0], b[1], NAMES[b[0]]]; });
  };

  // The cursor of the force and power curves: a line where the finger or the mouse is, and the values of
  // every curve there in the p.gnow of the same section. The svg says what its sides stand for (curveAxes),
  // its curves are the paths with data-i. key(i): what comes before the value of curve i.
  root.curveAxes = function (box, across) {      // box: l, r, t, b in the drawing, high: the value at the top; across: {cm} or {from, to} in seconds
    return 'data-axes="' + JSON.stringify([box, across]).replace(/"/g, "&quot;") + '"';
  };
  function heightAt(path, x) {      // null beside the curve
    var lo = 0, hi = path.getTotalLength(), i, mid;
    if (x < path.getPointAtLength(0).x - 0.5 || x > path.getPointAtLength(hi).x + 0.5) return null;
    for (i = 0; i < 14; i++) { mid = (lo + hi) / 2; if (path.getPointAtLength(mid).x < x) lo = mid; else hi = mid; }
    return path.getPointAtLength(hi).y;
  }
  root.curveCursor = function (el, key) {
    function hide() {
      el.querySelectorAll(".ccur").forEach(function (c) { c.remove(); });
      el.querySelectorAll("p.gnow").forEach(function (c) { c.innerHTML = ""; });
    }
    function point(e) {
      var svg = e.target.closest("svg[data-axes]");
      if (!svg) return;
      var a = JSON.parse(svg.dataset.axes), box = a[0], across = a[1], r = svg.getBoundingClientRect(), x = (e.clientX - r.left) / r.width * svg.viewBox.baseVal.width, share = (x - box.l) / (box.r - box.l);
      hide();
      if (share < 0 || share > 1) return;
      var t = across.cm ? 0 : across.from * Math.pow(across.to / across.from, share), s = Math.round(t), dots = "";
      var words = "<span>" + (across.cm ? Math.round(share * across.cm) + " cm" : s < 60 ? s + " s" : s < 3600 ? Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0") + " min" : Math.floor(s / 3600) + ":" + String(Math.floor(s % 3600 / 60)).padStart(2, "0") + " h") + "</span>";
      Array.prototype.slice.call(svg.querySelectorAll("path[data-i]")).sort(function (p, q) { return p.dataset.i - q.dataset.i; }).forEach(function (path) {
        var y = heightAt(path, x);
        words += "<span>" + key(+path.dataset.i, path) + (y == null ? "\u2013" : Math.round(Math.max(0, (box.b - y) / (box.b - box.t) * box.high)) + (across.cm ? " N" : " W")) + "</span>";
        if (y != null) dots = '<circle cx="' + n1(x) + '" cy="' + n1(y) + '" r="5" style="fill: ' + getComputedStyle(path).stroke + '"/>' + dots;
      });
      svg.insertAdjacentHTML("beforeend", '<g class="ccur"><path d="M' + n1(x) + " " + n1(box.t) + "V" + n1(box.b) + '"/>' + dots + "</g>");
      svg.parentNode.querySelector("p.gnow").innerHTML = words;
    }
    el.addEventListener("pointermove", point);
    el.addEventListener("pointerdown", point);
    el.addEventListener("pointerleave", function (e) { if (e.pointerType === "mouse") hide(); });      // on a tablet the values stay after a tap
  };

  // The power curve as a graph: the best average power over each length of time, 5 s on the left and the
  // whole row on the right (each step to the right doubles the time). line: [[seconds, watts], ...];
  // marks: the points of bestPowers, shown with their numbers. W, H: size, f: size of the letters.
  root.powerGraph = function (line, marks, W, H, f) {
    if (line.length < 2) line = marks;
    var l = f * 2.4, r = W - f * 1.2, t0 = f * 1.7, b = H - f * 1.6, from = line[0][0], to = line[line.length - 1][0];
    var hi = Math.max.apply(null, line.concat(marks).map(function (p) { return p[1]; })), grid = "", n;
    var step = [20, 50, 100, 200, 500, 1000].filter(function (s) { return hi / s <= 4; })[0] || 2000, top = Math.ceil(hi / step) * step;
    var X = function (s) { return n1(l + Math.log(s / from) / Math.log(to / from) * (r - l)); }, Y = function (w) { return n1(b - w / top * (b - t0)); };
    var word = function (x, y, anchor, text, more) { return '<text x="' + x + '" y="' + n1(y) + '" text-anchor="' + anchor + '" font-size="' + f + '" ' + (more || 'fill="var(--band-muted)"') + ">" + text + "</text>"; };
    var rule = function (d) { return '<path d="' + d + '" stroke="var(--band-line)" stroke-opacity="0.55"/>'; };
    for (n = 0; n <= top; n += step) grid += rule("M" + n1(l) + " " + Y(n) + "H" + n1(r)) + word(n1(l - f * 0.5), +Y(n) + f * 0.35, "end", n);
    var last = marks[marks.length - 1];
    marks = marks.filter(function (m) { return m[0] >= from && m[0] <= to; }).reduce(function (kept, m) {      // only as many as have room
      var before = kept[kept.length - 1];
      if (before && X(m[0]) - X(before[0]) < f * 3.1) { if (m !== last || kept.length < 2) return kept; kept.pop(); }
      return kept.concat([m]);
    }, []);
    marks.forEach(function (m) { grid += rule("M" + X(m[0]) + " " + n1(t0) + "V" + n1(b)) + word(n1(Math.min(X(m[0]), W - f * 1.4)), H - f * 0.25, "middle", m[2]); });
    var d = "M" + line.map(function (p) { return X(p[0]) + " " + Y(p[1]); }).join("L");
    return '<svg class="paces" ' + root.curveAxes({ l: l, r: r, t: t0, b: b, high: top }, { from: from, to: to }) + ' viewBox="0 0 ' + W + " " + H + '" width="100%" role="img" aria-label="Power curve, best average power. ' + marks.map(function (m) { return m[2] + ": " + m[1] + " watts"; }).join(", ") + '">' + grid +
      '<path d="' + d + "L" + X(to) + " " + n1(b) + "L" + X(from) + " " + n1(b) + 'Z" fill="var(--accent)" fill-opacity="0.26"/><path data-i="0" d="' + d + '" fill="none" stroke="var(--accent)" stroke-width="3" stroke-linejoin="round"/>' +
      marks.map(function (m) { return '<circle cx="' + X(m[0]) + '" cy="' + Y(m[1]) + '" r="4.5" fill="var(--text)"/>' + word(X(m[0]), +Y(m[1]) - f * 0.7, "middle", m[1], 'font-weight="600" fill="var(--text)" stroke="var(--halo, var(--band))" stroke-width="4" paint-order="stroke"'); }).join("") + "</svg>";
  };

  // Pull and recovery of every 500 m: [[metres at the end, pull s, recovery s, spm], ...]. A long row
  // gets longer pieces, so that there are never more than ten: {metres: of a piece, rows: the same as above}
  root.pullPieces = function (rows) {
    var n = [1, 2, 4, 10, 20, 40, 100].filter(function (n) { return rows.length / n <= 10; })[0] || 200, out = [], i;
    function mean(part, k) { return part.reduce(function (a, r) { return a + (r[k] || 0); }, 0) / part.length; }
    for (i = 0; i < rows.length; i += n) { var part = rows.slice(i, i + n); out.push([part[part.length - 1][0], mean(part, 1), mean(part, 2), mean(part, 3)]); }
    return { metres: n * 500, rows: out };
  };

  // The pace of each piece of a training as bars, the lower the faster, with the time for 500 m on top.
  // paces: seconds for 500 m; names: what stands below each bar (its end); unit: what the names are.
  // W, H: size, f: size of the letters.
  root.paceBars = function (paces, names, unit, W, H, f) {
    var clock = function (x) { x = Math.round(x); return Math.floor(x / 60) + ":" + (x % 60 < 10 ? "0" : "") + x % 60; };
    var lo = Math.min.apply(null, paces), hi = Math.max.apply(null, paces), l = f * 2.7, t0 = f * 1.7, b = H - f * 2.8, n = paces.length;
    var step = [5, 10, 15, 30, 60, 120, 300].filter(function (s) { return (hi - lo) / s <= 3; })[0] || 600;
    var from = (Math.ceil(lo / step) - 1) * step, to = Math.ceil(hi / step) * step, slot = (W - l) / n, wide = Math.min(slot * 0.78, f * 6);      // even the fastest one is a bar
    var X = function (i) { return l + (i + 0.5) * slot; }, Y = function (p) { return b - (p - from) / (to - from) * (b - t0); };
    var word = function (x, y, anchor, text, more) { return '<text x="' + n1(x) + '" y="' + n1(y) + '" text-anchor="' + anchor + '" font-size="' + f + '" ' + (more || 'fill="var(--band-muted)"') + ">" + text + "</text>"; };
    var every = function (list, more) {      // only as many words as have room
      var long = Math.max.apply(null, list.map(function (t) { return String(t).length; }));
      return [1, 2, 4, 5, 10, 20].filter(function (e) { return slot * e >= long * f * 0.5 + more; })[0] || 50;
    };
    var times = paces.map(clock), few = every(times, 2), some = every(names, f * 0.5), out = "", p, best = paces.indexOf(lo), worst = paces.indexOf(hi);
    for (p = from; p <= to; p += step) out += '<path d="M' + n1(l) + " " + n1(Y(p)) + "H" + W + '" stroke="var(--band-line)" stroke-opacity="0.55"/>' + word(l - f * 0.5, Y(p) + f * 0.35, "end", clock(p));
    paces.forEach(function (pace, i) {
      var fast = i === best && times[best] !== times[worst];
      out += '<rect x="' + n1(X(i) - wide / 2) + '" y="' + n1(Y(pace)) + '" width="' + n1(wide) + '" height="' + n1(b - Y(pace)) + '" rx="2" fill="var(--accent)"' + (fast ? "" : ' fill-opacity="0.6"') + "/>";
      // with too little room for all the times, the fastest and the slowest keep theirs
      if (few === 1 || i === best || i === worst && Math.abs(best - worst) >= few) out += word(Math.max(l + f, Math.min(W - f, X(i))), Y(pace) - f * 0.4, "middle", times[i], 'font-weight="600" fill="var(--text)" stroke="var(--halo, var(--band))" stroke-width="4" paint-order="stroke"');
      if ((i + 1) % some === 0 || n < some) out += word(Math.min(X(i), W - String(names[i]).length * f * 0.25), b + f * 1.25, "middle", names[i]);
    });
    return '<svg class="paces" viewBox="0 0 ' + W + " " + H + '" width="100%" role="img" aria-label="Pace per 500 metres, a lower bar is faster. ' + names.map(function (name, i) { return name + ": " + times[i]; }).join(", ") + '">' + out +
      word((l + W) / 2, H - f * 0.25, "middle", unit + ", lower = faster") + "</svg>";
  };

  // The average stroke, filled, with the strongest one as a line: newtons over the way of the handle.
  // force: {avg, best} from the summary of a training. W, H: size, f: size of the letters.
  root.forceGraph = function (force, W, H, f) {
    var a = force.avg, s = force.best, l = f * 2.8, r = W - f * 1.2, t0 = f * 1.7, b = H - f * 2.8, grid = "", n;
    var hi = Math.max(a.peak, s.peak, 1), long = Math.max(root.CURVE_M, a.len, s.len);
    var step = [20, 50, 100, 200, 500].filter(function (x) { return hi / x <= 6; })[0] || 1000, top = Math.ceil(hi / step) * step;
    var X = function (m) { return l + m / long * (r - l); }, Y = function (v) { return b - v / top * (b - t0); };
    var word = function (x, y, anchor, text, more) { return '<text x="' + n1(x) + '" y="' + n1(y) + '" text-anchor="' + anchor + '" font-size="' + f + '" ' + (more || 'fill="var(--band-muted)"') + ">" + text + "</text>"; };
    var rule = function (d) { return '<path d="' + d + '" stroke="var(--band-line)" stroke-opacity="0.55"/>'; };
    var peak = function (st, colour, dy) {
      var x = X(st.f.indexOf(Math.max.apply(null, st.f)) * STEP_M);
      return '<circle cx="' + n1(x) + '" cy="' + n1(Y(st.peak)) + '" r="4.5" fill="var(--' + colour + ')"/>' +
        word(x, Y(st.peak) + dy, "middle", st.peak + " N", 'font-weight="600" fill="var(--text)" stroke="var(--halo, var(--band))" stroke-width="4" paint-order="stroke"');
    };
    for (n = 0; n <= top; n += step) grid += rule("M" + n1(l) + " " + n1(Y(n)) + "H" + n1(r)) + word(l - f * 0.5, Y(n) + f * 0.35, "end", n);
    for (n = 0; n <= long * 100 + 0.5; n += 50) grid += rule("M" + n1(X(n / 100)) + " " + n1(t0) + "V" + n1(b)) + word(X(n / 100), b + f * 1.35, "middle", n);
    return '<svg class="paces" ' + root.curveAxes({ l: l, r: r, t: t0, b: b, high: top }, { cm: long * 100 }) + ' viewBox="0 0 ' + W + " " + H + '" width="100%" role="img" aria-label="Average force curve, peak ' + a.peak + " newton, and strongest stroke, peak " + s.peak + ' newton">' + grid +
      word((l + r) / 2, H - f * 0.25, "middle", "Handle travel in cm") +
      '<path data-i="0" d="' + root.strokePath(a, X, Y) + '" fill="var(--accent)" fill-opacity="0.26" stroke="var(--accent)" stroke-width="3" stroke-linejoin="round"/>' +
      '<path data-i="1" d="' + root.strokePath(s, X, Y) + '" fill="none" stroke="var(--text)" stroke-width="2" stroke-linejoin="round"/>' + peak(a, "accent", f * 1.5) + peak(s, "text", -f * 0.7) + "</svg>";
  };
}(window));
