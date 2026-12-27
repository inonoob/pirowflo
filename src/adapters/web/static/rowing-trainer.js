// The trainer: compares strokes with your own easy stroke at the same stroke rate (trainings/trainer.py)
// and says what to do better: the tips while rowing and the page in the summary. Nothing here draws or
// asks the Pi; also loaded by Node for the tests. The idea comes from Oarlink and SmartRowBridge, see the
// README.
//
// Both strokes are drawn over the same length and up to the same peak, so only the shape counts, not how
// hard you pull. A pull starts with the legs, then the back swings, then the arms follow: where force is
// missing says what to change. The length is compared on its own.
(function (root) {
  "use strict";
  var E = root.RowingEngine || require("./rowing-engine.js"), dots = E.dots;

  var STEP_M = 0.0625, POINTS = 40;
  var SEEN_M = 23 * STEP_M;   // the pulley's curve ends here: a longer stroke goes on, but its last force isn't measured
  // the part of the pull, and how much force may be missing there before it counts, in %: every stroke is
  // a bit different, so the average of 8 strokes while rowing may differ more than that of 500 m
  var ZONES = [["Legs", 0, 0.38, 9, 12], ["Back", 0.38, 0.68, 7, 9], ["Finish", 0.68, 1, 18, 22]];
  var SHORT = 4;             // % shorter than the easy stroke
  // A stroke below 65 % of your height is never good, also when all of them are like that and the easy stroke can't
  // tell. trainer.py works it out ("shortest"), with an average height while yours is missing.
  // At another stroke rate a stroke has another shape and gets shorter. Further than NEAR_SPM from the easy stroke
  // only the curve itself is checked: the box is grey, and says that there are too few rows to compare with.
  var NEAR_SPM = 3, FAR_SPM = 12, ENOUGH = 60;      // ENOUGH: LEAST_SAVED of trainer.py
  var LEAST = 6;             // strokes, fewer say nothing
  // The curve itself, without any easy stroke, so a habit is found too. A good one is one smooth hill, and its peak is
  // at about 40 % of the pull (the README says where that comes from). Wide limits, only a clear mistake counts:
  var DIP = 4;               // % of the peak that the force may come back after a drop
  var LATE = 55;             // % of the pull, the middle of the strongest part
  var VARY = 7;              // % of the peak that the strokes may differ, "vary" of trainer.py

  // Where a tip, a limit or an exercise comes from: every one that has a source names it on the page. Only what
  // the page behind the link really says; the limits without one are our own, and the text says so.
  var SOURCES = {
    curve: ["Concept2, force curve", "https://www.concept2.com/blog/improving-your-rows-with-the-force-curve"],
    drills: ["Concept2, drills", "https://www.concept2.com/indoor-rowers/training/technique-videos/rowing-drills"],
    legs10: ["Concept2, the drive", "https://www.concept2.co.nz/Blog/x_post/Technique-exercises-for-speed-on-the-indoor-rower-the-drive-00106.html"],
    faults: ["Concept2, technique", "https://www.concept2.com/training/improve-your-rowing-technique"],
    british: ["British Rowing, technique", "https://www.britishrowing.org/indoor-rowing/go-row-indoor/how-to-indoor-row/british-rowing-technique/"],
    slow: ["British Rowing, perfect your technique", "https://www.britishrowing.org/indoor-rowing/go-row/how-to-indoor-row/perfect-your-technique/"],
    rowiq: ["RowIQ", "https://rowiqapp.com/blog/how-to-analyze-your-concept2-force-curve"],
    hydrow: ["Hydrow", "https://hydrow.com/blog/legs-only-drill/"],
    biomex: ["Biomex", "https://biomex.studio/rowing/"],
    boxrox: ["BOXROX", "https://www.boxrox.com/?p=160840"],
    kleshnev: ["Kleshnev 2005", "https://ojs.ub.uni-konstanz.de/cpa/article/view/853/779"],
    cerne: ["Cerne 2013", "https://pubmed.ncbi.nlm.nih.gov/23756001/"]
  };
  function sources(keys) { return keys.map(function (k) { return SOURCES[k]; }); }

  // by: where the advice comes from, drill: the exercise
  var TIPS = {
    Legs: { name: "Legs first", live: ["Push, and keep your", "arms straight"], happened: "Your force came late.",
            todo: "Push with your legs, and keep your arms straight until your legs are almost straight.",
            practise: "Start your next row with 10 strokes using only your legs, then add back and arms.", by: ["rowiq", "british"], drill: ["legs10"] },
    Back: { name: "More back", live: ["Swing back while your", "legs still push"], happened: "Your force dropped after the peak.",
            todo: "Swing your back while your legs still push, so there is no gap between them.",
            practise: "Start your next row with 10 strokes with straight arms, only legs and back, then add your arms.", by: ["rowiq"], drill: ["hydrow", "legs10"] },
    Finish: { name: "Strong finish", live: ["Swing back, then", "pull through"], happened: "Your pull faded early.",
              todo: "Swing back first, then pull the handle through to your ribs.",
              practise: "Start your next row with 10 slow strokes (18 to 24 spm), and pull through to your ribs every time.", by: ["british"], drill: ["slow"] },
    Length: { name: "Longer strokes", live: ["All the way forward, all", "the way to your ribs"], happened: "Your strokes got shorter.",
              todo: "All the way forward, all the way to your ribs.",
              practise: "Start your next row with 10 slow strokes (18 to 24 spm), each as long as you can without leaning far back.", by: ["british", "faults"], drill: ["slow"] },
    Steady: { name: "Same strokes", live: ["Row slower, every", "stroke the same"], happened: "Your strokes differed a lot from each other.",
              todo: "Row slower and make every stroke the same.",
              practise: "Start your next row with 20 slow strokes (18 to 24 spm), each one like the one before.", by: ["rowiq"], drill: ["slow"] },
    Good: { name: "Looks good", live: ["Keep rowing like this"] }
  };
  var MEANS = "You rowed like you usually do, and your curve has no clear mistake.";

  // The force at 40 places from the start to the end of the pull
  function shape(s) {
    var out = [], i, x, k;
    for (i = 0; i < POINTS; i++) {
      x = (i + 0.5) / POINTS * s.len / STEP_M; k = Math.floor(x);
      out.push((s.f[k] || 0) + ((s.f[k + 1] || 0) - (s.f[k] || 0)) * (x - k));
    }
    return out;
  }

  function away(stroke, easy) { return Math.abs(stroke.spm - easy.spm); }

  // A clear mistake of the curve itself, or null. form: which one, size: how big in %, at: where in % of the pull
  function mistake(s) {
    var a = shape(s), top = Math.max.apply(null, a), i, dip = { word: "Back", form: "dip", size: 0 }, high = [], list;
    for (i = 1; i < POINTS - 1; i++) {
      var gap = (Math.min(Math.max.apply(null, a.slice(0, i)), Math.max.apply(null, a.slice(i + 1))) - a[i]) / top * 100;
      if (gap > dip.size) { dip.size = gap; dip.at = (i + 0.5) / POINTS * 100; }
    }
    a.forEach(function (x, k) { if (x >= top * 0.95) high.push(k); });
    var middle = (high[0] + high[high.length - 1] + 1) / 2 / POINTS * 100;
    dip.much = dip.size / DIP;
    list = [dip, { word: "Legs", form: "late", size: middle, much: 1 + (middle - LATE) / 10 }, { word: "Steady", form: "steady", size: s.vary || 0, much: (s.vary || 0) / VARY }];
    list.sort(function (x, y) { return y.much - x.much; });
    return list[0].much > 1 ? list[0] : null;
  }

  // least: the shortest stroke in m that isn't too short, 0 = not known.
  // word: what to work on ("Good", "Legs", "Back", "Finish", "Length" or "Steady"), or "Curve OK": no mistake, but nothing to compare with; much: how far over the limit, 1 = at it;
  // less: how much force is missing in that part in %, limit: how much may be
  function judge(stroke, easy, live, least) {
    // nothing else counts then, and without an easy stroke it can still be seen
    if (stroke.len < least) return { word: "Length", much: 1 + (1 - stroke.len / least) * 100 / SHORT };
    if (!easy || away(stroke, easy) > NEAR_SPM) return mistake(stroke) || { word: "Curve OK", much: 0 };
    var a = shape(stroke), b = shape(easy), ka = Math.max.apply(null, a), kb = Math.max.apply(null, b), found = { word: "Good", much: 1 };
    var seen = POINTS * Math.min(1, SEEN_M / Math.max(stroke.len, easy.len));      // compared only where both are measured
    ZONES.forEach(function (z) {
      var x = 0, y = 0;
      for (var i = Math.round(z[1] * POINTS); i < Math.min(seen - 0.5, Math.round(z[2] * POINTS)); i++) { x += a[i] / ka; y += b[i] / kb; }
      var less = (1 - x / y) * 100, limit = z[live ? 4 : 3], much = less / limit;
      if (much >= found.much) found = { word: z[0], much: much, less: less, limit: limit };
    });
    var short = (1 - stroke.len / easy.len) * 100 / SHORT;
    if (short >= found.much) return { word: "Length", much: short };
    return found.word === "Good" && mistake(stroke) || found;
  }

  // The average of some strokes or averages ({f, len, spm, n, pull, rec})
  function mean(list) {
    var all = 0, out = { f: [], len: 0, spm: 0, n: 0 };
    list.forEach(function (s) { all += s.n || 1; });
    list.forEach(function (s) {
      var w = (s.n || 1) / all;
      for (var i = 0; i < 24; i++) out.f[i] = (out.f[i] || 0) + (s.f[i] || 0) * w;
      out.len += s.len * w; out.spm += s.spm * w;
    });
    out.n = all; out.peak = Math.max.apply(null, out.f);
    // seconds of the pull and of the recovery, from those that have them
    var timed = list.filter(function (s) { return s.pull && s.rec; }), n = timed.reduce(function (a, s) { return a + (s.n || 1); }, 0);
    if (n) ["pull", "rec"].forEach(function (k) { out[k] = timed.reduce(function (a, s) { return a + s[k] * (s.n || 1); }, 0) / n; });
    return out;
  }

  // The easy stroke at the nearest rate, or null
  function pick(easy, spm) {
    var best = null;
    (easy || []).forEach(function (e) { if (Math.abs(e.spm - spm) <= FAR_SPM && (!best || Math.abs(e.spm - spm) < Math.abs(best.spm - spm))) best = e; });
    return best;
  }

  // --- while rowing ------------------------------------------------------------------------
  // run.coach, a plain object like the rest of run. Your first strokes of today only change the easy stroke:
  // it is a bit different every day. After them the tip looks at your last 8 strokes, comes when three
  // strokes in a row say the same, stays for 12, and comes back after 40 if nothing changed.
  var LAST = 8, SURE = 3, SHOW = 12, AGAIN = 40, SKIP = 5, LEARN = 40;
  var ROWER = 5;             // strokes that the rower is on the screen with a new tip (rowing-figure.js)

  function coach(easy) { return { easy: easy || [], n: 0, count: 0, first: [], learnt: false, last: [], word: "", same: 0, told: "", since: 0, left: 0 }; }

  // With every new value: looks at the stroke before the last one, whose length has arrived for sure
  function follow(run) {
    var c = run.coach, s = run.strokes[run.strokes.length - 2], p = run.parts[run.i];
    if (!c || run.n === c.n) return;
    c.n = run.n;
    if (!s || !s.spm) return;
    if (p && p.k !== "work") { c.last = []; c.left = 0; c.word = c.told = ""; return; }
    if (++c.count <= SKIP) return;
    var least = c.shortest ? c.shortest.len : 0;
    if (!c.learnt && s.len >= least) {                      // a stroke that is too short is no example to follow
      c.last = []; c.left = 0; c.word = ""; c.first.push(s);
      if (c.first.length >= LEARN) learn(c);
      return;
    }
    c.last = c.last.slice(1 - LAST).concat([s]);
    c.since++; if (c.left) c.left--;
    if (c.last.length < LAST) return;
    var m = mean(c.last), e = pick(c.easy, m.spm);
    var word = judge(m, e, true, least).word;
    if (word === "Curve OK") { c.left = 0; c.word = ""; return; }
    c.same = word === c.word ? c.same + 1 : 1; c.word = word;
    if (c.same < SURE) return;
    if (word !== c.told || word !== "Good" && c.since >= AGAIN) { c.told = word; c.since = 0; c.left = SHOW; c.tips = (c.tips || 0) + 1; }
  }
  function learn(c) {
    var today = mean(c.first), known = false;
    c.easy = c.easy.map(function (e) {
      if (e.late || Math.abs(e.spm - today.spm) > 2) return e;
      known = true;
      if (e.since) return today;                            // that one is old
      return mean([Object.assign({}, e, { n: 1 }), Object.assign({}, today, { n: 1 })]);
    });
    if (!known) c.easy.push(today);
    c.learnt = true; c.first = [];
  }

  // What the force curve shows: {easy, tip}, or null without the trainer. easy: null while it isn't known
  function now(run) {
    var c = run.coach, s = run.strokes[run.strokes.length - 1];
    if (!c || !s) return null;
    var tip = c.left ? TIPS[c.told] : null;
    var easy = pick(c.easy, c.last.length ? mean(c.last).spm : s.spm);
    return { easy: easy, want: wanted(easy, c.shortest), learning: !c.learnt, tip: tip && { name: tip.name, lines: tip.live, good: c.told === "Good", word: c.told, nth: c.tips, fresh: c.left > SHOW - ROWER } };
  }

  // --- after the row -----------------------------------------------------------------------

  function cm(m) { return Math.round(m * 100); }
  function peakAt(s) { var a = shape(s); return Math.round((a.indexOf(Math.max.apply(null, a)) + 0.5) / POINTS * 100); }

  // Every 500 m on its own, or everything of one hard block together
  function units(pieces) {
    var out = [];
    pieces.forEach(function (x) {
      var last = out[out.length - 1];
      if (x.block && last && last[0].block === x.block) last.push(x); else out.push([x]);
    });
    return out;
  }
  // At most ten boxes: every 500 m, or more in one box for a long row; or every hard block
  function group(pieces) {
    var all = units(pieces), out = [];
    var size = pieces[0].block ? Math.ceil(all.length / 10) : [1, 2, 4, 10, 20, 40, 100].filter(function (n) { return all.length / n <= 10; })[0] || 200;
    for (var i = 0; i < all.length; i += size) out.push([].concat.apply([], all.slice(i, i + size)));
    return out;
  }
  // The word of a box: what differs most in it, "" without anything to compare
  function worst(list) {
    var rank = function (x) { return x.word === "Curve OK" ? 1 : x.word === "Good" ? 2 : 3; };
    var most = list.reduce(function (a, x) { return x.word && (!a || rank(x) > rank(a) || rank(x) === rank(a) && x.much > a.much) ? x : a; }, null);
    return most ? most.word : "";
  }

  // "2.500 to 3.500 m", "block 3" or "blocks 5 to 8"
  function span(list) {
    var a = list[0], b = list[list.length - 1];
    if (!a.block) return dots(a.start) + " to " + dots(b.end) + " m";
    return a.block === b.block ? "block " + a.block : "blocks " + a.block + (b.block === a.block + 1 ? " and " : " to ") + b.block;
  }
  function where(list) { return (list[0].block ? "in " : "from ") + span(list); }

  // pieces after each other with the same word
  function runs(list, word) {
    var out = [], before = false;
    list.forEach(function (x) {
      var yes = x.word === word;
      if (yes && before) out[out.length - 1].push(x); else if (yes) out.push([x]);
      before = yes;
    });
    return out;
  }
  function many(list) { return list.reduce(function (a, x) { return a + x.n; }, 0); }
  function longest(list) { return list.slice().sort(function (a, b) { return many(b) - many(a); })[0]; }

  // Below half of the height the legs aren't needed: the arms and the back alone move the handle that far (0.44 +
  // 0.47 m of 1.80 m, https://ojs.ub.uni-konstanz.de/cpa/article/view/853)
  function tiny(s, low) { return s.len < low.height / 200; }
  function called(e) { return e && e.late ? "usual sprint" : "easy stroke"; }
  function kept(e) { return "Your strokes had the same shape and length as " + (e && e.late ? "in your usual sprint" : "your easy stroke") + (e && e.since ? " from " + e.since : "") + "."; }
  // The sources of what happened() says about a mistake of the curve or a stroke that is too short
  function proof(word, s, low, bad) {
    if (bad && bad.form) return sources({ dip: ["curve"], late: ["biomex", "kleshnev"], steady: ["rowiq", "cerne"] }[bad.form]);
    return word === "Length" && low && s.len < low.len ? sources(["cerne"]) : [];
  }
  // low: "shortest" of trainer.py; bad: the piece that differs most, with what judge() found
  function happened(word, s, e, low, bad) {
    var size = bad && Math.round(bad.size);
    if (bad && bad.form === "dip") return "Your force drops at " + Math.round(bad.at) + " % of the pull, then comes back by " + size + " % of the peak. A good curve is one smooth hill.";
    if (bad && bad.form === "late") return "Your force is strongest at " + size + " % of the pull. About 40 % is good, after " + LATE + " % is late.";
    if (bad && bad.form === "steady") return "Your strokes differ by " + size + " % of the peak from their average, our own limit is " + VARY + " %.";
    if (word === "Length" && low && s.len < low.len)
      return cm(s.len) + " cm is too short. " + (low.guess ? "For " + low.guess + " of " : "At your height of ") + low.height + " cm it should be at least " + cm(low.len) + " cm." +
        (tiny(s, low) ? " The arms and the back alone can do that, without the legs." : "");
    if (word === "Length") return "Your strokes got shorter: " + cm(s.len) + " cm instead of " + cm(e.len) + " cm.";
    var a = peakAt(s), b = peakAt(e), j = judge(s, e, false, 0), what = TIPS[word].happened;
    if (word === "Legs" && a >= b + 4) what = "Your force came late: strongest at " + a + " % of the pull, on your " + called(e) + " at " + b + " %.";
    return what + (j.word !== word ? "" : " " + { Legs: "The start", Back: "The middle", Finish: "The end" }[word] + " has " + Math.round(j.less) + " % less force than your " + called(e) + ", our own limit is " + Math.round(j.limit) + " %.");
  }
  // What the strokes are compared with, and where that comes from
  function against(e) {
    var n = e.n - (e.today || 0), rows = e.rows === 1 ? "one earlier row" : "your last " + e.rows + " rows with this rate";
    return ["Compared with", "Your " + called(e) + ": " + dots(e.n) + (e.late ? " strokes" : " calm strokes") + " at " + e.spm.toFixed(1) + " spm, " + cm(e.len) + " cm. " +
      (e.since ? "They are from " + e.since + "." : !e.rows ? "They are from the start of this row." : e.today ? dots(n) + " are from " + rows + ", " + dots(e.today) + " from the start of this one." : "They are from " + rows + ".")];
  }

  // The page for one training: verdict(), and how long the strokes should be (want, short, note). data: from /api/trainings/<id>/trainer; at: the box that was tapped, -1 for the whole
  // row. {none: text} when there is nothing to compare.
  function page(data, at) {
    var out = verdict(data, at), low = data.shortest;
    if (!out.stroke || !out.easy && !out.lacks) return out;
    out.want = wanted(out.easy, low); out.short = !!out.lacks && out.stroke.len < out.want; out.tiny = !!low && tiny(out.stroke, low);
    if (low && low.guess && (out.pick < 0 || out.short)) out.note = "The length is judged for " + low.guess + ". Add your height under your name.";
    return out;
  }
  // How long a stroke should be, in m
  function wanted(easy, low) { return Math.max(easy ? easy.len : 0, low ? low.len : 0); }

  function verdict(data, at) {
    var low = data.shortest;
    var pieces = data.pieces.map(function (x) {
      var e = x.n >= LEAST ? pick(data.easy, x.spm) : null;
      var found = x.n >= LEAST ? judge(x, e, false, low ? low.len : 0) : { word: "", much: 0 };
      return Object.assign({}, x, found);
    });
    var known = pieces.filter(function (x) { return x.word; });
    if (!known.length) return { none: "There are too few strokes to say anything. Row a few minutes, then the trainer can compare." };
    var boxes = group(pieces).map(function (list) {
      var a = list[0], b = list[list.length - 1];
      return { list: list, word: worst(list),
               name: a.block ? (a.block === b.block ? String(a.block) : a.block + "–" + b.block) : dots(b.end) };
    });
    var box = boxes[at], blocks = !!pieces[0].block, out = { pick: box ? at : -1, word: box ? box.word : "", blocks: blocks, found: [], inside: null,
      boxes: boxes.map(function (b) { return { name: b.name, word: b.word }; }) };
    var usable = (box ? box.list : pieces).filter(function (x) { return x.word; });
    var compare = function (list, name) { out.stroke = mean(list); out.easy = pick(data.easy, out.stroke.spm) || pick(data.easy, list[0].spm); out.name = name; };
    var sure = usable.filter(function (x) { return x.word !== "Curve OK"; });
    if (sure.length) usable = sure;
    if (!box) {
      var judged = boxes.filter(function (b) { return b.word && b.word !== "Curve OK"; }), grey = boxes.filter(function (b) { return b.word === "Curve OK"; }), good = judged.filter(function (b) { return b.word === "Good"; }).length;
      var tips = ["Legs", "Back", "Finish", "Length", "Steady"].map(function (w) { return { word: w, runs: runs(pieces, w) }; }).filter(function (t) { return t.runs.length; });
      tips.forEach(function (t) { t.n = t.runs.reduce(function (a, r) { return a + many(r); }, 0); });
      tips.sort(function (a, b) { return b.n - a.n; });
      compare(usable, "Whole row"); out.lacks = !!tips.length && tips[0].word === "Length";
      out.unsure = !sure.length;
      out.head = !sure.length ? "Your curve looks OK" : !good && out.lacks ? "Your strokes are too short" : !good && (!out.easy || usable.every(function (x) { return x.form; })) ? "Your curve can be better" : !good ? "No part is as good as your easy stroke" : "Good stroke in " + good + " of " + judged.length + (judged.length === 1 ? " part" : " parts");
      tips.slice(0, 2).forEach(function (t) {
        var r = longest(t.runs), s = mean(r), more = t.runs.length - 1;
        out.found.push([TIPS[t.word].name + ", " + where(r) + (more ? " and " + more + " more" : ""),
                        (t.word === "Length" ? happened(t.word, s, pick(data.easy, s.spm) || out.easy, low) : TIPS[t.word].happened) + " " + TIPS[t.word].todo, proof(t.word, s, low).concat(sources(TIPS[t.word].by))]);
      });
      if (tips.length) out.found.push(["To practise", TIPS[tips[0].word].practise, sources(TIPS[tips[0].word].drill)]);
      if (grey.length) out.found.push([grey.length + (grey.length === 1 ? " part" : " parts") + " not compared", "There are too few rows at that stroke rate, so only the curve was checked. It has no clear mistake. Tap " + (grey.length === 1 ? "it" : "one") + " to see more."]);
      if (!tips.length && sure.length) out.found.push(["Nothing to change", MEANS, sources(["curve"])]);
      if (sure.length && out.easy) out.found.push(against(out.easy));
      return out;
    }
    var mixed = blocks && box.list[0].block !== box.list[box.list.length - 1].block;      // several blocks in one box
    out.insideName = mixed ? "Every block in this part" : "Every 500 m in this part";
    if (mixed) out.inside = units(box.list).map(function (u) { return { name: String(u[0].block), word: worst(u) }; });
    else if (box.list.length > 1) out.inside = box.list.map(function (x) { return { name: dots(x.end), word: x.word }; });
    if (!usable.length) {
      out.head = "Nothing to compare"; out.name = span(box.list);
      out.found.push(["Why?", "There were too few strokes."]);
      var some = box.list.filter(function (x) { return x.n; });
      out.stroke = some.length ? mean(some) : null; out.easy = null;
      return out;
    }
    if (box.word === "Curve OK") {
      compare(usable, span(box.list)); out.unsure = true;
      out.head = "Curve OK, " + where(box.list);
      out.found.push(["The curve", "One smooth hill, and your strokes are alike.", sources(["curve"])], ["Why is it grey?", "You rowed it at " + out.stroke.spm.toFixed(1) + (out.easy ? " spm, too far from your easy stroke at " + out.easy.spm.toFixed(1) + " spm to compare them." : " spm. You have no easy strokes at anything like this rate.")],
                     ["What helps", "The trainer needs " + ENOUGH + " strokes at about " + Math.round(out.stroke.spm) + " spm from earlier rows. Sprints count too."]);
      return out;
    }
    if (box.word === "Good") {
      compare(usable, span(box.list));
      out.head = "Good stroke, " + where(box.list);
      out.found.push(["What happened", kept(out.easy)], against(out.easy), ["What does Good mean?", MEANS, sources(["curve"])]);
      return out;
    }
    var part = longest(runs(box.list, box.word)), bad = part.reduce(function (a, x) { return x.much > a.much ? x : a; });
    out.unsure = !!bad.form;                                // seen without the easy stroke
    compare(part, span(part)); out.lacks = box.word === "Length";
    out.head = TIPS[box.word].name + ", " + where(part);
    out.found.push(["What happened", happened(box.word, out.stroke, out.easy, low, bad), proof(box.word, out.stroke, low, bad)], ["What to do", TIPS[box.word].todo, sources(TIPS[box.word].by)], ["To practise", TIPS[box.word].practise, sources(TIPS[box.word].drill)]);
    if (out.easy && away(out.stroke, out.easy) <= NEAR_SPM) out.found.push(against(out.easy));
    else if (bad.form) out.found.push(["Compared with", "Only with a good curve in general: there are too few strokes at " + out.stroke.spm.toFixed(1) + " spm yet to compare with your own."]);
    return out;
  }

  root.RowingTrainer = { judge: judge, mean: mean, pick: pick, coach: coach, follow: follow, now: now, page: page, sources: sources };
  if (typeof module !== "undefined") module.exports = root.RowingTrainer;
})(typeof window !== "undefined" ? window : globalThis);
