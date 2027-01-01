// The rowing page's screens as HTML text. Every function gets plain values and returns a string;
// nothing here keeps state or touches the page. Buttons carry data-do="action:argument", which
// rowing.js handles. Sizes that differ between tablet and phone are arguments.
(function (root) {
  "use strict";
  var E = root.RowingEngine, strokePath = root.strokePath, dots = E.dots, metres = E.metres, clock = E.clock, F = root.RowingFigure;
  var HR_COLORS = ["var(--z1)", "var(--z2)", "var(--z3)", "var(--z4)", "var(--z5)"];
  var POWER_COLORS = ["var(--z1)", "var(--z2)", "var(--z3)", "var(--p4)", "var(--p5)", "var(--p6)", "var(--p7)"];
  // your own steps: light in zones 1 and 2, darker in zone 3, full from zone 4 on
  function stepColor(zone) { return zone < 2 ? "color-mix(in srgb, var(--accent) 32%, var(--band)); color: var(--text)" : zone < 3 ? "color-mix(in srgb, var(--accent) 68%, var(--band))" : "var(--accent)"; }
  var PART_COLORS = { work: "var(--accent)", rest: "var(--part-rest)", warm: "var(--part-easy)", cool: "var(--part-easy)" };

  var MEDAL = '<span class="medal"><svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3.5l2.5 5.3 5.8.7-4.3 4 1.2 5.8L12 16.4l-5.2 2.9L8 13.5l-4.3-4 5.8-.7z"/></svg></span>';
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  var LOST = "#E6BDB6";                 // the force you lose, and the boxes of the trainer that need work
  function n1(x) { return Number(x).toFixed(1); }
  function cm(m) { return Math.round(m * 100) + " cm"; }
  function each(list, fn) { return list.map(fn).join(""); }
  function btn(act, text, fs, mh, pad, more) {
    return `<button type="button" data-do="${act}" style="font-size: ${fs}px; min-height: ${mh}px; padding: 0 ${pad}px" ${more || ""}>${text}</button>`;
  }
  function pressed(on) { return `aria-pressed="${!!on}"`; }
  function title(text, fs) { return `<h2 style="font-size: ${fs}px">${text}</h2>`; }
  function para(text, fs) { return `<div class="soft" style="font-size: ${fs}px; line-height: 1.35">${text}</div>`; }
  // label above a large number, with an optional line below
  function stat(label, value, unit, size, fs, below, gap) {
    return `<div class="col" style="gap: ${gap || 12}px"><div class="lab nw" style="font-size: ${fs}px">${label}</div>` +
      `<div class="num" style="font-size: ${size}px">${value}${unit ? `<i style="font-size: ${Math.round(size * (size > 90 ? 0.3 : 0.45))}px; margin-left: 6px">${unit}</i>` : ""}</div>${below || ""}</div>`;
  }

  function live(v, w) { return '<b class="val" style="min-width: ' + w + 'ch">' + v + "</b>"; }
  function full(size, more) {
    return `<button type="button" class="full" data-full aria-label="Full screen on or off" style="width: ${size}px; height: ${size}px" ${more || ""}><svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path class="off" d="M8 3H5a2 2 0 0 0-2 2v3m18 0V5a2 2 0 0 0-2-2h-3m0 18h3a2 2 0 0 0 2-2v-3M3 16v3a2 2 0 0 0 2 2h3"/><path class="on" d="M8 3v3a2 2 0 0 1-2 2H3m18 0h-3a2 2 0 0 1-2-2V3m0 18v-3a2 2 0 0 1 2-2h3M3 16h3a2 2 0 0 1 2 2v3"/></svg></button>`;
  }

  // a list to pick one from; options: [{id, name}]
  function choose(what, label, options, value, p, width) {
    return `<select data-pick="${what}" data-value="${esc(value)}" aria-label="${label}" class="fix" style="font-size: ${p ? 17 : 20}px; height: ${p ? 44 : 50}px; max-width: ${width}px">` +
      each(options, function (o) { return `<option value="${esc(o.id)}"${o.id === value ? " selected" : ""}>${esc(o.name)}</option>`; }) + `</select>`;
  }

  // --- setup -------------------------------------------------------------------------------

  // both choices in one button, the chosen one filled, arrows between them
  function swapKey(st, ls) {
    var two = st.swap === "by" ? ["Pace", "Watt"] : ["Time", "Distance"], second = st.label === "Target power" || st.label === "Distance";
    return `<div class="row swapline" style="gap: 8px; font-size: ${ls}px">${st.swap === "by" ? '<span class="lab">Target</span>' : ""}<button type="button" class="swap" data-do="${st.swap}" aria-label="${two[+second]}, change to ${two[+!second].toLowerCase()}" style="font-size: ${ls - 1}px"><span${second ? "" : ' class="on"'}>${two[0]}</span><svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M7 4L3 8l4 4M3 8h14M17 12l4 4-4 4M21 16H7"/></svg><span${second ? ' class="on"' : ""}>${two[1]}</span></button></div>`;
  }
  function steppers(list, set, vs, ls, bs, gap) {
    return each(list, function (st, i) {
      var b = function (way, sign, word) {
        return `<button type="button" data-do="step:${set}:${i}:${way}" aria-label="${esc(st.label)}, ${word}" ${st.fixed ? "disabled" : ""} style="width: ${bs}px; height: ${bs}px">${sign}</button>`;
      };
      return `<div class="col stepper" style="gap: ${gap}px">${st.swap ? swapKey(st, ls) : `<div class="lab" style="font-size: ${ls}px">${st.label}</div>`}` +
        `<div class="row" style="justify-content: space-between; gap: 6px">${b(-1, "−", st.less || "less")}<div class="num" style="font-size: ${vs}px">${st.text}</div>${b(1, "+", st.more || "more")}</div></div>`;
    });
  }

  // The blocks are numbered; where they are too narrow for that, only every 2nd, 5th or 10th.
  function blockNumbers(v, tag) {
    var wide = tag ? 880 : 350, digit = tag ? 9 : 7, n = 0, all = 0, least = wide;
    v.parts.forEach(function (p) { all += p.est; if (p.k === "work") n++; });
    v.parts.forEach(function (p) { if (p.k === "work") least = Math.min(least, p.est / all * (wide - 3 * v.parts.length)); });
    var every = [1, 2, 5, 10].filter(function (e) { return least * e >= String(n).length * digit + (e > 1 ? 4 : 0); })[0] || 20, i = 0;
    return v.parts.map(function (p) { return p.k === "work" && ++i % every === 0 ? i : ""; });
  }

  function planChart(v, tag) {
    var numbers = blockNumbers(v, tag);
    return `<div class="plan fill">` + each(v.parts, function (p, i) {
      var on = i === v.sel, text = tag && (p.k === "work" && v.parted && v.parts.length < 26 || on && v.type === "pyramid") ? p.tag || E.amount(p) : "";
      return `<button type="button" data-do="part:${i}" ${v.parted ? "" : "disabled"} aria-label="${esc(v.partTitle(i))}, ${E.amount(p)}" style="flex: ${p.est.toFixed(1)} 1 0px">` +
        `<span class="tag nw" style="font-size: ${tag}px">${text}</span><span class="bar" style="height: calc(${p.h.toFixed(1)}% * ${tag ? 0.86 : 1}); background: ${on ? "var(--now)" : p.zone >= 0 ? stepColor(p.zone) : PART_COLORS[p.k]}; font-size: ${tag ? 16 : 12}px">${numbers[i]}</span></button>`;
    }) + `</div>`;
  }

  function onePart(v, p) {
    var bs = p ? 48 : 56, fs = p ? 16 : 18;
    var arrow = function (way, sign, word) { return `<button type="button" data-do="part-by:${way}" aria-label="${word}" class="fix" style="width: ${bs - 4}px; height: ${bs - 4}px; font-size: ${fs + 8}px">${sign}</button>`; };
    return `<div class="row" style="gap: 12px"><h2 class="fill" style="font-size: ${p ? 20 : 28}px">${esc(v.partTitle(v.sel))}</h2>${arrow(-1, "‹", "Part before")}${arrow(1, "›", "Next part")}</div>` +
      `<div style="display: grid; grid-template-columns: repeat(${p ? 2 : 3}, minmax(0, 1fr)); column-gap: ${p ? 12 : 48}px">${steppers(v.partSteps, "part", p ? 28 : 42, p ? 15 : 18, bs, 8)}</div>` +
      `<div class="row" style="flex-wrap: wrap; gap: 10px">${v.isPause ? btn("part-all", "Use for all pauses", fs, bs - 4, 20) : ""}${v.isOwn ? btn("part-undo", "Undo this change", fs, bs - 4, 20) : ""}${btn("part-close", "Back to all settings", fs, bs - 4, 20)}</div>`;
  }

  function ownSteps(v, p) {
    var bs = p ? 46 : 52, fs = p ? 16 : 19;
    var arrow = function (way, sign, word) { return `<button type="button" data-do="part-by:${way}" aria-label="${word}" class="fix" style="width: ${bs}px; height: ${bs}px; font-size: ${fs + 8}px">${sign}</button>`; };
    var n = v.parts.length, key = function (act, text, off, name) { return btn(act, text, fs, bs, p ? 4 : 16, 'aria-label="' + name + '"' + (off ? " disabled" : "")); };
    var keys = key("own-add", "Add step", n >= 30, "Add a step after this one") + key("own-del", "Delete", n < 2, "Delete this step") + key("own-move:-1", "‹ Move", !v.sel, "Move this step to the left") + key("own-move:1", "Move ›", v.sel === n - 1, "Move this step to the right");
    return `<div class="row" style="gap: ${p ? 8 : 12}px"><h2 class="${p ? "fill" : "nw"}" style="font-size: ${p ? 20 : 28}px; ${p ? "" : "min-width: 262px"}">${v.partTitle(v.sel)}</h2>${arrow(-1, "‹", "Step before")}${arrow(1, "›", "Next step")}${p ? "" : '<span class="fill"></span>' + keys}</div>` +
      `<div class="roomy" style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); column-gap: ${p ? 12 : 48}px">${steppers(v.ownSteps, "own", p ? 23 : 42, p ? 15 : 18, p ? 44 : 56, p ? 2 : 8)}</div>` +
      (p ? `<div style="display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px">${keys}</div>` : "");
  }

  function setup(v, p) {
    var grid = function (gap, body) { return `<div style="display: grid; grid-template-columns: repeat(${p ? 2 : 3}, minmax(0, 1fr)); column-gap: ${p ? 12 : 48}px; row-gap: ${gap}px">${body}</div>`; };
    var st = function (list, set) { return steppers(list, set, p ? 23 : 42, p ? 15 : 18, p ? 44 : 56, p ? 2 : 8); };
    var types = each(v.types, function (t) { return btn("type:" + t[0], t[1], p ? 17 : 22, p ? 46 : 56, p ? 14 : 20, pressed(t[0] === v.type)); });
    var presets = each(v.presets, function (x, i) {
      return `<button type="button" class="preset" data-do="preset:${i}" ${pressed(i === v.preset)} style="font-size: ${p ? 16 : 19}px; min-height: ${p ? 46 : 52}px; padding: 0 ${p ? 8 : 16}px">${x.name}${x.record ? `<small style="font-size: ${p ? 14 : 17}px">Record ${x.record}</small>` : ""}</button>`;
    });
    if (v.mine) {
      var m = v.mine, look = (w) => `style="font-size: ${p ? 16 : 19}px; min-height: ${p ? 46 : 52}px; padding: 0 ${p ? 12 : 16}px; ${w}"`;
      presets += `<button type="button" class="mine" data-mine data-do="mine" aria-haspopup="true" aria-expanded="${v.open[0]}" ${pressed(m.name)} ${look(p ? "" : "max-width: " + (v.type === "pyramid" ? 204 : 270) + "px")}><span>${m.name ? esc(m.name) : "My trainings"}${m.changed ? `<small style="font-size: ${p ? 14 : 16}px">changed</small>` : ""}</span><svg aria-hidden="true"><use href="icons.svg#i-chevron-right"/></svg></button>` +
        `<button type="button" class="saveas" data-saveas data-do="saveas" aria-haspopup="dialog" aria-expanded="${v.open[1]}" ${m.save ? "" : "disabled"} ${look(p ? "" : "margin-left: auto")}>Save as…</button>`;
    }
    var rules = `<div class="col" style="gap: ${p ? 6 : 8}px"><div class="lab" style="font-size: ${p ? 15 : 18}px">Pause after each step</div><div class="row" style="gap: ${p ? 6 : 8}px; align-items: stretch">` +
      each([["half", "Half the step"], ["same", "The whole step"], ["fixed", "Fixed"]], function (x) {
        return btn("rule:" + x[0], x[1], p ? 15 : 19, p ? 46 : 54, p ? 10 : 16, pressed(v.rule === x[0]) + (p ? ' class="wrap"' : ""));
      }) + `</div></div>`;
    var half = (label, body) => `<div class="col" style="gap: 6px"><div class="lab" style="font-size: 15px">${label}</div>${body}</div>`, tgt = v.byPower ? "Target watt" : "Target pace";
    if (p && v.type === "pyramid") rules = grid(0, half("Pause after a step", choose("rule", "Pause after each step", [{ id: "half", name: "Half the step" }, { id: "same", name: "As the step" }, { id: "fixed", name: "Fixed" }], v.rule, p, 200)) +
      half("Race against", choose("against", "Race against", [{ id: "off", name: "Off" }, { id: "target", name: tgt }].concat(v.against.has ? [{ id: "best", name: "My record " + v.presetless }] : []), v.against.off ? "off" : v.against.best ? "best" : "target", p, 200)));
    // the other boat in the race
    var a = v.against, against = !a ? "" : `<div class="col" style="gap: ${p ? 6 : 8}px"><div class="lab" style="font-size: ${p ? 15 : 18}px">Race against${a.note ? " (" + a.note + ")" : a.has || !a.name ? "" : ` (no record yet)`}</div><div class="row" style="gap: ${p ? 6 : 8}px">` +
      each([["off", "Off", a.off], ["target", v.byPower ? "Target watt" : "Target pace", !a.off && !a.best]].concat(a.name ? [["best", a.name, a.best]] : []), function (x) {
        return btn("against:" + x[0], x[1], p ? 16 : 19, p ? 46 : 54, p ? 14 : v.type === "pyramid" ? 16 : 24, pressed(x[2]) + (x[0] === "best" && !a.has ? " disabled" : ""));
      }) + `</div></div>`;
    var body = v.type === "free" ? para("Row as long as you like. The session ends when you save it, or after 5 minutes without rowing.", p ? 20 : 26) :
      (p ? grid(8, presets).replace("column-gap: 12px", "column-gap: 8px") : `<div class="row" style="gap: 12px">${presets}</div>`) +
      (v.type === "steps" ? ownSteps(v, p) + against : v.sel >= 0 ? onePart(v, p) : grid(p ? 14 : v.type === "hiit" ? 20 : 34, st(v.steps, "main")) + (v.type === "pyramid" ? (p ? rules : `<div class="row" style="gap: 48px">${rules}${against}</div>`) + grid(10, st(v.steps2, "extra")) : against)) +
      (v.aim ? `<div style="font-size: ${p ? 19 : 26}px; line-height: 1.4; max-width: 760px">${v.aim}</div>` : "");
    var note = v.error ? `<div class="note" role="alert" style="font-size: ${p ? 16 : 19}px">${esc(v.error)}</div>` : "";
    var start = `<button type="button" class="go${v.rower === "ok" ? "" : " notyet"}" data-do="${v.rower === "off" ? "connect" : "start"}" ${v.busy || v.rower === "wait" ? "disabled" : ""} style="font-size: ${p ? 20 : 26}px; min-height: ${p ? 56 : 76}px">${v.busy ? "One moment…" : v.rower === "off" ? "Start connection" : v.rower === "wait" ? "Not ready yet" : "Ready"}</button>`;
    if (p) return `<div class="row fix" style="padding: 8px 20px 0; flex-wrap: wrap; gap: 8px"><div class="types" style="display: contents"><button type="button" class="kind" data-kind aria-haspopup="menu" aria-expanded="false" aria-label="Kind of training"><b>${v.types.filter(function (t) { return t[0] === v.type; })[0][1]}</b><svg class="ic chev" aria-hidden="true"><use href="icons.svg#i-chevron-right"/></svg></button><span hidden>${types}</span></div></div>` +
      `<div class="col fill" style="padding: 14px 20px 0; gap: 12px">${note}${body}</div>` +
      `<div class="band col fix" style="height: 222px; padding: 12px 20px 16px; justify-content: flex-end; gap: 10px">` +
      (v.type === "free" ? para(esc(v.status), 15) : `<div class="row fix" style="gap: 12px; min-height: 44px"><div class="num" style="font-size: 30px">${v.total}</div><div class="fill soft" style="font-size: 15px; line-height: 1.2">${v.noFtp ? "Power needs your FTP: tap your name" : v.totalM}</div>${v.parted && v.sel < 0 ? btn("part-open", "Change parts", 15, 44, 12) : ""}</div>${planChart(v, 0)}` + (v.rower === "ok" ? "" : para(esc(v.status), 15))) +
      `${start}</div>`;
    return `<div class="fix" style="height: 420px; padding: 24px ${v.side}px 0; display: grid; grid-template-columns: 236px minmax(0, 1fr); column-gap: 56px"><div class="col types left" style="gap: 10px">${types}</div><div class="col" style="gap: 24px">${note}${body}</div></div>` +
      `<div class="band fill" style="padding: 26px ${v.side}px 22px; display: grid; grid-template-columns: minmax(0, 1fr) 280px; column-gap: 48px"><div class="col" style="gap: 8px; min-height: 0; padding-bottom: 28px">` +
      (v.type === "free" ? "" : (v.noFtp ? `<div style="font-size: 18px; line-height: 22px; color: var(--now)">Power needs your FTP: tap your name at the top and fill it in</div>` : v.type === "steps" ? `<div class="soft" style="font-size: 18px; line-height: 22px">Tap a step to change it</div>` : v.parted && v.sel < 0 ? `<div class="soft" style="font-size: 18px; line-height: 22px">Tap a step or a pause to change only that one</div>` : "") + planChart(v, 16)) +
      `</div><div class="col" style="justify-content: space-between"><span></span>${v.type === "free" ? "" : `<div class="col" style="gap: 10px"><div class="num" style="font-size: 50px">${v.total}</div><div class="soft" style="font-size: 20px; line-height: 1.2">${v.totalM}</div></div>`}` +
      `<div class="col" style="gap: 8px">${start}<div class="soft nw" style="font-size: 17px; line-height: 20px; overflow: hidden; text-overflow: ellipsis">${esc(v.status)}</div></div></div></div>`;
  }

  // --- rowing ------------------------------------------------------------------------------

  function forceCurve(run, w, h, p, waiting, rower) {
    var strokes = run.strokes;
    var g = p ? { x0: 50, end: w - 32, y0: h - 34, gap: 12, t: 13, s: 4, l: 15, n: 27, wy: 32, ly: 56, dx: -4 } :
      { x0: 70, end: w - 40, y0: h - 34, gap: 14, t: 16, s: 6, l: 18, n: 38, wy: 36, ly: 42, dx: 20 };
    var top = Math.max(600, Math.ceil((run.peak || 0) / 200) * 200);      // only ever grows during a session, so the curves can be compared
    var long = strokes.reduce(function (a, s) { return Math.max(a, s.len); }, root.CURVE_M);
    var perN = (g.y0 - g.gap - g.n - (p ? 60 : 0)) / top, perM = (g.end - g.x0) / long;
    var X = function (m) { return g.x0 + m * perM; }, Y = function (f) { return g.y0 - f * perN; };
    var axis = `<line x1="${g.x0}" x2="${g.end}" y1="${g.y0}" y2="${g.y0}" stroke="var(--axis)" stroke-width="2"/>` + each(root.forceTicks(top), function (n) {
      return (n ? `<line x1="${g.x0}" x2="${g.end}" y1="${n1(Y(n))}" y2="${n1(Y(n))}" stroke="var(--grid)"/>` : "") +
        `<text x="${g.x0 - 8}" y="${n1(Y(n) + g.t * 0.35)}" text-anchor="end" font-size="${g.t}" fill="var(--band-muted)">${n}${n ? " N" : ""}</text>`;
    }) + each([0, 0.5, 1, 1.5, 2], function (m) {
      return `<line x1="${X(m)}" x2="${X(m)}" y1="${g.y0}" y2="${g.y0 + 8}" stroke="var(--axis)" stroke-width="2"/><text x="${X(m)}" y="${g.y0 + 10 + g.t}" text-anchor="middle" font-size="${g.t}" fill="var(--band-muted)">${m * 100}${m === 2 ? " cm" : ""}</text>`;
    });
    var cur = strokes[strokes.length - 1], svg = function (body) { return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="Force curve of the last stroke over the five before it">${axis}${body}${rower ? F.dot(g.x0, g.y0, perM, perN, g.s + 3) : ""}</svg>`; };
    if (!cur) return svg(`<text x="${g.x0}" y="${g.y0 - 60}" font-size="${g.l}" fill="var(--soft)">${waiting ? "Your force curve appears with the first stroke." : "The force curve needs a SmartRow or a PM5."}</text>`);
    var d = strokePath(cur, X, Y), px = X(cur.f.indexOf(cur.peak) * 0.0625), py = Y(cur.peak), ex = X(cur.len), mx = X(cur.len * 0.47), lx = Math.min(ex + g.dx, w - g.n * 2.7);
    var big = function (x, y, text, more) { return `<text class="num" x="${n1(x)}" y="${n1(y)}" fill="var(--text)" font-size="${g.n}" ${more}>${text}</text>`; };
    var small = function (x, y, text, more) { return `<text x="${n1(x)}" y="${n1(y)}" fill="var(--soft)" font-size="${g.l}" ${more}>${text}</text>`; };
    var T = root.RowingTrainer.now(run);
    if (T && (T.easy || T.tip)) return svg(easyStroke(T, cur, { w: w, p: p, g: g, X: X, Y: Y, d: d, px: px, py: py, ex: ex, mx: mx, big: big, small: small }));
    return svg((T && T.learning ? `<text x="${w - 12}" y="${p ? 72 : 22}" text-anchor="end" font-size="${g.t}" fill="var(--soft)">Trainer: getting to know your easy stroke</text>` : "") + `<path d="${d}Z" fill="var(--accent)" fill-opacity="0.26"/>` + each(strokes.slice(0, -1), function (s, i) {
      return `<path d="${strokePath(s, X, Y)}" fill="none" stroke="var(--soft)" stroke-width="2" stroke-opacity="${(0.14 + i * 0.09).toFixed(2)}"/>`;
    }) + `<path d="${d}" fill="none" stroke="var(--accent)" stroke-width="${g.s}" stroke-linejoin="round" stroke-linecap="round"/>` +
      `<circle cx="${n1(px)}" cy="${n1(py)}" r="${g.s + 3}" fill="var(--text)"/><circle cx="${n1(ex)}" cy="${g.y0}" r="${g.s + 3}" fill="var(--text)"/>` +
      `<text x="${n1(Math.max(px, g.x0 + g.n * 2.1))}" y="${n1(py - g.gap)}" text-anchor="middle" fill="var(--text)" font-size="${g.l}">Peak <tspan class="num" font-size="${g.n}">${Math.round(cur.peak)} N</tspan></text>` +
      big(mx, g.y0 - g.wy, Math.round(cur.work) + " J", 'text-anchor="middle"') + small(mx, g.y0 - g.wy + g.l + 6, "work", 'text-anchor="middle"') +
      big(lx, g.y0 - g.ly, cm(cur.len), "") + small(lx, g.y0 - g.ly + g.l + 4, "length", ""));
  }

  // The force curve with the trainer: over your easy stroke (dashed, with the same peak) instead of the strokes
  // before, with the force you lose and the tip of the moment. o: what forceCurve() worked out
  function easyStroke(T, cur, o) {
    var g = o.g, p = o.p, w = o.w, k = T.easy ? cur.peak / T.easy.peak : 1, tip = T.tip, dash = p ? "5 4" : "8 6";
    var easy = T.easy && strokePath({ f: T.easy.f.map(function (x) { return x * k; }), len: T.easy.len }, o.X, o.Y);
    var lacks = tip && tip.word === "Length" && cur.len < T.want;
    var right = Math.min(Math.max(o.ex, T.easy ? o.X(T.easy.len) : 0, lacks ? o.X(T.want) : 0) + (p ? 8 : 16), w - g.n * 2.7), box = p ? { x: w - 146, y: 58, w: 136, h: 66, a: 19, b: 14 } : { x: w - 262, y: 4, w: 250, h: 94, a: 34, b: 19 };
    var keyY = box.y + box.h + (p ? 19 : 20), keyX = box.x + (p ? 0 : 28), low = tip && tip.lines.length === 1 ? (p ? 5 : 10) : 0, ink = tip && tip.good ? "var(--text)" : "var(--on-fill)";
    return `<defs><mask id="own"><rect width="${w}" height="${g.y0 + 2}" fill="#fff"/><path d="${o.d}Z" fill="#000"/></mask></defs>` + (easy ? `<path d="${easy}Z" fill="${LOST}" fill-opacity="0.75" mask="url(#own)"/>` : "") + (lacks ? lacking(o.ex, Math.min(w - 4, o.X(T.want)), g.y0, g.y0 - 70, g.s) : "") +
      `<path d="${o.d}Z" fill="var(--accent)" fill-opacity="0.26"/><path d="${o.d}" fill="none" stroke="var(--accent)" stroke-width="${g.s}" stroke-linejoin="round" stroke-linecap="round"/>` +
      (easy ? `<path d="${easy}" fill="none" stroke="var(--text)" stroke-width="${p ? 2 : 3}" stroke-dasharray="${dash}"/>` : "") +
      `<circle cx="${n1(o.px)}" cy="${n1(o.py)}" r="${g.s + 3}" fill="var(--text)"/><circle cx="${n1(o.ex)}" cy="${g.y0}" r="${g.s + 3}" fill="var(--text)"/>` +
      `<text x="${n1(Math.max(o.px, g.x0 + g.n * 2.1))}" y="${n1(o.py - g.gap)}" text-anchor="middle" fill="var(--text)" font-size="${g.l}">Peak <tspan class="num" font-size="${g.n}">${Math.round(cur.peak)} N</tspan></text>` +
      o.big(o.mx, g.y0 - g.wy, Math.round(cur.work) + " J", 'text-anchor="middle"') + o.small(o.mx, g.y0 - g.wy + g.l + 6, "work", 'text-anchor="middle"') +
      o.big(right, g.y0 - g.ly + 14, cm(cur.len), "") + o.small(right, g.y0 - g.ly + g.l + 18, "length", "") +
      (!tip ? "" : `<rect x="${box.x}" y="${box.y}" width="${box.w}" height="${box.h}" rx="10" fill="${tip.good ? "var(--band)" : "var(--fill)"}" stroke="${tip.good ? "var(--band-line)" : "var(--fill)"}" stroke-width="2"/>` +
        `<text x="${box.x + box.w / 2}" y="${box.y + (p ? 22 : 36) + low}" text-anchor="middle" font-weight="600" font-size="${box.a}" fill="${ink}">${tip.name}</text>` + each(tip.lines, function (line, i) { return `<text x="${box.x + box.w / 2}" y="${box.y + (p ? 41 + i * 17 : 60 + i * 22) + low}" text-anchor="middle" font-size="${p ? 13 : box.b}" fill="${ink}">${line}</text>`; })) +
      (!easy ? "" : `<line x1="${keyX}" x2="${keyX + (p ? 22 : 34)}" y1="${keyY - 5}" y2="${keyY - 5}" stroke="var(--text)" stroke-width="${p ? 2 : 3}" stroke-dasharray="${dash}"/><text x="${keyX + (p ? 28 : 44)}" y="${keyY}" font-size="${p ? 14 : 18}" fill="var(--text)">Your easy stroke</text>`);
  }

  // Heart rate over the session, on the zones. starts: where zones 1 to 5 begin (null without a
  // max heart rate); zone: the one to light up, -1 for none; peak: mark the highest value.
  function heartGraph(o) {
    var w = o.w, h = o.h, l = o.l, r = o.r, f = o.f, t0 = 2, b = h - f - 10, pts = o.points;
    var end = Math.max(60, o.seconds), z = o.starts;
    var lo = z ? z[0] - 25 : 60, hi = z ? Math.max(o.max || 0, z[4] + 8) : 190;
    pts.forEach(function (p) { hi = Math.max(hi, p[1] + 2); });
    var X = function (t) { return l + t / end * (w - l - r); }, Y = function (v) { return b - (Math.max(lo, v) - lo) / (hi - lo) * (b - t0); };
    var back = z ? each(z, function (from, i) {
      var y = Y(i === 4 ? hi : z[i + 1]), y2 = Y(i ? from : lo), on = i === o.zone;
      return `<rect x="${l}" y="${n1(y + 1)}" width="${w - l}" height="${n1(Math.max(1, y2 - y - 2))}" rx="2" fill="${HR_COLORS[i]}" fill-opacity="${on ? 0.5 : o.zone < 0 ? 0.3 : 0.2}"/>` +
        `<text x="${w - 8}" y="${n1((y + y2) / 2 + f * 0.35)}" text-anchor="end" font-size="${f}" font-weight="${on ? 600 : 400}" fill="${on ? "var(--text)" : "var(--soft)"}">Zone ${i + 1}</text>` +
        (i ? `<text x="${l - 8}" y="${n1(y2 + f * 0.35)}" text-anchor="end" font-size="${f}" fill="var(--band-muted)">${from}</text>` : "");
    }) : each([75, 100, 125, 150, 175], function (v) {
      return `<line x1="${l}" x2="${w}" y1="${n1(Y(v))}" y2="${n1(Y(v))}" stroke="var(--grid)"/><text x="${l - 8}" y="${n1(Y(v) + f * 0.35)}" text-anchor="end" font-size="${f}" fill="var(--band-muted)">${v}</text>`;
    });
    // evenly spaced times, as many as have room
    var room = Math.floor((w - l - r) / (f * 4)), times = [], t;
    var every = [10, 15, 20, 30, 60, 120, 180, 300, 600, 900, 1200, 1800, 3600].filter(function (n) { return end / n <= room; })[0] || 7200;
    for (t = 0; t <= end; t += every) times.push(t);
    var line = "";
    if (pts.length) {
      var step = Math.ceil(pts.length / 240);
      var few = pts.filter(function (p, i) { return i % step === 0 || i === pts.length - 1; });
      var d = "M" + few.map(function (p) { return n1(X(Math.min(p[0], end))) + "," + n1(Y(p[1])); }).join("L");
      var dot = pts[pts.length - 1];
      if (o.peak) dot = pts.reduce(function (a, p) { return p[1] > a[1] ? p : a; }, pts[0]);
      var dx = X(Math.min(dot[0], end)), dy = Y(dot[1]);
      line = `<path d="${d}" fill="none" stroke="var(--band)" stroke-width="7" stroke-linejoin="round" stroke-opacity="0.6"/><path d="${d}" fill="none" stroke="var(--text)" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>` +
        `<circle cx="${n1(dx)}" cy="${n1(dy)}" r="6" fill="var(--text)" stroke="var(--band)" stroke-width="2"/>` +
        (o.peak ? `<text x="${n1(Math.min(w - r - 30, Math.max(l + 36, dx)))}" y="${n1(dy < t0 + f + 18 ? dy + f + 14 : dy - 14)}" text-anchor="middle" font-size="${f + 1}" font-weight="600" fill="var(--text)" stroke="var(--band)" stroke-width="4" paint-order="stroke">Peak ${o.top || dot[1]}</text>` : "");
    }
    return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="Heart rate over the session" class="fix">${back}${line}` +
      each(times, function (t) {
        return `<line x1="${n1(X(t))}" x2="${n1(X(t))}" y1="${b}" y2="${b + 5}" stroke="var(--axis)"/><text x="${n1(X(t))}" y="${b + f + 6}" text-anchor="middle" font-size="${f}" fill="var(--band-muted)">${clock(t)}</text>`;
      }) + `</svg>`;
  }

  // The race against the target. The part being rowed is drawn as wide as all the others together,
  // so that a few metres can be seen: your bar is light green in front and light red behind, the
  // other boat is the see-through one. Finished parts stay green or red.
  function raceBar(v, h, h2) {
    var run = v.run, r = v.race, single = v.band.parts, i0 = run.i, others = 0;
    run.parts.forEach(function (p, i) { if (i !== i0) others += p.est; });
    var pct = function (x) { return (x * 100).toFixed(2) + "%"; };
    var lane = function (q, i) {
      var now = i === i0, body = `<b class="you ${q.won === true ? "won" : q.won === false ? "lost" : r.behind ? "behind" : "front"}" style="width: ${pct(q.me)}"></b>`;
      if (q.boat > q.me) body += `<b class="boat lead" style="left: ${pct(q.me)}; width: ${pct(q.boat - q.me)}"></b>`;
      else if (q.boat > 0 && q.boat < 1) body += `<b class="boat" style="left: 0; width: ${pct(q.boat)}"></b>`;
      return `<span style="flex-grow: ${(single ? 1 : now ? others || 1 : run.parts[i].est).toFixed(1)}; height: ${now ? h2 : h}px">${body}</span>`;
    };
    return `<div class="race" role="img" aria-label="Race against the target${v.band.gap ? ": " + v.band.gap : ""}" style="height: ${h2}px; gap: ${run.parts.length > 30 ? 1 : 3}px">` +
      (single ? lane(r.parts[i0], i0) : each(r.parts, lane)) + `</div>`;
  }

  function marks(v, h, h2) {
    var b = v.band, run = v.run, on = b.hard;
    if (v.race && (!b.parts || v.race.parts[run.i].pace)) return raceBar(v, h, h2);
    var bar = function (grow, bg, share, height) { return `<span style="flex: ${grow} 1 0px; height: ${height}px; background: ${bg}"><span style="width: ${(share * 100).toFixed(1)}%; background: ${on ? "var(--on-fill)" : "var(--accent)"}"></span></span>`; };
    var rest = on ? "var(--on-mark)" : "var(--mark)";
    if (!run.parts.length) return `<div style="height: ${h2}px"></div>`;
    return `<div class="marks" aria-hidden="true" style="height: ${h2}px">` + (b.parts ? bar(1, rest, b.part, h2) : each(run.parts, function (p, i) {
      return bar(p.est.toFixed(1), rest, i < run.i ? 1 : i === run.i ? b.part : 0, i === run.i ? h2 : h);
    })) + `</div>`;
  }
  function profile(v, h) {
    return `<div class="profile fill" role="img" aria-label="The whole training, with the current part in white" style="height: ${h}px">` + each(v.run.parts, function (p, i) {
      var c = i === v.run.i ? (v.band.hard ? "#FFFFFF" : "var(--now)") : v.band.hard ? (i < v.run.i ? "var(--on-fill)" : "var(--on-mark)") : (i < v.run.i ? "var(--accent)" : "var(--part-next)");
      var won = v.race && v.race.parts[i].won;
      if (won === true || won === false) c = won ? "var(--race-won)" : "var(--race-lost)";
      return `<span style="flex: ${p.est.toFixed(1)} 1 0px; height: ${p.h.toFixed(1)}%; background: ${c}"></span>`;
    }) + `</div>`;
  }

  // The rower on a phone: over the curve of the stroke, with the tip beside it
  function rowerPhone(v) {
    var tip = v.tip;
    return `<div class="col" style="padding: 58px 0 0 6px" data-rower-box>${F.html(v.rower, 246, 34)}</div>` + (!tip ? "" :
      `<div style="position: absolute; right: 12px; top: 66px; width: 122px; padding: 8px 4px; border-radius: 10px; text-align: center; line-height: 1.2; background: ${tip.good ? "transparent" : "var(--fill)"}; color: ${tip.good ? "var(--text)" : "var(--on-fill)"}"><b style="font-size: 18px; font-weight: 600">${tip.name}</b><div style="font-size: 14px; margin-top: 3px">${tip.lines.join(" ")}</div></div>`);
  }

  function rowing(v, p) {
    var b = v.band, long = v.run.t >= 3600, wide = v.W;
    var colors = `background: ${b.hard ? "var(--fill)" : "var(--track)"}; color: ${b.hard ? "var(--on-fill)" : "var(--text)"}`;
    var fs = p ? 17 : 26, bigSize = p ? 60 : 188;
    var sideSize = long ? (p ? 49 : 154) : p ? 60 : 188, sideW = p ? (long ? 136 : 124) : (long ? 430 : 392);
    if (b.big.length > 7) bigSize = Math.round(bigSize * 7 / b.big.length);
    var three = b.three ? `<div role="status" class="col" style="position: absolute; left: ${p ? 47 : 46}%; top: 0; bottom: 0; transform: translateX(-50%); align-items: center; justify-content: space-between"><div style="font-size: ${fs}px; font-weight: 600; line-height: 1">${b.countName}</div>` +
      `<div class="count num" style="width: ${p ? 50 : 160}px; height: ${p ? 50 : 160}px; font-size: ${p ? 40 : 132}px; background: ${b.hard ? "var(--on-fill)" : "var(--fill)"}; color: ${b.hard ? "var(--fill)" : "var(--on-fill)"}">${b.count}</div></div>` : "";
    var head = `<div class="spread nw" style="position: relative">${three}<div class="col" style="gap: ${p ? 9 : 14}px"><div style="font-size: ${fs}px; font-weight: 600; line-height: 1">${b.head}</div><div class="num" style="font-size: ${bigSize}px; height: ${p ? 52 : 162}px; display: flex; align-items: flex-end; margin-left: ${p ? -2 : -6}px">${b.big}</div></div>${v.ready && !b.three ? `<div class="readyword num" style="font-size: ${b.big.replace(/<.*?>/g, "").length > 7 ? (p ? 20 : 64) : p ? 24 : 88}px; height: ${p ? 52 : 162}px; color: ${b.hard ? "inherit" : "var(--accent)"}">READY</div>` : ""}` +
      `<div class="col fix" style="width: ${sideW}px; justify-content: space-between"><div style="font-size: ${fs}px; font-weight: 600; line-height: 1">${b.sideName}</div><div class="num" style="font-size: ${sideSize}px; margin-left: ${p ? -1 : -4}px">${b.side}</div></div></div>`;
    var below = p ? `<div class="col" style="gap: 3px; line-height: 1.2"><span style="font-size: 17px; font-weight: 600">${v.line}</span>${b.line2 ? `<span style="font-size: 16px">${b.line2}</span>` : ""}${b.parts ? `<div class="row" style="align-items: flex-end; gap: 12px"><span style="font-size: 15px">${b.totalLeft}</span>${profile(v, 22)}</div>` : ""}</div>` :
      `<div class="spread nw" style="align-items: baseline; gap: 32px; line-height: 1.1"><div style="font-size: 32px; font-weight: 600">${v.line}</div>${b.line2 ? `<div style="font-size: 28px; font-weight: 600">${b.line2}</div>` : ""}${b.parts ? `<div class="row" style="width: ${wide - 520}px; align-items: flex-end; gap: 24px"><div style="font-size: 24px">${b.totalLeft}</div>${profile(v, 34)}</div>` : ""}</div>`;
    var zone = v.zone >= 0 ? `, zone ${v.zone + 1}` : "";
    // below power and heart rate: all zones, the own one from its start to the next, its name and the room that is left
    var zones = function (z, colors, names) {
      return !z ? "" : `<div class="${p ? "zonebox small" : "zonebox"}"><div class="zoneline" style="--n: ${colors.length}" aria-hidden="true">${each(colors, function (c, i) { return `<span style="background: ${i === z.zone ? c : "var(--zone-off)"}"></span>`; })}</div>` +
        `<div class="zonefill" aria-hidden="true"><span style="width: ${z.used.toFixed(1)}%; background: ${colors[z.zone]}"></span></div><div class="zonetext nw"><b>${names[z.zone]}</b><span>${z.room}</span></div></div>`;
    };
    var powerZones = zones(v.powerRoom, POWER_COLORS, root.POWER_NAMES), hrZones = zones(v.hrRoom, HR_COLORS, root.HR_NAMES), pz = v.powerRoom ? `, zone ${v.powerRoom.zone + 1}` : "";
    var top = `<h1 class="fill nw" style="font-size: ${p ? 18 : 22}px; overflow: hidden; text-overflow: ellipsis">${esc(p ? v.titleShort : v.title)}</h1>` +
      (b.parts && v.run.started ? btn("skip", "Skip", p ? 16 : 18, p ? 44 : 46, p ? 12 : 22) : "") +
      btn("drop", `<span class="holdfill" aria-hidden="true">${p ? "Dismiss" : "Dismiss session"}</span>${p ? "Dismiss" : "Dismiss session"}`, p ? 16 : 18, p ? 44 : 46, p ? 9 : 22, `data-hold aria-label="Dismiss session without saving, keep it pressed" ${v.run.started ? "" : 'class="keep" disabled'}`) +
      (v.tap ? btn("ready", "Ready", p ? 16 : 18, p ? 44 : 46, p ? 14 : 22) : "") +
      btn(v.run.started ? "save" : "cancel", "Stop session", p ? 16 : 18, p ? 44 : 46, p ? 14 : 22, 'class="stop"') + (p ? "" : full(46));
    var diff = `<div class="nw" style="font-size: ${p ? 16 : 20}px; color: var(--muted)">${v.hintW ? (v.hint === "&nbsp;" ? "Power " : v.hint + " · ") + v.hintW : v.hint}</div>`;
    var graph = function (w, h) { return heartGraph({ w: w, h: h, l: p ? 32 : 40, r: p ? 52 : 66, f: p ? 13 : 15, points: v.run.hrs, seconds: v.run.t, starts: v.zoneStarts, max: v.maxHr, zone: v.zone }); };
    var small = 26;
    if (p) return `<div class="row fix" style="height: 60px; padding: 0 16px 0 22px; gap: 8px">${top}</div>` +
      `<div class="col fix nw" style="height: 178px; padding: 14px 22px 0; gap: 10px; ${colors}">${head}${marks(v, 9, 16)}${below}</div>` +
      `<div class="fix" style="padding: 10px 22px 0">${stat("Pace per 500 m", v.pace, "", 84, 16, diff)}</div>` +
      `<div class="fix spread" style="height: 158px; padding: 12px 22px 0">${stat("Stroke rate", live(v.spm, 3.5), "spm", 48, 15)}${stat("Power" + pz, live(v.watts, 3), "W", 48, 15, powerZones)}${stat("Heart" + zone, live(v.hr, 3), "bpm", 48, 15, hrZones)}</div>` +
      `<div class="band fix" style="position: relative; height: 240px"><div class="row" style="position: absolute; left: 20px; top: 10px; gap: 6px">${btn("view:force", "Force curve", 15, 44, 14, pressed(v.view === "force" && !v.rower))}${v.always ? btn("view:hr", "Rower", 15, 44, 14, pressed(v.view === "hr")) : btn("view:hr", "Heart rate", 15, 44, 14, pressed(v.view === "hr" && !v.rower))}</div>` +
      (v.rower ? rowerPhone(v) : v.view === "hr" ? `<div style="padding: 62px 20px 0">${graph(wide - 40, 176)}</div>` : forceCurve(v.run, wide, 240, true, v.waiting)) + `</div>` +
      `<div class="fill spread" style="padding: 0 22px; align-items: center">${stat("Distance", live(dots(Math.floor(v.run.d)) + `<i style="font-size: 12px; margin-left: 5px">m</i>`, 5.2), "", small, 14, "", 8)}${stat("Average", live(v.average, 3.5), "", small, 14, "", 8)}${stat("Last 500 m", live(v.split, 3.5), "", small, 14, "", 8)}${stat("Pull : recovery", live(v.ratio || "–", 4.2), "", small, 14, "", 8)}</div>`;
    var foot = function (label, value, unit) { return `<div class="row nw" style="align-items: baseline; gap: 12px"><span class="lab" style="font-size: 18px">${label}</span><span class="num" style="font-size: 38px">${value}</span>${unit ? `<span class="lab" style="font-size: 17px; margin-left: -6px">${unit}</span>` : ""}</div>`; };
    return `<div class="row fix" style="height: 60px; padding: 0 48px; gap: 12px">${top}</div>` +
      `<div class="col fix" style="height: 296px; padding: 0 48px; justify-content: center; gap: 11px; ${colors}">${head}${marks(v, 14, 24)}${below}</div>` +
      `<div class="fix" style="height: 194px; padding: 12px 48px 0; display: grid; grid-template-columns: 240px 220px 215px 219px; justify-content: space-between">${stat("Pace per 500 m", v.pace, "", 100, 20, diff, 8)}${stat("Stroke rate", live(v.spm, 3.5), "spm", 100, 20, "", 8)}${stat("Power" + pz, live(v.watts, 3), "W", 100, 20, powerZones, 8)}${stat("Heart rate" + zone, live(v.hr, 3), "bpm", 100, 20, hrZones, 8)}</div>` +
      `<div class="band fix row" style="height: 212px; align-items: flex-start" data-rower-box>${forceCurve(v.run, 690, 212, false, v.waiting, !!v.rower)}` + (v.rower ? `<div style="margin: 4px 0 0 ${Math.round((wide - 738 - 346) / 2)}px">${F.html(v.rower, 346)}</div>` : v.always ? `<div style="padding: 60px 48px 0 0">${para("The rower comes with your first strokes.", 18)}</div>` : `<div class="col" style="padding-top: 8px; gap: 4px"><div class="soft" style="font-size: 17px; line-height: 20px">Heart rate</div>${v.run.hrs.length ? graph(wide - 738, 178) : para(v.hr === "–" ? "No heart rate. Wear an ANT+ strap to see it here." : "The graph starts with your first stroke.", 18)}</div>`) + `</div>` +
      `<div class="fill spread" style="padding: 0 48px; align-items: center">${foot("Distance", live(dots(Math.floor(v.run.d)) + `<i style="font-size: 17px; margin-left: 6px">m</i>`, 5.2), "")}${foot("Average pace", live(v.average, 3.5), "")}${foot("Last 500 m", live(v.split, 3.5), "")}${foot("Pull : recovery", live(v.ratio || "–", 4.2), "")}</div>`;
  }

  // --- summary -----------------------------------------------------------------------------

  // A small line chart, 360 x 106. up: more is higher (VO2max), otherwise lower values are higher (pace)
  function spark(values, up, label, text) {
    var lo = Math.min.apply(null, values), hi = Math.max.apply(null, values), r = hi - lo || 1, n = values.length;
    var pts = values.map(function (v, i) { return [n < 2 ? 180 : 14 + i * 332 / (n - 1), up ? 92 - (v - lo) / r * 56 : 36 + (v - lo) / r * 56]; });
    var word = function (x, y, t, anchor, c) { return `<text x="${n1(x)}" y="${n1(y)}" text-anchor="${anchor}" fill="${c || "var(--text)"}" font-size="19" font-weight="600">${t}</text>`; };
    var mark = up ? n - 1 : values.indexOf(lo), m = pts[mark];
    var words = up ? (n > 1 ? word(4, pts[0][1] - 14, text(values[0]), "start", "var(--band-muted)") : "") + word(356, m[1] - 14, text(values[mark]), "end") :
      word(Math.min(328, Math.max(32, m[0])), m[1] - 14, text(values[mark]), "middle");
    return `<svg viewBox="0 0 360 106" role="img" aria-label="${label}" width="100%" style="max-width: 460px"><path d="M${pts.map(function (q) { return n1(q[0]) + "," + n1(q[1]); }).join("L")}" fill="none" stroke="var(--accent)" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>` +
      `<circle cx="${n1(m[0])}" cy="${n1(m[1])}" r="7" fill="var(--text)" stroke="var(--band)" stroke-width="2"/>${words}</svg>`;
  }

  function zoneRows(times, highs, colors, fs, gap, names) {
    var total = times.reduce(function (a, b) { return a + b; }, 0) || 1, most = Math.max.apply(null, times) || 1;
    var exact = times.map(function (t) { return t / total * 100; }), whole = exact.map(Math.floor);
    // whole percents that add up to 100
    exact.map(function (x, i) { return [x - whole[i], i]; }).sort(function (a, b) { return b[0] - a[0]; })
      .slice(0, 100 - whole.reduce(function (a, b) { return a + b; }, 0)).forEach(function (x) { whole[x[1]]++; });
    var rows = times.map(function (t, i) {
      var from = i ? highs[i - 1] + 1 : 0, last = i === times.length - 1;
      return `<div class="zrow ${!names ? "" : fs < 16 ? "named small" : "named"} ${t ? "" : "none"}" style="font-size: ${fs}px"><b style="font-weight: 600">${names ? i + 1 + " " + names[i] : "Zone " + (i + 1)}</b><span style="color: var(--band-muted)">${!i ? "up to " + highs[0] : last ? "from " + from : from + " to " + highs[i]}</span>` +
        `<span class="track"><span style="width: ${(t / most * 100).toFixed(1)}%; background: ${colors[i]}"></span></span><b style="font-weight: 600">${t && !whole[i] ? "&lt;1" : whole[i]} %</b><span>${clock(t)}</span></div>`;
    });
    return `<div class="col" style="gap: ${gap}px">${rows.reverse().join("")}</div>`;
  }

  function powerCurve(r, f, w, h) {
    var best = root.bestPowers(r);
    if (best.length < 2) return para("Too short for a power curve.", f + 2);
    return root.powerGraph(r.curve || [], best, w, h, f);
  }

  function twoCurves(force, w, h, l, f) {
    var a = force.avg, s = force.best, b = h - f - 10, most = Math.max(a.peak, s.peak), high = Math.ceil(most / 200) * 200, max = Math.max(most * 1.16, high * 1.04), long = Math.max(root.CURVE_M, a.len, s.len);
    var X = function (m) { return l + m / long * (w - l - 12); }, Y = function (n) { return b - n / max * (b - 4); }, grid = "", n;
    for (n = 0; n <= high; n += 200) grid += `<line x1="${l}" x2="${w - 12}" y1="${n1(Y(n))}" y2="${n1(Y(n))}" stroke="var(--grid)"/><text x="${l - 8}" y="${n1(Y(n) + 5)}" text-anchor="end" font-size="${f}" fill="var(--band-muted)">${n}${n ? " N" : ""}</text>`;
    var top = function (st) { return [X(st.f.indexOf(st.peak) * 0.0625), Y(st.peak)]; }, at = top(a), st = top(s);
    var dot = function (q, c) { return `<circle cx="${n1(q[0])}" cy="${n1(q[1])}" r="6" fill="${c}" stroke="var(--band)" stroke-width="2"/>`; };
    var word = function (x, y, t) { return `<text x="${n1(x)}" y="${n1(y)}" text-anchor="middle" font-size="${f + 1}" font-weight="600" fill="var(--text)">${t}</text>`; };
    return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="Average force curve and strongest stroke" class="fix">${grid}` +
      `<path d="${strokePath(a, X, Y)}" fill="var(--accent)" fill-opacity="0.28" stroke="var(--accent)" stroke-width="4" stroke-linejoin="round"/><path d="${strokePath(s, X, Y)}" fill="none" stroke="var(--text)" stroke-width="2.5" stroke-linejoin="round"/>` +
      dot(at, "var(--accent)") + dot(st, "var(--text)") + word(st[0], st[1] - 12, "Strongest stroke") + word(at[0], at[1] + 26, "Average") +
      each([0, 50, 100, 150, 200], function (x) { return `<text x="${n1(X(x / 100))}" y="${b + f + 6}" text-anchor="${x === 200 ? "end" : "middle"}" font-size="${f}" fill="var(--band-muted)">${x}${x === 200 ? " cm" : ""}</text>`; }) + `</svg>`;
  }
  function strokeTable(force, fs, size, gap) {
    var a = force.avg, b = force.best, cols = `display: grid; grid-template-columns: minmax(0, 1fr) ${size * 3 + 12}px ${size * 3 + 12}px; column-gap: 12px; align-items: baseline; font-size: ${fs}px; line-height: 1.25`;
    var key = function (t, c) { return `<span class="row" style="justify-content: flex-end; gap: 7px"><span aria-hidden="true" style="width: 14px; height: 4px; border-radius: 2px; background: ${c}"></span>${t}</span>`; };
    return `<div class="col nw" style="gap: ${gap}px"><div style="${cols}; color: var(--band-muted)"><span></span>${key("Average", "var(--accent)")}${key("Strongest", "var(--text)")}</div>` +
      each([["Peak force", a.peak + " N", b.peak + " N"], ["Work per stroke", a.work + " J", b.work + " J"], ["Stroke length", cm(a.len), cm(b.len)], ["Peak comes at", a.at + " %", b.at + " %"]], function (x) {
        return `<div class="soft" style="${cols}"><span>${x[0]}</span><span class="num" style="font-size: ${size}px; text-align: right; color: var(--text)">${x[1]}</span><span class="num" style="font-size: ${size}px; text-align: right">${x[2]}</span></div>`;
      }) + `</div>`;
  }

  // Pull and recovery of every 500 m, one bar each (pullPieces in shared.js)
  function pullBars(rows, p, room) {
    var pieces = root.pullPieces(rows), some = pieces.rows, fs = p ? 14 : 16;
    var most = Math.max.apply(null, some.map(function (r) { return r[1] + r[2]; })), high = p ? Math.max(15, Math.min(28, Math.floor((room - 34) / some.length) - 5)) : some.length < 8 ? 28 : 19;
    var piece = function (s, back, ink) { return `<b class="nw" style="width: ${n1(s / most * 100)}%; overflow: hidden; padding: 0 ${p ? 5 : 9}px; border-radius: 4px; background: ${back}; color: ${ink}; font-size: ${fs - 1}px; line-height: ${high}px">${s.toFixed(1)} s</b>`; };
    return title("For every " + metres(pieces.metres), p ? 18 : 22) + `<div class="col" style="gap: ${high > 19 ? p ? 5 : 7 : p ? 5 : 4}px">` + each(some, function (r) {
      return `<div class="nw" style="display: grid; grid-template-columns: ${p ? "58px minmax(0, 1fr) 48px 58px" : "84px minmax(0, 1fr) 64px 72px"}; column-gap: ${p ? 7 : 12}px; align-items: center; font-size: ${fs}px; line-height: 1"><span class="soft">${metres(r[0])}</span><span style="display: flex; gap: 2px">${piece(r[1], "var(--accent)", "var(--on-accent)")}${piece(r[2], "var(--part-next)", "var(--text)")}</span><span class="num" style="font-size: ${p ? 18 : high > 19 ? 22 : 19}px; text-align: right">${ratio(r[1], r[2])}</span><span class="soft" style="text-align: right">${r[3] ? r[3].toFixed(1) + " spm" : ""}</span></div>`;
    }) + `</div>`;
  }
  function ratio(pull, rec) { return "1 : " + (rec / pull).toFixed(1); }
  function pullPage(x, p, room) {
    var key = function (name, s, c) { return `<div class="soft spread" style="align-items: baseline; font-size: ${p ? 15 : 18}px; line-height: 1.25"><span class="row" style="gap: 8px">${c ? `<span aria-hidden="true" style="width: 14px; height: 10px; border-radius: 2px; background: ${c}"></span>` : ""}${name}</span><span class="num" style="font-size: ${p ? 24 : 30}px; color: var(--text)">${s.toFixed(1)} s</span></div>`; };
    var all = `<div class="col" style="gap: ${p ? 10 : 14}px">${title("Pull to recovery", p ? 18 : 22)}<div class="num" style="font-size: ${p ? 60 : 76}px">${ratio(x.pull, x.rec)}</div>${key("Average pull", x.pull, "var(--accent)")}${key("Average recovery", x.rec, "var(--part-next)")}${key("Average time per stroke", x.pull + x.rec, "")}</div>`;
    if (p) all = `<div class="spread" style="gap: 20px; align-items: flex-end"><div class="col nw" style="gap: 8px">${title("Pull to recovery", 18)}<div class="num" style="font-size: 60px">${ratio(x.pull, x.rec)}</div></div><div class="col" style="flex: 0 1 215px; gap: 3px">${key("Average pull", x.pull, "var(--accent)")}${key("Average recovery", x.rec, "var(--part-next)")}${key("Per stroke", x.pull + x.rec, "")}</div></div>`;
    var bars = x.rows.length ? `<div class="col" style="gap: ${p ? 10 : 12}px; min-width: 0">${pullBars(x.rows, p, room - 104)}</div>` : "";
    return p ? `<div class="col" style="gap: 16px">${all}${bars}</div>` : `<div style="display: grid; grid-template-columns: 300px minmax(0, 1fr); column-gap: 76px">${all}${bars}</div>`;
  }

  // The length that a short stroke lacks: a band from its end to where it should end
  function lacking(from, to, y0, y1, line) {
    return `<rect x="${n1(from)}" y="${y1}" width="${n1(to - from)}" height="${n1(y0 - y1)}" fill="${LOST}" fill-opacity="0.22"/><path d="M${n1(from)} ${y0}H${n1(to)}V${y1}" fill="none" stroke="${LOST}" stroke-width="${line}"/>`;
  }

  // The trainer's curve: some strokes over the easy stroke, with the same peak
  function trainerGraph(t, p, w, id, rower) {
    var l = p ? 48 : 56, f = p ? 14 : 16, c = t.stroke, e = t.easy, long = Math.max(c.len, e ? e.len : 0, t.short ? t.want : 0) * 1.12, high = Math.ceil(c.peak / 200) * 200 || 200;
    var t0 = 26, h = p ? 172 : 214, b = h - f - 14;
    var X = function (m) { return l + m / long * (w - l - 12); }, Y = function (n) { return b - n / high * (b - t0); }, d = strokePath(c, X, Y), k = e ? c.peak / e.peak : 1;
    var easy = e && strokePath({ f: e.f.map(function (x) { return x * k; }), len: e.len }, X, Y);
    var ticks = [0, 0.5, 1, 1.5].filter(function (m) { return m < long * 0.95; }), last = ticks[ticks.length - 1], px = X(c.f.indexOf(Math.max.apply(null, c.f)) * 0.0625);
    return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="Force curve compared with your easy stroke, peak ${Math.round(c.peak)} newton" class="fix">` + each(root.forceTicks(high), function (n) {
        return (n ? `<line x1="${l}" x2="${w - 12}" y1="${n1(Y(n))}" y2="${n1(Y(n))}" stroke="var(--grid)"/>` : "") + `<text x="${l - 8}" y="${n1(Y(n) + f * 0.35)}" text-anchor="end" font-size="${f}" fill="var(--band-muted)">${n}${n ? " N" : ""}</text>`;
      }) + `<line x1="${l}" x2="${w - 12}" y1="${b}" y2="${b}" stroke="var(--axis)" stroke-width="2"/>` +
      (t.short ? lacking(X(c.len), X(t.want), b, t0, 3) : "") +
      (e && !t.unsure ? `<defs><mask id="${id}"><rect width="${w}" height="${h}" fill="#fff"/><path d="${d}Z" fill="#000"/></mask></defs><path d="${easy}Z" fill="${LOST}" fill-opacity="0.75" mask="url(#${id})"/>` : "") +
      `<path d="${d}" fill="var(--accent)" fill-opacity="0.28" stroke="var(--accent)" stroke-width="4"/>` + (e ? `<path d="${easy}" fill="none" stroke="var(--text)" stroke-width="2.5" stroke-dasharray="7 5"/>` : "") +
      `<text x="${n1(px)}" y="${n1(Y(c.peak) - 8)}" text-anchor="middle" font-size="${f}" fill="var(--text)" stroke="var(--band)" stroke-width="4" paint-order="stroke">Peak <tspan font-weight="600" font-size="${f + 2}">${Math.round(c.peak)} N</tspan></text>` +
      each(ticks, function (m) { return `<line x1="${n1(X(m))}" x2="${n1(X(m))}" y1="${b}" y2="${b + 7}" stroke="var(--axis)" stroke-width="2"/><text x="${n1(X(m))}" y="${b + f + 9}" text-anchor="middle" font-size="${f}" fill="var(--band-muted)">${m * 100}${m === last ? " cm" : ""}</text>`; }) +
      each(t.tiny ? [] : [[0.18, "Legs"], [0.51, "Back"], [0.8, "Arms"]], function (q) { return `<text x="${n1(X(q[0] * (e || c).len))}" y="${b - 12}" text-anchor="middle" font-size="${f + 2}" font-weight="600" fill="var(--text)">${q[1]}</text>`; }) + (rower ? F.dot(l, b, X(1) - X(0), (b - t0) / high, 7) : "") + `</svg>`;
  }

  // What the lines of that graph mean: beside it, above it on a phone. Never on it, a curve can be anywhere
  function trainerKey(t, p) {
    var key = function (line, text) { return `<span class="row nw" style="gap: 8px; font-size: ${p ? 14 : 16}px; line-height: 1.2"><svg aria-hidden="true" width="24" height="14" viewBox="0 0 24 14" class="fix">${line}</svg>${text}</span>`; };
    return `<div class="${p ? "row" : "col"}" style="gap: ${p ? "6px 16px" : "7px"}; flex-wrap: wrap">` + key(`<path d="M0 7H24" stroke="var(--accent)" stroke-width="4"/>`, t.name[0].toUpperCase() + t.name.slice(1)) +
      (t.easy ? key(`<path d="M0 7H24" stroke="var(--text)" stroke-width="2.5" stroke-dasharray="7 5"/>`, t.easy.late ? "Your usual sprint" : "Your easy stroke") + (t.short || t.unsure ? "" : key(`<rect width="24" height="14" rx="2" fill="${LOST}" fill-opacity="0.75"/>`, "Force you lose")) : "") +
      (t.short ? key(`<rect width="22" height="14" fill="${LOST}" fill-opacity="0.22"/><path d="M0 12.500H22V0" fill="none" stroke="${LOST}" stroke-width="3"/>`, "Missing: " + Math.round((t.want - t.stroke.len) * 100) + " cm") : "") + `</div>`;
  }

  // The rhythm of the rower in the trainer, as a bar and in seconds: the measured one of the strokes on the curve
  function rhythmLine(s, p) {
    var fs = p ? 16 : 15, sw = function (c) { return `<span aria-hidden="true" style="display: inline-block; width: 12px; height: 10px; border-radius: 2px; margin-right: 5px; background: ${c}"></span>`; };
    var known = s.pull && s.rec, bar = `<div style="width: ${p ? "100%" : "auto"}; margin: ${p ? "0 0 10px" : "3px 0 6px"}">${F.beat(known ? s.pull : 1, known ? s.rec : F.BACK, p ? 14 : 10)}</div>`;
    if (!known) return bar + `<span class="nw" style="font-size: ${fs}px; line-height: 1; color: var(--band-muted)">Rhythm not measured, shown as 1 : ${F.BACK}</span>`;
    return bar + `<span class="nw" style="display: flex; gap: ${p ? 16 : 11}px; font-size: ${fs}px; line-height: 1"><span>${sw("var(--accent)")}Pull ${s.pull.toFixed(1)} s</span><span>${sw("var(--soft)")}Recovery ${s.rec.toFixed(1)} s</span><b style="font-weight: 600">${ratio(s.pull, s.rec)}</b></span>`;
  }

  // Where a text comes from, as links. list: [[name, address], ...]
  function sourceLine(list, fs) {
    return !list || !list.length ? "" : `<span style="font-size: ${fs}px; color: var(--band-muted)">Source: ${list.map(function (x) { return `<a href="${x[1]}" target="_blank" rel="noopener noreferrer" style="color: var(--accent)">${x[0]}</a>`; }).join(", ")}</span>`;
  }

  function voSource(sex, fs) { return `<span style="font-size: ${fs}px; line-height: 1.35; color: var(--band-muted)">${root.vo2Source(sex)}</span>`; }

  // What stands beside the tabs, or below the page on a phone. o: see trainerPage
  function trainerKeys(t, o, p) {
    var fs = p ? 16 : 17, high = p ? 46 : 48;
    return (o.rower && t.stroke && o.fault < 0 ? btn("slow", "Slow motion", fs, high, 16, pressed(o.slow)) : "") + (o.fault < 0 ? btn("fault:0", "Common mistakes", fs, high, 16) : btn("fault:-1", "Back to the trainer", fs, high, 16));
  }
  // The example curve of a mistake over the good one. both: the right rower is on the page too
  function faultGraph(i, both, w) {
    var f = F.FAULTS[i], wrong = F.example(i, false), good = F.example(i, true), same = wrong === good, l = 58, b = 176, perCm = 2.15, perN = 0.325;
    var X = function (m) { return l + m * perCm; }, Y = function (n) { return b - n * perN; }, line = function (q) { return "M" + q.map(function (x) { return n1(X(x[0])) + " " + n1(Y(x[1])); }).join("L"); };
    return `<svg viewBox="0 0 420 208" style="width: 100%; max-width: ${w}px; height: auto; display: block" role="img" aria-label="${esc(f.shape)}">` + each([0, 200, 400], function (n) {
        return `<path d="M${l} ${Y(n)}H412" stroke="var(--${n ? "grid" : "axis"})" stroke-width="${n ? 1 : 2}"/><text x="${l - 8}" y="${Y(n) + 5}" text-anchor="end" font-size="15" fill="var(--band-muted)">${n}${n ? " N" : ""}</text>`;
      }) + each([0, 50, 100, 150], function (m) { return `<path d="M${X(m)} ${b}v6" stroke="var(--axis)" stroke-width="2"/><text x="${X(m)}" y="${b + 24}" text-anchor="middle" font-size="15" fill="var(--band-muted)">${m}${m === 150 ? " cm" : ""}</text>`; }) +
      (wrong && !(both && same) ? `<path d="${line(wrong)}Z" fill="var(--fault-wrong)" fill-opacity="0.24"/>` : "") +
      (same && !both ? "" : `<path d="${line(good)}" fill="none" ${both ? 'stroke="var(--fault-right)" stroke-width="4"' : 'stroke="var(--text)" stroke-width="2.5" stroke-dasharray="7 5"'}/>`) +
      (wrong && !(both && same) ? `<path d="${line(wrong)}" fill="none" stroke="var(--fault-wrong)" stroke-width="4" stroke-linejoin="round"/>` : "") +
      (both ? F.faultDot(l, b, perCm, perN, 7, true, "var(--fault-right)") : "") + (wrong ? F.faultDot(l, b, perCm, perN, 7, false, both ? "var(--fault-wrong)" : "var(--text)") : "") + `</svg>`;
  }
  // The help with common mistakes, for everyone: the curve, the rower who does it wrong and what it is about.
  // o.right: the rower who does it right in place of the text
  function faultPage(o, p, W) {
    var i = o.fault, both = !!o.right, f = F.FAULTS[i], fs = p ? 16 : 17, same = F.example(i, false) === F.example(i, true);
    var key = function (colour, name, dash) { return `<span class="row nw" style="gap: 6px"><svg aria-hidden="true" width="24" height="8" viewBox="0 0 24 8" class="fix"><path d="M0 4H24" stroke="${colour}" stroke-width="${dash ? 2.5 : 4}" ${dash ? 'stroke-dasharray="7 5"' : ""}/></svg>${name}</span>`; };
    var keys = both ? (F.example(i, false) && !same ? key("var(--fault-wrong)", "Wrong") : "") + key("var(--fault-right)", same ? "The same for both" : "Right") : same ? "" : key("var(--text)", "A good stroke", true);
    var head = function (text, more) { return `<div class="row" style="gap: 9px; font-size: 20px; line-height: 1; margin-bottom: 8px">${more}<b style="font-weight: 600">${text}</b></div>`; };
    var curve = `<div style="min-width: 0"><div class="row" style="justify-content: space-between; align-items: baseline; gap: 12px; max-width: 420px">${head("Force curve", "")}<span class="row" style="gap: 14px; font-size: 15px; line-height: 1; color: var(--band-muted)">${keys}</span></div>${faultGraph(i, both, 420)}</div>`;
    var narrow = p && both, w = p ? both ? Math.floor((Math.min(W, 640) - 12) / 2) : Math.min(W, 380) : both && f.back && !o.high ? 270 : 300;      // the summary on a tablet has no more room
    var one = function (right) {
      return `<div style="min-width: 0" data-rower-box>${head(right ? "Right" : "Wrong", `<span aria-hidden="true" class="fix" style="width: 14px; height: 14px; border-radius: 50%; background: var(--fault-${right ? "right" : "wrong"})"></span>`)}${F.html({ fault: i, right: right, pair: both }, w)}` +
        (f.back ? `<div style="max-width: ${w}px; margin-top: 6px">${F.beat(0.9, right ? 1.8 : f.back, 10)}</div>` : "") + (both ? `<div class="soft" style="margin-top: 6px; font-size: ${narrow ? 15 : 16}px; line-height: 1.3">${right ? f.right : f.wrong}</div>` : "") + `</div>`;
    };
    var word = function (name, text) { return `<div class="col" style="gap: 2px; line-height: 1.3"><b style="font-size: ${fs + 1}px; font-weight: 600">${name}</b><span class="soft" style="font-size: ${fs}px">${text}</span></div>`; };
    var text = word(f.shape, f.wrong) + word("Right", f.right) + sourceLine(root.RowingTrainer.sources(f.by), 15) + word("Can PiRowFlo notice it?", f.sees) + `<span style="font-size: 15px; line-height: 1.25; color: var(--band-muted)">The curves are drawn examples, not measured.</span>`;
    var tabs = each(F.FAULTS, function (x, n) { return btn("fault:" + n, x.name, p ? 15 : 17, p ? 44 : 46, p ? 11 : 17, pressed(n === i)); });
    var swap = `<button type="button" data-do="right" style="font-size: 17px; min-height: 46px; padding: 0 12px; ${p ? "width: 100%" : "width: 256px; margin-left: auto"}; background: var(--fill); border-color: var(--fill); color: var(--on-fill)">${both ? "Back to the mistake" : "Compare with the right way"}</button>`;
    if (p) return `<div class="col" style="gap: 16px" data-coach data-fault-box>${title("Common mistakes", 18)}<div class="row" style="gap: 8px; flex-wrap: wrap">${tabs}${swap}</div>${curve}${both ? `<div style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px">${one(false)}${one(true)}</div>` : one(false) + text}</div>`;
    return `<div class="col" style="gap: 14px" data-fault-box><div class="row" style="gap: 8px; flex-wrap: wrap">${tabs}${swap}</div><div style="display: grid; grid-template-columns: minmax(0, 420px) 320px 330px; justify-content: space-between; align-items: start">${curve}${one(false)}${both ? one(true) : `<div class="col scroll" style="gap: 10px; max-height: ${o.high || 240}px">${text}</div>`}</div></div>`;
  }

  // t: RowingTrainer.page(). o.rower: with the rower beside the curve, o.slow: in slow motion; o.fault: the
  // common mistake that is open, -1 for none, o.right: with the right way beside it; o.id: for a second one in the same document
  function trainerPage(t, p, W, o) {
    var early = `<span style="font-size: 15px; line-height: 1.25; color: var(--band-muted)">* Still experimental, this part needs more work.</span>`;
    var keys = p ? `<div class="row" style="gap: 8px; flex-wrap: wrap">${trainerKeys(t, o, p)}</div>` : "";
    if (o.fault >= 0) return p ? `<div class="col" style="gap: 18px">${faultPage(o, p, W - 44)}${keys}</div>` : faultPage(o, p, W);
    if (t.none) return p ? `<div class="col" style="gap: 12px" data-coach>${title("Trainer *", 18)}${early}${para(t.none, 16)}${keys}</div>` : `<div class="col" style="gap: 12px">${para(t.none, 18)}${early}</div>`;
    // the whole row and its parts look the same, so nothing jumps with a tap
    var rower = o.rower && t.stroke, w = p ? W - 44 : rower ? 390 : 440, manW = o.high ? 250 : 206;      // the summary on a tablet has 232 px below the boxes
    var man = rower ? F.html({ stroke: t.stroke, word: t.word, want: t.want, short: t.short, slow: o.slow }, p ? Math.min(w, 380) : manW) : "", key = t.stroke ? trainerKey(t, p) : "";
    var found = `<div class="col" style="gap: ${p ? 12 : 7}px; min-width: 0">${title(t.head, p ? 20 : 23)}` + each(t.found, function (x) { return `<div class="col" style="gap: 1px; line-height: 1.25"><b style="font-weight: 600; font-size: 18px">${x[0]}</b><span class="soft" style="font-size: 16px">${x[1]}</span>${sourceLine(x[2], 14)}</div>`; }) +
      (t.note ? `<span style="font-size: ${p ? 14 : 15}px; line-height: 1.25; color: var(--band-muted)">${t.note}</span>` : "") + (!t.inside ? "" : `<div class="col" style="gap: 6px; margin-top: 2px"><b style="font-weight: 600; font-size: 18px">${t.insideName}</b><div style="display: grid; grid-template-columns: repeat(${p ? 5 : 10}, minmax(0, 1fr)); gap: 4px">` + each(t.inside, function (q) { var grey = q.word === "Curve OK", bad = !grey && q.word && q.word !== "Good"; return `<span class="nw" style="text-align: center; padding: 6px 0; font-size: 15px; line-height: 1; border-radius: 4px; background: ${bad ? LOST : grey ? "var(--part-next)" : "var(--band-row)"}; color: ${bad ? "#0D1117" : "var(--text)"}">${q.name}</span>`; }) + `</div></div>`) + `</div>`;
    var box = function (i, name, word, more) {
      var on = i === t.pick, grey = word === "Curve OK", bad = !grey && word && word !== "Good";
      return `<button type="button" data-do="box:${i}" ${pressed(on)} style="${more || ""}; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 5px; height: ${p ? 46 : 58}px; min-width: 0; padding: 0; box-sizing: border-box; border-radius: 8px; border: 3px solid ${on ? "var(--text)" : "transparent"}; background: ${bad ? LOST : grey ? "var(--part-next)" : i < 0 ? "var(--bg)" : "var(--band-row)"}; color: ${bad ? "#0D1117" : "var(--text)"}; line-height: 1"><span class="nw" style="font-size: ${p ? 14 : 16}px; font-weight: 400">${name}</span>${word === null ? "" : `<b class="nw" style="font-size: ${p ? 16 : 18}px; font-weight: 600">${p && grey ? "OK" : word || "–"}</b>`}</button>`;
    };
    var boxes = `<div style="display: grid; grid-template-columns: ${p ? "repeat(5, minmax(0, 1fr))" : "120px repeat(" + t.boxes.length + ", minmax(0, 1fr))"}; gap: 6px">${box(-1, "Whole row", null, p ? "grid-column: 1 / -1; height: 36px" : "")}` +
      each(t.boxes, function (q, i) { return box(i, (t.blocks && !p ? "Block " : "") + q.name + (t.blocks || p ? "" : " m"), q.word); }) + `</div>`;
    var graph = t.stroke ? trainerGraph(t, p, w, "part" + (o.id || ""), rower) : "<span></span>";
    if (p) return `<div class="col" style="gap: 11px" data-coach>${title("Trainer *, tap a part to see its curve", 18)}${boxes}${rower ? `<div class="col" style="gap: 6px; align-items: center" data-rower-box><div class="col" style="gap: 10px; margin-bottom: 8px">${key}${graph}</div>${man}${rhythmLine(t.stroke, p)}</div>` : `<div class="col" style="gap: 10px">${key}${graph}</div>`}${found}${keys}${early}</div>`;
    if (rower) return `<div class="col" style="gap: 10px">${boxes}<div style="display: grid; grid-template-columns: ${w}px 250px minmax(0, 1fr); grid-template-rows: auto 1fr; gap: 0 28px" data-rower-box>${graph}<div class="col" style="grid-row: 1 / 3; grid-column: 2; justify-content: space-between; ${o.high ? "gap: 8px" : "height: 232px"}">${key}<div>${man}${rhythmLine(t.stroke, p)}</div></div><div class="scroll" style="grid-row: 1 / 3; grid-column: 3; max-height: ${o.high || 232}px">${found}</div><div style="grid-row: 2; grid-column: 1; margin-top: -5px">${early}</div></div></div>`;
    return `<div class="col" style="gap: 10px">${boxes}<div style="display: grid; grid-template-columns: ${w}px 172px minmax(0, 1fr); grid-template-rows: auto 1fr; gap: 0 24px">${graph}<div>${key}</div><div style="grid-row: 1 / 3; grid-column: 3; min-width: 0">${found}</div><div style="grid-row: 2; grid-column: 1 / 3; margin-top: -5px">${early}</div></div></div>`;
  }

  // Rowing Level, a website: only a link, the rower types both numbers in there. v.level: {time, s4: time by the S4, or 0}
  function levelPage(v, p) {
    var f = p ? 16 : 18, strong = function (t) { return `<b style="font-weight: 600; color: var(--text)">${t}</b>`; };
    var link = `<a href="https://rowinglevel.com/" target="_blank" rel="noopener noreferrer" class="nw" style="display: flex; align-items: center; justify-content: center; min-height: ${p ? 48 : 56}px; padding: 0 28px; border-radius: 10px; color: var(--on-fill); background: var(--fill); font-size: ${p ? 18 : 20}px; font-weight: 600; text-decoration: none">Compare on Rowing Level ↗</a>`;
    var one = function (name, value, unit) { return `<div class="col" style="gap: ${p ? 8 : 12}px"><div style="font-size: ${f}px; color: var(--band-muted)">${name}</div><div class="num" style="font-size: ${p ? 48 : 76}px">${value}${unit ? `<i style="font-size: ${p ? 20 : 30}px; margin-left: 6px; color: var(--band-muted)">${unit}</i>` : ""}</div></div>`; };
    var mine = title("How good is this time?", p ? 18 : 22) + `<div class="row" style="gap: ${p ? 36 : 56}px">${one("Distance", dots(v.r.target), "m")}${one(v.level.s4 ? "Time as a SmartRow, about" : "Time", clock(v.level.time), "")}</div>` +
      para(v.level.s4 ? `Your S4 said ${strong(clock(v.level.s4))}. Type these two in on their page, with your sex, age and weight.` : "Type this distance and time in on their page, with your sex, age and weight, to see your level.", f);
    var notes = para(strong("Tip:") + (v.level.s4 ? " their levels are for the Concept2 RowErg, and a SmartRow compares well with it. The S4 counts about 10.6 % too many metres, so this time is an estimate at the same pace. Your rower can differ." : " their levels are for the Concept2 RowErg. A SmartRow time compares well. The S4 is about 10.6 % too optimistic, and other rowers can differ too."), f) + `<div style="font-size: ${p ? 14 : 15}px; line-height: 1.3; color: var(--band-muted)">Linked with the kind permission of Rowing Level</div>`;
    return p ? `<div class="col" style="gap: 11px">${mine}${link}${notes}</div>` :
      `<div style="display: grid; grid-template-columns: 480px minmax(0, 1fr); column-gap: 76px"><div class="col" style="gap: 24px">${mine}</div><div class="col" style="gap: 20px; align-items: flex-start; padding-top: 6px">${link}${notes}</div></div>`;
  }

  function summary(v, p) {
    var r = v.r, h = p ? 18 : 22, fs = p ? 16 : 18, wide = v.W, graphW = v.W - 440 - 2 * v.side, gap = `gap: ${p ? 9 : 14}px`;
    // a phone: all of it fits on the screen, the graphs get the height that is left
    var out = v.out ? `<div class="nw" style="font-size: ${p ? 14 : 17}px; line-height: 1.1; font-weight: 600; color: var(--red)">${v.out}</div>` : "";
    var room = p ? v.H - (out ? 468 : 446) : 0, left = function (rest, least) { return Math.max(least, Math.min(270, room - rest)); };
    var buttons = `<div class="row" style="gap: ${p ? 8 : 12}px">${btn("done", "Done", p ? 17 : 20, p ? 42 : 50, p ? 20 : 34, p ? "" : 'class="go"')}</div>`;
    var colors = `background: ${v.record ? "var(--fill)" : "var(--track)"}; color: ${v.record ? "var(--on-fill)" : "var(--text)"}`;
    var pages = [["fit", "Fitness"], ["hr", p ? "Heart" : "Heart rate"], ["pw", "Power"], ["st", "Stroke"]].concat(v.pull ? [["pull", p ? "Pull" : "Pull and recovery"]] : [], v.trainer ? [["coach", "Trainer *"]] : [], v.level ? [["level", "Level"]] : []);
    var tabs = `<div class="row fix" style="gap: ${p ? 5 : 8}px; ${p ? "" : "flex-wrap: wrap"}">` + each(pages, function (t) { return btn("tab:" + t[0], t[1], p ? pages.length > 6 ? 14 : 16 : 19, p ? 46 : 48, p ? 0 : 24, pressed(v.tab === t[0]) + (p ? ' class="nw"' : "")); }) + (v.trainer && v.tab === "coach" && !p ? `<span class="fill"></span>${trainerKeys(v.trainer, v.coach, p)}` : "") + `</div>`;
    var section = function (name, body, small) { return `<div class="col" style="${gap}; min-width: 0">${title(name, h)}${body}</div>`; };
    var none = function (text) { return para(text, fs); };
    var body;
    if (v.tab === "fit") {
      var two = p && r.paces.length > 1;      // number and line side by side, so the bars have room too
      var vo = section(!v.vo.value ? "VO2max" : v.vo.isNew ? "VO2max *" : "VO2max *, last value", v.vo.value ? `${two ? `<div style="display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 20px; align-items: center">` : ""}<div class="row" style="align-items: baseline; gap: 10px"><span class="num" style="font-size: ${p ? 72 : 76}px">${v.vo.value}</span><span class="nw" style="font-size: ${fs}px; color: var(--band-muted)">ml/kg/min</span></div>${v.vo.line.length > 1 ? spark(v.vo.line, true, "VO2max over the last rows", function (x) { return x.toFixed(1); }) : ""}${two ? `</div>` : ""}` +
        none(v.vo.isNew ? "Estimated from your best row of the last 90 days." : "Needs 4 minutes or more, rowed flat out.") + voSource(v.vo.sex, p ? 14 : 16) : none(v.vo.why));
      var pc = r.paces.length < 2 ? "" : section(v.pacesName, root.paceBars(r.paces, v.paceNames, v.paceUnit, p ? wide - 44 : wide - 2 * v.side - 456, p ? left(212, 110) : 242, p ? 14 : 16));
      body = p ? `<div class="col" style="gap: 16px">${vo}${pc}</div>` : `<div style="display: grid; grid-template-columns: 380px minmax(0, 1fr); column-gap: 76px">${vo}${pc}</div>`;
    } else if (v.tab === "hr") {
      if (!r.hr_line.length) body = none("No heart rate in this session. Wear an ANT+ strap to see it here.");
      else {
        var z = r.hr_zones, starts = z ? v.zoneStarts(z) : null;
        var graph = heartGraph({ w: p ? wide - 44 : graphW, h: p ? left(z ? 206 : 40, 120) : 262, l: p ? 32 : 40, r: p ? 54 : 70, f: p ? 14 : 16, points: r.hr_line, seconds: r.time_s, starts: starts, max: z && z.max_hr, zone: -1, peak: true, top: r.max_hr });
        var rows = z ? title("Time in heart rate zones", h) + zoneRows(z.time_s, z.highs, HR_COLORS, p ? 15 : 18, p ? 9 : 13) + para(`Average is ${Math.round(r.hr / z.max_hr * 100)} % of your maximum, ${z.max_hr} bpm`, p ? 15 : 18) : none("Add your max heart rate to your athlete settings to see the zones.");
        body = p ? `<div class="col" style="${gap}">${rows}${graph}</div>` : `<div style="display: grid; grid-template-columns: ${graphW}px minmax(0, 1fr); column-gap: 48px">${graph}<div class="col" style="gap: 16px">${rows}</div></div>`;
      }
    } else if (v.tab === "pw") {
      if (!r.max_watts) body = none("No power in this session.");
      else {
        var q = r.power_zones, zones = section("Time in power zones (FTP)", q ? zoneRows(q.time_s, q.highs, POWER_COLORS, p ? 15 : 17, p ? 2 : 5, root.POWER_NAMES) + para(`Average is ${Math.round(r.watts / q.ftp * 100)} % of your FTP, ${q.ftp} W`, p ? 15 : 17) : none("Add your FTP to your athlete settings to see the zones."));
        var curve = section("Power curve, best average (W)", p ? powerCurve(r, 15, wide - 44, left(250, 88)) : powerCurve(r, 17, 660, 225));
        body = p ? `<div class="col" style="gap: 13px">${zones}${curve}</div>` : `<div style="display: grid; grid-template-columns: minmax(0, 660px) minmax(0, 1fr); column-gap: 56px">${curve}${zones}</div>`;
      }
    } else if (v.tab === "level" && v.level) {
      body = levelPage(v, p);
    } else if (v.tab === "pull" && v.pull) {
      body = pullPage(v.pull, p, room);
    } else if (v.tab === "coach" && v.trainer) {
      body = trainerPage(v.trainer, p, p ? wide : wide - 2 * v.side, v.coach);
    } else {
      var note = r.force && para(dots(r.strokes) + (r.type === "steps" ? " strokes, average without the easy steps" : r.type === "pyramid" || r.type === "hiit" ? " strokes, average of the hard blocks" : " strokes in this session"), p ? 15 : 18);
      body = !r.force ? none("The force curve needs a SmartRow or a PM5.") : p ? `<div class="col" style="gap: 9px">${title("Force curve", h)}${twoCurves(r.force, wide - 44, left(206, 136), 50, 14)}${strokeTable(r.force, 15, 24, 6)}${note}</div>` :
        `<div style="display: grid; grid-template-columns: ${graphW}px minmax(0, 1fr); column-gap: 48px">${twoCurves(r.force, graphW, 262, 58, 16)}<div class="col" style="gap: 14px">${title("Force curve", h)}${strokeTable(r.force, 18, 30, 14)}${note}</div></div>`;
    }
    var sub = function (text, s) { return `<div class="soft nw" style="font-size: ${s}px; line-height: 1.2">${text}</div>`; };
    var dash = "–", rate = r.spm ? r.spm.toFixed(1) : dash, big = v.kg || v.beat ? 50 : 56;
    // How wide a text in the narrow digits is, in font sizes: the result gets the room beside the last three
    var ems = function (t) { return t.split("").reduce(function (sum, c) { return sum + (/\d/.test(c) ? 0.46 : c === "m" ? 0.65 : 0.28); }, 0); };
    var bare = function (t) { return t.replace(/ m$/, ""); };      // the large result has the unit already
    var most = function (key) { return Math.max.apply(null, v.last3.map(function (w) { return bare(w[key]).length; })); };
    var lastW = v.last3.length ? 12 + 6.9 * most("day") + 9 + 22 * Math.max.apply(null, v.last3.map(function (w) { return ems(bare(w.value)); })) + 9 + 7.4 * most("shift") : 0;
    var bigSize = Math.max(34, Math.min(v.big.length > 7 ? 52 : 64, Math.floor((wide - 44 - lastW) / ems(v.big))));
    // a phone: one band with the result, the date and Done, then all nine numbers in the same size
    if (p) return `<div class="col fix" style="height: ${out ? 184 : 162}px; padding: 10px 22px 12px; box-sizing: border-box; justify-content: space-between; ${colors}"><div class="spread" style="align-items: center"><div class="nw" style="font-size: 19px; font-weight: 600; display: flex; align-items: center; gap: 10px">${v.record ? MEDAL : ""}${v.plan ? `<span style="line-height: 1.2; min-width: 0; overflow: hidden; text-overflow: ellipsis">${v.short}<small style="display: block; font-size: 15px; font-weight: 400">${v.plan}</small></span>` : v.short}</div>${buttons}</div>` +
      `<div class="spread" style="align-items: center; gap: 12px"><div class="num" style="font-size: ${bigSize}px; margin-left: -2px">${v.big}</div><div class="nw" style="display: grid; grid-template-columns: repeat(3, auto); align-items: baseline; gap: 4px 9px; line-height: 1">` +
      each(v.last3, function (w) { return `<span style="font-size: 14px">${w.day}</span><span class="num" style="font-size: 22px; text-align: right">${bare(w.value)}</span><span style="font-size: 14px; text-align: right">${bare(w.shift)}</span>`; }) + `</div></div>` +
      `<div class="spread nw" style="font-size: 16px; line-height: 1.1; gap: 12px"><b style="font-weight: 600">${v.push}</b><h1 style="font-size: 16px; font-weight: 400">${v.heading}</h1></div>${out}</div>` +
      `<div class="fix nw" style="padding: 14px 22px 16px; display: grid; grid-template-columns: auto auto auto; justify-content: space-between; gap: 13px 10px">` +
      each([["Average pace", clock(r.pace_s), "/500 m"], ["Stroke rate", rate, "spm"], ["Calories", dots(r.kcal), "kcal"],
        ["Average power", r.watts || dash, "W"], ["Peak power", r.max_watts || dash, "W"], ["Power per kg", v.kg || dash, "W/kg"],
        ["Average heart", r.hr || dash, "bpm"], ["Peak heart", r.max_hr || dash, "bpm"], ["Watts per beat", v.beat || dash, "W/bpm"]], function (k) {
        return `<div class="col" style="gap: 5px"><div class="lab" style="font-size: 15px; line-height: 1">${k[0]}</div><div class="num" style="font-size: 32px">${k[1]}<i style="font-size: 16px; margin-left: 5px">${k[2]}</i></div></div>`; }) + `</div>` +
      `<div class="band fix" style="padding: 14px 22px 0" data-tabs>${tabs}</div><div class="band fill scroll" tabindex="0" aria-label="More results" style="padding: 14px 22px 12px">${body}</div>`;
    return `<div class="spread fix" style="height: 62px; padding: 0 ${v.side}px; align-items: center"><div class="col" style="gap: 3px"><h1 style="font-size: 26px${out ? "; line-height: 1" : ""}">${v.heading}${v.plan ? `<span class="soft" style="font-weight: 400; margin-left: 20px">${v.plan}</span>` : ""}</h1>${out}</div>${buttons}</div>` +
      `<div class="fix spread" style="height: 184px; padding: 0 ${v.side}px; align-items: center; gap: 40px; ${colors}"><div class="col nw" style="gap: 16px"><div style="font-size: 26px; font-weight: 600; line-height: 1.1; display: flex; align-items: center; gap: 14px">${v.record ? MEDAL : ""}${v.long}</div><div class="num" style="font-size: 132px; margin-left: -5px">${v.big}</div></div><div class="fix" style="width: 500px; line-height: 1.15">` +
      (v.last3.length ? `<div class="col" style="gap: 10px">${title(v.lastName, 22)}` + each(v.last3, function (w) { return `<div class="nw" style="display: grid; grid-template-columns: 150px 160px minmax(0, 1fr); align-items: baseline; font-size: 22px"><span>${w.day}</span><span class="num" style="font-size: 38px">${w.value}</span><span>${w.diff}</span></div>`; }) + `</div>` :
        `<div class="col" style="gap: 12px"><div style="font-size: 40px; font-weight: 600">${v.push}</div><div style="font-size: 25px">${v.pushLine}</div></div>`) + `</div></div>` +
      `<div class="fix" style="height: 142px; padding: 16px ${v.side}px 0; display: flex; justify-content: space-between; gap: 20px; align-items: flex-start">${stat("Average pace", clock(r.pace_s), "/500 m", big, 19, "", 8)}${stat("Stroke rate", rate, "spm", big, 19, "", 8)}${stat("Average power", r.watts || dash, "W", big, 19, r.max_watts ? sub("Peak " + r.max_watts + " W", 19) : "", 8)}${v.kg && stat("Power per kg", v.kg, "W/kg", big, 19, "", 8)}${stat("Average heart rate", r.hr || dash, "bpm", big, 19, r.max_hr ? sub("Peak " + r.max_hr + " bpm", 19) : "", 8)}${v.beat && stat("Watts per beat", v.beat, "W/bpm", big, 19, "", 8)}${stat("Calories", dots(r.kcal), "kcal", big, 19, "", 8)}</div>` +
      `<div class="band col fill" style="padding: 16px ${v.side}px 0; gap: 18px">${tabs}${body}</div>`;
  }

  // --- progress ----------------------------------------------------------------------------

  function progressChart(c, g) {
    var f = g.f, slot = (g.w - g.l - g.r) / c.slots, X = function (j) { return g.l + (j + 0.5) * slot; };
    var Y = function (v) { var q = (v - c.lo) / (c.hi - c.lo); return g.b - q * (g.b - g.t); };
    var out = each(c.grid, function (v) { return `<line x1="${g.l}" x2="${g.w - g.r}" y1="${n1(Y(v))}" y2="${n1(Y(v))}" stroke="var(--grid)"/><text x="${g.l - 10}" y="${n1(Y(v) + 5)}" text-anchor="end" font-size="${f - 1}" fill="var(--band-muted)">${c.axis(v)}</text>`; }) +
      each(c.labels, function (t, i) { return `<text x="${i === 0 ? g.l : i === 2 ? g.w - g.r : (g.l + g.w - g.r) / 2}" y="${g.h - 4}" text-anchor="${["start", "middle", "end"][i]}" font-size="${f - 1}" fill="var(--band-muted)">${t}</text>`; });
    var cur = c.points[c.pick], x = X(cur.j);
    if (c.bars) out += each(c.points, function (q, i) { var w = Math.min(44, slot * 0.72); return `<rect x="${n1(X(q.j) - w / 2)}" y="${n1(Y(q.v))}" width="${n1(w)}" height="${n1(Math.max(0, g.b - Y(q.v)))}" rx="2" fill="${i === c.pick ? "var(--text)" : "var(--accent)"}"/>`; });
    else out += `<line x1="${n1(x)}" x2="${n1(x)}" y1="${g.t - 10}" y2="${g.b}" stroke="var(--axis)"/><path d="M${c.points.map(function (q) { return n1(X(q.j)) + "," + n1(Y(q.v)); }).join("L")}" fill="none" stroke="var(--accent)" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>` +
      each(c.points, function (q) { return `<circle cx="${n1(X(q.j))}" cy="${n1(Y(q.v))}" r="${g.dot}" fill="var(--accent)" stroke="var(--band)" stroke-width="1.5"/>`; }) +
      `<circle cx="${n1(x)}" cy="${n1(Y(cur.v))}" r="7" fill="var(--text)" stroke="var(--band)" stroke-width="2"/>`;
    var half = c.tip.length * f * 0.27, rowed = c.points.filter(function (q) { return q.v; });
    return `<svg viewBox="0 0 ${g.w} ${g.h}" width="${g.w}" height="${g.h}" role="group" aria-label="${c.name} over the period">${out}` +
      `<text x="${n1(Math.min(g.w - half - 2, Math.max(g.l + half, x)))}" y="${g.t - 18}" text-anchor="middle" font-size="${f}" font-weight="600" fill="var(--text)" stroke="var(--band)" stroke-width="5" paint-order="stroke">${c.tip}</text>` +
      each(rowed, function (q, i) {      // a tap picks the nearest point, so each one reaches halfway to the next
        var prev = rowed[i - 1], next = rowed[i + 1], from = prev ? (X(prev.j) + X(q.j)) / 2 : 0, to = next ? (X(next.j) + X(q.j)) / 2 : g.w;
        return `<rect class="hit" data-do="pick:${c.points.indexOf(q)}" x="${n1(from)}" y="0" width="${n1(to - from)}" height="${g.b}" fill="transparent"><title>${c.text(q.v)}, ${q.when}</title></rect>`; }) + `</svg>`;
  }

  // The FTP: the hard rows, dashed the FTP that the zones use, and after today the forecast for six weeks
  function ftpChart(q, g, small) {
    var f = g.f, DAY = 86400, end = q.now + 42 * DAY, vs = q.points.map(function (p) { return p.ftp; }).concat(q.line.map(function (u) { return u[1]; }), q.ahead || []);
    var lo = Math.min.apply(null, vs), hi = Math.max.apply(null, vs), gap = Math.max(0, 30 - (hi - lo)) / 2, by = 10;
    lo -= gap; hi += gap;
    [10, 20, 50, 100, 200].some(function (s) { by = s; return Math.ceil(hi / s) - Math.floor(lo / s) <= 5; });
    lo = Math.max(0, Math.floor(lo / by) * by); hi = Math.ceil(hi / by) * by;
    var X = function (t) { return g.l + (t - q.from) / (end - q.from) * (g.w - g.l - g.r); }, Y = function (w) { return g.b - (w - lo) / (hi - lo) * (g.b - g.t); }, out = "", w;
    var word = function (x, y, t, anchor, strong) { return `<text x="${n1(x)}" y="${n1(y)}" text-anchor="${anchor}" font-size="${f}" ${strong ? 'font-weight="600" fill="var(--text)"' : 'fill="var(--band-muted)"'} stroke="var(--band)" stroke-width="5" paint-order="stroke">${t}</text>`; };
    var under = function (x, t, anchor) { return `<text x="${n1(x)}" y="${g.h - 4}" text-anchor="${anchor}" font-size="${f - 1}" fill="var(--band-muted)">${t}</text>`; };
    for (w = lo; w <= hi; w += by) out += `<line x1="${g.l}" x2="${g.w - g.r}" y1="${n1(Y(w))}" y2="${n1(Y(w))}" stroke="var(--grid)"/><text x="${g.l - 10}" y="${n1(Y(w) + 5)}" text-anchor="end" font-size="${f - 1}" fill="var(--band-muted)">${w}</text>`;
    var today = X(q.now), pts = q.points, last = pts[pts.length - 1], cur = pts[q.pick];
    if (q.ahead) out += `<path d="M${n1(X(last.start))},${n1(Y(last.ftp))}L${n1(X(end))},${n1(Y(q.ahead[1]))}V${n1(Y(q.ahead[0]))}Z" fill="var(--accent)" fill-opacity="0.28"/>`;
    if (q.line.length) out += `<path d="${q.line.map(function (u, i) { return i ? "H" + n1(X(u[0])) + "V" + n1(Y(u[1])) : "M" + n1(X(u[0])) + "," + n1(Y(u[1])); }).join("")}" fill="none" stroke="var(--band-muted)" stroke-width="2" stroke-dasharray="6 5"/>`;
    out += `<line x1="${n1(today)}" x2="${n1(today)}" y1="${g.t - 6}" y2="${g.b}" stroke="var(--axis)"/>`;
    if (pts.length) out += `<path d="M${pts.map(function (p) { return n1(X(p.start)) + "," + n1(Y(p.ftp)); }).join("L")}" fill="none" stroke="var(--accent)" stroke-width="3" stroke-linejoin="round"/>` +
      each(pts, function (p) { return `<circle cx="${n1(X(p.start))}" cy="${n1(Y(p.ftp))}" r="${g.dot}" fill="var(--accent)" stroke="var(--band)" stroke-width="1.5"/>`; });
    // the FTP in use: below the dashed line, or above it when the newest hard row is lower
    if (q.use && !(last && last.ftp === q.use)) out += word(today - 8, Y(q.use) + (last && last.ftp < q.use ? -8 : f + 5), small ? "in use" : "in use " + q.use + " W", "end");
    if (q.ahead) out += word(g.w - g.r, Y(q.ahead[1]) - 9, q.ahead[0] + "–" + q.ahead[1] + " W", "end", true);
    if (cur) out += word(Math.max(g.l + f * 2, X(cur.start) - 4), last.ftp < q.use && cur === last ? Y(cur.ftp) + f + 12 : Y(cur.ftp) - 15, cur.ftp + " W", cur === last ? "end" : "middle", true) +
      `<circle cx="${n1(X(cur.start))}" cy="${n1(Y(cur.ftp))}" r="7" fill="var(--text)" stroke="var(--band)" stroke-width="2"/>`;
    out += under(g.l, q.first, "start") + under(today, "today", small ? "end" : "middle") + under(g.w - g.r, small ? "+6 wk" : "in 6 weeks", "end");
    return `<svg viewBox="0 0 ${g.w} ${g.h}" width="${g.w}" height="${g.h}" role="group" aria-label="FTP over the period and the next 6 weeks">${out}` +
      each(pts, function (p, i) {
        var from = i ? (X(pts[i - 1].start) + X(p.start)) / 2 : 0, to = pts[i + 1] ? (X(pts[i + 1].start) + X(p.start)) / 2 : g.w;
        return `<rect class="hit" data-do="pick:${i}" x="${n1(from)}" y="0" width="${n1(to - from)}" height="${g.b}" fill="transparent"><title>${p.ftp} W</title></rect>`; }) + `</svg>`;
  }
  function ftpBand(v, p, g) {
    var q = v.ftp, some = q.points && q.points.length, soon = q.ahead && q.ahead[0] + " to " + q.ahead[1] + " W";
    var num = `<div class="num" style="font-size: ${p ? 60 : some ? 96 : 116}px; margin-left: -3px">${q.big || "–"}<i style="font-size: ${p ? 24 : 32}px; margin-left: 8px">${q.big ? "W" : ""}</i></div>`;
    var go = q.button && btn(q.act, q.button, p ? 16 : 20, p ? 46 : 52, p ? 16 : 24, 'class="go"');
    var note = q.error ? `<div class="note" role="alert" style="font-size: ${p ? 15 : 18}px">${esc(q.error)}</div>` : "";
    if (p && some) g = Object.assign({}, g, { h: 158, b: 134, t: 28 });
    var body = some ? ftpChart(q, g, p) : `<div style="width: ${g.w}px; ${p ? "padding: 14px 0 6px" : "height: " + g.h + "px"}; display: grid; align-content: center; justify-items: ${p ? "start" : "center"}; gap: ${p ? 6 : 12}px; text-align: ${p ? "left" : "center"}"><b style="font-size: ${p ? 18 : 28}px; font-weight: 600">${q.head}</b><span style="font-size: ${p ? 15 : 20}px; line-height: 1.4; max-width: 580px">${q.text}</span></div>`;
    if (p) return `<div class="band col fix" style="padding: 10px 20px 8px; gap: ${some ? 4 : 8}px">${title("FTP", 18)}<div class="spread" style="height: 54px; align-items: center">${num}${go}</div>${note || `<div style="font-size: 15px; line-height: 1.35">${q.sub}${q.used && ". " + q.used}</div>`}${body}</div>`;
    return `<div class="band spread fix" style="height: 376px; padding: 0 ${v.side}px; align-items: center"><div class="col fix" style="width: 300px; gap: ${some ? 13 : 16}px; align-items: flex-start">${title("FTP", 26)}${num}${note || `<div style="font-size: 19px; line-height: 1.4">${q.sub}${q.used && "<br>" + q.used}</div>`}${go}${soon ? `<div style="font-size: 19px; line-height: 1.4">Forecast in 6 weeks:<br><b style="font-weight: 600">${soon}</b></div>` : ""}</div>${body}</div>`;
  }

  function progress(v, p) {
    var c = v.chart, ranges = `<div role="group" aria-label="Period" class="row${p ? " fill" : ""}" style="gap: ${p ? 5 : 6}px">` + each(v.ranges, function (t, i) { return btn("range:" + i, t, p ? 14 : 19, p ? 44 : 50, p ? 4 : 16, pressed(i === v.range) + (p ? ' class="wide"' : "")); }) + `</div>`;
    var lists = choose("cat", "Which trainings", v.cats, v.cat, p, p ? 172 : 180) + (v.targets.length ? choose("cat", v.cat === "time" ? "Which time" : "Which distance", v.targets, v.target, p, p ? 150 : 170) : "");
    var vs = p ? 29 : 46, ls = p ? 14 : 18;
    var kpis = each(v.kpis, function (k) {
      return `<button type="button" class="kpi" data-do="kpi:${k.key}" ${pressed(k.key === v.kpi)} style="padding: 0 ${p ? 12 : 18}px; gap: ${p ? 5 : 7}px"><span style="font-size: ${ls}px; color: var(--muted)">${k.name}</span><span class="num" style="font-size: ${vs}px">${k.value}<i style="font-size: ${Math.round(vs * 0.45)}px; margin-left: 6px">${k.unit}</i></span><span class="soft" style="font-size: ${p ? 14 : 17}px">${k.sub}</span></button>`;
    });
    var g = p ? { w: v.W - 40, h: 172, l: 46, r: 6, t: 34, b: 146, f: 13, dot: 4.5 } : { w: v.W - 324 - 2 * v.side, h: 340, l: 76, r: 8, t: 44, b: 304, f: 17, dot: 6 };
    if (p && v.vo) { g.h -= 24; g.b -= 24; }      // room for the source below it
    var size = Math.round((p ? 60 : v.vo ? 104 : 116) * Math.min(1, 5.6 / Math.max(1, v.value.length)));
    var graph = c ? progressChart(c, g) : `<div class="soft" style="width: ${g.w}px; height: ${g.h}px; display: grid; place-items: center; font-size: ${p ? 16 : 22}px; text-align: center">${v.empty}</div>`;
    var unit = `<span style="color: var(--band-muted)">${v.under}</span>`;
    var a = v.average, average = !a ? "" : p ?
      `<div class="col" style="gap: 4px"><span style="font-size: 14px; color: var(--band-muted)">${a.name}</span><span class="num" style="font-size: 30px">${a.value}<i style="font-size: 15px; margin-left: 4px">${a.unit}</i></span></div>` :
      `<div class="row" style="gap: 12px; align-items: baseline"><span class="num" style="font-size: 42px">${a.value}<i style="font-size: 20px; margin-left: 5px">${a.unit}</i></span><span style="font-size: 19px; color: var(--band-muted)">${a.name}</span></div>`;
    if (p) return `<div class="row fix" style="padding: 8px 20px 8px; gap: 8px">${lists}</div><div class="row fix" style="padding: 0 20px 12px">${ranges}</div>` +
      (v.ftp ? ftpBand(v, p, g) : `<div class="band col fix" style="padding: 12px 20px 10px; gap: 8px">${title(v.name, 18)}<div class="row" style="height: 54px; gap: 16px"><div class="num" style="font-size: ${size}px">${v.value}<i style="font-size: 24px; margin-left: 5px">${v.unit}</i></div>${average}</div><div style="font-size: 15px; line-height: 1.3">${v.under ? unit + ", " : ""}${v.sub}</div>${graph}${v.vo ? voSource(v.vo.sex, 13) : ""}</div>`) +
      `<div class="fill" style="padding: 12px 20px 16px; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); grid-template-rows: repeat(5, minmax(0, 1fr)); gap: 8px">${kpis}</div>`;
    return `<div class="spread fix" style="height: 76px; padding: 0 ${v.side}px; gap: 24px; align-items: center"><div class="row" style="gap: 8px">${lists}</div>${ranges}</div>` +
      (v.ftp ? ftpBand(v, p, g) : `<div class="band spread fix" style="height: 376px; padding: 0 ${v.side}px; align-items: center"><div class="col fix" style="width: 300px; gap: ${v.vo ? 11 : 18}px">${title(v.name, 26)}<div class="num" style="font-size: ${size}px; margin-left: -3px">${v.value}<i style="font-size: 32px; margin-left: 8px">${v.unit}</i></div>${v.under ? `<div style="font-size: 19px">${unit}</div>` : ""}${average}<div style="font-size: 22px; line-height: 1.35">${v.sub}</div><div style="font-size: 17px; color: var(--band-muted)">${v.vo ? voSource(v.vo.sex, 16) : v.note}</div></div>${graph}</div>`) +
      `<div class="fill" style="padding: 18px ${v.side}px 22px; display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); grid-template-rows: repeat(2, minmax(0, 1fr)); gap: 12px">${kpis}</div>`;
  }

  // The end of a row: two ribbons in the chosen colour, between them what to do now, on the page's own
  // day or night ground
  function message(v, p) {
    var done = v.watch && v.metres >= 100, line = 'fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"';
    var tick = `<span class="tick"><svg viewBox="0 0 24 24" stroke-width="2.6" ${line}><path d="M5 12.5l4.6 4.6L19 7.5"/></svg></span>`;
    var watch = `<div class="watch"><i></i><svg viewBox="0 0 48 64" stroke-width="3" ${line}><path d="M15 15l2-12h14l2 12M15 49l2 12h14l2-12"/><circle cx="24" cy="32" r="19"/><rect x="18" y="26" width="12" height="12" rx="2" fill="currentColor" stroke="none"/></svg></div>`;
    var top = done ? tick + `<b>Well done! ${metres(v.metres)}${v.time ? " in " + clock(v.time) : ""}</b>` : v.watch ? `<b>${esc(v.text)}</b>` : "";
    var low = done ? `<b>Set the distance to ${metres(v.metres)} in Garmin Connect</b><span>${esc(v.text)}</span>` : v.watch ? "<b>Garmin watches ignore the ANT+ stop signal</b>" : "";
    return `<div class="endpage${p ? " small" : ""}"><div class="ribbon top">${top}</div><div class="mid">` +
      (v.watch ? watch + '<div role="alert" class="say">Stop your watch now</div>' : `<div class="plain">${esc(v.text)}</div>`) +
      (v.button ? btn("done", "Back to the training setup", p ? 18 : 24, p ? 56 : 72, 32, 'class="go"') : "") + `</div><div class="ribbon low">${low}</div></div>`;
  }

  root.RowingViews = { esc: esc, setup: setup, rowing: rowing, summary: summary, trainerPage: trainerPage, trainerKeys: trainerKeys, progress: progress, message: message };
})(window);
