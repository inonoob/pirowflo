// The rower: a painter's jointed wooden figure on a rowing machine, seen from the side. It repeats a stroke of
// the SmartRow, so you see which part of the body does the work. The pulley only measures the handle: the
// body around it is how a stroke should look at that place, not how you sat.
//
// The other scripts write html() or dot() into their pages; one loop here moves every figure that is on the
// screen. All sizes are centimetres of a real rower. It faces left, so that the handle goes to the right like
// the force curve.
(function (root) {
  "use strict";
  var STEP_M = 0.0625, FULL = 1.36;          // a pull of this length goes from the feet to the ribs
  var ANKLE = [88, 28], SHANK = 44, THIGH = 45, TORSO = 50, UPPER = 29, FORE = 32;
  var ZONES = [0.38, 0.68];                  // where the back, then the arms take over, as in rowing-trainer.js
  var LOST = "#E6BDB6", CALM = 0.3, BACK = 2;   // the part of the tip; the speed of slow motion; recovery per second of pull if not known
  var PARTS = { Legs: 0, Back: 1, Finish: 2 };

  function mix(a, b, t) { return a + (b - a) * t; }
  function clamp(t) { return Math.max(0, Math.min(1, t)); }
  function smooth(t) { return t * t * (3 - 2 * t); }
  function ease(t, a, b) { return smooth(clamp((t - a) / (b - a))); }
  function f1(n) { return n.toFixed(1); }
  function P(p) { return f1(p[0]) + " " + f1(-p[1]); }

  // Where the knee or the elbow is, between a and b
  function joint(a, b, la, lb, side) {
    var dx = b[0] - a[0], dy = b[1] - a[1], d = Math.min(Math.hypot(dx, dy), la + lb - .01), u = [dx / d, dy / d];
    var k = (la * la - lb * lb + d * d) / (2 * d), h = Math.sqrt(Math.max(0, la * la - k * k));
    return [a[0] + u[0] * k - side * u[1] * h, a[1] + u[1] * k + side * u[0] * h];
  }

  // A body from its parts, each 0 (forward) to 1 (back). o: hip0, lean0, lean1: another place at the ends;
  // lift: the hands go up over the knees
  function build(legs, back, arms, o) {
    o = o || {};
    var hip = [mix(o.hip0 || 113, 173.5, legs), 39.5], lean = mix(o.lean0 || -31, o.lean1 || 23, back) * Math.PI / 180;
    var sh = [hip[0] + TORSO * Math.sin(lean), hip[1] + TORSO * Math.cos(lean)], knee = joint(ANKLE, hip, SHANK, THIGH, 1), arm = UPPER + FORE - 0.6;
    var reach = function (y) { return Math.sqrt(arm * arm - (sh[1] - y) * (sh[1] - y)); };
    var y = mix(58, 64, arms), x = sh[0] - mix(reach(y), 19, arms);
    if (o.lift) {
      y = Math.max(y, mix(y, knee[1] + 13, Math.exp(-Math.pow((x - knee[0]) / 26, 2))));
      if (Math.hypot(sh[0] - x, sh[1] - y) > arm) x = sh[0] - reach(y);
    }
    return { hip: hip, sh: sh, hand: [x, y], lean: lean, knee: knee, elbow: joint(sh, [x, y], UPPER, FORE, 1) };
  }
  // A good stroke, q: 0 = forward, 1 = at the ribs. Legs, then back, then arms
  function good(q, o) { return build(ease(q, -0.12, 0.68), ease(q, 0.28, 0.9), ease(q, 0.6, 1.08), o); }

  var TABLE = [], i;                         // where the handle is on the way back
  for (i = 0; i <= 400; i++) TABLE.push(good(i / 400).hand[0]);
  // The body that belongs to a handle position; part: 0 to 1 of a full pull
  function pose(part) {
    var x = mix(TABLE[0], TABLE[400], clamp(part)), n = 1;
    while (n < 400 && TABLE[n] < x) n++;
    return good((n - 1 + clamp((x - TABLE[n - 1]) / (TABLE[n] - TABLE[n - 1]))) / 400);
  }

  // Two circles and the skin around them
  function limb(a, ra, b, rb) {
    var d = Math.hypot(b[0] - a[0], b[1] - a[1]), t = Math.atan2(b[1] - a[1], b[0] - a[0]), g = Math.acos((ra - rb) / d);
    var at = (c, r, w) => [c[0] + r * Math.cos(w), c[1] + r * Math.sin(w)];
    return `M${P(at(a, ra, t + g))}A${ra} ${ra} 0 ${g < Math.PI / 2 ? 1 : 0} 0 ${P(at(a, ra, t - g))}L${P(at(b, rb, t - g))}A${rb} ${rb} 0 ${g < Math.PI / 2 ? 0 : 1} 0 ${P(at(b, rb, t + g))}Z`;
  }

  var MACHINE = (() => {
    var s = 'fill="var(--band-row)" stroke="var(--axis)" stroke-width="1.3" stroke-linejoin="round"';
    var slats = ""; for (var y of [36.5, 41]) slats += `<path d="M10 ${-y}H57" stroke="var(--axis)" stroke-width="1.3"/>`;
    return `<path d="M8 -46.5H60V-42" ${s} fill-opacity="0"/>${slats}` +
      `<rect x="7" y="-32" width="54" height="17" rx="8" ${s}/><path d="M8 -23.5c4 -2 8 -2 12 0s8 2 12 0 8 -2 12 0 8 2 12 0" fill="none" stroke="var(--accent)" stroke-width="1.6" stroke-linecap="round"/>` +
      `<path d="M88 -14L62.5 -45.5L58.5 -42.5L81 -14Z" ${s}/><rect x="0" y="-52" width="7" height="40" rx="1.5" ${s}/>` +
      `<rect x="-3" y="-14.5" width="215" height="11.5" rx="1.5" ${s}/><circle cx="2" cy="-6" r="6" ${s}/><circle cx="2" cy="-6" r="1.6" fill="var(--axis)"/>` +
      `<path d="M34 -3h9v3h-9zM193 -3h9v3h-9z" ${s}/>`;
  })();

  // One turned piece of wood between two joints: narrow at the ends, r wide at the place m (0 to 1)
  function wood(a, b, r0, r, r1, m, ga, gb) {
    var d = Math.hypot(b[0] - a[0], b[1] - a[1]), u = [(b[0] - a[0]) / d, (b[1] - a[1]) / d], at = (k, s) => P([a[0] + u[0] * k - u[1] * s, a[1] + u[1] * k + u[0] * s]);
    var s = ga, e = d - gb, c = s + (e - s) * m, h1 = (c - s) * .55, h2 = (e - c) * .55;
    var side = k => [`${at(s + h1 * .5, k * (r0 + (r - r0) * .8))} ${at(c - h1, k * r)} ${at(c, k * r)}`, `${at(c + h2, k * r)} ${at(e - h2 * .5, k * (r1 + (r - r1) * .35))} ${at(e, k * r1)}`];
    var back = `${at(c + h2, -r)}`, q = side(1);
    return `M${at(s, -r0)}L${at(s, r0)}C${q[0]}C${q[1]}L${at(e, -r1)}C${at(e - h2 * .5, -(r1 + (r - r1) * .35))} ${back} ${at(c, -r)}C${at(c - h1, -r)} ${at(s + h1 * .5, -(r0 + (r - r0) * .8))} ${at(s, -r0)}Z`;
  }

  // zone: the part that works, 0 legs, 1 back, 2 arms, -1 none; bad: the part of the tip, 3 = the whole stroke
  function figure(b, zone, bad) {
    var ink = "var(--text)", fill = function (n) { return bad === 3 && zone === n ? LOST : n === bad ? (zone === n ? LOST : "var(--rower-tip)") : zone === n ? "var(--accent)" : "var(--band-row)"; };
    var dir = [Math.sin(b.lean), Math.cos(b.lean)], on = (k, side) => [b.hip[0] + dir[0] * k + dir[1] * side, b.hip[1] + dir[1] * k - dir[0] * side];
    var leg = fill(0), back = fill(1), arm = fill(2), h = b.hand, w = 'stroke-width="1.7" stroke-linejoin="round"';
    var piece = (d, c) => `<path d="${d}" fill="${c}" stroke="${ink}" ${w}/>`, ball = (p, r, c) => `<circle cx="${f1(p[0])}" cy="${f1(-p[1])}" r="${r}" fill="${c}" stroke="${ink}" stroke-width="1.7"/>`;
    var nod = b.lean * .35 - .06, neck = on(57, -.5), head = [neck[0] + Math.sin(nod) * 14.5 - 1.5, neck[1] + Math.cos(nod) * 14.5], deg = nod * 180 / Math.PI;
    var turn = (p, a, body) => `<g transform="translate(${f1(p[0])} ${f1(-p[1])}) rotate(${f1(a)})">${body}</g>`, lean = b.lean * 180 / Math.PI;
    var wrist = [mix(b.elbow[0], h[0], .8), mix(b.elbow[1], h[1], .8)], heel = [88, 26];
    return `<path d="M3 -50.5L${P(h)}" stroke="${ink}" stroke-width="1.1"/>` +
      `<rect x="${f1(b.hip[0] - 14)}" y="-29" width="28" height="4.500" rx="2.2" fill="${ink}"/><path d="M${f1(b.hip[0] - 10)} -25h20l2 7h-24z" fill="var(--band-row)" stroke="${ink}" stroke-width="1.1"/><circle cx="${f1(b.hip[0] - 8)}" cy="-17" r="2.6" fill="${ink}"/><circle cx="${f1(b.hip[0] + 8)}" cy="-17" r="2.6" fill="${ink}"/>` +
      ball(neck, 4, "var(--band-row)") + // neck, then an egg as head with the seam of the wood
      turn(head, deg - 8, `<path d="M0 -13.5C6.500 -13.5 10 -8.500 9.700 -2.500C9.400 4.500 4.500 11.500 -.8 11.500C-6 11.500 -9.300 5 -9.500 -2C-9.700 -8.500 -6.500 -13.5 0 -13.5Z" fill="var(--band-row)" stroke="${ink}" ${w}/><path d="M3.500 -12.6C6 -6 5.500 4 1.800 10.800" fill="none" stroke="${ink}" stroke-width=".9" stroke-opacity=".6"/>`) +
      ball(on(20, 1), 7.2, back) + // waist ball between hips and chest
      turn(on(3, 0), lean, `<path d="M-9.500 -11.500C-4 -13.500 5 -13.500 10 -11.500C13 -6 13 4 9 9.500C4 12 -5 12 -9 9.500C-12.500 4 -12.500 -6 -9.500 -11.500Z" fill="${back}" stroke="${ink}" ${w}/>`) +
      turn(on(39.500, 0), lean, `<path d="M-6 -14.500C-2 -16.500 4 -16.500 7.500 -14C12.500 -9 13 0 10.500 7C9 12 6.500 14.500 1 14.500C-5 14.500 -8 12 -10 7C-13 0 -11.500 -10.500 -6 -14.500Z" fill="${back}" stroke="${ink}" ${w}/>`) +
      piece(`M${P([90, 21])}Q${P([92, 26])} ${P([88, 28.5])}Q${P([79, 34])} ${P([71, 45])}Q${P([67, 48])} ${P([65.2, 43.6])}L${P([84.5, 19])}Q${P([88, 17.5])} ${P([90, 21])}Z`, leg) +
      piece(wood(b.knee, ANKLE, 4.4, 6.6, 3, .3, 4, 2.5), leg) + ball(heel, 3.4, leg) +
      piece(wood(b.hip, b.knee, 6.5, 9.2, 4.6, .35, 5, 4), leg) + ball(b.hip, 7.5, leg) + ball(b.knee, 5.6, leg) +
      ball(wrist, 2.7, arm) + piece(wood(b.elbow, wrist, 3.2, 4.700, 2.3, .3, 3, 2), arm) + piece(wood(b.sh, b.elbow, 4.2, 6, 3.3, .4, 4, 3), arm) + ball(b.sh, 6.4, arm) + ball(b.elbow, 4.1, arm) +
      piece(limb([mix(wrist[0], h[0], .45), mix(wrist[1], h[1], .45)], 3.1, h, 4), arm) + `<circle cx="${f1(h[0])}" cy="${f1(-h[1])}" r="2.1" fill="${ink}"/>`;
  }

  // --- common mistakes -----------------------------------------------------------------------
  // PiRowFlo can't see most of them, so they are help for everyone and never a verdict. They are the ones
  // Concept2 and others name; the angles are drawn by eye. part: what turns pink, when(pulling, q): and when,
  // by: the sources (rowing-trainer.js), body: the wrong stroke, back: seconds of the way back
  // shape: what the force curve looks like then, curve: an example of it, [cm of the handle, N], drawn from what the
  // sources say and not measured; none: no source tells, GOOD: the pull itself is fine.
  var GOOD = [[0, 0], [10, 190], [25, 350], [40, 425], [52, 440], [68, 415], [88, 325], [110, 180], [126, 65], [136, 0]];
  var FAULTS = [
    { name: "Arms too early", by: ["rowiq", "faults", "slow"], shape: "The force builds slowly and is strongest in the second half.", curve: [[0, 0], [10, 90], [25, 190], [45, 285], [65, 355], [82, 380], [96, 350], [112, 235], [126, 90], [136, 0]], part: 2, when: function (d, q) { return d && q < 0.75; },
      body: function (d, q) { return d ? build(ease(q, 0, 0.9), ease(q, 0.25, 0.95), ease(q, 0, 0.6)) : good(q); },
      wrong: "The arms pull before the legs have pushed.", right: "Arms stay straight until the legs are almost straight.",
      sees: "Partly. If the force comes late, the trainer says “Legs first”." },
    { name: "Seat runs away", by: ["rowiq", "faults"], shape: "Almost no force at the start, then it comes late.", curve: [[0, 0], [10, 28], [22, 60], [34, 170], [48, 330], [62, 405], [74, 395], [92, 300], [112, 165], [126, 60], [136, 0]], part: 0, when: function (d, q) { return d && q < 0.6; },
      body: function (d, q) { return d ? build(ease(q, -0.05, 0.5), q < 0.5 ? -0.28 * ease(q, 0, 0.45) : -0.28 + 1.28 * ease(q, 0.5, 1), ease(q, 0.65, 1.05)) : good(q); },
      wrong: "The legs push the seat back, but the handle hardly moves.", right: "Seat and handle move back together.",
      sees: "Partly. If the force drops after the peak, the trainer says “More back”." },
    { name: "Too far back", by: ["curve", "british", "faults"], shape: "The force drops early, then comes a long weak tail.", curve: [[0, 0], [10, 190], [25, 350], [40, 425], [52, 435], [66, 385], [82, 250], [96, 130], [112, 70], [132, 42], [150, 22], [158, 0]], part: 1, when: function (d, q) { return q > 0.72; }, body: function (d, q) { return good(q, { lean1: 43 }); },
      wrong: "The body leans far back at the end. It costs strength and adds nothing.", right: "Stop just behind upright, at about eleven o’clock.",
      sees: "No. It only sees that the stroke is longer." },
    { name: "Rushing back", by: ["rowiq", "slow", "drills"], shape: "Maybe a spike at the start that collapses.", curve: [[0, 0], [8, 270], [18, 455], [27, 480], [38, 400], [52, 285], [70, 220], [90, 170], [112, 95], [126, 38], [136, 0]], part: 0, back: 0.9, when: function (d) { return !d; }, body: function (d, q) { return good(q); },
      wrong: "You roll forward as fast as you pulled, without a rest.", right: "Take 1.5 to 3 times as long to roll forward as to pull.",
      sees: "Yes. Look at “Pull : recovery” while you row." },
    { name: "Over the knees", by: ["slow", "faults"], shape: "The curve can look perfect. It happens on the way back, without any force.", curve: GOOD, part: 0, when: function (d, q) { return !d && q < 0.97 && q > 0.12; },
      body: function (d, q) { return d ? good(q) : build(1 - ease(1 - q, 0, 0.75), 1 - ease(1 - q, 0.3, 0.95), 1 - ease(1 - q, 0.12, 0.8), { lift: true }); },
      wrong: "The knees bend first, so the handle has to go up and over them.", right: "Arms straight, body forward, and only then bend the knees.",
      sees: "No. There is no force on the way back." },
    { name: "Too far forward", by: ["boxrox", "faults"], shape: "No example: no source says what this curve looks like.", part: 0, when: function (d, q) { return q < 0.3; }, body: function (d, q) { return good(q, { hip0: 101, lean0: -44 }); },
      wrong: "The seat rolls too close to the feet and the body falls forward.", right: "Stop when the shins are upright.",
      sees: "No. It only sees that the stroke is longer." }
  ];

  // A smooth line through the points of an example curve: 91 places from its start to its end
  function sample(P) {
    var n = P.length, d = [], m = [], out = [], i, k;
    for (i = 0; i < n - 1; i++) d.push((P[i + 1][1] - P[i][1]) / (P[i + 1][0] - P[i][0]));
    m[0] = d[0]; m[n - 1] = d[n - 2];
    for (i = 1; i < n - 1; i++) m[i] = d[i - 1] * d[i] <= 0 ? 0 : 2 * d[i - 1] * d[i] / (d[i - 1] + d[i]);
    for (k = 0, i = 0; k <= 90; k++) {
      var x = P[n - 1][0] * k / 90;
      while (i < n - 2 && P[i + 1][0] < x) i++;
      var h = P[i + 1][0] - P[i][0], t = (x - P[i][0]) / h, a = t * t, b = a * t;
      out.push([x, (2 * b - 3 * a + 1) * P[i][1] + (b - 2 * a + t) * h * m[i] + (3 * a - 2 * b) * P[i + 1][1] + (b - a) * h * m[i + 1]]);
    }
    return out;
  }
  // The example curve of a mistake, or the good one; null without an example
  var samples = {};
  function example(i, right) {
    var P = right ? GOOD : FAULTS[i].curve, key = P === GOOD ? "good" : i;
    return P ? samples[key] = samples[key] || sample(P) : null;
  }

  // --- on the page ---------------------------------------------------------------------------

  function force(s, m) {
    if (m <= 0 || m >= s.len) return 0;
    var k = Math.floor(m / STEP_M), end = Math.min(s.len, (k + 1) * STEP_M), next = end < s.len ? s.f[k + 1] || 0 : 0;
    return mix(s.f[k] || 0, next, (m - k * STEP_M) / (end - k * STEP_M));
  }
  function attr(o) { return JSON.stringify(o).replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;"); }

  // o.stroke: {f, len, spm} and, where they were measured, pull and rec: the seconds of the pull and the recovery;
  // o.word: what the trainer says ("Legs", ...), o.back: recovery per second of pull for a stroke without them,
  // o.want: how long the stroke should be in m, a full pull of the figure; o.short: shorter than that, then the way
  // the handle lacks is pink. The pulley can't tell at which end it lacks, so half of it is drawn at each.
  // o.n: a new number with every stroke while rowing, then it stops when no stroke follows; o.slow: slow motion.
  // Or o.fault: which of FAULTS, and o.right: how it should be; o.pair: with the other one beside it, both start together. w: width; plot: height of a curve below it.
  function html(o, w, plot) {
    var s = o.stroke, at = o.word in PARTS ? PARTS[o.word] : -1, timed = s && s.pull && s.rec, all = s && 60 / Math.min(45, Math.max(14, s.spm || 24));
    var data = s ? { s: { f: s.f.map(Math.round), len: +s.len.toFixed(3) }, bad: o.short ? 3 : at, pull: +(timed ? s.pull : all / (1 + (o.back || BACK))).toFixed(2), n: o.n, slow: !!o.slow, want: +(o.want || FULL).toFixed(3), short: !!o.short && s.len < o.want } : { fault: o.fault, right: !!o.right, pair: !!o.pair };
    if (s) data.roll = +(timed ? s.rec : all - data.pull).toFixed(2);
    var under = plot ? plot + 4 : 0, k = w / 236, max = s && Math.max.apply(null, s.f) || 1, curve = "";
    if (under) {     // in centimetres too, so the handle hangs right above its place on the curve
      data.plot = plot / k;
      var X = function (m) { return handle(data, m); }, Y = function (n) { return 6 + plot / k - n / max * (plot / k - 4); }, d = root.strokePath(s, X, Y);
      curve = `<path d="${d}Z" fill="var(--accent)" fill-opacity="0.26"/><path d="${d}" fill="none" stroke="var(--accent)" stroke-width="2.4" stroke-linejoin="round"/><path d="M${f1(TABLE[0])} ${f1(Y(0))}H212" stroke="var(--axis)" stroke-width="1.2"/>`;
    }
    run();
    return `<svg data-rower="${attr(data)}" width="${w}" height="${Math.round(135 * k + under)}" viewBox="-6 -133 236 ${f1(135 + under / k)}" role="img" aria-label="${s ? "Rower who repeats the stroke" : (o.right ? "The right way instead of: " : "The mistake: ") + FAULTS[o.fault].name}" stroke-linecap="round" style="overflow: visible" class="fix">${curve}${MACHINE}<g></g></svg>`;
  }
  // A longer pull than a full one is drawn as a full one: there is no more room behind the ribs
  function handle(o, m) {
    var way = TABLE[400] - TABLE[0], share = Math.min(1, o.s.len / o.want);
    return TABLE[0] + way * ((o.short ? (1 - share) / 2 : 0) + share * m / o.s.len);
  }
  // The way that a short stroke lacks, in front of and behind it
  function lacks(o) {
    var part = function (a, b, end) { return `<path d="M${f1(a)} -61H${f1(b)}M${f1(end)} -68V-54" stroke="${LOST}" stroke-width="3.4" fill="none"/>`; };
    return part(TABLE[0], handle(o, 0), TABLE[0]) + part(handle(o, o.s.len), TABLE[400], TABLE[400]);
  }
  // A bar that fills with the stroke, first the pull, then the recovery, each as wide as the time it takes
  function beat(pull, rec, high) {
    var part = function (s, c) { return `<span style="flex: ${+s.toFixed(2)} 1 0px; border-radius: ${high / 2}px; overflow: hidden; background: var(--band-row)"><span style="display: block; height: 100%; width: 0; background: ${c}"></span></span>`; };
    return `<div data-beat aria-hidden="true" style="display: flex; gap: 3px; height: ${high}px">${part(pull, "var(--accent)")}${part(rec, "var(--soft)")}</div>`;
  }
  // The same place on a curve elsewhere on the page. x, y: of 0 m and 0 N; perM, perN: how much a metre and a newton are
  function dot(x, y, perM, perN, r) { return `<circle data-dot="${attr([x, y, +perM.toFixed(3), +perN.toFixed(4)])}" r="${r}" fill="var(--text)"/>`; }

  // The same for a mistake (example()): perCm: how much a centimetre is; right: of the rower who does it right
  function faultDot(x, y, perCm, perN, r, right, colour) { return `<circle data-hand="${right ? "right" : "wrong"}" data-at="${attr([x, y, perCm, perN])}" r="${r}" fill="${colour}" stroke="var(--band)" stroke-width="2"/>`; }

  var still = root.matchMedia && root.matchMedia("(prefers-reduced-motion: reduce)");

  // t: seconds since the start of the pull -> [pulling, 0 to 1 of the way back]
  function place(t, pull, roll) { var on = t < pull, u = on ? t / pull : 1 - (t - pull) / roll; return [on, on ? 0.35 * u + 0.65 * smooth(u) : smooth(u)]; }

  // One step of one figure; el.rower keeps where it is
  function move(el, dt, dots, beats) {
    var text = el.getAttribute("data-rower"), me = el.rower || (el.rower = { t: 0, left: 0 }), o, f, at, zone, bad;
    if (me.text !== text) {
      o = JSON.parse(text);
      if (o.fault !== undefined && (!me.o || me.o.fault !== o.fault || me.o.pair !== o.pair)) me.t = 0;
      if (!me.o || me.o.n !== o.n) me.left = 2;            // strokes to show until the next one has to come
      me.text = text; me.o = o;
    }
    o = me.o; f = FAULTS[o.fault];
    var pull = f ? 0.9 : o.pull, roll = f ? (!o.right && f.back || 1.8) : o.roll, all = pull + roll;
    if (still && still.matches) me.t = pull * 0.45;        // no movement wanted: the middle of the pull
    else if (o.n === undefined || me.left > 0) {
      me.t += dt * (f ? 0.75 : o.slow ? CALM : 1);
      if (me.t >= all) { me.t = --me.left > 0 || o.n === undefined ? me.t % all : 0; }
    }
    at = place(me.t, pull, roll);
    beats.forEach(function (b) {
      [me.t / pull, (me.t - pull) / roll].forEach(function (share, i) { b.children[i].firstElementChild.style.width = f1(clamp(share) * 100) + "%"; });
    });
    var q = at[1], body;
    if (f) {
      zone = !at[0] ? -1 : q < ZONES[0] ? 0 : q < ZONES[1] ? 1 : 2; bad = -1; body = good(q);
      if (!o.right) { body = f.body(at[0], q); if (f.when(at[0], q)) zone = bad = f.part; }
    } else {
      var m = q * o.s.len; zone = !at[0] ? -1 : q < ZONES[0] ? 0 : q < ZONES[1] ? 1 : 2; bad = o.bad;
      body = pose((handle(o, m) - TABLE[0]) / (TABLE[400] - TABLE[0]));
    }
    var out = figure(body, zone, bad) + (o.short ? lacks(o) : "");
    if (o.plot) {
      var x = body.hand[0], y = 6 + o.plot - (at[0] ? force(o.s, m) : 0) / (Math.max.apply(null, o.s.f) || 1) * (o.plot - 4);
      out += `<path d="M${f1(x)} ${f1(6 - body.hand[1])}V${f1(y)}" stroke="var(--text)" stroke-width="1.2" stroke-dasharray="1.5 4"/><circle cx="${f1(x)}" cy="${f1(y)}" r="4.5" fill="var(--text)"/>`;
    }
    el.lastElementChild.innerHTML = out;
    if (f) dots.forEach(function (c) {
      if (c.getAttribute("data-hand") !== (o.right ? "right" : "wrong")) return;
      var line = example(o.fault, o.right), k = JSON.parse(c.getAttribute("data-at")), hand = function (on, u) { return (o.right ? good(u) : f.body(on, u)).hand[0]; };
      var from = hand(true, 0), at90 = clamp((body.hand[0] - from) / (hand(true, 1) - from)) * 90, n = Math.min(89, Math.floor(at90)), p = function (j) { return mix(line[n][j], line[n + 1][j], at90 - n); };
      c.setAttribute("cx", f1(k[0] + p(0) * k[2])); c.setAttribute("cy", f1(k[1] - (at[0] ? p(1) : 0) * k[3]));
    });
    else dots.forEach(function (c) {
      var k = JSON.parse(c.getAttribute("data-dot"));
      c.setAttribute("cx", f1(k[0] + m * k[2])); c.setAttribute("cy", f1(k[1] - (at[0] ? force(o.s, m) : 0) * k[3]));
    });
  }

  var last = 0, seen = 0, going = false;
  function run() {
    seen = Date.now();
    if (going || !root.requestAnimationFrame) return;
    going = true; last = 0; root.requestAnimationFrame(step);
  }
  function step(now) {
    var dt = last ? Math.min(0.1, (now - last) / 1000) : 0; last = now;
    document.querySelectorAll("svg[data-rower]").forEach(function (el) {
      if (!el.getClientRects().length) return;             // on another page
      seen = Date.now();
      var box = el.closest("[data-rower-box]");
      var all = function (what) { return box ? [].slice.call(box.querySelectorAll(what)) : []; };
      var pair = el.closest("[data-fault-box]");            // both rowers of a mistake share one graph
      move(el, dt, pair ? [].slice.call(pair.querySelectorAll("[data-hand]")) : all("[data-dot]"), all("[data-beat]"));
    });
    going = Date.now() - seen < 2000;                      // nothing to move: rests until the next html()
    if (going) root.requestAnimationFrame(step);
  }

  root.RowingFigure = { FAULTS: FAULTS, BACK: BACK, html: html, dot: dot, faultDot: faultDot, example: example, beat: beat, pose: pose, good: good, force: force, place: place };
  if (typeof module !== "undefined") module.exports = root.RowingFigure;
})(typeof window !== "undefined" ? window : globalThis);
