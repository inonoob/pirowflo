// What the Rowing and Trainings pages both need for their charts.
(function (root) {
  "use strict";
  var STEP_M = 0.0625;
  function n1(x) { return Number(x).toFixed(1); }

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
    return '<svg class="paces" viewBox="0 0 ' + W + " " + H + '" width="100%" role="img" aria-label="Power curve, best average power. ' + marks.map(function (m) { return m[2] + ": " + m[1] + " watts"; }).join(", ") + '">' + grid +
      '<path d="' + d + "L" + X(to) + " " + n1(b) + "L" + X(from) + " " + n1(b) + 'Z" fill="var(--accent)" fill-opacity="0.26"/><path d="' + d + '" fill="none" stroke="var(--accent)" stroke-width="3" stroke-linejoin="round"/>' +
      marks.map(function (m) { return '<circle cx="' + X(m[0]) + '" cy="' + Y(m[1]) + '" r="4.5" fill="var(--text)"/>' + word(X(m[0]), +Y(m[1]) - f * 0.7, "middle", m[1], 'font-weight="600" fill="var(--text)" stroke="var(--halo, var(--band))" stroke-width="4" paint-order="stroke"'); }).join("") + "</svg>";
  };

  // The average stroke, filled, with the strongest one as a line: newtons over the way of the handle.
  // force: {avg, best} from the summary of a training. W, H: size, f: size of the letters.
  root.forceGraph = function (force, W, H, f) {
    var a = force.avg, s = force.best, l = f * 2.8, r = W - f * 1.2, t0 = f * 1.7, b = H - f * 2.8, grid = "", n;
    var hi = Math.max(a.peak, s.peak, 1), long = Math.max(1.5, a.len, s.len);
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
    return '<svg class="paces" viewBox="0 0 ' + W + " " + H + '" width="100%" role="img" aria-label="Average force curve, peak ' + a.peak + " newton, and strongest stroke, peak " + s.peak + ' newton">' + grid +
      word((l + r) / 2, H - f * 0.25, "middle", "Handle travel in cm") +
      '<path d="' + root.strokePath(a, X, Y) + '" fill="var(--accent)" fill-opacity="0.26" stroke="var(--accent)" stroke-width="3" stroke-linejoin="round"/>' +
      '<path d="' + root.strokePath(s, X, Y) + '" fill="none" stroke="var(--text)" stroke-width="2" stroke-linejoin="round"/>' + peak(a, "accent", f * 1.5) + peak(s, "text", -f * 0.7) + "</svg>";
  };
}(window));
