// PiRowFlo web interface. Plain JavaScript, no framework: polls /api/status once a second.
(function () {
  "use strict";

  var $ = function (id) { return document.getElementById(id); };
  function ic(name) { return '<svg class="ic" aria-hidden="true"><use href="icons.svg#i-' + name + '"/></svg>'; }
  function setLabel(el, icon, text) {  // button with an icon; only touched when it changes
    var html = ic(icon) + text;
    if (el.innerHTML !== html) el.innerHTML = html;
  }
  var LABELS = { s4: "S4 Monitor", sr: "SmartRow", ftms: "FTMS rower", ble: "Bluetooth", ant: "ANT+" };
  var ACTIVE = ["RUNNING", "STARTING", "STOPPING", "BACKOFF"];

  var saved = {};
  try { saved = JSON.parse(localStorage.getItem("pirowflo-choice") || "{}"); } catch (e) { /* private mode */ }
  var choice = { input: saved.input || "s4", outputs: saved.outputs || ["ble"] };
  var last = null;      // last /api/status answer
  var busy = false;     // a start/stop request is on its way
  var lastLogAt = 0;
  var lastState = null, lastScanState = "";

  var choiceSentAt = 0; // the screen's choice (from the Pi) wins, except right after a click here

  function save() {
    try { localStorage.setItem("pirowflo-choice", JSON.stringify(choice)); } catch (e) { /* ignore */ }
    // share it with the OLED screen (a choice without an output is only kept here)
    if (choice.outputs.length) {
      choiceSentAt = Date.now();
      api("POST", "/api/choice", { input: choice.input, outputs: choice.outputs }).catch(function () { /* no screen */ });
    }
  }

  function api(method, path, body) {
    var opts = { method: method, headers: {} };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    return fetch(path, opts).then(function (r) {
      return r.json().then(function (data) {
        if (!r.ok) throw new Error(data.error || ("HTTP " + r.status));
        return data;
      });
    });
  }

  function showError(msg) {
    var el = $("error");
    el.textContent = msg || "";
    el.hidden = !msg;
  }

  // --- formatting ---
  function clock(s) {
    s = Math.max(0, Math.round(s));
    var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    var mm = h ? String(m).padStart(2, "0") : String(m);
    return (h ? h + ":" : "") + mm + ":" + String(sec).padStart(2, "0");
  }
  function duration(s) {
    if (s == null) return "";
    var d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
    return "Up " + (d ? d + " d " : "") + (d || h ? h + " h " : "") + m + " min";
  }
  function thousands(n) { return String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, "."); }  // 1.145.969 m: dots read easier
  function setText(id, text) { var el = $(id); if (el.textContent !== text) el.textContent = text; }
  // a short pop-up at the bottom of the page that goes away by itself (confirmations)
  var toastTimer = null;
  function toast(text, ms) {
    var el = $("toast");
    el.textContent = text;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove("show"); }, ms || 4000);
  }

  var END_REASONS = { end: "Save session", stop: "Stop connection", idle: "5 min without rowing", reset: "monitor reset" };
  function workoutHint(wk) {  // "Session saved" itself comes as a pop-up (see savedToast)
    return wk && wk.state === "ended" ? " Row to start a new session." : "";
  }
  // Pop-up once per saved session: when the workout ends while PiRowFlo runs, or a new training
  // turns up after PiRowFlo stopped (Stop connection saves it too)
  var lastEnd = null, expectSave = 0, toastedId = null, markSaved = false;
  function savedToast(reason, t) {
    toast("Session saved" + (t ? ": " + thousands(t.distance_m) + " m" : "") + (reason ? " (" + (END_REASONS[reason] || reason) + ")" : "") +
      ". See Trainings. Pause and save your watch yourself.", 7000);
  }

  // --- rendering ---
  function render() {
    var st = last;
    var prog = st ? st.program : { state: "CONNECTING" };
    var running = ACTIVE.indexOf(prog.state) >= 0;
    var shown = running && prog.input ? { input: prog.input, outputs: prog.outputs } : choice;

    document.querySelectorAll("[data-input]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.input === shown.input));
      b.disabled = running || busy;
    });
    document.querySelectorAll("[data-output]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(shown.outputs.indexOf(b.dataset.output) >= 0));
      b.disabled = running || busy;
    });

    // status badge
    var cls = "", text = "Stopped";
    switch (prog.state) {
      case "CONNECTING": text = "Connecting…"; break;
      case "RUNNING": cls = "ok"; text = "Running"; break;
      case "STARTING": cls = "warn"; text = "Starting…"; break;
      case "STOPPING": cls = "warn"; text = "Stopping…"; break;
      case "BACKOFF": cls = "bad"; text = "Restarting after an error"; break;
      case "FATAL": case "EXITED": cls = "bad"; text = "Stopped with an error, see the log"; break;
      case "NO SUPERVISOR": cls = "bad"; text = "PiRowFlo service not reachable"; break;
    }
    $("status").className = "status " + cls;
    setText("status-text", text);

    // run button
    var run = $("run"), hint = "";
    var noOutput = choice.outputs.length === 0;
    if (running) {
      setLabel(run, "square", "Stop connection");
      run.className = "btn-run stop";
      run.disabled = busy || prog.state === "STOPPING";
      var since = prog.since ? new Date(prog.since * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
      hint = (prog.input ? LABELS[prog.input] + " → " + prog.outputs.map(function (o) { return LABELS[o]; }).join(" + ") : prog.name) +
        (since ? " · since " + since : "") + ". Stop connection to change the rower or outputs.";
      hint += workoutHint(st && st.live && st.live.workout);
    } else {
      setLabel(run, "play", busy ? "Starting…" : "Start rowing");
      run.className = "btn-run";
      run.disabled = busy || noOutput || !st || !st.supervisor;
      hint = noOutput ? "Pick at least one output." : "Starts PiRowFlo for this rower and these outputs.";
    }
    setText("run-hint", hint);

    // Save session: ends the session on the Pi (FIT file) and tells FTMS apps; PiRowFlo keeps running
    var wk = running && st && st.live && st.live.workout;
    var end = $("end-workout");
    end.hidden = !(wk && wk.state === "active");
    end.disabled = busy || prog.state !== "RUNNING";

    if (!st) return;

    // header facts
    var sys = st.system;
    setText("f-host", sys.hostname + ".local");
    setText("s-host", sys.hostname + ".local" + (sys.ip ? " · " + sys.ip : " · no network"));
    setText("s-wifi", sys.wifi_dbm != null ? sys.wifi_dbm + " dBm" : "–");
    setText("s-temp", sys.cpu_temp_c != null ? Math.round(sys.cpu_temp_c) + " °C" : "–");
    setText("s-up", sys.uptime_s != null ? duration(sys.uptime_s).replace(/^Up /, "") : "–");
    setText("s-model", sys.model || "–");
    setText("s-os", sys.os || "–");
    setText("s-kernel", sys.kernel || "–");
    setText("f-version", sys.version || "–");

    // live values
    var live = running && st.live && st.live.values && Object.keys(st.live.values).length ? st.live.values : null;
    var dash = "–";
    setText("m-pace", live && live.pace_s > 0 ? clock(live.pace_s) : dash);
    setText("m-spm", live ? String(Math.round(live.spm)) : dash);
    // S4 only: drive time and recovery:drive ratio under the stroke rate
    setText("m-ratio", live && live.ratio > 0 ? "Drive " + live.drive_s.toFixed(1) + " s · 1 : " + live.ratio.toFixed(1) : "");
    setText("m-watts", live ? String(Math.round(live.watts)) : dash);
    setText("m-dist", live ? thousands(live.distance_m) : dash);
    // SmartRow only: work per stroke under the power, stroke length under the distance
    var work = [];
    if (live && live.work_j > 0) work.push("Work " + Math.round(live.work_j) + " J");
    if (live && live.force_n > 0) work.push("Peak " + Math.round(live.force_n) + " N");
    setText("m-work", work.join(" · "));
    setText("m-stroke", live && live.stroke_length_cm > 0 ? "Stroke length " + (live.stroke_length_cm / 100).toFixed(2) + " m" : "");
    setText("m-time", live ? clock(live.elapsed_s) : dash);
    setText("m-hr", live && live.heart_rate > 0 ? String(live.heart_rate) : dash);
    setText("live-note", live ? "updates every second" : (running ? "waiting for the rower…" : "start a session to see live data"));

    // connections
    setText("c-hr", live && live.heart_rate > 0 ? live.heart_rate + " bpm" : "No signal");
    renderConnections(running && st.live ? st.live.connections : null, live, running);
    var radios = sys.bluetooth_adapters || [];
    setText("c-bt", radios.length ? radios.map(function (r) { return r.usb ? "USB" : "built-in"; }).join(" + ") : "Not found");
    setText("c-ant", sys.ant_dongle ? "Found" : "Not found");
    renderDevices(st, running);
    renderDueNote(st);
    renderAthletes(st);
    renderAddons(st, running);
  }

  // "connections" in the live file (rower program): what the rower, Bluetooth and ANT+ are doing
  function renderConnections(c, live, running) {
    var dash = running ? "Waiting…" : "–";
    if (!c) {  // older rower program without connection data
      setText("c-rower", live ? "Receiving" : dash);
      setText("c-ble", dash); setText("c-antout", dash);
      return;
    }
    var i = c.input || {}, who = i.name || i.port || i.address || LABELS[i.kind] || "rower", t;
    switch (i.state) {
      case "searching": t = "Searching…"; break;
      case "connecting": t = "Connecting to " + who + "…"; break;
      case "connected": t = who + (i.data_age_s == null || i.data_age_s > 5 ? " · no data" : ""); break;
      case "lost": t = "Lost " + who + ", reconnecting…"; break;
      case "resting": t = "Resting, row to reconnect"; break;
      default: t = live ? "Receiving" : dash;
    }
    if (i.drops) t += " (" + i.drops + (i.drops === 1 ? " drop)" : " drops)");
    setText("c-rower", t);

    var b = c.ble || {};
    setText("c-ble", !b.enabled ? "Off" : (b.clients && b.clients.length ? b.clients.join(", ") : "Nothing connected"));

    var a = c.ant || {};
    var ant = { off: "Off", starting: "Starting…", error: "Error, see the log",
                broadcasting: a.watch_heard ? "Broadcasting · watch heard" : "Broadcasting" }[a.enabled ? a.state : "off"];
    setText("c-antout", ant || dash);
    // where the heart rate comes from: the rower's own or the ANT+ strap (Devices tab choice)
    var hr = c.hr || {}, srcName = { rower: "from the rower", ant: "ANT+ strap" }[hr.source];
    if (live && live.heart_rate > 0) setText("c-hr", live.heart_rate + " bpm" + (srcName ? " · " + srcName : ""));
    else if (hr.choice === "ant" && !a.enabled) setText("c-hr", "ANT+ strap chosen, but ANT+ is off");
    else setText("c-hr", a.enabled && a.hr_strap ? "Strap paired, no beat" : "No signal");
  }

  // --- Devices view ---
  var KIND = { ftms: "FTMS rower", sr: "SmartRow", hr: "ANT+ heart rate", s4: "WaterRower S4 (USB)", led: "LED controller" };
  var MODE = { auto: "Auto", fav: "Favourites", manual: "Manual", pinned: "Fixed in the settings" };
  var devError = "";

  function esc(t) {
    return String(t == null ? "" : t).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function setHtml(id, html) { var el = $(id); if (el.innerHTML !== html) el.innerHTML = html; }
  function bars(rssi) {
    // -50 dBm or better: 4 bars, -90 or worse: 1
    var n = rssi == null ? 0 : Math.max(1, Math.min(4, Math.round((rssi + 100) / 12.5)));
    var h = [5, 8, 11, 14], out = '<span class="bars" aria-label="Signal ' + n + ' of 4">';
    for (var i = 0; i < 4; i++) out += '<i class="' + (i < n ? "on" : "") + '" style="height:' + h[i] + 'px"></i>';
    return out + "</span>";
  }
  function savedById(store, id) {
    for (var i = 0; i < store.saved.length; i++) if (store.saved[i].id === id) return store.saved[i];
    return null;
  }
  function devRow(o) {  // o: name, tag, detail, rssi, dbm, button (html), hi
    return '<li class="' + (o.hi ? "hi" : "") + '"><div class="grow"><div class="name">' + esc(o.name) +
      (o.tag ? ' <span class="tag ' + o.tag + '">' + { inuse: "In use", saved: "Saved", "new": "New" }[o.tag] + "</span>" : "") +
      '</div><div class="detail">' + esc(o.detail) + "</div></div>" +
      (o.dbm !== undefined ? bars(o.rssi) + '<span class="dbm">' + esc(o.dbm) + "</span>" : "") +
      (o.button || "") + "</li>";
  }
  function saveButton(kind, attrs) {
    var a = 'data-act="save" data-kind="' + kind + '"';
    for (var k in attrs) a += " data-" + k + '="' + esc(attrs[k]) + '"';
    return '<button type="button" class="btn-sm save" ' + a + ">" + ic("star") + "Save</button>";
  }

  function renderDevices(st, running) {
    var store = st.devices || { modes: { rower: "fav", hr: "fav", leds: "fav" }, saved: [] };
    var c = running && st.live ? st.live.connections : null;
    $("dev-note").hidden = !running;
    document.querySelectorAll("[data-mode]").forEach(function (g) {
      g.querySelectorAll("button").forEach(function (b) {
        b.setAttribute("aria-pressed", String(store.modes[g.dataset.mode] === b.dataset.m));
      });
    });

    // rower
    var input = c && c.input ? c.input : {};
    var bt = input.kind === "sr" || input.kind === "ftms";
    var using;
    if (!c) using = "Not running. " + MODE[store.modes.rower] + " is used at the next start.";
    else if (input.kind === "s4") using = "S4 Monitor over USB" + (input.port ? " (" + input.port + ")" : "") + ": no choice needed.";
    else {
      var rm = c.rower_mode || {}, mode = MODE[rm.mode] || MODE[store.modes.rower];
      var who = input.address ? (nickFor(store, input.address, input.name) || input.name || input.address) : null;
      if (input.state === "connected" || input.state === "connecting") using = mode + " · using <b>" + esc(who) + "</b>";
      else if (rm.wanted && rm.wanted.length) using = mode + " · looking for <b>" + esc(rm.wanted.join(", ")) + "</b>…";
      else using = mode + " · searching…";
    }
    if (c && input.kind !== "s4" && c.rower_mode && MODE[c.rower_mode.mode] && c.rower_mode.mode !== "pinned" &&
        c.rower_mode.mode !== store.modes.rower) using += " · " + MODE[store.modes.rower] + " from the next start";
    setHtml("rower-using", using);

    var scan = st.scan || { bt: { state: "idle" }, ant: { state: "idle" } };
    scan.led = scan.led || { state: "idle" };
    var anyScan = scan.bt.state === "running" || scan.ant.state === "running" || scan.led.state === "running";
    var rows = [];
    function rowerRow(d) {
      var saved = savedRower(store, d.kind, d.address, d.name);
      var inuse = input.state === "connected" && input.kind === d.kind &&
        ((input.address && input.address.toUpperCase() === d.address) || (d.changing && input.name === d.name));
      return devRow({
        name: saved ? saved.nick : d.name, hi: inuse,
        tag: inuse ? "inuse" : (saved ? "saved" : "new"),
        detail: KIND[d.kind] + " · " + (saved && saved.nick !== d.name ? d.name + " · " : "") +
          (d.changing ? "address changes, saved by name" : d.address),
        rssi: d.rssi, dbm: d.rssi != null ? d.rssi + " dBm" : "",
        button: saved ? "" : saveButton(d.kind, { address: d.address, name: d.name, changing: d.changing ? "true" : "false" })
      });
    }
    var bs = $("scan-bt");
    bs.disabled = running || anyScan;
    setLabel(bs, "radar", scan.bt.state === "running" ? "Scanning…" : (scan.bt.state === "idle" ? "Scan" : "Scan again"));
    if (running) {
      setText("rower-listtitle", "Found this session");
      rows = (c && c.seen || []).map(rowerRow);
      if (!rows.length) rows.push('<li class="empty">' + (c && bt ? "Searching… rowers show up here as they are found." : "No Bluetooth rower in this session.") + "</li>");
    } else {
      setText("rower-listtitle", scan.bt.time ? "Nearby · scanned " + new Date(scan.bt.time * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "Nearby");
      rows = (scan.bt.found || []).map(rowerRow);
      var msg = { idle: "Press Scan to look for SmartRow pulleys and FTMS rowers nearby. Wake the rower first (pull the handle).",
                  running: "Scanning for 30 s… wake the rower now if it sleeps.",
                  error: "Scan failed: " + esc(scan.bt.error),
                  done: "Nothing found. Wake the rower (pull the handle, or open the app that rebroadcasts) and scan again." }[scan.bt.state];
      if (!rows.length || scan.bt.state === "error") rows.unshift('<li class="empty">' + msg + "</li>");
    }
    // the S4 is plugged in, not scanned: shown whenever the Pi sees it on USB, running or not
    var s4 = st.system && (st.system.s4 || (st.system.s4_usb ? { port: st.system.s4_usb } : null));
    var s4saved = s4 ? savedById(store, "s4-" + String(s4.serial || "USB").toLowerCase()) : null;
    if (s4) rows.unshift(devRow({ name: s4saved ? s4saved.nick : "S4 Monitor", hi: input.kind === "s4" && input.state === "connected",
      tag: input.kind === "s4" ? "inuse" : (s4saved ? "saved" : ""),
      button: s4saved ? "" : saveButton("s4", { address: s4.serial || "USB", name: "S4 Monitor" }),
      detail: "WaterRower over USB · " + s4.port + (s4.product ? " · " + s4.product : "") + (s4.usb_id ? " · " + s4.usb_id : "") }));
    setHtml("rower-list", rows.join(""));

    // heart rate
    var a = c && c.ant ? c.ant : null, hrRows = [];
    var bpm = st.live && st.live.values ? st.live.values.heart_rate : 0;
    if (!a || !a.enabled) using = c ? "ANT+ is off in this session." : "Not running. " + MODE[store.modes.hr] + " is used at the next start.";
    else {
      var hm = MODE[a.hr_mode] || MODE[store.modes.hr];
      if (a.hr_number) {
        var nick = nickForHr(store, a.hr_number);
        using = hm + " · using <b>" + esc(nick || "strap #" + a.hr_number) + "</b>" + (bpm > 0 ? " · " + bpm + " bpm" : "");
      } else if (a.hr_strap) using = hm + " · strap paired, reading its number…";
      else using = hm + " · " + (a.hr_wanted ? "looking for <b>" + esc(a.hr_wanted) + "</b>…" : "listening for a strap…");
    }
    if (a && a.enabled && a.hr_mode && a.hr_mode !== "pinned" && a.hr_mode !== store.modes.hr)
      using += " · " + MODE[store.modes.hr] + " from the next start";
    setHtml("hr-using", using);
    function hrRow(number, maker, bpmNow, rssi, inuse) {
      var sv = savedById(store, "hr-" + number);
      var label = (maker ? maker + " " : "") + "HR strap #" + number;
      return devRow({
        name: sv ? sv.nick : label, hi: inuse, tag: inuse ? "inuse" : (sv ? "saved" : "new"),
        detail: "ANT+ heart rate · #" + number + (bpmNow > 0 ? " · " + bpmNow + " bpm" : ""),
        rssi: rssi, dbm: rssi != null ? rssi + " dBm" : undefined,
        button: sv ? "" : saveButton("hr", { ant_number: number, name: label })
      });
    }
    var as = $("scan-ant");
    as.disabled = running || anyScan || !(st.system && st.system.ant_dongle);
    setLabel(as, "radar", scan.ant.state === "running" ? "Scanning…" : (scan.ant.state === "idle" ? "Scan" : "Scan again"));
    if (running) {
      setText("hr-listtitle", "Paired strap");
      if (a && a.hr_number) hrRows.push(hrRow(a.hr_number, a.hr_maker, bpm, null, a.hr_strap));
      else hrRows.push('<li class="empty">' + (a && a.enabled ? "No strap paired yet. Put the strap on, it pairs within a few seconds."
        : "ANT+ is off in this session.") + "</li>");
    } else {
      setText("hr-listtitle", scan.ant.time ? "Nearby · scanned " + new Date(scan.ant.time * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "Nearby");
      (scan.ant.found || []).forEach(function (d) { hrRows.push(hrRow(d.ant_number, d.maker, d.bpm, d.rssi, false)); });
      var hmsg = { idle: st.system && st.system.ant_dongle ? "Press Scan to list the heart rate straps in range. Wear the strap (or wet it) so it sends."
                         : "No ANT+ USB stick found.",
                   running: "Listening for 30 s…",
                   error: "Scan failed: " + esc(scan.ant.error),
                   done: "No strap heard. Put the strap on (wet the contacts) and scan again." }[scan.ant.state];
      if (!hrRows.length || scan.ant.state === "error") hrRows.unshift('<li class="empty">' + hmsg + "</li>");
    }
    setHtml("hr-list", hrRows.join(""));
    document.querySelectorAll("#hr-source button").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.v === (store.hr_source || "auto")));
    });

    renderLedDevice(st, store, scan, running, anyScan);

    // saved devices
    var defaults = 0, saved = store.saved.map(function (d) {
      if (d.default) defaults++;
      var detail = KIND[d.kind] + " · " + (d.kind === "hr" ? "#" + d.ant_number : d.match === "name" ? "found by name" : d.address) +
        (d.nick !== d.name ? " · " + d.name : "");
      return '<li><div class="grow"><div class="name">' + esc(d.nick) + (d.default ? ' <span class="star" title="Default">★</span>' : "") +
        '</div><div class="detail">' + esc(detail) + '</div></div><div class="actions">' +
        '<button type="button" class="btn-sm" data-act="rename" data-id="' + esc(d.id) + '">' + ic("pencil") + 'Rename</button>' +
        (d.default ? "" : '<button type="button" class="btn-sm" data-act="default" data-id="' + esc(d.id) + '">' + ic("star") + 'Default</button>') +
        '<button type="button" class="btn-sm danger" data-act="remove" data-id="' + esc(d.id) + '">' + ic("trash-2") + 'Remove</button></div></li>';
    });
    setHtml("saved-list", saved.join("") || '<li class="empty">Nothing saved yet. Save a rower or strap from the lists above while a session runs.</li>');
    $("forget-all").hidden = !store.saved.length;
    var de = $("dev-error"); de.textContent = devError; de.hidden = !devError;
  }
  // LED controller (LED add-on): like the rower, only shown with the add-on on
  function renderLedDevice(st, store, scan, running, anyScan) {
    var on = !!(st.addons && st.addons.leds && st.addons.leds.enabled);
    $("led-card").hidden = !on;
    $("view-devices").classList.toggle("withleds", on);
    if (!on) return;
    var l = running && st.live && st.live.leds ? st.live.leds : null;
    var mode = MODE[l && l.mode] || MODE[store.modes.leds || "fav"], using;
    if (!running) using = "Not running. " + MODE[store.modes.leds || "fav"] + " is used at the next start.";
    else if (!l || l.state === "off") using = "The LED add-on starts with the next session.";
    else if (l.state === "connected" || l.state === "connecting") {
      using = mode + " · using <b>" + esc(nickFor(store, l.address, l.name) || l.name || l.address) + "</b>";
    } else if (l.wanted && l.wanted.length) using = mode + " · looking for <b>" + esc(l.wanted.join(", ")) + "</b>…";
    else using = mode + " · searching…";
    if (l && l.mode && l.mode !== "pinned" && MODE[l.mode] && l.mode !== store.modes.leds)
      using += " · " + MODE[store.modes.leds] + " from the next start";
    setHtml("led-using", using);

    function ledRow(d, inuse) {
      var saved = savedRower(store, "led", d.address, null);
      return devRow({
        name: saved ? saved.nick : d.name, hi: inuse, tag: inuse ? "inuse" : (saved ? "saved" : "new"),
        detail: "LED controller · " + (saved && saved.nick !== d.name ? d.name + " · " : "") + d.address +
          (d.radios ? " · " + Object.keys(d.radios).sort(function (x, y) { return d.radios[y] - d.radios[x]; })
            .map(function (r) { return r + " " + d.radios[r] + " dBm"; }).join(", ") : ""),
        rssi: d.rssi, dbm: d.rssi != null ? d.rssi + " dBm" : undefined,
        button: saved ? "" : saveButton("led", { address: d.address, name: d.name, changing: "false" })
      });
    }
    var b = $("scan-led"), rows = [];
    b.disabled = running || anyScan;
    setLabel(b, "radar", scan.led.state === "running" ? "Scanning…" : (scan.led.state === "idle" ? "Scan" : "Scan again"));
    if (running) {
      setText("led-listtitle", "This session");
      if (l && l.address) rows.push(ledRow({ name: l.name || "LED controller", address: l.address }, l.state === "connected"));
      else rows.push('<li class="empty">' + (l && l.state !== "off" ? "Searching… the controller shows up here once it is found." : "The LED add-on is not running in this session.") + "</li>");
    } else {
      setText("led-listtitle", scan.led.time ? "Nearby · scanned " + new Date(scan.led.time * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "Nearby");
      rows = (scan.led.found || []).map(function (d) { return ledRow(d, false); });
      var msg = { idle: "Press Scan to look for LED controllers nearby. Power the controller first.",
                  running: "Scanning for 30 s…",
                  error: "Scan failed: " + esc(scan.led.error),
                  done: "No LED controller heard. Is it powered and not connected to a phone or another program?" }[scan.led.state];
      if (!rows.length || scan.led.state === "error") rows.unshift('<li class="empty">' + msg + "</li>");
    }
    setHtml("led-list", rows.join(""));
  }

  // a saved rower: same address, or same name when it is saved by name (its address changes)
  function savedRower(store, kind, address, name) {
    for (var i = 0; i < store.saved.length; i++) {
      var d = store.saved[i];
      if (kind && d.kind !== kind) continue;
      if (d.address && address && d.address.toUpperCase() === String(address).toUpperCase()) return d;
      if (d.match === "name" && name && d.name === name) return d;
    }
    return null;
  }
  function nickFor(store, address, name) {
    var d = savedRower(store, null, address, name);
    return d ? d.nick : null;
  }
  function nickForHr(store, number) {
    var d = savedById(store, "hr-" + number);
    return d ? d.nick : null;
  }

  function devAction(action, body) {
    devError = "";
    return api("POST", "/api/devices/" + action, body || {}).then(function (data) {
      if (last) last.devices = data.devices;
    }).catch(function (e) { devError = e.message; }).then(render);
  }

  function showView() {
    var view = { "#devices": "devices", "#trainings": "trainings", "#maintenance": "maintenance", "#leds": "leds", "#system": "system",
                 "#settings": "system" }[location.hash] || "session";
    ["session", "devices", "trainings", "maintenance", "leds", "system"].forEach(function (v) { $("view-" + v).hidden = view !== v; });
    if (view === "trainings" || view === "system") loadTrainings();
    if (view === "maintenance") loadMaint();
    document.querySelectorAll(".tabs a").forEach(function (a) {
      if (a.dataset.view === view) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    });
  }

  // --- data ---
  function poll() {
    api("GET", "/api/status").then(function (data) {
      last = data;
      // follow a choice made on the OLED screen (or on another phone)
      if (data.choice && Date.now() - choiceSentAt > 3000 && choice.outputs.length &&
          (data.choice.input !== choice.input || data.choice.outputs.slice().sort().join() !== choice.outputs.slice().sort().join())) {
        choice = { input: data.choice.input, outputs: data.choice.outputs.slice() };
        try { localStorage.setItem("pirowflo-choice", JSON.stringify(choice)); } catch (e) { /* ignore */ }
      }
      var state = data.program.state;
      var wk = data.live && data.live.workout;
      var endKey = wk && wk.state === "ended" ? wk.since + wk.reason : null;
      if (endKey && lastEnd !== null && endKey !== lastEnd) { lastEnd = endKey; savedToast(wk.reason); markSaved = true; setTimeout(loadTrainings, 3000); }
      if (lastEnd === null || endKey) lastEnd = endKey || "";
      // refresh the log when the program changes state, and every 10 s while it runs
      var now = Date.now();
      // and when a scan ends: its lines show up in the log while PiRowFlo is stopped
      var scanState = data.scan ? data.scan.bt.state + data.scan.ant.state : "";
      if (state !== lastState || scanState !== lastScanState ||
          (ACTIVE.indexOf(state) >= 0 && now - lastLogAt > 10000)) loadLog();
      // a session is saved when PiRowFlo stops: refresh the trainings list a moment later
      if (lastState && ACTIVE.indexOf(lastState) >= 0 && ACTIVE.indexOf(state) < 0) expectSave = Date.now();
      if (lastState && ACTIVE.indexOf(lastState) >= 0 && ACTIVE.indexOf(state) < 0) setTimeout(function () { loadTrainings(); if (location.hash === "#maintenance") loadMaint(); }, 3000);
      lastState = state;
      lastScanState = scanState;
    }).catch(function () {
      last = last ? Object.assign({}, last, { supervisor: false, program: { state: "NO SUPERVISOR", outputs: [] } }) : null;
    }).then(function () {
      render();
      setTimeout(poll, document.hidden ? 5000 : 1000);
    });
  }

  function loadLog() {
    lastLogAt = Date.now();
    api("GET", "/api/log").then(function (data) {
      var el = $("log");
      var atBottom = el.scrollTop + el.clientHeight >= el.scrollHeight - 8;
      // "2026-12-12 15:02:11,101 - adapters.ble - INFO - msg" -> "15:02:11 adapters.ble INFO msg"
      var text = (data.text || "").replace(/^\d{4}-\d\d-\d\d (\d\d:\d\d:\d\d),\d+ - /gm, "$1 ").replace(/ - (\w+) - /g, " $1 ");
      // once PiRowFlo stops, the log of the run that just ended stays here
      if (text && data.last) text = "(last run" + (data.program ? ": " + data.program.replace(/^pirowflo_/, "") : "") + ")\n" + text;
      el.textContent = text || (data.program ? "No output yet." : "No program has run yet.");
      if (atBottom) el.scrollTop = el.scrollHeight;
    }).catch(function () { /* the status poll shows connection problems */ });
  }

  function action(path, body) {
    busy = true; showError(""); render();
    return api("POST", path, body).catch(function (e) { showError(e.message); })
      .then(function () { busy = false; render(); });
  }

  // --- events ---
  document.querySelectorAll("[data-input]").forEach(function (b) {
    b.addEventListener("click", function () { choice.input = b.dataset.input; save(); render(); });
  });
  document.querySelectorAll("[data-output]").forEach(function (b) {
    b.addEventListener("click", function () {
      var o = b.dataset.output, i = choice.outputs.indexOf(o);
      if (i >= 0) choice.outputs.splice(i, 1); else choice.outputs.push(o);
      save(); render();
    });
  });
  $("run").addEventListener("click", function () {
    var running = last && ACTIVE.indexOf(last.program.state) >= 0;
    if (running) action("/api/stop", {});
    else action("/api/start", { input: choice.input, outputs: choice.outputs });
  });
  $("end-workout").addEventListener("click", function () {
    action("/api/end-workout", {}).then(function () { setTimeout(loadTrainings, 3000); });
  });
  $("log-refresh").addEventListener("click", loadLog);
  // Copy the log to paste it into a bug report. navigator.clipboard only works on https or
  // localhost; the Pi's page is plain http, so fall back to a hidden text field + execCommand.
  $("log-copy").addEventListener("click", function () {
    var text = $("log").textContent, b = $("log-copy");
    function done(ok) { b.textContent = ok ? "Copied" : "Copy failed"; setTimeout(function () { b.textContent = "Copy"; }, 2000); }
    function fallback() {
      var t = document.createElement("textarea");
      t.value = text; t.setAttribute("readonly", ""); t.style.position = "fixed"; t.style.opacity = "0";
      document.body.appendChild(t); t.select(); t.setSelectionRange(0, text.length);
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { /* old browser */ }
      document.body.removeChild(t);
      done(ok);
    }
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(function () { done(true); }, fallback);
    else fallback();
  });
  $("btn-update").addEventListener("click", function () {
    if (confirm("Update PiRowFlo from GitHub now? Stop rowing first; the update takes a few minutes.")) {
      action("/api/update", {}).then(function () { setTimeout(loadLog, 2000); });
    }
  });
  $("btn-shutdown").addEventListener("click", function () {
    if (confirm("Shut down the Raspberry Pi? Wait for the green light to stop before unplugging it.")) {
      action("/api/shutdown", {});
    }
  });
  document.querySelectorAll("#hr-source button").forEach(function (b) {
    b.addEventListener("click", function () { devAction("hr_source", { source: b.dataset.v }); });
  });
  document.querySelectorAll("[data-mode] button").forEach(function (b) {
    b.addEventListener("click", function () {
      devAction("mode", { which: b.parentNode.dataset.mode, mode: b.dataset.m });
    });
  });
  $("view-devices").addEventListener("click", function (e) {
    var b = e.target.closest("button[data-act]");
    if (!b) return;
    var act = b.dataset.act, store = last && last.devices, d = store && savedById(store, b.dataset.id);
    if (act === "save") {
      devAction("save", { kind: b.dataset.kind, address: b.dataset.address, ant_number: b.dataset.ant_number ? Number(b.dataset.ant_number) : undefined, name: b.dataset.name, changing: b.dataset.changing });
    } else if (act === "rename" && d) {
      var nick = prompt("Name for " + d.name, d.nick);
      if (nick !== null) devAction("rename", { id: d.id, nick: nick });
    } else if (act === "default" && d) {
      devAction("default", { id: d.id });
    } else if (act === "remove" && d) {
      var alone = !store.saved.some(function (o) { return o.kind === d.kind && o.id !== d.id; });
      var manual = store.modes[d.kind === "hr" ? "hr" : "rower"] === "manual";
      if (confirm("Remove " + d.nick + "?" + (manual && alone ? " Manual then has no device to wait for and takes the first one it finds." : ""))) {
        devAction("remove", { id: d.id });
      }
    }
  });
  document.querySelectorAll("[data-scan]").forEach(function (b) {
    b.addEventListener("click", function () {
      devError = "";
      api("POST", "/api/scan", { what: b.dataset.scan }).then(function (data) {
        if (last) last.scan = data.scan;
      }).catch(function (e) { devError = e.message; }).then(render);
    });
  });
  $("forget-all").addEventListener("click", function () {
    if (confirm("Forget all saved devices? PiRowFlo then takes the first rower and strap it finds.")) devAction("forget");
  });
  // --- Trainings view: sessions saved as FIT files on the Pi ---
  var RIC = { s4: "usb", sr: "disc-3", ftms: "bluetooth" };
  var RNAME = { s4: "S4", sr: "SmartRow", ftms: "FTMS" };
  var OUTNAME = { ble: "Bluetooth", ant: "ANT+" };
  var PAGE = 20;
  var trainings = [], tUsed = 0, tMaxBytes = 0, tShown = PAGE, tSel = null, tDetail = null, tLoading = false, tTotals = null;
  // filter: all, or one calendar week (Monday to Sunday) / month, offset 0 = the current one
  var tUnit = "all", tOffset = 0, tSort = "date";
  try { tUnit = localStorage.getItem("pirowflo-trainings-unit") || "all"; } catch (e) { /* private mode */ }

  function km(m) { return thousands(Math.round(m)) + " m"; }   // distances always in metres
  function hm(s) {  // 1 h 05 min / 25 min
    s = Math.round(s || 0);
    var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
    return h ? h + " h " + String(m).padStart(2, "0") + " min" : m + " min";
  }
  function sessionsText(n) { return n + (n === 1 ? " session" : " sessions"); }
  function sumOf(list) {
    return list.reduce(function (a, t) {
      a.n++; a.m += t.distance_m || 0; a.s += t.duration_s || 0; return a;
    }, { n: 0, m: 0, s: 0 });
  }
  function periodRange(unit, offset) {  // [start, end) in Unix seconds, local time
    var now = new Date(), a, b;
    if (unit === "week") {
      a = new Date(now.getFullYear(), now.getMonth(), now.getDate() - ((now.getDay() + 6) % 7) + 7 * offset);
      b = new Date(a.getFullYear(), a.getMonth(), a.getDate() + 7);
    } else {
      a = new Date(now.getFullYear(), now.getMonth() + offset, 1);
      b = new Date(a.getFullYear(), a.getMonth() + 1, 1);
    }
    return [a.getTime() / 1000, b.getTime() / 1000, a, b];
  }
  function rangeLabel(unit, r) {
    if (unit === "month") return r[2].toLocaleDateString([], { month: "long", year: "numeric" });
    var last = new Date(r[3].getTime() - 86400000);
    var sameMonth = r[2].getMonth() === last.getMonth();
    return r[2].toLocaleDateString([], sameMonth ? { day: "numeric" } : { day: "numeric", month: "short" }) + " – " +
      last.toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" });
  }
  var tAthlete = "";  // "" = all athletes
  function athleteOf(t) { return t.athlete ? t.athlete.id : "guest"; }
  function byAthlete() {
    return tAthlete ? trainings.filter(function (t) { return athleteOf(t) === tAthlete; }) : trainings;
  }
  function filtered() {
    var list = byAthlete();
    if (tUnit === "all") return list;
    var r = periodRange(tUnit, tOffset);
    return list.filter(function (t) { return t.start >= r[0] && t.start < r[1]; });
  }
  // sort: newest first (as saved), longest, fastest (lowest pace) or hardest (TSS); trainings
  // without that value go last, newest first among them
  var SORTS = {
    distance: function (t) { return t.distance_m > 0 ? -t.distance_m : null; },
    pace: function (t) { return t.pace_s > 0 ? t.pace_s : null; },
    tss: function (t) { return t.tss != null ? -t.tss : null; }
  };
  function sorted(list) {
    var key = SORTS[tSort];
    if (!key) return list;
    return list.map(function (t, i) { return [key(t), i, t]; }).sort(function (a, b) {
      if (a[0] === null || b[0] === null) return a[0] === b[0] ? a[1] - b[1] : (a[0] === null ? 1 : -1);
      return a[0] - b[0] || a[1] - b[1];
    }).map(function (x) { return x[2]; });
  }

  function renderStats() {
    var now = Date.now() / 1000;
    [[7, "ts-7"], [30, "ts-30"]].forEach(function (p) {
      var x = sumOf(byAthlete().filter(function (t) { return t.start >= now - p[0] * 86400; }));
      setText(p[1], km(x.m));
      setText(p[1] + "s", sessionsText(x.n) + " · " + hm(x.s));
    });
    var t = tTotals;
    if (t) {
      var mine = tAthlete ? (t.athletes || {})[tAthlete] : t;
      var who = tAthlete ? athleteName(tAthlete) + ", total" : "Total";
      if (mine) {
        setText("ts-all-t", who + " since " + new Date(mine.since * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }));
        setText("ts-all", km(mine.distance_m));
        setText("ts-alls", sessionsText(mine.sessions) + " · " + hm(mine.duration_s));
      } else {
        setText("ts-all-t", who); setText("ts-all", "0 m"); setText("ts-alls", sessionsText(0));
      }
      setText("odo-since", "Since " + new Date(t.since * 1000).toLocaleDateString([], { day: "numeric", month: "long", year: "numeric" }));
      setText("odo-sessions", String(t.sessions));
      setText("odo-dist", thousands(t.distance_m) + " m");
      setText("odo-time", hm(t.duration_s));
      setText("odo-strokes", thousands(t.strokes));
      setText("odo-kcal", thousands(t.kcal) + " kcal");
    }
  }

  function tenths(s) {  // pace: m:ss.t
    if (!(s > 0)) return "–";
    var m = Math.floor(s / 60), r = s - m * 60;
    return m + ":" + (r < 10 ? "0" : "") + r.toFixed(1);
  }
  function tDate(t, withYear) {
    var d = new Date(t * 1000);
    var o = { weekday: "short", day: "numeric", month: "short" };
    if (withYear || d.getFullYear() !== new Date().getFullYear()) o.year = "numeric";
    return d.toLocaleDateString([], o);
  }
  function tHour(t) { return new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); }
  function tError(msg) { var el = $("t-error"); el.textContent = msg || ""; el.hidden = !msg; }

  function mb(b) { return b >= 10e6 ? Math.round(b / 1e6) + " MB" : (b / 1e6).toFixed(1) + " MB"; }

  function loadTrainings() {
    if (tLoading) return;
    tLoading = true;
    api("GET", "/api/trainings").then(function (data) {
      trainings = data.trainings || [];
      var t0 = trainings[0];
      if (t0 && markSaved) toastedId = t0.id;        // its pop-up came when the session ended
      else if (t0 && expectSave && t0.id !== toastedId && (t0.start + t0.duration_s) * 1000 > expectSave - 120000) {
        toastedId = t0.id; savedToast("stop", t0);     // saved by Stop connection
      }
      markSaved = false; expectSave = 0;
      tUsed = data.used_bytes || 0;
      tMaxBytes = data.max_bytes || 0;
      tTotals = data.totals || null;
      tError("");
      if (tSel && !trainings.some(function (t) { return t.id === tSel; })) { tSel = null; tDetail = null; }
      if (!tSel && trainings.length) selectTraining(trainings[0].id);
    }).catch(function (e) { tError("Could not load the trainings: " + e.message); })
      .then(function () { tLoading = false; renderTrainings(); });
  }

  function renderTrainings() {
    athleteSelect();
    renderStats();
    document.querySelectorAll("#t-unit button").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.u === tUnit));
    });
    var list = filtered();
    $("t-period").hidden = tUnit === "all";
    if (tUnit !== "all") {
      var r = periodRange(tUnit, tOffset);
      setText("t-range", tOffset === 0 ? (tUnit === "week" ? "This week" : "This month") + " · " + rangeLabel(tUnit, r) : rangeLabel(tUnit, r));
      var oldest = trainings.length ? trainings[trainings.length - 1].start : Date.now() / 1000;
      $("t-prev").disabled = r[0] <= oldest;
      $("t-next").disabled = tOffset >= 0;
    }
    var sum = sumOf(list);
    setText("t-sum", list.length ? sessionsText(sum.n) + " · " + km(sum.m) + " · " + hm(sum.s) +
      (sum.m > 0 ? " · " + tenths(sum.s * 500 / sum.m) + " /500 m" : "") : "");
    // All athletes: show who rowed each session (only once athletes exist)
    var showWho = !tAthlete && athleteStore().athletes.length > 0;
    if ($("t-sort").value !== tSort) $("t-sort").value = tSort;
    document.querySelectorAll("#t-head .sortby").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.sort === tSort)); });
    var rows = sorted(list).slice(0, tShown).map(function (t) {
      var who = showWho ? (t.athlete ? t.athlete.name : "Guest") : "";
      var sum = (who ? who + " · " : "") + thousands(t.distance_m) + " m · " + clock(t.duration_s) + " · " + tenths(t.pace_s) + (t.avg_watts ? " · " + t.avg_watts + " W" : "") +
        (t.tss != null ? " · TSS " + Math.round(t.tss) : "");
      return '<li class="trow' + (t.id === tSel ? " sel" : "") + '" data-id="' + esc(t.id) + '">' +
        '<div class="c-date"><div class="day">' + esc(tDate(t.start)) + '</div><div class="hour">' + esc(tHour(t.start)) + "</div></div>" +
        '<div class="c-rower"><div class="rower">' + ic(RIC[t.interface] || "waves") + "<span>" + esc(RNAME[t.interface] || "Rower") + "</span></div>" +
        (who ? '<div class="who">' + ic("user") + "<span>" + esc(who) + "</span></div>" : "") + "</div>" +
        '<div class="c-time">' + clock(t.duration_s) + '</div><div class="c-dist">' + thousands(t.distance_m) + " m</div>" +
        '<div class="c-pace">' + tenths(t.pace_s) + '</div><div class="c-power">' + (t.avg_watts ? t.avg_watts + " W" : "–") +
          (t.tss != null ? '<small>TSS ' + Math.round(t.tss) + "</small>" : "") + "</div>" +
        '<div class="c-sum">' + esc(sum) + "</div>" +
        '<div class="acts"><a class="icon-btn" title="Download FIT" aria-label="Download FIT" href="/api/trainings/' + esc(t.id) + '.fit" download>' + ic("download") + "</a>" +
        '<button type="button" class="icon-btn danger" title="Delete" aria-label="Delete" data-del="' + esc(t.id) + '">' + ic("trash-2") + "</button></div></li>";
    });
    if (!rows.length && trainings.length) rows.push('<li class="empty">No training' + (tUnit === "all" ? " for this athlete" : " in this " + tUnit) + ".</li>");
    if (!rows.length) rows.push('<li class="empty">No trainings yet. Start a session and row: when you stop PiRowFlo (or rest for 5 minutes, or reset the monitor) the session is saved here as a FIT file.</li>');
    setHtml("t-list", rows.join(""));
    setText("t-count", trainings.length ? trainings.length + " saved · " + mb(tUsed) + " of " + mb(tMaxBytes) +
      " used · oldest removed automatically" : "");
    $("t-foot").hidden = list.length <= PAGE;
    setText("t-shown", "Showing " + Math.min(tShown, list.length) + " of " + list.length);
    $("t-more").hidden = tShown >= list.length;
    renderDetail();
  }

  function selectTraining(id) {
    tSel = id;
    api("GET", "/api/trainings/" + encodeURIComponent(id)).then(function (data) {
      if (tSel === id) { tDetail = data; renderTrainings(); }
    }).catch(function (e) { tError("Could not load the training: " + e.message); });
    renderTrainings();
  }

  function tile(icon, label, value, unit) {
    return '<div class="metric"><div class="label">' + ic(icon) + " " + label + '</div><div class="value">' + value +
      (unit ? "<i>" + unit + "</i>" : "") + "</div></div>";
  }

  function renderDetail() {
    var d = tDetail && tDetail.id === tSel ? tDetail : null;
    $("t-detail").hidden = !d;
    $("view-trainings").classList.toggle("single", !d);
    if (!d) return;
    setText("td-title", tDate(d.start) + " · " + tHour(d.start));
    var outs = (d.outputs || []).map(function (o) { return OUTNAME[o] || o; }).join(" + ");
    // each item (icon + text) stays on one line; only the " · " between items may wrap
    var items = [ic(RIC[d.interface] || "waves") + " " + esc(LABELS[d.interface] || "Rower")];
    if (outs) items.push(esc(outs));
    if (d.water_l) items.push(ic("droplet") + " " + d.water_l + " L water");
    if (d.athlete) items.push(ic("user") + " " + esc(d.athlete.name));
    setHtml("td-sub", items.map(function (x) { return '<span class="nw">' + x + "</span>"; }).join(" · "));
    renderLoad(d.load || {});
    var fit = $("td-fit");
    fit.href = "/api/trainings/" + encodeURIComponent(d.id) + ".fit";
    fit.setAttribute("download", "pirowflo-" + d.id + ".fit");
    $("td-delete").dataset.del = d.id;
    var dash = "–";
    setHtml("td-tiles", [
      tile("clock", "Time", clock(d.duration_s)),
      tile("ruler", "Distance", thousands(d.distance_m), "m"),
      tile("timer", "Pace", tenths(d.pace_s)),
      tile("zap", "Power", d.avg_watts || dash, d.avg_watts ? "W" : ""),
      tile("rotate-cw", "Stroke rate", d.avg_spm || dash, d.avg_spm ? "spm" : ""),
      tile("heart", "Heart rate", d.avg_hr || dash, d.avg_hr ? "bpm" : ""),
      tile("activity", "Strokes", d.strokes ? thousands(d.strokes) : dash),
      tile("flag", "Calories", d.kcal || dash, d.kcal ? "kcal" : "")
    ].join(""));
    var x = d.extras || {}, ex = [];
    if (x.stroke_length_cm) ex.push("Stroke length " + (x.stroke_length_cm / 100).toFixed(2) + " m");
    if (x.work_j) ex.push("Work " + x.work_j + " J per stroke");
    if (x.force_n) ex.push("Peak force " + x.force_n + " N");
    if (d.max_watts) ex.push("Max power " + d.max_watts + " W");
    if (d.max_hr) ex.push("Max heart rate " + d.max_hr + " bpm");
    setText("td-extras", ex.join(" · "));
    $("td-extras").hidden = !ex.length;

    var splits = d.splits || [];
    var paces = splits.filter(function (s) { return s.full && s.pace_s > 0; }).map(function (s) { return s.pace_s; });
    var best = paces.length ? Math.min.apply(null, paces) : 0, worst = paces.length ? Math.max.apply(null, paces) : 0;
    var html = '<div class="split shead"><div>Split</div><div>Pace<span class="long"> /500 m</span></div><div>Total</div><div>spm</div><div>W</div><div>bpm</div></div>';
    splits.forEach(function (s, i) {
      // bar: fastest split full and green, slowest a fifth and red (full 500 m splits only)
      var w = !(s.pace_s > 0) ? 0 : (worst > best ? 20 + 80 * (worst - s.pace_s) / (worst - best) : 100);
      w = Math.max(0, Math.min(100, w));
      html += '<div class="split"><div class="at">' + thousands(s.full ? (i + 1) * 500 : s.distance_m) + " m</div>" +
        '<div class="pace"><span>' + tenths(s.pace_s) + '</span><div class="bar"><i class="' +
        (s.full && paces.length > 1 && worst > best ? (s.pace_s === best ? "best" : s.pace_s === worst ? "worst" : "") : "") +
        '" style="width:' + w.toFixed(0) + '%"></i></div></div>' +
        "<div>" + clock(s.total_s) + "</div><div>" + (s.spm || dash) + "</div><div>" + (s.watts || dash) + "</div><div>" + (s.hr || dash) + "</div></div>";
    });
    setHtml("td-splits", html);
  }

  function zoneBars(z, label) {
    var total = z.time_s.reduce(function (a, b) { return a + b; }, 0) || 1;
    var start = label === "Z" && z.time_s.length === 6 ? 0 : 1;  // heart rate: zone 0 = below zone 1
    var rows = [];
    z.time_s.forEach(function (sec, i) {
      var n = i + start;
      if (n === 0 && !sec) return;
      // Garmin's zone colours: heart rate grey, blue, green, orange, red; power adds yellow and purple
      var cls = ' class="' + (label === "Z" ? "hz" : "pz") + n + '"';
      rows.push('<div class="zbar"><span class="zn">' + (n === 0 ? "< Z1" : "Z" + n) + '</span><div class="bar"><i' + cls + ' style="width:' +
        (100 * sec / total).toFixed(0) + '%"></i></div><span class="zt">' + clock(sec) + '</span><span class="zp">' +
        Math.round(100 * sec / total) + " %</span></div>");
    });
    return '<div class="zbars">' + rows.reverse().join("") + "</div>";  // highest zone first, as in Garmin Connect
  }
  function renderLoad(ld) {
    var el = $("td-load"), parts = [];
    if (ld.np) parts.push("<b>NP</b> " + ld.np + " W" + (ld.intensity ? " · <b>IF</b> " + ld.intensity.toFixed(2) : "") +
      (ld.tss != null ? " · <b>TSS</b> " + Math.round(ld.tss) : "") + " · FTP " + ld.ftp + " W");
    var cols = "";
    if (ld.hr_zones) cols += '<div><div class="listhead">' + "Heart rate zones</div>" + zoneBars(ld.hr_zones, "Z") + "</div>";
    if (ld.power_zones) cols += '<div><div class="listhead">' + "Power zones</div>" + zoneBars(ld.power_zones, "P") + "</div>";
    var html = (parts.length ? '<p class="small">' + parts.join("") + "</p>" : "") + (cols ? '<div class="loadgrid">' + cols + "</div>" : "");
    setHtml("td-load", html);
    el.hidden = !html;
  }

  function deleteTraining(id) {
    var t = trainings.filter(function (x) { return x.id === id; })[0];
    var what = t ? tDate(t.start, true) + " " + tHour(t.start) + " (" + thousands(t.distance_m) + " m)" : "this training";
    if (!confirm("Delete the training of " + what + "? Its FIT file is removed from the Pi.")) return;
    api("POST", "/api/trainings/delete", { id: id }).then(function () {
      if (tSel === id) { tSel = null; tDetail = null; }
      toast("Training deleted");
      loadTrainings();
    }).catch(function (e) { tError("Could not delete: " + e.message); });
  }

  $("view-trainings").addEventListener("click", function (e) {
    var del = e.target.closest("[data-del]");
    if (del) { e.preventDefault(); deleteTraining(del.dataset.del); return; }
    if (e.target.closest("a")) return;  // download
    var row = e.target.closest("li.trow");
    if (row) {
      selectTraining(row.dataset.id);
      if (window.matchMedia("(max-width: 1100px)").matches) $("t-detail").scrollIntoView({ behavior: "smooth", block: "start" });
    }
  });
  $("t-more").addEventListener("click", function () { tShown += PAGE; renderTrainings(); });
  document.querySelectorAll("#t-unit button").forEach(function (b) {
    b.addEventListener("click", function () {
      tUnit = b.dataset.u; tOffset = 0; tShown = PAGE;
      try { localStorage.setItem("pirowflo-trainings-unit", tUnit); } catch (e) { /* private mode */ }
      renderTrainings();
    });
  });
  function setSort(v) { tSort = SORTS[v] ? v : "date"; tShown = PAGE; renderTrainings(); }
  $("t-sort").addEventListener("change", function () { setSort(this.value); });
  $("t-head").addEventListener("click", function (e) {  // click a column title: sort by it, again: newest first
    var b = e.target.closest("[data-sort]");
    if (b) setSort(tSort === b.dataset.sort ? "date" : b.dataset.sort);
  });
  $("t-athlete").addEventListener("change", function () { tAthlete = this.value; tShown = PAGE; renderTrainings(); });
  $("t-prev").addEventListener("click", function () { tOffset--; tShown = PAGE; renderTrainings(); });
  $("t-next").addEventListener("click", function () { if (tOffset < 0) tOffset++; tShown = PAGE; renderTrainings(); });
  $("odo-reset").addEventListener("click", function () {
    if (!confirm("Reset the rowing totals to zero? The saved trainings and their FIT files stay.")) return;
    api("POST", "/api/trainings/reset-totals", {}).then(function (data) {
      tTotals = data.totals; renderStats(); toast("Totals reset");
    }).catch(function (e) { setText("odo-since", "Could not reset: " + e.message); });
  });

  // --- Maintenance (optional, off by default): checks, water, lifetime km, spare parts ---
  var maint = null;            // /api/maintenance
  var mSel = null;             // rower shown
  var mEdit = { checks: false, rower: false, water: false, start: false };
  var mLoading = false;
  var CHECK_IC = { chlorine: "pill", bolts: "wrench", seat: "circle", strap: "link", rail: "move-horizontal",
                   fan: "fan", chain: "link" };
  var TYPE_IC = { waterrower: "waves", water: "droplet", air: "fan", magnetic: "circle", other: "circle" };
  var TYPE_SUB = { waterrower: "Water, chlorine, level, parts drawings", water: "Water and level", air: "Fan cleaning, chain oiling",
                   magnetic: "Mechanical checks", other: "Mechanical checks" };

  function mError(msg) { var el = $("m-error"); el.textContent = msg || ""; el.hidden = !msg; }
  function dayText(t) { return t ? new Date(t * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) : "–"; }
  function shortDay(t) {
    var d = new Date(t * 1000), now = new Date();
    return d.toLocaleDateString([], d.getFullYear() === now.getFullYear() ? { day: "numeric", month: "short" } : { day: "numeric", month: "short", year: "numeric" });
  }
  function dateValue(t) {  // for <input type=date>
    var d = t ? new Date(t * 1000) : new Date();
    return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
  }
  function fromDate(v) { return v ? Math.round(new Date(v + "T12:00:00").getTime() / 1000) : null; }
  function kmText(m) { return thousands(Math.round(m)) + " m"; }
  function ruleText(c) {
    var p = [];
    if (c.km) p.push(thousands(c.km * 1000) + " m");
    if (c.months) p.push(c.months + (c.months === 1 ? " month" : " months"));
    return (p.length > 1 ? "" : "every ") + p.join(" or ");
  }
  var STATE_TEXT = { ok: "OK", soon: "Due soon", overdue: "Overdue", paused: "Paused" };

  function loadMaint() {
    if (mLoading) return;
    mLoading = true;
    api("GET", "/api/maintenance").then(function (data) { maint = data; mError(""); })
      .catch(function (e) { mError("Could not load maintenance: " + e.message); })
      .then(function () { mLoading = false; renderMaint(); });
  }
  function mAction(action, body) {
    body = body || {};
    if (mSel && body.rower === undefined) body.rower = mSel;
    return api("POST", "/api/maintenance/" + action, body).then(function (data) {
      maint = data.maintenance; mError("");
      if (last && last.maintenance) last.maintenance.enabled = maint.enabled;
      renderMaint(); render();
      return true;
    }).catch(function (e) { mError(e.message); toast("Could not save: " + e.message, 7000); return false; });
  }

  function curRower() {
    if (!maint || !maint.rowers.length) return null;
    var id = mSel || maint.current;
    var r = maint.rowers.filter(function (x) { return x.id === id; })[0] || maint.rowers[0];
    mSel = r.id;
    return r;
  }

  function renderMaint() {
    var on = !!(maint && maint.enabled);
    $("m-off").hidden = !maint || on;
    $("view-maintenance").classList.toggle("off", !on);
    if (!maint || !on) return;
    var r = curRower();
    // rower picker, only with more than one
    var chips = $("m-rowers");
    chips.hidden = maint.rowers.length < 2;
    setHtml("m-rowers", maint.rowers.map(function (x) {
      return '<button type="button" data-rower="' + esc(x.id) + '" aria-pressed="' + (x.id === mSel) + '">' + esc(x.name) + "</button>";
    }).join(""));
    if (!r) {
      setHtml("m-checks", '<p class="minfo">' + ic("info") + "<span>Row one session with PiRowFlo and your rower shows up here, with its kilometres.</span></p>");
      $("m-counts").innerHTML = ""; $("m-edit-checks").hidden = true; $("m-checks-hint").hidden = true;
      setHtml("m-rower", '<p class="muted small">No rower yet.</p>'); $("m-edit-rower").hidden = true;
      setHtml("m-odo", '<p class="muted small">Counting starts with your first session.</p>');
      $("m-water-card").hidden = true; $("m-parts-card").hidden = true;
      return;
    }
    $("m-edit-checks").hidden = !r.type; $("m-edit-rower").hidden = !r.type || mEdit.rower;
    setText("m-rower-title", r.name);
    $("m-checks-hint").hidden = !r.type;
    renderChecks(r); renderRower(r); renderOdo(r); renderWater(r); renderParts(r);
  }

  function renderChecks(r) {
    var counts = { overdue: 0, soon: 0 };
    if (!r.type) {
      setHtml("m-checks", '<p class="minfo">' + ic("info") + "<span>Pick your rower type in My rower: the checks depend on it.</span></p>");
      $("m-counts").innerHTML = "";
      return;
    }
    var inWater = r.type === "waterrower" || r.type === "water";  // chlorine is shown in the Water card, only its interval is set here
    var rows = r.checks.filter(function (c) { return mEdit.checks || (c.on && !(inWater && c.id === "chlorine")); }).map(function (c) {
      var icon = ic(CHECK_IC[c.id] || "wrench");
      if (mEdit.checks) {
        return '<div class="mcheck editing" data-check="' + c.id + '">' + icon + '<div class="body"><b>' + esc(c.label) + '</b>' +
          '<div class="nums"><span>every</span><input class="minput num" type="number" min="0" max="100000" step="1000" data-f="km" value="' + (c.km * 1000) + '" aria-label="metres"> m' +
          '<span>or</span><input class="minput num" type="number" min="0" max="120" step="1" data-f="months" value="' + c.months + '" aria-label="months"> months' +
          '<button type="button" class="btn-sm save" data-save-check>Save</button></div></div>' +
          '<button type="button" class="switch" role="switch" aria-checked="' + c.on + '" data-toggle-check aria-label="' + esc(c.label) + '"><i></i></button></div>';
      }
      var st = c.state;
      if (st in counts) counts[st]++;
      var prog = esc(c.progress), btn = '<button type="button" class="btn-sm accent" data-done="' + c.id + '">' + ic("check") + (c.id === "chlorine" ? "Tablet added" : "Done") + "</button>";
      if (st === "paused") { prog = "Water dyed blue: don't add chlorine"; btn = ""; }
      return '<div class="mcheck ' + st + '">' + icon + '<div class="body"><div class="top2"><b>' + esc(c.label) + '</b><span class="rule">' + ruleText(c) + "</span></div>" +
        '<div class="mbar"><i style="width:' + Math.max(3, Math.min(100, c.frac * 100)).toFixed(0) + '%"></i></div>' +
        '<div class="top2"><span class="prog">' + prog + '</span><span class="last">' + (c.done_at ? "last " + shortDay(c.done_at) : "") + "</span></div></div>" +
        '<span class="chip ' + st + '">' + STATE_TEXT[st] + "</span>" + btn + "</div>";
    });
    setHtml("m-checks", rows.join("") || '<p class="muted small">All checks are off. Use Edit checks and intervals to turn some on.</p>');
    $("m-counts").innerHTML = mEdit.checks ? "" : (counts.overdue ? '<span class="chip overdue">' + counts.overdue + " overdue</span>" : "") +
      (counts.soon ? '<span class="chip soon">' + counts.soon + " due soon</span>" : "") +
      (!counts.overdue && !counts.soon ? '<span class="chip ok">All OK</span>' : "");
    $("m-edit-checks").textContent = mEdit.checks ? "Done" : "Edit checks and intervals";
    setText("m-checks-hint", mEdit.checks ? "Each check is due after the metres or the months, whichever comes first. 0 = not used."
      : "Done starts the count again from today and from the rower's metres now.");
  }

  function typeList(r) {
    return '<div class="mtypes">' + Object.keys(maint.types).map(function (t) {
      return '<button type="button" data-type="' + t + '" aria-pressed="' + (r.type === t) + '">' + ic(TYPE_IC[t]) +
        "<span><b>" + esc(maint.types[t]) + "</b><small>" + TYPE_SUB[t] + "</small></span>" +
        (r.suggested === t && !r.type ? '<span class="sugg">SUGGESTED</span>' : "") + "</button>";
    }).join("") + "</div>";
  }

  var SOURCE_TEXT = { favourite: "Favourites (Devices tab)", usb: "Plugged in", scan: "Found by Scan" };
  function addSensorRow() {
    var av = maint.available || [];
    if (!av.length) {
      return '<p class="muted small">To add a sensor: save it as a favourite on the <a href="#devices">Devices</a> tab, plug in the S4, ' +
        "or press Scan there to find Bluetooth rowers. Rowing with an input also adds it.</p>";
    }
    var groups = Object.keys(SOURCE_TEXT).map(function (src) {
      var xs = av.filter(function (x) { return x.source === src; });
      return xs.length ? '<optgroup label="' + SOURCE_TEXT[src] + '">' + xs.map(function (x) {
        return '<option value="' + esc(x.id) + '" data-name="' + esc(x.name) + '">' + esc(x.name) + "</option>";
      }).join("") + "</optgroup>" : "";
    }).join("");
    return '<div class="maddsensor"><select class="mselect" id="ms-add" aria-label="Sensor to add"><option value="">Add sensor…</option>' + groups +
      '</select><button type="button" class="btn-sm" id="ms-addbtn">' + ic("plus") + "Add</button></div>";
  }
  function sensorsBlock(r) {  // the inputs PiRowFlo reads, each on one rower (S4 + SmartRow + tablet on one WaterRower)
    var many = maint.rowers.length > 1;
    var list = (maint.sensors || []).filter(function (x) { return many || x.rower === r.id; });
    var del = function (x) {
      return '<button type="button" class="icon-x" data-unsensor="' + esc(x.id) + '" data-name="' + esc(x.name) + '" title="Remove ' + esc(x.name) + '" aria-label="Remove ' + esc(x.name) + '">×</button>';
    };
    var rows = list.map(function (x) {
      if (!many) return '<span class="minp">' + esc(x.name) + " " + del(x) + "</span>";
      return '<div class="msensor"><span>' + esc(x.name) + " " + del(x) + '</span><select class="mselect" data-assign="' + esc(x.id) + '" aria-label="Rower of ' + esc(x.name) + '">' +
        maint.rowers.map(function (o) {
          return '<option value="' + esc(o.id) + '"' + (o.id === x.rower ? " selected" : "") + ">" + esc(o.name) + "</option>";
        }).join("") + "</select></div>";
    }).join("");
    return '<div class="msensors"><dt>Sensors' + (many ? " (which rower each one is on)" : " (all on this rower)") + "</dt>" +
      '<dd class="' + (many ? "msensorlist" : "minps") + '">' + (rows || '<span class="muted small">None yet.</span>') + "</dd>" +
      addSensorRow() +
      '<div class="row-between"><span class="muted small">An S4, a SmartRow and the SmartRow app\'s rebroadcast on one rower are sensors of that one rower.</span>' +
      '<span class="flexrow small-gap">' + (many ? '<button type="button" class="link" id="mr-remove">Remove this rower</button>' : "") +
      '<button type="button" class="link" id="mr-add">Add rower</button></span></div></div>';
  }

  function renderRower(r) {
    var html;
    if (!r.type) {
      var why = r.has_s4 ? "PiRowFlo reads an <b>S4 Monitor</b>, so this is most likely a WaterRower. Please confirm."
        : "Which rower do you row on? The checks depend on it.";
      html = '<p class="minfo">' + ic("info") + "<span>" + why + "</span></p>" + typeList(r) + sensorsBlock(r);
    } else if (mEdit.rower) {
      var models = '<option value="">Not set</option>' + Object.keys(maint.models).map(function (m) {
        return '<option value="' + m + '"' + (r.model === m ? " selected" : "") + ">" + esc(maint.models[m]) + "</option>";
      }).join("");
      var types = Object.keys(maint.types).map(function (t) {
        return '<option value="' + t + '"' + (r.type === t ? " selected" : "") + ">" + esc(maint.types[t]) + "</option>";
      }).join("");
      var water = r.type === "waterrower" || r.type === "water";
      html = '<div class="mform">' +
        '<label>Name<input class="minput" id="mr-name" maxlength="40" value="' + esc(r.name) + '"></label>' +
        '<label>Type<select class="mselect" id="mr-type">' + types + "</select></label>" +
        (r.type === "waterrower" ? '<label>Model<select class="mselect" id="mr-model">' + models + "</select></label>" : "") +
        (water ? '<label>Water level (L)<input class="minput" id="mr-water" type="number" min="' + maint.water_l[0] + '" max="' + maint.water_l[1] + '" step="0.5" value="' + (r.water_l || 17) + '"></label>' : "") +
        '</div><div class="mbtns"><button type="button" class="btn-sm save" id="mr-save">Save</button><button type="button" class="btn-sm" id="mr-cancel">Cancel</button></div>' +
        (water ? '<p class="muted small">WaterRower: 17 L is standard, never above 19 L (see the tank sticker).</p>' : "") +
""
    } else {
      var w = r.type === "waterrower" || r.type === "water";
      html = '<dl class="mkv"><div><dt>Type</dt><dd>' + esc(maint.types[r.type]) + "</dd></div>" +
        (r.type === "waterrower" ? "<div><dt>Model</dt><dd>" + (r.model ? esc(maint.models[r.model].replace(/ \(.*/, "")) : "Not set") + "</dd></div>" : "") +
        (w ? "<div><dt>Water level</dt><dd>" + (r.water_l ? r.water_l + " L" : "–") + "</dd></div>" : "") +
        "</dl>" + sensorsBlock(r) +
        (w ? '<p class="minfo">' + ic("info") + "<span>The water level is saved with every training, so you can compare sessions rowed at the same level.</span></p>" : "");
    }
    setHtml("m-rower", html);
  }

  function renderOdo(r) {
    var h = r.duration_s / 3600;
    var html = '<div class="mtiles">' +
      '<div class="metric"><div class="label">Distance</div><div class="value">' + thousands(Math.round(r.odometer_m)) + "<i>m</i></div></div>" +
      '<div class="metric"><div class="label">Time</div><div class="value">' + (h >= 10 ? thousands(h) : h.toFixed(1)) + "<i>h</i></div></div>" +
      '<div class="metric"><div class="label">Strokes</div><div class="value">' + (r.strokes >= 1e6 ? (r.strokes / 1e6).toFixed(2) + "<i>M</i>" : thousands(r.strokes)) + "</div></div></div>";
    if (mEdit.start) {
      html += '<div class="mform"><label>Distance before PiRowFlo (m)<input class="minput" id="mo-start" type="number" min="0" step="1" value="' + Math.round(r.start_m) + '"></label></div>' +
        '<div class="mbtns"><button type="button" class="btn-sm save" id="mo-save">Save</button><button type="button" class="btn-sm" id="mo-cancel">Cancel</button></div>';
    } else {
      html += '<div class="row-between"><span class="muted small">Counted by PiRowFlo since ' +
        new Date(r.since * 1000).toLocaleDateString([], { month: "short", year: "numeric" }) + " · " + r.sessions + (r.sessions === 1 ? " session" : " sessions") +
        (r.start_m ? " · start " + kmText(r.start_m) : "") + '</span><span class="mlinks"><button type="button" class="link" id="mo-edit">Set start value</button>' +
        '<button type="button" class="link danger" id="mo-reset">Reset lifetime</button></span></div>';
    }
    setHtml("m-odo", html);
  }

  function renderWater(r) {
    var w = r.type === "waterrower" || r.type === "water";
    $("m-water-card").hidden = !w;
    if (!w) return;
    var help = '<a href="' + esc(maint.water_help) + '" target="_blank" rel="noopener">WaterRower FAQ: water treatment ' + ic("external-link") + "</a>";
    var html, chl = r.checks.filter(function (c) { return c.id === "chlorine" && c.on; })[0];
    if (mEdit.water) {
      html = '<div class="mform"><label>Date<input class="minput" id="mw-date" type="date" max="' + dateValue() + '" value="' + dateValue() + '"></label>' +
        '<label>Water level (L)<input class="minput" id="mw-level" type="number" min="' + maint.water_l[0] + '" max="' + maint.water_l[1] + '" step="0.5" value="' + (r.water_l || 17) + '"></label>' +
        '<label class="inline"><input type="checkbox" id="mw-dyed"' + (r.dyed ? " checked" : "") + "> Water dyed blue</label></div>" +
        '<p class="muted small">Days in the tank and the chlorine tablet count start again. Treat the new water as WaterRower says: ' + help + "</p>" +
        '<div class="mbtns"><button type="button" class="btn-sm save" id="mw-save">' + ic("droplet") + 'Save water change</button><button type="button" class="btn-sm" id="mw-cancel">Cancel</button></div>';
    } else {
      html = (r.dyed ? '<p class="minfo warn">' + ic("ban") + "<span><b>Water dyed blue: don't add chlorine.</b> The chlorine reminder is paused. See the " + help + "</span></p>" : "") +
        '<dl class="mkv"><div><dt>Last water change</dt><dd>' + (r.water_changed ? dayText(r.water_changed) : "Not logged") + "</dd>" +
        (r.days_in_tank != null ? '<dd class="sub2">' + r.days_in_tank + (r.days_in_tank === 1 ? " day" : " days") + " in the tank</dd>" : "") + "</div>" +
        "<div><dt>Chlorine tablets since</dt><dd>" + r.tablets + "</dd>" + chlorineState(chl, r.dyed) + "</div>" +
        '<div><dt>Water dyed blue</dt><dd><button type="button" class="switch" role="switch" aria-checked="' + r.dyed + '" id="mw-dyedsw" aria-label="Water dyed blue"><i></i></button></dd></div></dl>' +
        '<div class="mbtns"><button type="button" class="btn-sm accent" id="mw-log">' + ic("droplet") + "Log water change</button>" +
        (r.dyed || !chl ? "" : '<button type="button" class="btn-sm" data-done="chlorine">' + ic("pill") + "Add chlorine tablet</button>") + "</div>" +
        '<p class="muted small">How much and how often: ' + help + "</p>";
    }
    setHtml("m-water", html);
  }

  function chlorineState(c, dyed) {  // the chlorine reminder lives here, not in Checks
    if (!c || dyed) return "";
    return '<dd class="sub2"><span class="chip ' + c.state + '">' + STATE_TEXT[c.state] + '</span></dd><dd class="sub2">' + esc(c.progress) + "</dd>";
  }

  function renderParts(r) {
    var show = r.type === "waterrower";
    $("m-parts-card").hidden = !show;
    if (!show) return;
    setHtml("m-parts", r.parts_url
      ? '<a class="mlink" href="' + esc(r.parts_url) + '" target="_blank" rel="noopener"><span><b>' + esc(maint.models[r.model].replace(/ \(.*/, "")) +
        ' parts drawings</b><small>waterrowerservice.com · exploded views with part numbers</small></span>' + ic("external-link") + "</a>" +
        '<p class="muted small">The link follows the model in My rower.</p>'
      : '<p class="muted small">Pick your WaterRower model in My rower to get the link to its parts drawings.</p>');
  }

  function renderDueNote(st) {
    var m = st && st.maintenance;
    var due = m && m.enabled ? m.due || [] : [];
    $("due-note").hidden = !due.length;
    if (due.length) {
      setHtml("due-text", "<b>" + esc(due[0].text) + "</b>" + due.slice(1).map(function (d) { return "<span> · " + esc(d.text) + "</span>"; }).join(""));
    }
    var on = !!(m && m.enabled);
    $("tab-maint").hidden = !on && location.hash !== "#maintenance";
    $("sw-maint").setAttribute("aria-checked", String(on));
    $("sw-note-row").hidden = !on;
    if (m) $("sw-note").setAttribute("aria-checked", String(m.note !== false));
  }

  $("sw-maint").addEventListener("click", function () {
    var on = this.getAttribute("aria-checked") !== "true";
    mAction("settings", { enabled: on }).then(function (ok) {
      if (ok && last && last.maintenance) { last.maintenance.enabled = on; render(); }
    });
  });
  $("sw-note").addEventListener("click", function () {
    var on = this.getAttribute("aria-checked") !== "true";
    mAction("settings", { note: on }).then(function (ok) {
      if (ok && last && last.maintenance) { last.maintenance.note = on; render(); }
    });
  });
  // --- Add-ons (System tab) and the LEDs tab ---
  // LED colours as the rower program sends them (adapters/leds/effects.py)
  var LED_HR = ["#969696", "#0078ff", "#00ff00", "#ff8c00", "#ff0000"];
  var LED_POWER = ["#969696", "#0078ff", "#00ff00", "#ffdc00", "#ff8c00", "#ff0000", "#aa00ff"];
  var LED_STATE = { searching: ["warn", "Searching…"], connecting: ["warn", "Connecting…"], lost: ["bad", "Lost, reconnecting…"] };

  function ledStatus(st, running) {  // [class, text]
    var l = running && st.live && st.live.leds;
    if (!running) return ["", "Connects when you start rowing"];
    if (l && l.state === "connected") return ["ok", l.name || "Connected"];
    return LED_STATE[l && l.state] || ["", "From the next start"];
  }

  function swatches(colours) {
    return colours.map(function (c, i) {
      return '<span><i style="--sw:' + c + '"></i>' + (i + 1) + "</span>";
    }).join("");
  }

  function setSeg(id, value) {
    document.querySelectorAll("#" + id + " button").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.v === value));
    });
  }

  function renderAddons(st, running) {
    var leds = (st.addons && st.addons.leds) || {};
    var on = !!leds.enabled;
    $("sw-leds").setAttribute("aria-checked", String(on));
    $("leds-link").hidden = !on;
    $("tab-leds").hidden = !on && location.hash !== "#leds";
    document.querySelector(".tabs").classList.toggle("five", !$("tab-maint").hidden || !$("tab-leds").hidden);

    // Session page: an LEDs item in the connections strip, only with the add-on on
    $("c-leds-item").hidden = !on;
    document.querySelector(".a-conn .strip").classList.toggle("five", on);
    var status = ledStatus(st, running);
    setText("c-leds", on ? (running ? status[1] : "–") : "–");

    // LEDs tab
    $("l-off").hidden = on;
    $("l-status").className = "status " + status[0];
    setText("l-status-text", on ? status[1] : "Off");
    var mode = leds.colour || "hr";
    setSeg("l-colour", mode);
    setText("l-colour-note", {
      hr: "Zone colours from the athlete's max heart rate (Trainings tab). Without a heart rate: the power zone, without both: the One colour.",
      power: "Zone colours from the athlete's FTP (Trainings tab), averaged over 10 s. Without FTP: the One colour.",
      own: "Always your own colour."
    }[mode]);
    setHtml("l-zones", mode === "own" ? "" : swatches(mode === "hr" ? LED_HR : LED_POWER));
    $("l-own-row").hidden = mode !== "own";
    if (document.activeElement !== $("l-own")) $("l-own").value = leds.own_colour || "#0078ff";
    if (document.activeElement !== $("l-wait")) $("l-wait").value = leds.waiting_colour || "#8c00ff";
    if (typeof markPresets === "function") markPresets();
    var stroke = leds.stroke || "pulse";
    setSeg("l-stroke", stroke);
    setText("l-stroke-note", {
      off: "The light keeps its colour.",
      pulse: "The light brightens a little at each of your strokes.",
      strong: "The light flashes towards white at each of your strokes.",
      rhythm: "The light beats at the stroke rate below: it rises during the drive and fades during the recovery. Pull as it brightens. (Needs LED controller firmware 0.5 for the drive : recovery shape.)"
    }[stroke]);
    $("l-rhythm-row").hidden = $("l-ratio-row").hidden = stroke !== "rhythm";
    setSeg("l-ratio", String(leds.rhythm_ratio || 20));
    setText("l-spm", String(leds.rhythm_spm || 24));
    setSeg("l-bright", leds.brightness || "medium");
    setSeg("l-waiting", leds.waiting || "breath");
    $("l-wait-row").hidden = leds.waiting === "off";
    $("l-end").setAttribute("aria-checked", String(leds.session_end !== false));
    document.querySelectorAll("#view-leds button, #view-leds input").forEach(function (el) { el.disabled = !on; });
  }

  function ledsSave(body) {
    return api("POST", "/api/addons/leds", body).then(function (data) {
      if (last) last.addons = data.addons;
      $("addons-error").hidden = true; $("l-error").hidden = true;
      render();
      if (last && ACTIVE.indexOf(last.program.state) >= 0) toast("enabled" in body ? "Saved. Applies at the next start." : "Saved. The LEDs use it now.");
    }).catch(function (e) {
      ["addons-error", "l-error"].forEach(function (id) { var el = $(id); el.textContent = "Could not save: " + e.message; el.hidden = false; });
    });
  }
  function ledSwitch(id, key) {
    $(id).addEventListener("click", function () {
      var body = {}; body[key] = this.getAttribute("aria-checked") !== "true"; ledsSave(body);
    });
  }
  function ledSeg(id, key) {
    document.querySelectorAll("#" + id + " button").forEach(function (b) {
      b.addEventListener("click", function () { var body = {}; body[key] = b.dataset.v; ledsSave(body); });
    });
  }
  ledSwitch("sw-leds", "enabled");
  [["l-spm-down", -1], ["l-spm-up", 1]].forEach(function (p) {
    $(p[0]).addEventListener("click", function () {
      var spm = Math.max(14, Math.min(40, ((last && last.addons.leds.rhythm_spm) || 24) + p[1]));
      ledsSave({ rhythm_spm: spm });
    });
  });
  ledSwitch("l-end", "session_end");
  ledSeg("l-colour", "colour");
  ledSeg("l-bright", "brightness");
  ledSeg("l-stroke", "stroke");
  document.querySelectorAll("#l-ratio button").forEach(function (b) {
    b.addEventListener("click", function () { ledsSave({ rhythm_ratio: Number(b.dataset.v) }); });
  });
  ledSeg("l-waiting", "waiting");
  // pure colours one tap away: the browser's colour picker often offers only mixed shades
  var LED_PRESETS = [["Red", "#ff0000"], ["Orange", "#ff8000"], ["Yellow", "#ffff00"], ["Green", "#00ff00"],
                     ["Cyan", "#00ffff"], ["Blue", "#0000ff"], ["Purple", "#8c00ff"], ["White", "#ffffff"]];
  var LED_PRESET_KEY = { "l-own": "own_colour", "l-wait": "waiting_colour" };
  document.querySelectorAll(".lpresets").forEach(function (box) {
    var input = box.dataset.for;
    box.innerHTML = LED_PRESETS.map(function (p) {
      return '<button type="button" style="--sw:' + p[1] + '" data-c="' + p[1] + '" title="' + p[0] + '" aria-label="' + p[0] + '"></button>';
    }).join("");
    box.addEventListener("click", function (e) {
      var b = e.target.closest("button");
      if (!b) return;
      $(input).value = b.dataset.c;
      var body = {}; body[LED_PRESET_KEY[input]] = b.dataset.c;
      ledsSave(body);
    });
  });
  function markPresets() {
    document.querySelectorAll(".lpresets").forEach(function (box) {
      var v = $(box.dataset.for).value.toLowerCase();
      box.querySelectorAll("button").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.c === v)); });
    });
  }
  $("l-own").addEventListener("change", function () { ledsSave({ own_colour: this.value }); });
  $("l-wait").addEventListener("change", function () { ledsSave({ waiting_colour: this.value }); });

  $("m-edit-checks").addEventListener("click", function () { mEdit.checks = !mEdit.checks; renderMaint(); });
  $("m-edit-rower").addEventListener("click", function () { mEdit.rower = true; renderMaint(); });
  $("view-maintenance").addEventListener("change", function (e) {
    var t = e.target;
    if (t.dataset && t.dataset.assign) mAction("assign", { sensor: t.dataset.assign, rower: t.value });
  });
  $("view-maintenance").addEventListener("click", function (e) {
    var t = e.target.closest("button");
    if (!t) return;
    var r = curRower();
    if (t.dataset.rower) { mSel = t.dataset.rower; mEdit = { checks: false, rower: false, water: false, start: false }; mAction("select", { rower: mSel }); return; }
    if (t.dataset.type) { mAction("rower", { type: t.dataset.type }); return; }
    if (t.dataset.done) {
      var c = r.checks.filter(function (x) { return x.id === t.dataset.done; })[0];
      var q = t.dataset.done === "chlorine" ? "Log a chlorine tablet added today?" : "Mark \"" + (c ? c.label : t.dataset.done) + "\" as done today?";
      if (confirm(q)) mAction("done", { check: t.dataset.done }).then(function (ok) { if (ok) toast("Marked as done"); });
      return;
    }
    var row = t.closest("[data-check]");
    if (row && t.hasAttribute("data-toggle-check")) {
      mAction("check", { check: row.dataset.check, on: t.getAttribute("aria-checked") !== "true" }); return;
    }
    if (row && t.hasAttribute("data-save-check")) {
      mAction("check", { check: row.dataset.check, km: Number(row.querySelector('[data-f="km"]').value) / 1000, months: row.querySelector('[data-f="months"]').value }); return;
    }
    if (t.dataset.unsensor) {
      if (confirm("Remove " + t.dataset.name + " from the sensors? Its metres stay on the rower.")) mAction("remove", { rower: t.dataset.unsensor });
      return;
    }
    switch (t.id) {
      case "ms-addbtn":
        var sel = $("ms-add");
        if (sel.value) mAction("add_sensor", { sensor: sel.value, name: sel.selectedOptions[0].dataset.name, rower: r.id });
        break;
      case "mr-add":
        mAction("add_rower", {}).then(function (ok) { if (ok) { mSel = maint.current; mEdit.rower = true; renderMaint(); } });
        break;
      case "mr-remove":
        if (confirm("Remove " + r.name + "? Its metres and checks are deleted; its sensors go to your other rower.")) {
          mEdit.rower = false;
          mAction("remove", { rower: r.id }).then(function (ok) { if (ok) { mSel = maint.current; renderMaint(); } });
        }
        break;
      case "mr-save":
        var body = { name: $("mr-name").value, type: $("mr-type").value };
        if ($("mr-model")) body.model = $("mr-model").value;
        if ($("mr-water")) body.water_l = $("mr-water").value;
        mAction("rower", body).then(function (ok) { if (ok) { mEdit.rower = false; renderMaint(); } });
        break;
      case "mr-cancel": mEdit.rower = false; renderMaint(); break;
      case "mo-edit": mEdit.start = true; renderMaint(); break;
      case "mo-cancel": mEdit.start = false; renderMaint(); break;
      case "mo-save":
        mAction("rower", { start_km: Number($("mo-start").value) / 1000 }).then(function (ok) { if (ok) { mEdit.start = false; renderMaint(); toast("Start value saved"); } });
        break;
      case "mo-reset":
        if (confirm("Reset the lifetime distance, time and strokes of " + curRower().name + " to zero? Counting starts again today. " +
            "The checks keep their distance since last done, and your saved trainings stay."))
          mAction("reset_odometer", {}).then(function (ok) { if (ok) toast("Lifetime reset"); });
        break;
      case "mw-log": mEdit.water = true; renderMaint(); break;
      case "mw-cancel": mEdit.water = false; renderMaint(); break;
      case "mw-save":
        mAction("water", { at: fromDate($("mw-date").value), water_l: $("mw-level").value, dyed: $("mw-dyed").checked })
          .then(function (ok) { if (ok) { mEdit.water = false; renderMaint(); toast("Water change saved"); } });
        break;
      case "mw-dyedsw": mAction("rower", { dyed: t.getAttribute("aria-checked") !== "true" }); break;
    }
  });
  // --- Athletes: who rows, optional max heart rate / zones / FTP (stored on the Pi) ---
  var athEditing = null;  // null = form closed, "" = new athlete, else the id

  function athleteStore() { return (last && last.athletes) || { current: "guest", athletes: [] }; }
  function athleteName(id) {
    if (id === "guest") return "Guest";
    var a = athleteStore().athletes.filter(function (x) { return x.id === id; })[0];
    return a ? a.name : "Athlete";
  }
  function strapName(store, number) {
    var d = store && savedById(store, "hr-" + number);
    if (!d) return "strap #" + number;
    return d.nick.indexOf("#" + number) >= 0 ? d.nick : d.nick + " (#" + number + ")";  // no "#N (#N)"
  }
  function athleteDetail(a, devs) {
    var p = [];
    if (a.max_hr) p.push("Max HR " + a.max_hr + (a.hr_zones ? " · own zones" : ""));
    if (a.ftp) p.push("FTP " + a.ftp + " W");
    if (a.hr_strap) p.push(strapName(devs, a.hr_strap));
    return p.length ? p.join(" · ") : "No zones: basic FIT file";
  }

  function athleteFacts(a, devs) {  // the small lines inside an athlete card on the Session tab
    var p = [];
    if (a.max_hr) p.push("<span>" + ic("heart") + "Max " + esc(a.max_hr) + "</span>");
    if (a.ftp) p.push("<span>" + ic("zap") + "FTP " + esc(a.ftp) + " W</span>");
    if (a.hr_strap) {
      var d = savedById(devs, "hr-" + a.hr_strap);
      var s = d && d.nick.indexOf("#" + a.hr_strap) < 0 ? d.nick : "Strap #" + a.hr_strap;
      p.push("<span>" + ic("link") + esc(s) + "</span>");
    }
    return p.length ? '<span class="facts">' + p.join("") + "</span>" : "<small>No zones: basic FIT file</small>";
  }

  function athleteSelect() {  // the athlete filter of the trainings list
    var store = athleteStore();
    var opts = '<option value="">All athletes</option><option value="guest">Guest</option>' +
      store.athletes.map(function (a) { return '<option value="' + esc(a.id) + '">' + esc(a.name) + "</option>"; }).join("");
    var sel = $("t-athlete");
    if (sel.innerHTML !== opts) sel.innerHTML = opts;
    if (tAthlete && tAthlete !== "guest" && !store.athletes.some(function (a) { return a.id === tAthlete; })) {
      tAthlete = "";
      renderTrainings();
    }
    if (sel.value !== tAthlete) sel.value = tAthlete;
  }

  function renderAthletes(st) {
    athleteSelect();
    var store = athleteStore(), devs = st.devices;
    var cards = [{ id: "guest", name: "Guest" }].concat(store.athletes).map(function (a) {
      var facts = a.id === "guest" ? "<small>Basic FIT file, no zones</small>" : athleteFacts(a, devs);
      var av = a.id === "guest" ? ic("user") : esc((a.name || "?").charAt(0).toUpperCase());
      return '<button type="button" class="choice ath" data-ath="' + esc(a.id) + '" aria-pressed="' + (store.current === a.id) + '"><span class="av" aria-hidden="true">' + av + '</span><span class="who"><b>' + esc(a.name) + "</b>" + facts + "</span></button>";
    });
    setHtml("athlete-chips", cards.join(""));
    var linked = store.athletes.filter(function (a) { return a.hr_strap; });
    setHtml("athlete-hint", !store.athletes.length ? "Add athletes on the Trainings tab to get heart rate and power zones in the FIT file." :
      linked.length ? ic("link") + "A linked heart rate strap picks its athlete by itself" : "");

    var rows = store.athletes.map(function (a) {
      return devRow({ name: a.name, hi: store.current === a.id, tag: store.current === a.id ? "inuse" : "",
        detail: athleteDetail(a, devs),
        button: '<span class="actions"><button type="button" class="btn-sm" data-ath-edit="' + esc(a.id) + '">' + ic("pencil") + "Edit</button>" +
          '<button type="button" class="btn-sm danger" data-ath-del="' + esc(a.id) + '">' + ic("trash-2") + "Remove</button></span>" });
    });
    if (!rows.length) rows.push('<li class="empty">No athletes yet: sessions are saved for Guest with the basic FIT file. Add one to get heart rate and power zones, NP, IF and TSS.</li>');
    setHtml("ath-list", rows.join("").replace(/>In use</g, ">Selected<"));
  }

  function athError(msg) { var el = $("ath-error"); el.textContent = msg || ""; el.hidden = !msg; }
  // Power zones of the FTP typed in the form (the same split the rower process uses)
  var PZ_PCT = [49, 68, 82, 94, 108, 135];   // Garmin default
  function renderPowerZones() {
    var ftp = Number($("ath-form").elements.ftp.value);
    if (!(ftp >= 30)) { setHtml("ath-pz", '<span class="muted small">Enter an FTP to see your 7 power zones.</span>'); return; }
    var w = PZ_PCT.map(function (p) { return Math.floor(ftp * p / 100 + 0.5); }), rows = [];
    for (var z = 1; z <= 7; z++) {     // low to high, like the heart rate zone fields above
      var lo = z === 1 ? 0 : w[z - 2] + 1, hi = z === 7 ? null : w[z - 1];
      rows.push('<span class="pz"><i class="pz' + z + '"></i>Z' + z + " " + (z === 1 ? "up to " + hi : hi === null ? "over " + w[5] : lo + "–" + hi) + " W</span>");
    }
    setHtml("ath-pz", rows.join(""));
  }
  $("ath-form").elements.ftp.addEventListener("input", renderPowerZones);

  function openAthForm(id) {
    var store = athleteStore(), f = $("ath-form");
    var a = id ? store.athletes.filter(function (x) { return x.id === id; })[0] : null;
    athEditing = id || "";
    athError("");
    setText("ath-form-title", a ? "Edit " + a.name : "New athlete");
    f.elements.name.value = a ? a.name : "";
    f.elements.max_hr.value = a && a.max_hr ? a.max_hr : "";
    f.elements.ftp.value = a && a.ftp ? a.ftp : "";
    for (var i = 1; i <= 5; i++) f.elements["z" + i].value = a && a.hr_zones ? a.hr_zones[i - 1] : "";
    renderPowerZones();
    var devs = (last && last.devices) || { saved: [] };
    var straps = devs.saved.filter(function (d) { return d.kind === "hr"; });
    var opts = '<option value="">None</option>' + straps.map(function (d) {
      return '<option value="' + d.ant_number + '">' + esc(d.nick) + " (#" + d.ant_number + ")</option>";
    }).join("");
    if (a && a.hr_strap && !straps.some(function (d) { return d.ant_number === a.hr_strap; }))
      opts += '<option value="' + a.hr_strap + '">Strap #' + a.hr_strap + "</option>";
    f.elements.hr_strap.innerHTML = opts;
    f.elements.hr_strap.value = a && a.hr_strap ? String(a.hr_strap) : "";
    $("ath-reset").hidden = !a;
    zonePlaceholders();
    f.hidden = false;
    f.elements.name.focus();
  }
  function zonePlaceholders() {
    var f = $("ath-form"), mx = Number(f.elements.max_hr.value);
    [50, 60, 75, 85, 95].forEach(function (p, i) { f.elements["z" + (i + 1)].placeholder = mx ? String(Math.floor(mx * p / 100 + 0.5)) : p + " %"; });
  }
  function athAction(action, body) {
    return api("POST", "/api/athletes/" + action, body).then(function (data) {
      if (last) last.athletes = data.athletes;
      render(); renderTrainings();
      return data;
    });
  }

  $("ath-add").addEventListener("click", function () { openAthForm(""); });
  $("ath-cancel").addEventListener("click", function () { $("ath-form").hidden = true; athEditing = null; });
  $("ath-form").elements.max_hr.addEventListener("input", zonePlaceholders);
  $("ath-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var f = this, zones = [];
    for (var i = 1; i <= 5; i++) zones.push(f.elements["z" + i].value);
    var any = zones.some(function (z) { return z !== ""; });
    if (any && zones.some(function (z) { return z === ""; })) { athError("Fill in all 5 zones, or leave them all empty."); return; }
    var body = { name: f.elements.name.value, max_hr: f.elements.max_hr.value || null, ftp: f.elements.ftp.value || null,
                 hr_strap: f.elements.hr_strap.value || null, hr_zones: any ? zones.map(Number) : null };
    if (athEditing) body.id = athEditing;
    athAction(athEditing ? "update" : "add", body).then(function () {
      f.hidden = true; athEditing = null; toast(body.name + " saved");
    }).catch(function (err) { athError(err.message); });
  });
  $("ath-reset").addEventListener("click", function () {
    var id = athEditing;
    if (!id || !confirm("Reset the totals of " + athleteName(id) + " to zero? The saved trainings stay.")) return;
    api("POST", "/api/trainings/reset-totals", { athlete: id }).then(function (data) {
      tTotals = data.totals; renderStats(); toast("Totals of " + athleteName(id) + " reset");
    }).catch(function (err) { athError(err.message); });
  });
  $("view-trainings").addEventListener("click", function (e) {
    var b = e.target.closest("[data-ath-edit]");
    if (b) { openAthForm(b.dataset.athEdit); return; }
    b = e.target.closest("[data-ath-del]");
    if (b && confirm("Remove " + athleteName(b.dataset.athDel) + "? Their saved trainings stay.")) {
      athAction("remove", { id: b.dataset.athDel }).catch(function (err) { athError(err.message); });
    }
  });
  $("athlete-chips").addEventListener("click", function (e) {
    var b = e.target.closest("[data-ath]");
    if (b) athAction("current", { id: b.dataset.ath }).catch(function (err) { showError(err.message); });
  });

  // --- Settings: day / night mode (per browser) ---
  var themeQuery = window.matchMedia("(prefers-color-scheme: light)");
  function themeChoice() {
    try { return localStorage.getItem("pirowflo-theme") || "dark"; } catch (e) { return "dark"; }
  }
  function applyTheme() {
    var t = themeChoice();
    var used = t === "auto" ? (themeQuery.matches ? "day" : "dark") : t;
    document.documentElement.dataset.theme = used;
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = used === "day" ? "#F3F6F8" : "#0E1418";
    document.querySelectorAll("#theme button").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.t === t));
    });
  }
  document.querySelectorAll("#theme button").forEach(function (b) {
    b.addEventListener("click", function () {
      try { localStorage.setItem("pirowflo-theme", b.dataset.t); } catch (e) { /* private mode */ }
      applyTheme();
    });
  });
  if (themeQuery.addEventListener) themeQuery.addEventListener("change", applyTheme);
  applyTheme();

  window.addEventListener("hashchange", showView);
  showView();

  $("advanced-tunnel").textContent = "ssh -L 9001:localhost:9001 <user>@" + location.hostname;

  render();
  poll();
})();
