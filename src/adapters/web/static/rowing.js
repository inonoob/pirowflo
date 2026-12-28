// The rowing page: which screen is shown, the values behind it, and what the buttons do.
// rowing-engine.js runs the training, rowing-views.js draws the screens as HTML text.
(function () {
  "use strict";
  var E = window.RowingEngine, V = window.RowingViews, T = window.RowingTrainer, Feel = window.PiRowFloFeel;
  var dots = E.dots, metres = E.metres, clock = E.clock, span = E.span;
  var stage = document.getElementById("stage");

  var TYPES = [["free", "Just row"], ["distance", "Distance"], ["time", "Time"], ["pyramid", "Pyramid"], ["hiit", "HIIT"]];
  var PRESETS = {
    free: [],
    distance: [["2.000 m", { m: 2000 }], ["5.000 m", { m: 5000 }], ["6.000 m", { m: 6000 }], ["10.000 m", { m: 10000 }],
               ["Half marathon", { m: 21097 }], ["Marathon", { m: 42195 }]],
    time: [["20 min", { min: 20 }], ["30 min", { min: 30 }], ["45 min", { min: 45 }], ["60 min", { min: 60 }]],
    pyramid: [["1 to 4 min", { unit: "time", lo: 60, hi: 240 }], ["1 to 5 min", { unit: "time", lo: 60, hi: 300 }],
              ["250 to 1.000 m", { unit: "dist", lo: 250, hi: 1000 }], ["500 to 2.000 m", { unit: "dist", lo: 500, hi: 2000 }]],
    hiit: [["30 / 30", { hard: 30, easy: 30, rounds: 10 }], ["40 / 20", { hard: 40, easy: 20, rounds: 10 }],
           ["Tabata 20 / 10", { hard: 20, easy: 10, rounds: 8 }], ["4 x 4 min", { hard: 240, easy: 180, rounds: 4 }]]
  };
  var RUN_MAX_AGE_MS = 30 * 60 * 1000;   // a running training is picked up again after a reload

  function recall(key) { try { return JSON.parse(localStorage.getItem(key)); } catch (e) { return null; } }
  function keep(key, value) {
    try { if (value === null) localStorage.removeItem(key); else localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* private mode */ }
  }

  var saved = recall("pirowflo-rowing") || {};
  var st = { screen: "setup", type: E.DEFAULTS[saved.type] ? saved.type : "distance", cfg: {}, sel: -1, view: saved.view || "force", alone: !!saved.alone,
             tab: "fit", box: -1, slow: true, fault: -1, right: false, seen: 0, range: 1, kpi: "vo", cat: "all", pick: -1, busy: false, error: "", text: "", button: false };
  TYPES.forEach(function (t) { st.cfg[t[0]] = Object.assign({}, E.DEFAULTS[t[0]], (saved.cfg || {})[t[0]]); });
  var lastProgress = recall("pirowflo-progress");      // what the progress page showed last
  if (lastProgress && /^(all|free|pyramid|hiit|(distance|time)(:\d+)?)$/.test(lastProgress.cat)) { st.cat = lastProgress.cat; st.kpi = String(lastProgress.kpi); st.range = Number(lastProgress.range) || 0; }
  var visit = 0;            // counts up when another page comes on the screen: what still runs for this one then stops
  var data = null;          // last /api/rowing answer
  var status = null;        // last /api/status answer
  var run = null, live = null, liveAt = 0;
  var fromTrainings = false;
  var shown = null;         // the training on the summary page

  function api(method, path, body) {
    var opts = { method: method, headers: {} };
    if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    return fetch(path, opts).then(function (r) {
      return r.json().then(function (d) { if (!r.ok) throw new Error(d.error || "HTTP " + r.status); return d; });
    });
  }
  // the current athlete's rows, or those of the athlete who rowed one training
  function load(id) { return api("GET", "/api/rowing" + (id ? "?training=" + encodeURIComponent(id) : "")).then(function (d) { data = d; return d; }); }
  function rows() { return data ? data.rows : []; }

  // --- records and earlier rows --------------------------------------------------------------

  function amountOf(type, c) { return type === "distance" ? c.m : type === "time" ? c.min * 60 : 0; }
  // the best earlier result: seconds for a distance, metres for a time, 0 without one
  function record(type, target, before) {
    var best = 0;
    rows().forEach(function (r) {
      if (r.type !== type || r.target !== target || !r.done || before && r.start >= before) return;
      var v = type === "distance" ? r.t : r.m;
      if (!best || (type === "distance" ? v < best : v > best)) best = v;
    });
    return best;
  }
  function day(unix, year) {
    var d = new Date(unix * 1000);
    return year ? window.PiRowFloDates.month(d, true) : window.PiRowFloDates.day(d);
  }

  // --- setup ---------------------------------------------------------------------------------

  function cfg() { return st.cfg[st.type]; }
  // The average pace of the best row at this distance or time, 0 without one
  function paceOf(type, target, best) { return !best ? 0 : type === "distance" ? best / target * 500 : target / best * 500; }
  function bestPace() { var target = amountOf(st.type, cfg()); return paceOf(st.type, target, record(st.type, target)); }
  function racesBest() { return !st.alone && cfg().against === "best" && bestPace() > 0; }
  function parts() { return E.build(st.type, racesBest() ? Object.assign({}, cfg(), { pace: bestPace() }) : cfg()); }
  function setCfg(change) {
    Object.assign(cfg(), change);
    keep("pirowflo-rowing", { type: st.type, cfg: st.cfg, view: st.view, alone: st.alone });
  }
  function setOwn(keys, change) {
    var own = Object.assign({}, cfg().own);
    keys.forEach(function (k) { if (change) own[k] = Object.assign({}, own[k], change); else delete own[k]; });
    setCfg({ own: own });
  }
  function minutes(n) { return n ? n + " min" : "none"; }
  function pause(n) { return n ? span(n) : "none"; }

  // [label, key, step, lowest, highest, format]
  function stepList() {
    var c = cfg(), D = c.unit === "dist", size = D ? metres : span;
    // on a phone the fixed pause goes beside the target pace, so everything fits above the plan
    var beside = screenSize.phone && c.rule === "fixed", every = [["Every pause", "rest", 15, 0, 600, pause]];
    var pace = ["Target pace", "pace", 1, 90, 210, clock], easy = [["Warm-up", "warm", 1, 0, 15, minutes], ["Cool-down", "cool", 1, 0, 15, minutes]];
    return {
      free: [[], []],
      distance: [[["Distance", "m", 500, 100, 42195, metres], pace], []],
      time: [[["Time", "min", 5, 5, 120, minutes], pace], []],
      pyramid: [[["First step", "lo", D ? 250 : 30, D ? 250 : 30, D ? 500 : 120, size], ["Top step", "hi", c.lo, c.lo, c.lo * 6, size], pace].concat(beside ? every : []),
                (c.rule === "fixed" && !beside ? every : []).concat(easy)],
      hiit: [[["Hard", "hard", 5, 10, 480, span], ["Pause", "easy", 5, 0, 300, pause], ["Rounds", "rounds", 1, 1, 30, String]].concat(easy, [pace]), []]
    }[st.type];
  }
  function partSteps(p) {
    if (!p) return [];
    var by = p.m ? 50 : p.k === "warm" || p.k === "cool" ? 60 : st.type === "hiit" ? 5 : 15;
    var list = [["Length", "len", by, p.m ? 50 : 5, p.m ? 5000 : 1800, p.m ? metres : span]];
    if (p.k === "work") list.push(["Target pace", "pace", 1, 90, 210, clock]);
    return list;
  }
  function between(n, lo, hi) { return Math.min(hi, Math.max(lo, n)); }
  function doStep(set, i, way) {
    if (set === "part") {
      var p = parts()[st.sel], x = partSteps(p)[i], now = x[1] === "len" ? p.m || p.s : p.pace, o = {};
      o[x[1]] = between(now + way * x[2], x[3], x[4]);
      setOwn([p.key], o);
      return;
    }
    var s = stepList()[set === "main" ? 0 : 1][i], c = cfg(), ch = {}, by = s[2];
    if (s[1] === "pace" && racesBest()) return;
    if (s[1] === "m" && (way < 0 ? c.m <= 500 : c.m < 500)) by = 100;      // short distances in steps of 100 m
    // back to round numbers from 21.097 m or 42.195 m
    var from = s[1] === "m" ? (way > 0 ? Math.floor : Math.ceil)(c.m / by) * by : c[s[1]];
    ch[s[1]] = between(from + way * by, s[3], s[4]);
    if (s[1] === "lo") ch.hi = ch.lo * between(Math.round(c.hi / ch.lo), 1, 6);
    // another number of steps or rounds: single changes would end up on the wrong part
    if (s[1] === "lo" || s[1] === "hi") ch.own = {};
    setCfg(ch);
  }

  function presetIndex() {
    var c = cfg(), found = -1;
    PRESETS[st.type].forEach(function (p, i) { if (Object.keys(p[1]).every(function (k) { return c[k] === p[1][k]; })) found = i; });
    return found;
  }

  // Whether the rower was told Ready (adapters/ready.py): "tap" and "resetting" mean that nothing counts yet
  var rower = {};
  function holds() { return rower.ready === "tap" || rower.ready === "resetting"; }

  // The rower: "off" (no connection started), "wait" (none found yet) or "ok", and what to say about it.
  // Rowing starts only with "ok"
  function rowerState() {
    if (!status) return ["wait", "Connecting to the Pi…"];
    if (!status.supervisor) return ["wait", "PiRowFlo can't be reached"];
    var i = status.live && status.live.connections && status.live.connections.input || {}, kind = status.program.input;
    if (["RUNNING", "STARTING", "STOPPING", "BACKOFF"].indexOf(status.program.state) < 0) return ["off", "No rower connected"];
    if (status.program.state === "RUNNING" && i.state === "connected") return ["ok", kind === "sr" ? "Put the handle back first" : "Rower connected"];
    if (i.state === "resting") return ["wait", "The rower is asleep, pull to wake it"];
    if (i.state === "lost") return ["wait", "Rower lost, reconnecting…"];
    if (i.state === "searching") return ["wait", kind === "sr" ? "Pull the handle to wake the SmartRow" : kind === "s4" ? "Searching, check the USB cable" : "Searching for the rower…"];
    return ["wait", "Connecting to the rower…"];
  }
  function chosen() {        // as picked on the Connections page
    var c = status && status.choice || recall("pirowflo-choice") || {};
    return { input: c.input || "s4", outputs: c.outputs || ["ble"] };
  }
  function connect() {
    st.busy = true; st.error = "";
    api("POST", "/api/start", chosen()).then(function () {
      if (status) status.program.state = "STARTING";      // until the next status
    }).catch(function (e) { st.error = e.message; }).then(function () { st.busy = false; render(); });
  }

  function setupView() {
    var c = cfg(), list = parts(), T = st.type, est = E.planSeconds(list), estM = E.planMetres(list), aim = "";
    var show = function (x, value) { return { label: x[0], text: x[5](value), less: x[1] === "pace" ? "faster" : "less", more: x[1] === "pace" ? "slower" : "more" }; };
    var rower = rowerState(), steps = stepList(), P = list[st.sel];
    if (T === "distance" || T === "time") {
      var isD = T === "distance", rec = record(T, amountOf(T, c)), dif = Math.round(isD ? rec - est : estM - rec), by = isD ? E.gap(dif) : metres(Math.abs(dif));
      if (racesBest()) aim = "Your record: " + (isD ? clock(rec) : metres(rec)) + ", at " + clock(bestPace()) + " per 500 m";
      else aim = "At " + clock(c.pace) + (isD ? " you finish in " + clock(est) : " you row " + metres(estM)) +
        (!rec ? ". No record yet, so this one sets it." : !dif ? ", the same as your record." : ", " + by + (isD ? (dif > 0 ? " faster" : " slower") : (dif > 0 ? " more" : " less")) + " than your record.");
    }
    return {
      side: screenSize.side, types: TYPES, type: T, preset: presetIndex(), rule: c.rule, parts: list, sel: P ? st.sel : -1, parted: T === "pyramid" || T === "hiit",
      presets: PRESETS[T].map(function (p) {
        var r = T === "distance" || T === "time" ? record(T, amountOf(T, p[1])) : 0;
        return { name: p[0], record: r ? (T === "distance" ? clock(r) : metres(r)) : "" };
      }),
      steps: steps[0].map(function (x) {
        return x[1] === "pace" && racesBest() ? Object.assign(show(x, bestPace()), { label: "Pace of your record", fixed: true }) : show(x, c[x[1]]);
      }),
      against: T === "free" ? null : { off: st.alone, best: racesBest(), has: bestPace() > 0, name: T === "distance" || T === "time" ? "My current record" : "" }, steps2: steps[1].map(function (x) { return show(x, c[x[1]]); }),
      partSteps: partSteps(P).map(function (x) { return show(x, x[1] === "len" ? P.m || P.s : P.pace); }),
      partTitle: function (i) { return list[i].k === "rest" ? "Pause after " + list[i - 1].name.toLowerCase() : list[i].name; },
      isPause: !!P && P.k === "rest", isOwn: !!P && P.own, aim: aim, error: st.error, busy: st.busy, rower: rower[0], status: rower[1],
      total: T === "time" ? minutes(c.min) : clock(est) + (est < 3600 ? " min" : " h"),
      totalM: (T === "distance" ? "" : "about ") + metres(T === "distance" ? c.m : Math.round(estM / 100) * 100)
    };
  }

  function planName(type, target) {
    return type === "distance" ? metres(target) : type === "time" ? Math.round(target / 60) + " min" : { free: "Just row", pyramid: "Pyramid", hiit: "HIIT" }[type];
  }

  function start() {
    var c = cfg(), list = parts(), target = amountOf(st.type, c), mode = trainerMode();
    if (rowerState()[0] !== "ok") return;
    fromTrainings = false;
    st.busy = true; st.error = "";
    rowAt = Date.now();
    awake();         // in the tap itself: browsers may want one before a video plays
    api("POST", "/api/rowing/start", { type: st.type,
      parts: list.map(function (p) { return p.s ? { k: p.k, s: p.s } : { k: p.k, m: p.m }; }) }).then(function (r) {
      run = E.newRun(st.type, list, record(st.type, target), r.plan.time);
      run.name = planName(st.type, target); run.target = target; run.best = racesBest(); run.alone = st.alone;
      if (mode === "live") {
        run.coach = T.coach([]);
        var mine = run;            // its easy strokes come from the saved rows, a slow Pi needs a moment for them
        api("GET", "/api/trainer").then(function (d) { mine.coach.easy = d.easy.concat(mine.coach.easy); mine.coach.shortest = d.shortest; }).catch(function () { /* it learns them from this row */ });
      }
      st.busy = false; st.screen = "row"; live = null;
      keepRun(); follow(); render();
    }).catch(function (e) { st.busy = false; st.error = e.message; render(); });
  }

  // The screen stays on while rowing, and for 10 minutes while it waits for the first stroke
  var rowAt = Date.now(), WAIT_MS = 10 * 60 * 1000;
  function awake() {
    window.PiRowFloAwake.keep(!behind() && !away() && (st.busy || st.screen === "row" && !!run && (run.started || Date.now() - rowAt < WAIT_MS)));
  }

  // --- rowing --------------------------------------------------------------------------------

  var keptAt = 0;
  function keepRun() { keptAt = Date.now(); keep("pirowflo-run", run && { at: keptAt, run: run }); }

  function sendProgress() {
    var f = run.fin && E.whole(run) ? [run.fin.t, run.fin.d] : null;
    return api("POST", "/api/rowing/progress", { time: run.planTime, marks: run.marks, result: f });
  }

  var stream = null;
  function behind() { return !!window.PiRowFloFull && window.PiRowFloFull.behind; }     // this page goes on in the full screen frame
  function away() { return !window.PiRowFloPages.rowing(); }      // one of the other pages is on the screen (pages.js)
  window.addEventListener("pirowflo-behind", function () {
    if (st.screen === "row" && run) keepRun();
    if (stream) { stream.close(); stream = null; }
    awake();
  });
  function follow() {        // the live values, pushed by the Pi as they change
    if (behind() || away() || stream && stream.readyState !== 2) return;
    stream = new EventSource("/api/live");
    stream.onmessage = function (e) {
      if (!run) return;
      var d = JSON.parse(e.data), w = d.workout || {}, now = Date.now();
      var ours = w.since && w.since > run.planTime - 2;
      // ended elsewhere, or after 5 minutes without rowing (5 s: "Ready" ends the session before this one)
      if (w.state === "ended" && w.since > run.planTime + 5) { finish(false); return; }
      rower = d.rower || {};
      if (!d.values || d.values.distance_m === undefined) return;
      // before the reset to 0: these values are not where the training starts from
      if (holds() && !run.started) { run.base = null; live = null; render(); return; }
      live = d.values; liveAt = now;
      var ended = E.feed(run, live, now, w.state === "active" && ours ? d.time - w.since : 0);
      if (run.coach) T.follow(run);
      if (ended) partEnded();
      render();
    };
  }
  function partEnded() {
    keepRun();
    sendProgress().catch(function () { /* sent again with the next part, and on save */ });
    if (run.fin) finish(false);          // the last one: the Pi ends the session by itself, but the watch can't wait for that
  }

  function rowingView() {
    var v = live || {}, pace = v.pace_s > 0 ? v.pace_s : 0, b = E.band(run, pace ? 500 / pace : 0), p = run.parts[run.i];
    var highs = data && data.hr_highs, zone = -1, hr = v.heart_rate > 0 ? v.heart_rate : 0, waiting = !run.started;
    if (highs && hr) for (zone = 0; zone < 4 && hr > highs[zone + 1]; zone++);
    var target = p && p.pace, off = target && pace ? Math.round(pace) - Math.round(target) : 0, name = run.best ? "your record " : "target ", hint = "&nbsp;";
    if (run.parts.length && !waiting && !run.fin) {
      hint = !target ? "easy, no target" : !pace ? name + clock(target) : !off ? (run.best ? "same as " : "on ") + name + clock(target) :
        Math.abs(off) + " s " + (off < 0 ? "faster" : "slower") + " than " + name + clock(target);
    } else if (waiting && target) hint = name + clock(target);
    var line = b.line, input = status && status.live && status.live.connections && status.live.connections.input;
    var up = !input || input.state === "connected";
    var tap = waiting && up && rower.ready === "tap" && Date.now() - rowAt > 2500;      // not for the moment until the tap arrives
    if (waiting) line = tap ? "Put the handle back, then tap Ready" : up && holds() ? "One moment, the rower goes back to 0…" :
      live && up ? (rower.monitor_workout ? "Ready! The S4 has a workout of its own too" : "Ready! Your first pull starts the clock") : status && !status.supervisor ? rowerState()[1] : "Connecting to the rower…";
    else if (Date.now() - liveAt > 5000) line = "No values from the rower, trying again…";
    // the rower (System page): all the time in place of the heart rate graph, or for some strokes with a new tip
    var now = T.now(run), tip = now && now.tip, always = !!run.coach && trainerMode() === "live" && figureMode() === "always", man = null, cur = run.strokes[run.strokes.length - 1];
    if (now && trainerMode() === "live" && (always ? !screenSize.phone || st.view === "hr" : figureMode() === "tip" && tip && !tip.good && tip.fresh && tip.nth !== st.seen))
      man = { stroke: cur, word: tip ? tip.word : "", want: now.want, short: !!tip && tip.word === "Length", back: v.ratio, n: run.n };
    if (!run.parts.length && !waiting && line === b.line) line = v.kcal ? dots(v.kcal - run.base.kcal) + " kcal" : "";
    return {
      W: screenSize.w, run: run, waiting: waiting || !live || live.strokes - run.base.strokes < 3, band: b, line: line, tap: tap, ready: waiting && !!live && up && !tap && !holds(), title: waiting && live ? run.name + ", start rowing" : run.name, titleShort: run.name,
      pace: pace ? clock(pace) : "–", hint: hint, spm: v.spm ? v.spm.toFixed(1) : "–", ratio: v.ratio ? "1 : " + v.ratio.toFixed(1) : run.ratio ? "–" : "", race: E.race(run), watts: v.watts ? dots(v.watts) : "–", hr: hr || "–",
      zone: zone, zoneStarts: highs ? starts(highs.slice(1), highs[0]) : null, maxHr: data && data.athlete.max_hr, view: st.view,
      rower: man, always: always, tip: tip,
      average: run.d >= 5 ? clock(run.t / run.d * 500) : "–", split: run.split ? clock(run.split) : "–"
    };
  }
  // where zones 1 to 5 begin, from the highest heart rate of each (and of what lies below zone 1)
  function starts(highs, below) {
    return [below ? below + 1 : Math.round(highs[4] * 0.5)].concat(highs.slice(0, 4).map(function (h) { return h + 1; }));
  }

  // The session is over: wait until the Pi has written it, then show the summary. drop: dismissed,
  // so it is deleted instead (the Pi always saves a session that ends).
  // "Stop your watch now" comes at once: the right time on the watch counts more than its last metres,
  // which arrive up to a second later (the countdown before the end is in E.band).
  var finishing = false, READ_MS = 4000;       // long enough to read "Stop your watch now"
  function finish(ask, drop) {
    if (finishing) return;
    var now = visit;
    finishing = true;
    var done = run, tries = run.d < 90 ? 9 : 0;       // too short to be saved: no long wait
    st.screen = "msg"; st.watch = true; st.metres = drop ? 0 : Math.floor(run.fin && E.whole(run) ? run.fin.d : run.d); st.time = run.fin && E.whole(run) ? run.fin.t : 0; st.text = drop ? "Dismissing the session…" : "Saving your session…"; st.button = false;
    render();
    function look() {
      if (now !== visit) return;
      load().then(function (d) {
        if (now !== visit) return null;
        var mine = d.newest;            // of anyone: the strap can pick another athlete
        if (mine && mine.start > done.planTime - 2) {
          return drop ? api("POST", "/api/trainings/delete", { id: mine.id }).then(function () { return load(); }).then(setup) : show(mine.id).then(stop);
        }
        if (++tries < 12) { setTimeout(look, 1500); return null; }
        if (drop && done.d < 90) { setup(); return null; }
        st.text = done.d < 100 ? "Nothing was saved: a session needs at least 100 m." : "The session is not in the list yet. Look at Trainings in the menu.";
        st.button = true; st.watch = false; stop(); return render();
      }).catch(function () { if (now !== visit) return; if (++tries < 12) setTimeout(look, 1500); else { st.text = "The Pi can't be reached."; st.button = true; st.watch = false; stop(); render(); } });
    }
    function setup() { stop(); st.screen = "setup"; render(); }
    function stop() { finishing = false; run = null; keepRun(); if (stream) { stream.close(); stream = null; } }
    if (!ask) { setTimeout(look, READ_MS); return; }
    sendProgress().catch(function () { /* the Pi works out the parts from its own records */ }).then(function () { return api("POST", "/api/end-workout", {}); })
      // an error too: without a connection the session has ended already, and this page must never keep anyone
      .catch(function () { /* see above */ }).then(function () { setTimeout(look, READ_MS); });
  }

  // Why there is no VO2max, for one training or for all of them
  function whyNot(row) {
    var a = data ? data.athlete : {};
    if (a.id === "guest") return "Trainings of Guest have no VO2max. Pick yourself at the top before you row.";
    var missing = [["weight_kg", "weight"], ["sex", "sex"]].filter(function (x) { return !a[x[0]]; }).map(function (x) { return x[1]; });
    if (missing.length) return "Your " + missing.join(" and ") + (missing.length > 1 ? " are" : " is") + " missing. Tap your name at the top to add " + (missing.length > 1 ? "them." : "it.");
    var need = "Row a Distance or Time training to its end, 4 minutes and 1.000 m or more, as fast as you can.";
    if (!row) return need;
    if (row.type !== "distance" && row.type !== "time") return need + " Other trainings don't count.";
    if (!row.done) return "This training was stopped before its end. " + need;
    return "This training was too short. " + need;
  }

  // --- summary -------------------------------------------------------------------------------

  function show(id) {
    var now = visit, from = st.screen;
    return Promise.all([api("GET", "/api/trainings/" + encodeURIComponent(id)), load(id)]).then(function (got) {
      if (now !== visit || st.screen !== from) return;       // something else was opened meanwhile
      var d = got[0].training || got[0];
      if (!d.rowing) throw new Error("This session was saved before the rowing page existed.");
      if (from !== "sum") { st.tab = "fit"; st.box = st.fault = -1; }
      if (shown && shown.id === id) { d.trainer = shown.trainer; d.sizes = shown.sizes; }
      if (from === "sum" && shown.id === id && shown.rowing.curve) { d.rowing.curve = shown.rowing.curve; d.rowing.rhythm = shown.rowing.rhythm; }
      shown = d; st.screen = "sum";
      history.replaceState(history.state, "", "#t=" + id);
      render();
      // the power curve in full and the pull of every 500 m, from the training's seconds (older trainings have only a few points)
      api("GET", "/api/trainings/" + encodeURIComponent(id) + "/graphs").then(function (g) { d.rowing.curve = g.curve; d.rowing.rhythm = g.rhythm; render(); }).catch(function () { /* the few points stay */ });
    });
  }

  // The trainer's page: only with force curves, and unless it is off (System page). Asked for once
  function trainerMode() { return status && status.trainer || data && data.trainer || "off"; }
  function figureMode() { return status && status.figure || data && data.figure || "off"; }
  function trainerOn() { return trainerMode() !== "off" && !!shown.rowing.force; }
  function trainerMissing() {
    if (shown.trainer && status && shown.sizes === undefined) shown.sizes = window.athleteSizes(status);
    return trainerOn() && (shown.trainer === undefined || !!status && !!shown.trainer && shown.sizes !== window.athleteSizes(status));
  }
  function trainerData() {
    if (!trainerOn()) return null;
    if (trainerMissing()) {
      var id = shown.id;
      shown.trainer = shown.trainer || null; shown.sizes = status ? window.athleteSizes(status) : undefined;
      api("GET", "/api/trainings/" + encodeURIComponent(id) + "/trainer").then(function (d) {
        if (!shown || shown.id !== id) return;
        shown.trainer = d; render();
      }).catch(function () {
        if (!shown || shown.id !== id) return;
        shown.trainer = { none: "The trainer needs every second of a training, and this one was saved without them." }; render();
      });
    }
    // the tab is there at once; the Pi can need a moment to read the last rows
    return !shown.trainer ? { none: "One moment, looking at your strokes…" } : shown.trainer.none ? shown.trainer : T.page(shown.trainer, st.box);
  }

  function summaryView() {
    var r = shown.rowing, isD = r.type === "distance", isT = r.type === "time", all = isD || isT, name = r.type === "free" && r.planned === false ? "Rower only" : planName(r.type, r.target);
    var row = rows().filter(function (x) { return x.id === shown.id; })[0] || {};
    var old = all ? record(r.type, r.target, shown.start) : 0, better = !old ? 0 : isD ? old - r.time_s : r.distance_m - old;
    // a record stays one until a later row beats it
    var beaten = all && r.done && (!old || better > 0) ? rows().filter(function (x) {
      return x.start > shown.start && x.done && x.type === r.type && x.target === r.target && (isD ? x.t < r.time_s : x.m > r.distance_m);
    }).sort(function (a, b) { return a.start - b.start; })[0] : null;
    var isRecord = all && r.done && (!old || better > 0) && !beaten, by = isD ? E.gap(better) : metres(Math.abs(better));
    var free = r.type === "free", ok = all && r.done;
    var earlier = rows().filter(function (x) {
      return x.start < shown.start && !free && r.done && x.done && x.type === r.type && (all ? x.target === r.target : x.same === r.same);
    }).slice(-3).reverse();
    var x = shown.extras || {};
    var v = {
      trainer: trainerData(), coach: { rower: figureMode() !== "off", slow: st.slow, fault: st.fault, right: st.right },
      pull: x.drive_s && x.recovery_s ? { pull: x.drive_s, rec: x.recovery_s, rows: r.rhythm || [] } : null,
      r: r, kg: window.wattsPerKg(shown), beat: window.wattsPerBeat(shown), W: screenSize.w, H: screenSize.h, side: screenSize.side, tab: st.tab, record: isRecord, heading: day(shown.start) + (shown.athlete && shown.athlete.name && status && status.athletes && shown.athlete.id !== status.athletes.current ? ", " + V.esc(shown.athlete.name) : ""),
      short: name + (isRecord ? ", new record" : free ? "" : r.done ? ", done" : ", stopped early"),
      big: isT && r.done ? metres(r.distance_m) : clock(r.time_s),
      push: !ok ? metres(r.distance_m) + " rowed" : beaten ? "Your record until " + day(beaten.start) : !old ? "Your first one at this " + r.type : better > 0 ? by + " better than before" : !better ? "The same as your record" : by + " short of your record",
      pushLine: beaten ? "Your record now: " + (isD ? clock(record(r.type, r.target)) : metres(record(r.type, r.target))) : ok ? (!old ? "This is the one to beat now" : "Record before: " + (isD ? clock(old) : metres(old))) : dots(r.strokes) + " strokes",
      lastName: "Your last " + (["", "", "two ", "three "][earlier.length] || "") + (all ? name : r.type === "hiit" ? "HIIT" : "pyramids").replace("pyramids", earlier.length === 1 ? "pyramid" : "pyramids"),
      last3: earlier.map(function (x) {
        var q = Math.round(isD ? x.t - r.time_s : r.distance_m - x.m), a = Math.abs(q);
        return { day: day(x.start), value: isD ? clock(x.t) : metres(x.m), diff: !q ? "same" : isD ? E.gap(a) + " " + (q > 0 ? "slower" : "faster") : metres(a) + (q > 0 ? " less" : " more"),
          shift: !q ? "same" : (q > 0 === isD ? "+" : "−") + (isD ? E.gap(a) : metres(a)) };      // the same for a phone
      }),
      pacesName: isT ? "Pace per 500 m, every 5 minutes" : free || isD ? "Time for every 500 m" : "Pace per 500 m of the hard blocks",
      paceNames: r.paces.map(function (_, i) {       // where each bar ends; the last one can be shorter
        if (!isT && !isD && !free) return i + 1;
        var size = isT ? 300 : 500, all = isT ? r.time_s : r.distance_m, before = r.paces.length < 60 ? 0 : Math.max(0, Math.ceil(all / size) - 60);      // a long row keeps its last 60
        var end = Math.min((before + i + 1) * size, all);
        return isT ? (end % 60 ? clock(end) : end / 60) : dots(end);
      }),
      paceUnit: isT ? "Minutes" : free || isD ? "Metres" : "Hard block",
      zoneStarts: function (z) { return starts(z.highs, data && data.hr_highs && data.athlete.max_hr === z.max_hr ? data.hr_highs[0] : 0); }
    };
    v.long = beaten && earlier.length ? name + ", your record until " + day(beaten.start) : v.short + (ok && old ? ", " + v.push.replace("than before", "than your old one") : free ? ", " + metres(r.distance_m) : "");
    var line = rows().filter(function (x) { return x.start <= shown.start && x.vo2max && x.vo2max_new; }).slice(-8).map(function (x) { return x.vo2max; });
    v.vo = { value: row.vo2max ? tenth(row.vo2max) : 0, isNew: !!row.vo2max_new, line: line,
             why: whyNot(row) };
    return v;
  }

  // --- progress ------------------------------------------------------------------------------

  function tenth(v) { return v.toFixed(1); }

  // [name, days, days per point]
  var RANGES = [["Week", 7, 1], ["Month", 30, 1], ["90 days", 91, 7], ["6 months", 182, 7], ["2 years", 730, 30.42]];
  // sum: added up; span: the chart shows at least this much; fine: 10 for one decimal, axis: whole numbers there
  var KPIS = [
    { key: "vo", name: "VO2max", unit: "", text: tenth, axis: dots, fine: 10, up: "higher", low: "lower", span: 6, of: function (r) { return r.vo2max_row; } },
    { key: "five", name: "Time rowed", unit: "min", text: dots, sum: true, of: function (r) { return r.t / 60; } },
    { key: "pace", name: "Average pace", unit: "", text: clock, up: "slower", low: "faster", span: 10, of: function (r) { return r.pace; } },
    { key: "watts", name: "Power", unit: "W", text: dots, up: "more", low: "less", span: 30, of: function (r) { return r.watts; } },
    { key: "hr", name: "Heart rate", unit: "bpm", text: dots, up: "higher", low: "lower", span: 15, of: function (r) { return r.hr; } },
    { key: "spm", name: "Stroke rate", unit: "spm", text: tenth, axis: dots, fine: 10, up: "higher", low: "lower", span: 6, of: function (r) { return r.spm; } },
    { key: "m", name: "Distance rowed", unit: "m", text: dots, sum: true, of: function (r) { return r.m; } },
    { key: "kcal", name: "Calories", unit: "kcal", text: dots, sum: true, of: function (r) { return r.kcal; } }
  ];
  // Which trainings the progress page counts: all, one kind, or one distance or time ("distance:5000").
  function catOf(type, target) { return target && (type === "distance" || type === "time") ? type + ":" + target : type; }
  function setCat(c) {
    st.cat = c; st.pick = -1;
    if (c.indexOf(":") > 0) st.kpi = "five"; else if (st.kpi === "five") st.kpi = "vo";
  }
  function catList() { return [{ id: "all", name: "All trainings" }].concat(TYPES.map(function (t) { return { id: t[0], name: t[1] }; })); }
  // the second list: which distance or time, the usual ones and every other one that was rowed
  function targetList() {
    var type = st.cat.split(":")[0], now = Number(st.cat.split(":")[1]);
    if (type !== "distance" && type !== "time") return [];
    var all = PRESETS[type].map(function (p) { return amountOf(type, p[1]); });
    if (now) all.push(now);
    rows().forEach(function (r) { if (r.type === type && r.target && r.done) all.push(r.target); });
    all = all.filter(function (n, i) { return all.indexOf(n) === i; }).sort(function (a, b) { return a - b; });
    return [{ id: type, name: type === "distance" ? "All distances" : "All times" }].concat(all.map(function (n) { return { id: catOf(type, n), name: planName(type, n) }; }));
  }
  // the tiles for that choice: the second is the result for one distance or time, else the time rowed
  function kpiList() {
    var c = st.cat.split(":"), type = c[0], target = Number(c[1]), list = KPIS.slice();
    if (type === "distance" && target) list[1] = { key: "five", name: metres(target) + " time", unit: "", text: clock, up: "slower", low: "faster", span: 60,
      of: function (r) { return r.done && r.t; } };
    else if (type === "time" && target) list[1] = { key: "five", name: "Distance in " + planName(type, target), unit: "m", text: dots, up: "more", low: "less", span: 200, of: function (r) { return r.done && r.m; } };
    if (type === "free" || type === "pyramid" || type === "hiit") list[0] = { key: "vo", name: "Trainings", unit: "", text: dots, sum: true, count: true, of: function () { return 1; } };
    return list;
  }

  function progressView() {
    var rg = RANGES[st.range] || RANGES[1], N = Math.round(rg[1] / rg[2]), today = new Date(); today.setHours(0, 0, 0, 0);
    var ago = function (n, year) { var d = new Date(today); d.setDate(d.getDate() - Math.round(n)); return day(d / 1000, year); };
    // days since a row, by the calendar
    var age = function (r) { var d = new Date(r.start * 1000); d.setHours(0, 0, 0, 0); return Math.round((today - d) / 86400000); };
    var slot = function (r) { return N - 1 - Math.min(N - 1, Math.floor(age(r) / rg[2])); };
    var recent = rows().filter(function (r) { var a = age(r); return a >= 0 && a < rg[1] && (st.cat === "all" || st.cat === r.type || st.cat === catOf(r.type, r.target)); });
    var on = function (point) { return (rg[2] === 1 ? "on " : rg[2] === 7 ? "in the " : "in ") + point.when; };
    // at: the point that was tapped, else the newest one (or the total, for what is added up)
    var info = function (k, at) {
      var bins = [], j;
      for (j = 0; j < N; j++) bins.push([]);
      recent.forEach(function (r) { var x = k.of(r); if (x) bins[slot(r)].push(x); });
      var points = [];
      bins.forEach(function (b, j) {
        if (!b.length && !k.sum) return;
        var total = b.reduce(function (p, q) { return p + q; }, 0);
        var when = rg[2] === 1 ? ago(N - 1 - j) : rg[2] === 7 ? "week from " + ago((N - j) * 7 - 1) : ago((N - 1 - j) * rg[2], true);
        // by day every row is a point of its own, side by side; by week or month one point is the average
        if (rg[2] === 1 && !k.sum) b.forEach(function (x, i) { points.push({ j: j + (i + 0.5) / b.length - 0.5, v: x, when: when }); });
        else points.push({ j: j, v: k.sum ? total : total / b.length, when: when });
      });
      if (k.sum && points[at]) return { points: points, value: dots(points[at].v), sub: on(points[at]) };
      if (k.sum) {
        var all = points.reduce(function (p, q) { return p + q.v; }, 0), n = recent.length;
        return { points: all ? points : [], value: dots(all), sub: k.count && all ? (all / rg[1] * 7 < 1 ? "in this period" : (all / rg[1] * 7).toFixed(1) + " per week") : !all ? "nothing yet" : st.range ? dots(all / rg[1] * 7) + " " + k.unit + " per week" : n + (n === 1 ? " row" : " rows") };
      }
      if (!points.length) return { points: [], value: "–", sub: "nothing yet" };
      var a = points[0], z = points[at] || points[points.length - 1], fine = k.fine || 1, d = (Math.round(z.v * fine) - Math.round(a.v * fine)) / fine, D = k.fine ? tenth(Math.abs(d)) : Math.abs(d);
      var amount = k.text === clock ? (D < 60 ? D + " s" : clock(D) + " min") : k.unit ? D + " " + k.unit : D;
      return { points: points, value: k.text(z.v), sub: points.length < 2 ? "only one so far" : z === a ? "the first in this period" : !d ? "no change" : amount + " " + (d > 0 ? k.up : k.low) };
    };
    // the average of every row in the period; for what is added up, the average per row
    var average = function (k) {
      var vs = k.count ? [] : recent.map(k.of).filter(Boolean);
      if (!vs.length) return null;
      return { value: k.text(vs.reduce(function (p, q) { return p + q; }, 0) / vs.length), unit: k.unit,
        name: k.sum ? "Average per row" : ["Week", "Month", "90-day", "6-month", "2-year"][RANGES.indexOf(rg)] + " average" };
    };
    var list = kpiList(), K = list.filter(function (k) { return k.key === st.kpi; })[0] || list[0], I = info(K, st.pick), P = I.points;
    var v = {
      W: screenSize.w, side: screenSize.side, ranges: RANGES.map(function (r) { return r[0]; }), range: st.range, kpi: st.kpi, name: K.name, value: I.value, average: average(K),
      unit: P.length ? K.unit : "", under: K.name === "VO2max" ? "ml/kg/min" : "", sub: K.sum || P.length < 2 || !st.pick ? I.sub : I.sub + (I.sub === "no change" ? " since " + P[0].when : " than " + on(P[0])),
      note: K.low === "faster" ? "Lower in the chart is faster" : K.sum && !P[st.pick] ? "Total for the period" : "",
      empty: K.name === "VO2max" ? "No VO2max in this period.<br>" + whyNot().replace(/\. |, (?=as)/g, "$&<br>") : "Nothing in this period yet.",
      cats: catList(), cat: st.cat.split(":")[0], targets: targetList(), target: st.cat, kpis: list.map(function (k) { var n = info(k); return { key: k.key, name: k.name, unit: n.points.length ? k.unit : "", value: n.value, sub: n.sub }; })
    };
    if (!P.length) return v;
    var vs = P.map(function (p) { return p.v; }), lo = K.sum ? 0 : Math.min.apply(null, vs), hi = Math.max.apply(null, vs);
    var gap = K.sum ? 0 : (K.span - (hi - lo)) / 2;      // never zoom in so far that ordinary ups and downs look dramatic
    if (gap > 0) { lo -= gap; hi += gap; }
    var by = 1, sizes = [1, 2, 5, 10, 15, 30, 60, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000, 100000, 200000];
    sizes.some(function (q) { by = q; return Math.ceil(hi / q) - Math.floor(lo / q) <= 4; });
    lo = Math.floor(lo / by) * by; hi = Math.max(lo + by, Math.ceil(hi / by) * by);
    var grid = [], q, newest = P.length - 1, mid = Math.floor((N - 1) / 2), long = rg[2] > 30;
    for (q = lo; q <= hi; q += by) grid.push(q);
    while (newest && !P[newest].v) newest--;
    var pick = st.pick >= 0 && st.pick < P.length ? st.pick : newest;
    v.chart = { name: K.name, slots: N, lo: lo, hi: hi, bars: !!K.sum, grid: grid, axis: K.axis || K.text, text: K.text, points: P, pick: pick,
      tip: K.text(P[pick].v) + (K.unit ? " " + K.unit : "") + ", " + P[pick].when,
      labels: [0, mid].map(function (j) { return long ? ago((N - 1 - j) * rg[2], true) : ago((N - j) * rg[2] - 1); }).concat([long ? ago(0, true) : "today"]) };
    return v;
  }

  // --- drawing -------------------------------------------------------------------------------

  // The page is drawn at a fixed size and scaled to the screen; what is left over is given to the drawing.
  var screenSize = { w: 1280, h: 800, side: 48, phone: false };
  var HEIGHTS = { setup: [742, 784], sum: [788, 794], wait: [788, 844], prog: [762, 800], row: [800, 844], msg: [742, 784] };      // drawn for tablet, phone
  var top = document.getElementById("top"), tabs = document.getElementById("tabs"), menu = document.getElementById("menu"), fitted = "";
  function openMenu(open) { tabs.classList.toggle("open", open); menu.setAttribute("aria-expanded", String(open)); }      // on a phone
  function fit() {
    // no menu while rowing: nothing to tap by accident, and more room for the numbers
    top.hidden = st.screen === "row" || st.screen === "msg";
    var open = tabs.classList.contains("open");
    if (open) tabs.classList.remove("open");             // the open menu pushes the page down, it doesn't shrink it
    var bar = top.offsetHeight;
    if (open) tabs.classList.add("open");
    var w = document.documentElement.clientWidth, full = window.innerHeight, phone = w < full && w < 1000 || w < 560;
    var h = full - bar, high = HEIGHTS[st.screen][phone ? 1 : 0];
    var s = phone ? Math.max(0.7, Math.min(w / 390, h / high)) : Math.min(w / 1280, h / high);
    if (phone && w / s < 390) s = w / 390;
    screenSize = { w: Math.floor(w / s), h: Math.floor(Math.max(h / s, high)), phone: phone,
      side: bar && !phone ? Math.round(parseFloat(getComputedStyle(top).paddingLeft) / s) : 48 };       // in line with the logo
    fitted = st.screen;
    stage.style.width = screenSize.w + "px"; stage.style.height = screenSize.h + "px";
    stage.style.transform = "scale(" + s + ")";
    // a scaled element keeps its unscaled room: don't let the page scroll into it
    document.body.style.height = Math.ceil(screenSize.h * s + bar) + "px"; document.body.style.overflowY = screenSize.h * s > h + 1 ? "auto" : "hidden";
  }

  // Change only what is different, so a button keeps being the same one while it is pressed.
  function patch(from, to) {
    var a = from.firstChild, b = to.firstChild, nextA, nextB;
    while (b) {
      nextB = b.nextSibling;
      if (!a) { from.appendChild(b); b = nextB; continue; }
      nextA = a.nextSibling;
      if (a.nodeType !== b.nodeType || a.nodeName !== b.nodeName) from.replaceChild(b, a);
      else if (a.nodeType !== 1) { if (a.nodeValue !== b.nodeValue) a.nodeValue = b.nodeValue; }
      else if (!a.isEqualNode(b)) {
        var i, at;
        for (i = a.attributes.length - 1; i >= 0; i--) if (!b.hasAttribute(a.attributes[i].name)) a.removeAttribute(a.attributes[i].name);
        for (i = 0; i < b.attributes.length; i++) { at = b.attributes[i]; if (a.getAttribute(at.name) !== at.value) a.setAttribute(at.name, at.value); }
        if (!b.hasAttribute("data-rower")) patch(a, b);        // rowing-figure.js moves what is in it
      }
      a = nextA; b = nextB;
    }
    while (a) { nextA = a.nextSibling; if (a.className !== "sheen") from.removeChild(a); a = nextA; }      // the shine over a record ends by itself
  }

  // The menu: which page this is, and the pages that are switched off on System
  function markTab() {
    var on = st.screen === "prog" ? "tab-progress" : "tab-rowing";
    document.querySelectorAll(".tabs a, #me").forEach(function (a) {
      if (a.id === on) { a.setAttribute("aria-current", "page"); document.getElementById("here").textContent = a.textContent.trim(); } else a.removeAttribute("aria-current");
    });
  }
  document.getElementById("tab-progress").addEventListener("click", function (e) {
    if (away()) return;
    e.preventDefault(); openMenu(false);
    if (st.screen !== "prog") { ACTIONS.progress(); render(); }
  });

  var before = "";
  function render() {
    if (away()) return;
    if (fitted !== st.screen) { openMenu(false); fit(); markTab(); }
    var p = screenSize.phone, html = { setup: function () { return V.setup(setupView(), p); }, row: function () { return V.rowing(rowingView(), p); },
      sum: function () { return V.summary(summaryView(), p); }, prog: function () { return V.progress(progressView(), p); },
      wait: function () { return V.message({ text: "Opening the summary…" }, p); },
      msg: function () { return V.message(st, p); } }[st.screen]();
    var key = st.screen + (p ? "p" : "t"), box = document.createElement("template");
    box.innerHTML = html;
    if (before !== key) { stage.textContent = ""; window.scrollTo(0, 0); }
    var was = before;
    before = key;
    if (st.screen === "prog") keep("pirowflo-progress", { cat: st.cat, kpi: st.kpi, range: st.range });
    patch(stage, box.content);
    if (was !== key) Feel.screen(was, key);
    if (st.screen === "prog") Feel.progress(st.cat + (data && data.athlete.id), st.range, st.kpi, st.pick);
    else Feel.progressOff();
    awake();
    stage.querySelectorAll("select").forEach(function (l) {      // a list that was used no longer follows its "selected"
      if (l.value !== l.dataset.value) l.value = l.dataset.value;
    });
  }

  // --- what the buttons do ---------------------------------------------------------------------

  var ACTIONS = {
    type: function (t) { st.type = t; st.sel = -1; st.error = ""; setCfg({}); },
    preset: function (i) { st.sel = -1; setCfg(Object.assign(st.type === "pyramid" || st.type === "hiit" ? { own: {} } : {}, PRESETS[st.type][i][1])); },
    step: function (set, i, way) { doStep(set, Number(i), Number(way)); },
    against: function (who) { st.alone = who === "off"; setCfg(st.alone ? {} : { against: who }); },      // off counts for every kind of training
    rule: function (r) {
      var c = cfg(), own = {};
      Object.keys(c.own || {}).forEach(function (k) { if (k[0] !== "p") own[k] = c.own[k]; });
      setCfg({ rule: r, own: own });
    },
    part: function (i) { st.sel = st.sel === Number(i) ? -1 : Number(i); },
    "part-by": function (way) { var n = parts().length; st.sel = (st.sel + Number(way) + n) % n; },
    "part-open": function () { st.sel = Math.min(1, parts().length - 1); },
    "part-close": function () { st.sel = -1; },
    "part-undo": function () { setOwn([parts()[st.sel].key], null); },
    "part-all": function () {
      var list = parts(), p = list[st.sel];
      setOwn(list.filter(function (x) { return x.k === "rest"; }).map(function (x) { return x.key; }), { len: p.s });
    },
    start: start,
    connect: connect,
    skip: function () { E.skip(run); partEnded(); },
    save: function () { finish(true); },
    drop: function () { finish(true, true); },
    ready: function () { rowAt = Date.now(); api("POST", "/api/ready", {}).catch(function () { /* the button stays */ }); },
    cancel: function () {
      api("POST", "/api/rowing/cancel", {}).catch(function () { /* forgotten after an hour anyway */ });
      run = null; keepRun(); st.screen = "setup";
      if (stream) { stream.close(); stream = null; }
    },
    view: function (v) {
      var c = run && run.coach;
      st.view = v; st.seen = c && c.tips || 0;        // a tap puts the rower of this tip away
      setCfg({});
    },
    tab: function (t) { st.tab = t; },
    box: function (i) { st.box = Number(i); },
    slow: function () { st.slow = !st.slow; },
    right: function () { st.right = !st.right; },
    fault: function (i) {      // on a phone the other page starts at its top
      var turn = st.fault < 0 || Number(i) < 0;
      if (turn) st.right = false;
      st.fault = Number(i); render();
      var top = turn && screenSize.phone && stage.querySelector("[data-coach]");
      if (top) top.scrollIntoView({ block: "start" });
    },
    done: function () {
      if (fromTrainings) { history.back(); return; }
      st.screen = "setup"; shown = null; history.replaceState(null, "", location.pathname); load().then(render).catch(function () { /* keep the last */ });
    },
    progress: function () {
      // start with the training that is set, or the one just rowed
      var set = st.screen === "sum" && shown ? shown.rowing : { type: st.type, target: amountOf(st.type, cfg()) };
      setCat(catOf(set.type, set.target));
      st.screen = "prog"; history.pushState({ own: true }, "", "#progress");      // the same page as the menu's Progress
      load().then(render).catch(function () { /* keep the last */ });
    },
    range: function (i) { st.range = Number(i); st.pick = -1; },
    kpi: function (k) { st.kpi = k; st.pick = -1; },
    pick: function (i) { st.pick = Number(i); }
  };
  stage.addEventListener("click", function (e) {
    var b = e.target.closest("[data-do]");
    if (!b || b.disabled) return;
    var a = b.getAttribute("data-do").split(":");
    ACTIONS[a[0]].apply(null, a.slice(1));
    render();
  });

  // Another athlete, picked at the top of the page, by a strap or in another browser: their records and zones.
  window.addEventListener("pirowflo-athletes", function (e) { if (status) status.athletes = e.detail; followAthlete(); });
  function followAthlete() {
    var a = status && status.athletes;
    if (!a || !data || data.athlete.id === a.current || a.current !== "guest" && !a.athletes.some(function (x) { return x.id === a.current; })) return;
    load().then(function () {
      if (run && run.target) {
        run.record = record(run.type, run.target);
        if (run.best) {      // now against the best of this athlete, or the target pace without one
          run.best = run.record > 0;
          var pace = paceOf(run.type, run.target, run.record) || st.cfg[run.type].pace;
          run.parts.forEach(function (p) { p.pace = pace; });
        }
      }
      render();
    }).catch(function () { /* keep the last, tried again with the next status */ });
  }
  stage.addEventListener("change", function (e) {
    if (e.target.getAttribute("data-pick") === "cat") { setCat(e.target.value); render(); }
  });

  document.addEventListener("visibilitychange", function () {
    if (document.hidden) return;
    if (st.screen === "row") follow();
  });

  setInterval(function () {
    if (st.screen !== "row" || !run || behind()) return;
    if (E.tick(run, Date.now())) partEnded();
    if (Date.now() - keptAt > 3000) keepRun();
    render();
  }, 200);

  // The connection was stopped while this page shows a training: that ended the session on the Pi
  var gone = 0;
  function connectionGone() {
    var off = status.supervisor && ["STOPPED", "EXITED", "FATAL"].indexOf(status.program.state) >= 0 && Date.now() - rowAt > 5000;
    gone = off ? gone + 1 : 0;
    if (gone < 2) return;
    gone = 0;
    if (run.started) { finish(false); return; }
    ACTIONS.cancel();
    st.error = "The connection was stopped.";
    render();
  }

  var pollTimer = null, polling = false;
  function poll() {
    clearTimeout(pollTimer);
    if (polling || behind() || away()) return;
    if (document.hidden) { pollTimer = setTimeout(poll, 3000); return; }
    polling = true;
    api("GET", "/api/status").then(function (s) {
      status = s; window.PiRowFloPages.status(s);
      if (st.screen === "row") { follow(); connectionGone(); }
      if (st.screen === "setup" || st.screen === "row" || st.screen === "prog") followAthlete();
      if (st.screen === "setup" || st.screen === "sum" && trainerMissing()) render();
    }).catch(function () { status = null; }).then(function () { polling = false; pollTimer = setTimeout(poll, 2500); });
  }

  window.addEventListener("pirowflo-dates", function () { if (!away()) render(); });
  window.addEventListener("resize", function () { if (away()) return; fit(); render(); });

  // This page comes on the screen: a running training goes on, else what the address says
  function arrive() {
    var kept = recall("pirowflo-run"), link = /^#t=([\w-]+)$/.exec(location.hash);
    fromTrainings = !!link && !!(history.state && history.state.from);      // "Done" goes back there
    fitted = "";
    status = window.PiRowFloPages.latest() || status;
    if (kept && kept.run && Date.now() - kept.at < RUN_MAX_AGE_MS) { run = kept.run; st.screen = "row"; follow(); }
    else if (link) {
      // Trainings has fetched it already: there at once, and brought up to date below
      var ahead = window.PiRowFloPages.ahead(link[1]);
      if (ahead) { shown = ahead.training; data = ahead.rowing; st.tab = "fit"; st.box = st.fault = -1; }
      st.screen = shown && shown.id === link[1] && data ? "sum" : "wait";
    }
    else st.screen = location.hash === "#progress" ? "prog" : "setup";
    render();
    var now = visit;
    (st.screen === "sum" || st.screen === "wait" ? show(link[1]) : load().then(render)).catch(function (e) {
      if (now !== visit) return;
      st.error = e.message;
      if (st.screen === "wait") st.screen = "setup";
      render();
    });
    poll();
  }
  // Another page does: a running training is kept, as when this page is closed
  function leave() {
    if (run) keepRun();
    visit++; finishing = false; run = live = null; st.busy = false; st.error = ""; st.sel = -1; st.screen = "setup";
    if (stream) { stream.close(); stream = null; }
    awake();
    document.body.style.height = document.body.style.overflowY = "";
    top.hidden = false;
  }
  window.addEventListener("pirowflo-page", function () {
    if (away()) { leave(); return; }
    if (st.screen !== "row" && st.screen !== "msg") arrive();
  });
  window.addEventListener("popstate", function () {       // the browser's back and forward buttons
    if (away()) return;
    if (location.hash === "#progress") { if (st.screen === "setup" || st.screen === "sum" || st.screen === "wait") st.screen = "prog"; }
    else if (st.screen === "prog") {
      if (location.hash.indexOf("#t=") === 0) { arrive(); return; }
      st.screen = "setup";
    }
    render();
  });
  if (document.fonts) document.fonts.ready.then(render);
  if (!away()) arrive();
})();
