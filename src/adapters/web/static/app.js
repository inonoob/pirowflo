// PiRowFlo web interface. Plain JavaScript, no framework: polls /api/status once a second.
// While PiRowFlo runs, the live values are pushed by /api/live as they change.
(function () {
  "use strict";

  var $ = function (id) { return document.getElementById(id); }, Feel = window.PiRowFloFeel;
  function ic(name) { return '<svg class="ic" aria-hidden="true"><use href="icons.svg#i-' + name + '"/></svg>'; }
  var ROWERS = ["s4", "sr", "ftms", "fec", "pmusb", "pmble"];      // the inputs, in this order
  var LABELS = { s4: "S4 Monitor", sr: "SmartRow", ftms: "FTMS rower", fec: "ANT+ rower", pmusb: "PM5 over USB", pmble: "PM5 Bluetooth", ble: "Bluetooth", ant: "ANT+" };
  var ACTIVE = ["RUNNING", "STARTING", "STOPPING", "BACKOFF"];

  var saved = {};
  try { saved = JSON.parse(localStorage.getItem("pirowflo-choice") || "{}"); } catch (e) { /* private mode */ }
  var choice = { input: saved.input || "s4", outputs: saved.outputs || ["ble"] };
  var Dates = window.PiRowFloDates;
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
    // a status that never comes (the Wi-Fi was gone for a moment) must not stop the page
    var stop = path === "/api/status" && window.AbortController ? new AbortController() : null;
    if (stop) { opts.signal = stop.signal; setTimeout(function () { stop.abort(); }, 20000); }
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
    if (msg && $("view-connections").hidden) toast(msg, 7000);     // Update and Shut down are on another page
  }

  // --- formatting ---
  function clock(s) {
    s = Math.max(0, Math.round(s));
    var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    var mm = h ? String(m).padStart(2, "0") : String(m);
    return (h ? h + ":" : "") + mm + ":" + String(sec).padStart(2, "0");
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

  var END_REASONS = { end: "Stop session", stop: "Stop connection", idle: "5 min without rowing", reset: "monitor reset", done: "training done" };
  function workoutHint(wk) {  // "Session saved" itself comes as a pop-up (see savedToast)
    return wk && wk.state === "ended" ? " Row to start a new session." : "";
  }
  // Pop-up once per saved session: when the workout ends while PiRowFlo runs, or a new training
  // turns up after PiRowFlo stopped (Stop connection saves it too)
  var lastEnd = null, expectSave = 0, endedShort = false, toastedId = null, markSaved = false;
  function savedToast(reason, t) {
    toast("Session saved" + (t ? ": " + thousands(t.distance_m) + " m" : "") + (reason ? " (" + (END_REASONS[reason] || reason) + ")" : "") +
      ". See Trainings. Pause and save your watch yourself.", 7000);
  }

  function notSavedToast() { toast("Not saved: a session needs at least 100 m.", 7000); }

  // --- rendering ---
  // The connections, with the heart rate: on every status answer and every pushed value
  function renderLive() {
    var st = last, running = ACTIVE.indexOf(st.program.state) >= 0;
    var live = running && st.live && st.live.values && Object.keys(st.live.values).length ? st.live.values : null;
    renderConnections(st, running && st.live ? st.live.connections : null, live, running);
  }

  // The rowers, to choose from on the Devices and the Connections page. What each can be connected
  // with (as in maintenance.inputs_of()): its own sensors, and what fits its kind. An only rower without a kind can have anything; with more
  // rowers a new one starts without the sensors of the others
  var rowerInput = {};      // what each was connected with last
  try { rowerInput = JSON.parse(localStorage.getItem("pirowflo-rowers") || "{}"); } catch (e) { /* private mode */ }
  function inputsOf(r, only) {
    var own = r.sensors.map(function (x) { return x.kind; });
    var fit = !r.type && only ? ROWERS : r.type === "waterrower" ? ["s4", "sr"] : r.type === "air" ? ["ftms", "fec", "pmusb", "pmble"] : !own.length ? ["ftms", "fec"] : [];
    return ROWERS.filter(function (k) { return own.concat(fit).indexOf(k) >= 0; });
  }
  function rowerList(st) {
    var all = (st.maintenance || {}).rowers || [];
    return all.length ? all : [{ id: "", name: "My rower", type: null, looks: null, maint: false, about: "", sensors: [] }];
  }
  function rowerShown(st, input) {      // the current one, or the first that has the input that was chosen
    var all = rowerList(st), has = function (r) { return inputsOf(r, all.length < 2).indexOf(input) >= 0; };
    var now = all.filter(function (r) { return r.id === st.maintenance.current; })[0] || all[0], r = has(now) ? now : all.filter(has)[0] || now;
    var inputs = inputsOf(r, all.length < 2);
    if (inputs.indexOf(input) < 0) inputs.push(input);
    return { id: r.id, name: r.name, about: r.about, drawing: r.drawing || (r.looks ? "" : "water"), inputs: inputs, input: input, boxes: r.sensors.filter(function (x) { return x.label; }), all: all, s4: !!(st.system.s4 || st.system.s4_usb) };
  }
  Feel.chooseRower = function (id) {
    var r = rowerList(last).filter(function (x) { return x.id === id; })[0], inputs = inputsOf(r, rowerList(last).length < 2);
    if (inputs.indexOf(rowerInput[id]) >= 0) choice.input = rowerInput[id];
    else if (inputs.indexOf(choice.input) < 0) choice.input = inputs[0];
    var ask = rowerAsk = { id: id, known: false }, on = function () { return ask === rowerAsk; };
    last.maintenance.current = id;
    save();
    render();
    // one after the other, and only the last of some quick taps
    rowerSent = rowerSent.then(function () {
      if (on()) return api("POST", "/api/maintenance/select", { rower: id }).then(function (data) {
        ask.known = true;
        if (on()) { keepMaint(data.maintenance); mSel = null; }
      }).catch(function (e) { if (on()) rowerAsk = null; showError(e.message); });
    });
  };
  // The rower that was tapped, until a status that was asked for after the Pi knew it. An older answer still has
  // the rower before it, and the page would jump back for a moment
  var rowerAsk = null, rowerSent = Promise.resolve();
  // The same for one of several sensors of a kind
  var pickAsk = null;
  function pick(id) {
    var ask = pickAsk = { id: id };
    keepPick(last);
    render();
    rowerSent = rowerSent.then(function () {
      if (pickAsk === ask) return api("POST", "/api/devices/rower_pick", { rower: rowerWith(id).id, sensor: id })
        .catch(function (e) { if (pickAsk === ask) pickAsk = null; showError(e.message); });
    });
  }
  function keepPick(data) {
    if (!pickAsk) return;
    var id = pickAsk.id, home = data.maintenance.rowers.filter(function (r) { return r.sensors.some(function (x) { return x.id === id && x.label; }); })[0];
    if (!home || data !== last && home.sensors.some(function (x) { return x.id === id && x.picked; })) { pickAsk = null; return; }
    var kind = home.sensors.filter(function (x) { return x.id === id; })[0].kind;
    home.sensors.forEach(function (x) { if (x.kind === kind) x.picked = x.id === id; });
  }
  function keepRower(data, known) {
    keepPick(data);
    var ask = rowerAsk;
    if (!ask) return;
    if (known === ask || !data.maintenance.rowers.some(function (r) { return r.id === ask.id; })) rowerAsk = null;
    else data.maintenance.current = ask.id;
  }

  function shownChoice(st) {  // what runs, else what is picked
    var prog = st ? st.program : {};
    return ACTIVE.indexOf(prog.state) >= 0 && prog.input ? { input: prog.input, outputs: prog.outputs } : { input: choice.input, outputs: outputsOf(choice) };
  }
  // an ANT+ rower sends to the watch itself, so PiRowFlo only uses Bluetooth; the choice for the other inputs is kept
  function outputsOf(c) { return c.input === "fec" ? ["ble"] : c.outputs; }

  var toApp = false;      // READY was tapped for a rower that has nothing to reset
  function render() {
    var st = last;
    if (st) { window.PiRowFloPages.menu(st); }
    var prog = st ? st.program : { state: "CONNECTING" };
    var running = ACTIVE.indexOf(prog.state) >= 0;
    var shown = shownChoice(st);
    if (st) renderUpdate();

    document.querySelectorAll("[data-input]:not([data-sensor])").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.input === shown.input));
      b.disabled = running || busy;
    });
    if (st) Feel.rower(rowerShown(st, shown.input), running || busy);
    document.querySelectorAll("[data-output]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(shown.outputs.indexOf(b.dataset.output) >= 0));
      b.disabled = running || busy || shown.input === "fec";
    });
    setText("out-ant", shown.input === "fec" ? "Your rower sends it itself" : "Garmin watches, Zwift");

    // start button, with a line below it when there is something to say
    var run = $("run"), noOutput = outputsOf(choice).length === 0, note = ["", ""];
    setText("run", running ? "Stop connection" : busy ? "Starting…" : "Start connection");
    run.classList.toggle("stop", running);
    run.disabled = busy || prog.state === "STOPPING" || (!running && (noOutput || !st || !st.supervisor));
    var wk = running && st.live && st.live.workout;
    switch (prog.state) {
      case "CONNECTING": note = ["warn", "Connecting to the Pi…"]; break;
      case "RUNNING": note = ["ok", "Running" + (prog.since ? " since " + tHour(prog.since) : "") + "." + workoutHint(wk)]; break;
      case "STARTING": note = ["warn", "Starting…"]; break;
      case "STOPPING": note = ["warn", "Stopping…"]; break;
      case "BACKOFF": note = ["bad", "Restarting after an error"]; break;
      case "FATAL": case "EXITED": note = ["bad", "Stopped with an error, see the log on the System page"]; break;
      case "NO SUPERVISOR": note = ["bad", "PiRowFlo service not reachable"]; break;
      default: if (noOutput) note = ["warn", "Pick Bluetooth, ANT+ or both."];
    }
    // Connected: the tap on Ready takes the rower back to 0 (the pull that woke it doesn't count),
    // or the training is set on the Rowing page. FTMS rowers can't be reset: ready at once
    var rower = prog.state === "RUNNING" && st.live && st.live.rower || {}, rowing = !!wk && wk.state === "active";
    var up = rower.state === "connected" && !rowing, tap = up && rower.ready === "tap", ready = up && (!rower.ready || rower.ready === "ready");
    if (prog.state === "RUNNING" && rower.state && !up && !rowing) {
      note = ["warn", rower.state === "connecting" ? "Connecting to the rower…" : prog.input === "sr" ? "Pull the handle to wake the SmartRow." : prog.input === "s4" ? "Looking for the S4. Check the USB cable." : prog.input === "pmusb" ? "Looking for the PM5. Check the USB cable." : prog.input === "pmble" ? "Looking for the PM5. Turn on wireless on its screen." : prog.input === "fec" ? "Looking for the rower. Switch on its monitor." : "Looking for the rower…"];
    } else if (tap) note = ["", (prog.input === "sr" ? "Put the handle back, then tap READY. " : "Tap READY before you row. ") + "Nothing counts until then."];
    else if (up && !ready) note = ["warn", "Setting the rower back to 0…"];
    else if (ready) note = ["", ready && rower.monitor_workout ? "Using the workout on your S4 (" + rower.monitor_workout + ")." : "Your first pull starts the timer."];
    // A rower read directly has no other app in between, and nothing to reset: the tap on READY only says that
    // the app is next. An app needs Bluetooth
    var rowerName = up && ((st.live.connections || {}).input || {}).name || "";
    var direct = ready && ["ftms", "fec", "pmusb", "pmble"].indexOf(prog.input) >= 0 && (prog.input !== "ftms" || /^(EW-ST-|WP1500-C3)/i.test(rowerName));
    if (!up) toApp = false;
    var ask = direct && !toApp && prog.outputs.indexOf("ble") >= 0;
    $("go-keys").classList.toggle("ask", up);
    $("ready").hidden = !up || ready && !ask;
    $("ready").disabled = busy || !tap && !ask;
    setText("ready", up && !tap && !ask ? "One moment…" : "READY and go to your app");
    $("to-rowing").hidden = !up;
    $("ready-line").hidden = !ready || ask;
    setText("ready-line", !ready || ask ? "" : direct ? (toApp ? "Ready! Open your app and start rowing" : "Ready! To use an app, stop and turn on Bluetooth") :
      prog.input === "ftms" ? "Ready! Go back to the other app and start rowing" : "Ready! Go to your app and start rowing");

    $("run-hint").className = "state " + note[0];
    $("run-hint").hidden = !note[1];
    setHtml("run-hint", '<i class="dot"></i><span>' + esc(note[1]) + "</span>");

    // Stop session: ends the session on the Pi (FIT file) and tells FTMS apps; PiRowFlo keeps running
    var end = $("end-workout");
    end.hidden = !(wk && wk.state === "active");
    end.disabled = busy || prog.state !== "RUNNING";

    if (!st) return;
    renderSystem(st.system);
    setText("s-time", st.clock === "unset" || st.clock === "starting" ? (st.clock === "unset" ? "Not set, the date may be wrong" : "Waiting for the internet") : tDate(st.time) + ", " + tHour(st.time) + (st.clock === "page" ? ", from your phone or computer" : ", from the internet"));
    markSaver(st.screen);
    markHotspot(st.hotspot);
    markTrainer(st);
    drawTrainer();
    renderBackup();
    renderLive();
    renderDevices(st, running);
    renderDueNote(st);
    renderAthletes(st);
  }

  function stat(value, unit, label) {
    return '<div><dd class="num">' + value + (unit ? "<i> " + unit + "</i>" : "") + "</dd><dt>" + label + "</dt></div>";
  }

  function renderSystem(sys) {
    var up = sys.uptime_s, wifi = sys.wifi_dbm;
    var time = up == null ? ["–", ""] : up >= 86400 ? [Math.floor(up / 86400), up >= 172800 ? "days" : "day"] : up >= 3600 ? [Math.floor(up / 3600), "h"] : [Math.floor(up / 60), "min"];
    setHtml("s-stats", stat(sys.cpu_temp_c != null ? Math.round(sys.cpu_temp_c) : "–", "°C", "Temperature") +
      stat(wifi == null ? "–" : wifi >= -60 ? "Good" : wifi >= -72 ? "Fair" : "Weak", "", "Wi-Fi signal" + (wifi == null ? "" : ", " + wifi + " dBm")) +
      stat(time[0], time[1], "Running for"));
    setText("s-host", sys.hostname + ".local" + (sys.ip ? ", " + sys.ip : ", no network"));
    setText("s-model", sys.model || "–");
    setText("s-os", sys.os || "–");
    setText("s-kernel", sys.kernel || "–");
    setText("f-version", versionText(sys.version) || "–");
    var radios = sys.bluetooth_adapters || [], usb = radios.filter(function (r) { return r.usb; }).length, parts = [];
    if (usb < radios.length) parts.push("Built-in");
    if (usb) parts.push(usb + (usb === 1 ? " USB stick" : " USB sticks"));
    setText("c-bt", parts.join(" and ") || "Not found");
    setText("c-ant", sys.ant_dongle ? "Found" : "Not found");
  }

  // The connections one below the other: the rower, the heart rate and what the data goes to.
  // c: "connections" in the live file (rower program), null while stopped
  function renderConnections(st, c, live, running) {
    var shown = shownChoice(st), sys = st.system, wait = ["warn", "Waiting…"], start = ["", "Connects at start"];
    var ble = shown.outputs.indexOf("ble") >= 0, ant = shown.outputs.indexOf("ant") >= 0, rower, hr, out, antOut;
    var i = (c && c.input) || {}, name = LABELS[shown.input], bpm = live && live.heart_rate > 0 ? live.heart_rate + " bpm" : "";
    var fec = shown.input === "fec";      // the stick listens to the rower
    if (!running) {
      rower = fec && !sys.ant_dongle ? ["bad", "No USB stick found"] : ["s4", "pmusb"].indexOf(shown.input) < 0 ? start : (shown.input === "s4" ? sys.s4 || sys.s4_usb : sys.pm5_usb) ? ["", "Plugged in"] : ["none", "Not plugged in"];
      out = !(sys.bluetooth_adapters || []).length ? ["bad", "No Bluetooth found"] : ["", "Ready"];
      antOut = !sys.ant_dongle ? ["bad", "No USB stick found"] : ["", "Ready"];
      var one = chosen(st.devices, "hr"), stick = ant || fec;
      hr = st.devices.hr_source === "rower" ? ["none", shown.input === "sr" ? "Needs a strap" : "Not used"] : !one || !one.ant_number ? start : !stick ? ["none", "Not used, ANT+ is off"] : sys.ant_dongle ? start : ["bad", "No USB stick found"];
    } else if (!c) {           // starting, or an older rower program without connection data
      rower = live ? ["ok", "Receiving"] : wait;
      out = antOut = wait;
      hr = bpm ? ["ok", bpm] : wait;
    } else {
      name = i.name || LABELS[i.kind] || name;
      rower = { searching: ["warn", "Searching…"], connecting: ["warn", "Connecting…"], lost: ["bad", "Lost, reconnecting…"], resting: ["", "Resting, row to reconnect"],
                connected: i.data_age_s == null || i.data_age_s > 5 ? ["ok", "Connected, no data yet"] : ["ok", "Connected"] }[i.state] || (live ? ["ok", "Receiving"] : wait);
      if (i.drops) rower = [rower[0], rower[1] + " (" + i.drops + (i.drops === 1 ? " drop)" : " drops)")];
      var b = c.ble || {}, a = c.ant || {}, h = c.hr || {}, listens = a.enabled || a.state === "listening";
      out = b.clients && b.clients.length ? ["ok", b.clients.join(", ")] : ["", "Nothing connected"];
      antOut = { starting: ["warn", "Starting…"], error: ["bad", "Error, see the log"], broadcasting: ["ok", a.watch_heard ? "Watch heard" : "Broadcasting"] }[a.state] || wait;
      if (bpm) hr = ["ok", bpm + (h.source === "rower" ? " from the rower" : "")];
      else if (h.strap && h.strap.state === "connected") hr = ["warn", "Strap connected, no beat"];
      else if (h.strap && h.strap.wanted) hr = ["warn", "Searching…"];
      else if (h.choice === "ant" && !listens && !(h.strap && h.strap.state !== "off")) hr = ["warn", "Strap chosen, but ANT+ is off"];
      else hr = listens && a.hr_strap ? ["warn", "Strap paired, no beat"] : ["none", "No signal"];
    }
    // below them what is chosen on Devices, so it is clear before the start what gets connected
    var who = rowerShown(st, shown.input).name;
    var rows = [[name, rower, who === name ? "" : who], ["Heart rate", hr, strapLine(st, c, running)], ["Bluetooth", ble ? out : ["none", "Not used"]], ["ANT+", ant ? antOut : ["none", fec ? "From the rower to the watch" : "Not used"]]];
    Feel.chain(rows.map(function (r) {
      return '<li class="' + r[1][0] + '"><i aria-hidden="true"></i><b>' + esc(r[0]) + (r[2] ? "<small>" + esc(r[2]) + "</small>" : "") + "</b><span>" + esc(r[1][1]) + "</span></li>";
    }).join(""));
  }

  // --- Devices view: a card for the rower and one for the strap; the page below
  // them is about the one that is picked ---
  var KIND = { ftms: "FTMS rower", fec: "ANT+ rower", pmusb: "Concept2 over USB", pmble: "PM5 over Bluetooth", sr: "SmartRow", hr: "Heart rate strap", s4: "WaterRower over USB" };
  var DEV = { rower: { scan: "bt", q: "Known rowers", add: "Add a rower", tip: "Pull the handle first, so the rower wakes up." },
              hr: { scan: "ant", kind: "hr", q: "Known heart rate straps", add: "Add a strap", one: "strap", tip: "Put the strap on first, it only sends when it is worn." } };
  // devAdd: "rower", "sensor" or "hr", the list to add one from; devAsk: the row that asks how to connect; byHand: the form is open; scanStop: the connection is being stopped for a scan
  var devSel = "rower", devAdd = null, devAsk = null, byHand = false, devError = "", scanStop = false;

  function esc(t) {
    return String(t == null ? "" : t).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  // Only touched when it changes, so nothing typed, scrolled or animated in it starts again
  function setHtml(id, html) { var el = $(id); if (el.drawn !== html) { el.innerHTML = html; el.drawn = html; } }
  function bars(rssi) {
    // -50 dBm or better: 4 bars, -90 or worse: 1
    var n = rssi == null ? 0 : Math.max(1, Math.min(4, Math.round((rssi + 100) / 12.5))), out = "";
    for (var i = 1; i <= 4; i++) out += '<i class="' + (i <= n ? "on" : "") + '" style="height: ' + (0.25 + i * 0.3125) + 'rem"></i>';
    return '<span class="bars" role="img" aria-label="Signal ' + n + ' of 4">' + out + "</span>";
  }
  function savedById(store, id) {
    for (var i = 0; i < store.saved.length; i++) if (store.saved[i].id === id) return store.saved[i];
    return null;
  }
  // The strap that is chosen, null for the first one found
  function chosen(store, which) {
    if (store.modes[which] === "auto") return null;
    return store.saved.filter(function (d) { return d.kind === DEV[which].kind && d.default; })[0] || null;
  }
  function firstOne(which) { return "First " + DEV[which].one + " found"; }

  function rowerCard(st, store, c, running) {  // [name, class, status]
    var input = (c && c.input) || {}, kind = shownChoice(st).input, s4 = st.system.s4 || st.system.s4_usb;
    var who = rowerShown(st, kind).name;
    if (!c) {
      if (running) return [who, "warn", "Waiting…"];
      if (kind === "s4") return [who, "", s4 ? "Plugged in" : "Not plugged in"];
      if (kind === "pmusb") return [who, "", st.system.pm5_usb ? "Plugged in" : "Not plugged in"];
      return [who, "", "Connects at the next start"];
    }
    var rm = c.rower_mode || {};
    if (input.state === "connected") return [who, "ok", "Connected"];
    if (input.state === "connecting") return [who, "warn", "Connecting…"];
    if (input.state === "lost") return [who, "bad", "Lost, reconnecting…"];
    if (input.state === "resting") return [who, "", "Resting, row to reconnect"];
    return [who, "warn", rm.wanted && rm.wanted.length ? "Looking for " + rm.wanted.join(", ") : "Searching…"];
  }
  function strapOff(st) { var s = shownChoice(st); return s.input !== "fec" && s.outputs.indexOf("ant") < 0; }  // the stick isn't used
  function strapNow(c) { return c && c.hr && c.hr.strap && c.hr.strap.state !== "off" ? c.hr.strap : null; }      // over Bluetooth (hrstrap.py)
  function bleStrap(st) { var one = st.devices && chosen(st.devices, "hr"); return !!one && !one.ant_number && st.devices.hr_source !== "rower"; }
  function hrCard(st, store, c, running) {
    var b = strapNow(c), beat = running && st.live && st.live.values ? st.live.values.heart_rate : 0;
    if (b && b.state === "connected") return [nickFor(store, b.address, b.name) || b.name, beat > 0 ? "ok" : "warn", beat > 0 ? beat + " bpm" : "No beat"];
    if (b && b.wanted) return [b.wanted, b.state === "lost" ? "bad" : "warn", { connecting: "Connecting…", lost: "Lost, reconnecting…" }[b.state] || "Searching…"];
    if (!running && bleStrap(st)) return [chosen(store, "hr").nick, "", "Connects at the next start"];
    var a = c && c.ant, bpm = running && st.live && st.live.values ? st.live.values.heart_rate : 0, off = strapOff(st);
    if (!a || !(a.enabled || a.state === "listening")) {
      var one = chosen(store, "hr");
      return [one ? one.nick : firstOne("hr"), "", off && one ? "Not used, ANT+ is off" : running ? "Waiting…" : "Connects at the next start"];
    }
    if (a.hr_number || a.hr_strap) return [a.hr_number ? nickForHr(store, a.hr_number) || "Strap #" + a.hr_number : "Strap found", bpm > 0 ? "ok" : "warn", bpm > 0 ? bpm + " bpm" : "No beat"];
    return ["Not found yet", "warn", a.hr_wanted ? "Looking for " + a.hr_wanted : "Searching…"];
  }

  // The name on a card of Devices; the one that is looked for as long as none is found
  function pickedName(card, store, which) {
    var one = chosen(store, which);
    return card[0] === "Not found yet" || card[0] === "Strap found" ? one ? one.nick : firstOne(which) : card[0];
  }
  function strapLine(st, c, running) {
    var store = st.devices, one = chosen(store, "hr"), b = strapNow(c), a = (c && c.ant) || {};
    if (store.hr_source === "rower" || c && c.hr && c.hr.source === "rower") return "The rower's own";
    var way = b && b.state === "connected" ? "Bluetooth" : a.hr_number ? "ANT+" : one ? one.ant_number ? "ANT+" : "Bluetooth" : "";
    return pickedName(hrCard(st, store, c, running), store, "hr") + (way ? ", " + way : "");
  }

  function renderDevices(st, running) {
    var store = st.devices || { modes: {}, saved: [] };
    if (devAsked) { store.modes[devAsked.which] = devAsked.id ? "manual" : "auto"; if (devAsked.id) store.saved.forEach(function (d) { if (d.kind === DEV[devAsked.which].kind) d.default = d.id === devAsked.id; }); }
    var c = running && st.live ? st.live.connections : null;
    [["rower", rowerCard], ["hr", hrCard]].forEach(function (x) {
      var el = $("dev-" + x[0]), t = x[1](st, store, c, running);
      el.setAttribute("aria-pressed", String(devSel === x[0]));
      el.querySelector(".state").className = "state " + t[1];
      [["[data-n]", t[0]], ["[data-s]", t[2]]].forEach(function (y) { var e = el.querySelector(y[0]); if (e.textContent !== y[1]) e.textContent = y[1]; });
    });

    var dev = DEV[devSel], scans = st.scan || {}, scan = scans[dev.scan] || { state: "idle" };
    var anyScan = Object.keys(scans).some(function (k) { return scans[k].state === "running"; });
    setText("dev-q", dev.q);
    if ((devAdd === "sensor" ? "rower" : devAdd || devSel) !== devSel) devAdd = null;
    setText("rw-new", dev.add);
    $("rw-new").disabled = running || devAdd === devSel;
    $("rw-locked").hidden = !running;
    $("rw-part").hidden = !!devAdd;
    $("scan-part").hidden = !devAdd;
    $("hand-row").hidden = devAdd !== "rower" && devAdd !== "hr" || byHand;
    $("strap-form").hidden = devAdd !== "hr" || !byHand;
    $("known-form").hidden = devAdd !== "sensor";
    if (devAdd === "sensor") renderKnown(st);
    $("new-form").hidden = devAdd !== "rower" || !byHand;
    if (devSel === "rower") renderRowers(st, store, c, running);
    else renderThings(st, store, c, running, scan);
    if (devAdd === "rower" && byHand) renderNew(st);

    // what this session or the last scan found
    var rows = devSel === "hr" ? hrFound(st, c, running, scan) : rowerFound(st, c, running, scan);
    var used = {};
    rows.forEach(function (r) { r.saved = cable(r) ? savedById(store, r.id) : savedThing(store, r); if (r.saved) used[r.saved.id] = true; });
    var searched = !running && scan.state === "done" && !scan.cancelled, looking = scan.state === "running", left = Math.max(0, Math.ceil(scan.seconds - (st.time - scan.started)));
    if (devSel === "rower") store.saved.forEach(function (d) {
      if (!used[d.id] && ROWERS.indexOf(d.kind) >= 0) rows.push({ kind: d.kind, name: d.name, saved: d, far: cable(d) ? "Not plugged in" : searched && d.kind !== "fec" ? "Not in range" : "" });
    });
    var things = devSel !== "rower";
    if (devAdd && !things) rows = toAdd(st, rows);
    rows.sort(function (a, b) { return things ? !!a.saved - !!b.saved : !!a.home - !!b.home; });      // the new ones first
    var no = running ? "Nothing found yet." : scan.state === "running" ? "" :
      scan.state === "done" ? (devAdd === "sensor" ? noneFits : "Nothing found. " + dev.tip) : noRadio ? "No Bluetooth and no ANT+ USB stick found." : "Press Scan to look for what is nearby.";
    Feel.found(function () { setHtml("dev-list", (!devAdd ? [] : rows.map(function (r) { return things ? thingRow(r, rows) : addRow(r, rows, st); })).join("") || (no ? '<li class="empty">' + no + "</li>" : "")); }, scan);

    var noStick = devSel === "hr" && !st.system.ant_dongle, noRadio = noStick && !(st.system.bluetooth_adapters || []).length;
    setText("dev-tip", running ? "Changes apply at the next start. A scan needs the connection stopped." : byHand && things ? "" : noRadio ? "" : scan.state === "running" ? (devAdd === "rower" ? "" : "What is found is shown at once. ") + dev.tip + (noStick ? " Without the ANT+ stick only Bluetooth straps are found." : "") : devAdd === "rower" && rows.length ? "Which one do you want to connect? " + (rows.length > 1 ? "The strongest signal is most likely yours." : "") : (devAdd === "sensor" ? sensorTip(st) : "") + dev.tip);
    setText("scan", scanStop ? "Stopping…" : scan.stopping ? "Stopping…" : looking ? "Cancel, " + left + " s" : running ? "Stop and scan" : "Scan");
    // the same button cancels the scan; not in its first moment, so that a double tap doesn't end it at once
    $("scan").disabled = scanStop || noRadio || (looking ? scan.stopping || st.time - scan.started < 0.7 : anyScan);
    $("scan").classList.toggle("pri", !looking);
    $("scan").classList.toggle("cancel", looking);
    setText("scan-h", things ? (looking ? "Looking for " + dev.one + "s around you…" : rows.length ? dev.one[0].toUpperCase() + dev.one.slice(1) + "s found around you" : dev.add) : devAdd === "rower" ? (looking ? "Looking for rowers around you…" : rows.some(function (r) { return r.rssi != null || cable(r) && !r.far; }) ? "Rowers found around you" : "Add a rower") : devAdd ? "Add a sensor to " + rowerShown(st, shownChoice(st).input).name : "");
    $("add-cancel").hidden = !devAdd;
    setText("add-cancel", things ? "Cancel adding a new " + dev.one : devAdd === "rower" ? "Cancel adding a new rower" : "Cancel adding a new sensor");
    var error = devError || (scan.state === "error" ? "Scan failed: " + scan.error : "");
    setText("dev-error", error); $("dev-error").hidden = !error;
    var on = $("rw-list").querySelector('[aria-pressed="true"]');
    Feel.devices(devSel, devAdd ? "add " + devAdd + byHand : on ? JSON.stringify(on.dataset) : "");
  }
  function sensorTip(st) {      // what fits the rower
    var id = rowerShown(st, shownChoice(st).input).id, r = rowerList(st).filter(function (x) { return x.id === id; })[0];
    return r.takes && r.takes.text ? r.takes.text + " " : "";
  }
  function cable(r) { return r.kind === "s4" || r.kind === "pmusb"; }

  // The rowers: tap the one you row on. Its sensors and settings are beside the list
  function sensorId(r) {      // as maintenance.rower_id() has it
    if (r.saved) return cable(r) ? r.kind : r.saved.id;
    return cable(r) ? r.kind : r.changing ? r.kind + "-name-" + (r.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "x") : r.kind + "-" + String(r.address).replace(/:/g, "").toLowerCase();
  }
  function rowerWith(id) { return rowerList(last).filter(function (r) { return r.sensors.some(function (x) { return x.id === id; }); })[0]; }
  function savedFor(store, id) { return store.saved.filter(function (d) { return (d.kind === "s4" ? "s4" : d.id) === id; })[0]; }
  function isApart(store, r) {
    return r.sensors.some(function (x) { return (savedFor(store, x.id) || {}).apart || (store.apart_gone || []).indexOf(x.id) >= 0; });
  }
  // The list on the left. The settings of the one that is chosen are beside it, on a narrow screen right below it
  function drawPicks(html) {
    var part = $("rw-part"), list = $("rw-list"), narrow = matchMedia("(max-width: 860px)").matches;
    if (part.parentNode === list && (!narrow || list.drawn !== html)) $("scan-part").before(part);
    setHtml("rw-list", html);
    if (narrow && part.parentNode !== list) list.querySelector('[aria-pressed="true"]').after(part);
  }
  function renderRowers(st, store, c, running) {
    var all = rowerList(st), id = rowerShown(st, shownChoice(st).input).id, r = all.filter(function (x) { return x.id === id; })[0], html = all.map(function (x) {
      var about = [x.sensors.map(function (s) { return s.name === x.name ? KIND[s.kind] : s.name; }).join(", ") || "No sensor yet"].concat(isApart(store, x) ? "excluded from Progress" : [], x.maint ? "Maintenance on" : []);
      return '<button type="button" class="pick" data-rower="' + esc(x.id) + '" aria-pressed="' + (x === r) + '"' + (running ? " disabled" : "") + "><span><b>" + esc(x.name) + "</b>" + (x.place ? "<small>" + esc(x.place) + "</small>" : "") + "<small>" + esc(about.join(", ")) + '</small></span></button>';
    }).join("");
    drawPicks(html);

    var scan = (st.scan || {}).bt || {}, seen = {};
    rowerFound(st, c, running, scan).forEach(function (f) { f.saved = cable(f) ? savedById(store, f.id) : savedRower(store, f.kind, f.address, f.name); seen[sensorId(f)] = f; });
    setHtml("rw-part", '<div class="bar"><div><h2>' + esc(r.name) + "</h2>" + (r.place || r.water_range && r.water_l ? '<p class="hint">' + esc([r.place].concat(r.water_range && r.water_l ? r.water_l + " L of water" : []).filter(Boolean).join(", ")) + "</p>" : "") + '</div><div class="keys">' + (r.water_range ? '<button type="button" class="key" data-act="water">Water level</button>' : "") + '<button type="button" class="key" data-act="place">Location</button><button type="button" class="key" data-act="name">Rename</button></div></div><div class="rwblock"><h3>Connection</h3>' + (r.drawing ? '<div class="rwpic"><div class="mdraw" data-drawing="' + r.drawing + '">' + Feel.drawing(r.drawing).replace(/rw-tank/g, "d-tank") + '</div><svg class="rwleads" aria-hidden="true"></svg>' : "") + '<ul class="rows">' + (r.sensors.map(function (x) {
      var d = savedFor(store, x.id), f = seen[x.id], wire = cable(x);
      var state = x.id.indexOf("-hand-") > 0 ? null : f && f.inuse ? ["use", "In use"] : wire ? [f ? "use" : "", f ? "Plugged in" : "Not plugged in"] : f ? ["use", "In range"] : !running && scan.state === "done" && !scan.cancelled && x.kind !== "fec" ? ["", "Not in range"] : null;
      var how = x.id.indexOf("-hand-") > 0 ? "the first one found is taken" : wire ? f && f.detail || "USB cable" : d ? d.kind === "fec" ? "#" + d.address : d.match === "name" ? "found by its name" : d.address : "";
      return '<li data-kind="' + x.kind + '"><div class="line"><div class="grow"><b>' + esc(x.name) + "</b>" + (r.sensors.length > 1 && x.kind === shownChoice(st).input && x.picked !== false ? "<em>Selected</em>" : "") + "<small>" + esc(KIND[x.kind] + (how ? ", " + how : "")) + (state ? ' <span class="' + (state[0] || "far") + '">' + state[1] + "</span>" : "") + "</small></div>" +
        '<button type="button" class="key danger" data-act="drop" data-sensor="' + esc(x.id) + '" data-name="' + esc(x.name) + '" aria-label="Remove ' + esc(x.name) + '">Remove</button></div></li>';
    }).join("") || '<li class="empty">No sensor yet. Until you add one, PiRowFlo takes the first rower it finds.</li>') + "</ul>" + (r.drawing ? "</div>" : "") + '' + (r.takes && r.takes.own && r.sensors.length ? '<p class="hint">' + esc(r.takes.text) + "</p>" : '<div class="keys"><button type="button" class="key" data-act="sensor">Add a sensor</button></div>') + '</div><div class="rwblock"><h3>Options for this rower</h3>' + (r.sensors.length ? rowerSwitch("apart", "Count in Progress", "Use the trainings on this rower for your Progress page, FTP, VO2max and records. All trainings are saved, also when this is off.", !isApart(store, r)) : "") +
        rowerSwitch("maint", "Maintenance", "Reminders for this rower: cleaning, bolts, water.", r.maint, r.maint ? ' <a href="#maintenance">Open Maintenance</a>' : "") + "</div>" +
      (all.length > 1 ? '<div class="keys"><button type="button" class="key danger" data-act="remove">Forget this rower</button></div>' : ""));
    sensorLeads(r.drawing);
  }
  // the lines from the picture to the sensors, as on the Connections page; on a phone only the places
  function sensorLeads(drawing) {
    var svg = document.querySelector("#rw-part .rwleads"), pic = svg && svg.parentNode.querySelector(".mdraw");
    if (!pic || !pic.offsetWidth) return;
    // offset...: where they stand in the end, also while they still move in (feel.js)
    var k = pic.offsetWidth / 1080, right = pic.offsetLeft + pic.offsetWidth;
    var html = [].map.call(svg.parentNode.querySelectorAll("li[data-kind]"), function (li) {
      var at = Feel.sensorAt[drawing][li.dataset.kind], x = Math.round(pic.offsetLeft + (at[0] - 110) * k), y = Math.round(pic.offsetTop + (at[1] - 52) * k);
      return "<g>" + (li.offsetLeft >= right ? '<path d="M' + x + " " + y + "L" + (li.offsetLeft - 8) + " " + Math.round(li.offsetTop + li.offsetHeight / 2) + '"/>' : "") + '<circle cx="' + x + '" cy="' + y + '" r="5"/></g>';
    }).join("");
    if (svg.drawn !== html) { svg.innerHTML = html; svg.drawn = html; }
  }
  function rowerSwitch(act, name, text, on, more) {
    return '<div class="opt"><div><b>' + name + "</b><small>" + text + (more || "") + '</small></div><button type="button" class="switch" role="switch" aria-checked="' + on + '" data-act="' + act + '" aria-label="' + name + '"><i></i></button></div>';
  }
  // What can be added to the rower: what a scan finds or is plugged in, what is saved without a rower, and
  // the sensors of the other rowers
  var HAND = { s4: ["S4 Monitor"], sr: ["SmartRow (V1.00 to V3.10)", "SmartRow"], pmble: ["PM5, Bluetooth", "Concept2"], pmusb: ["PM5, USB cable", "Concept2"], ftms: ["Bluetooth (FTMS)", "FTMS rower"], fec: ["ANT+", "ANT+ rower"] };      // in the list, on the rower
  // the drop-down with every known sensor of the rower: what is on it already or can't be used yet is grey
  function renderKnown(st) {
    var id = rowerShown(st, shownChoice(st).input).id, r = rowerList(st).filter(function (x) { return x.id === id; })[0], water = r.takes.later.length;
    setHtml("known-kind", '<option value="" disabled selected>Choose…</option>' + r.takes.hand.map(function (k) {
      var there = r.sensors.some(function (x) { return x.kind === k && !(r.takes.several && /^WP1500-C3/i.test(x.name)); }), on = cable({ kind: k }) && rowerWith(k);
      var why = there ? "already on it" : k === "fec" && !st.system.ant_dongle ? "needs the ANT+ stick" : "";
      return '<option value="' + k + '"' + (why ? " disabled" : "") + ">" + esc(r.takes.names[k] ? r.takes.names[k] : r.takes.own ? "Its own Bluetooth" : water && k === "ftms" ? "Tablet that passes the SmartRow on" : HAND[k][0]) + (why ? ", " + why : on ? ", now on " + esc(on.name) : "") + "</option>";
    }).join("") + r.takes.later.map(function (n) { return "<option disabled>" + esc(n) + ", not supported yet</option>"; }).join("") + r.takes.scan.map(function (n) { return "<option disabled>" + esc(n) + ", press Scan to find it</option>"; }).join(""));
    $("known-add").disabled = !$("known-kind").value;
    $("known-hint").hidden = !$("known-kind").value || cable({ kind: $("known-kind").value });
  }
  var noneFits = "";      // why the list is empty
  function toAdd(st, rows) {
    var now = rowerShown(st, shownChoice(st).input).id, used = {}, on = rowerList(st).filter(function (o) { return o.id === now; })[0], no = devAdd === "sensor" && on.misfits || [];
    rows.forEach(function (r) { r.sensor = sensorId(r); r.home = rowerWith(r.sensor); used[r.sensor] = true; });
    if (devAdd === "sensor") rowerList(st).forEach(function (o) {
      o.sensors.forEach(function (x) { if (o.id !== now && !used[x.id]) rows.push({ kind: x.kind, name: x.name, sensor: x.id, home: o }); });
    });
    var not = rows.filter(function (r) { return r.rssi != null && no.indexOf(r.sensor) >= 0; }).map(function (r) { return r.saved ? r.saved.nick : r.name; });
    rows = rows.filter(function (r) { return no.indexOf(r.sensor) < 0; });      // what can't be on this rower (known_rowers.fits())
    var full = devAdd === "sensor" && on.takes && !on.takes.several && on.takes.hand.length && !on.takes.hand.some(function (k) { return !on.sensors.some(function (x) { return x.kind === k; }); });
    noneFits = devAdd !== "sensor" ? "" : (full ? on.name + " already has one of every kind that PiRowFlo can use. To change one, remove it first and then add the new one." : "Nothing found that fits " + on.name + ".") +
      (not.length ? " Nearby, but not for this rower: " + not.join(", ") + "." : "");
    return rows.filter(function (r) { return !r.home || r.rssi != null || devAdd === "sensor" && r.home.id !== now; }).map(function (r) { r.here = r.home && r.home.id === now; return r; });
  }
  function join(list, last) { return list.length < 2 ? list.join("") : list.slice(0, -1).join(", ") + last + list[list.length - 1]; }
  function aboutText(a) {      // known_rowers.py
    return a.text + (a.sends.length ? " Sends " + join(a.sends, " and ") + (a.lacks.length ? ", but no " + join(a.lacks, " and no ") : "") + "." : "") + (a.note ? " " + a.note : "") + (a.later === true ? " PiRowFlo can't use it yet." : a.tested === false ? " Not tested with PiRowFlo yet." : "");
  }
  function sensorOf(r) {
    return r.saved ? { kind: r.kind, sensor: r.sensor, name: r.saved.nick } : cable(r) ? { kind: r.kind, name: r.name } : { kind: r.kind, address: r.address, name: r.name, changing: r.changing };
  }
  // The ways to connect a rower that was found, to choose from; one way: nothing to ask.
  // An S4 and a SmartRow can be on the same rower, PiRowFlo can't know that
  function waysOf(r, rows, st) {
    var free = rows.filter(function (x) { return !x.home && x !== r && !x.far; }), other = r.kind === "s4" ? "sr" : r.kind === "sr" ? "s4" : "";
    var mate = other && free.filter(function (x) { return x.kind === other; }).sort(function (a, b) { return (b.rssi || 0) - (a.rssi || 0); })[0];
    if (mate) return { ask: "There is " + (other === "sr" ? "a SmartRow" : "an S4 Monitor") + " too. Is it on the same rower?", all: [
      { text: "Yes, both", sensors: [sensorOf(r), sensorOf(mate)] }, { text: "No, only the " + LABELS[r.kind], sensors: [sensorOf(r)] }] };
    var WAY = { pmusb: "USB cable", pmble: "Bluetooth", fec: "ANT+", ftms: "Bluetooth (FTMS)" };
    var kinds = [r.kind].concat(((r.about || {}).connect || []).filter(function (k) { return k !== r.kind && (k !== "fec" || st.system.ant_dongle); }));
    return { ask: "How do you want to connect it?" + (r.about && r.about.sends.indexOf("force curve") >= 0 && kinds.indexOf("fec") > 0 ? " The force curve needs the cable or Bluetooth." : ""), all: kinds.map(function (k) {
      var there = k === r.kind ? r : free.filter(function (x) { return x.kind === k; })[0];
      return { text: WAY[k] || LABELS[k], sensors: [there ? sensorOf(there) : { kind: k, hand: true }] };
    }) };
  }
  var ways = {};      // of the rows that are shown
  function addRow(r, rows, st) {
    var name = r.saved ? r.saved.nick : r.name, move = devAdd === "sensor" && r.home && !r.here, a = !r.home && r.about, way = devAdd === "rower" && !r.home ? waysOf(r, rows, st) : null;
    var near = rows.filter(function (x) { return x.rssi != null; }).sort(function (x, y) { return y.rssi - x.rssi; });
    if (way) ways[r.sensor] = { name: a && a.name || name, all: way.all };
    var what = way ? 'data-act="new" data-sensor="' + esc(r.sensor) + '"' : r.home || r.saved ? 'data-act="add" data-kind="' + r.kind + '" data-sensor="' + esc(r.sensor) + '" data-name="' + esc(name) + '"' : r.save.replace('data-act="save"', 'data-act="add"');
    return '<li><div class="line">' + (r.rssi == null && !cable(r) ? "" : bars(cable(r) ? r.far ? null : -50 : r.rssi)) + '<div class="grow"><b>' + esc(name) + "</b>" + (near.length > 1 && near[0] === r && r.rssi - near[1].rssi >= 6 ? '<em class="use">Closest to you</em>' : "") + "<small>" + esc(KIND[r.kind] + (r.home ? (move ? ", now on " : ", on ") + r.home.name : r.address ? ", " + (r.changing ? "found by its name" : r.address) : "")) +
      (r.far ? ' <span class="far">' + r.far + "</span>" : "") + "</small></div>" + (r.home && !move || a && a.later ? "" : '<button type="button" class="key" ' + what + (way && way.all.length > 1 ? ' aria-expanded="' + (devAsk === r.sensor) + '"' : "") + ">" + (move ? "Move to " + esc(rowerShown(st, shownChoice(st).input).name) : "Add") + "</button>") + "</div>" + (a ? (way && a.drawing ? '<div class="rwseen"><div class="mdraw" data-drawing="' + a.drawing + '" aria-hidden="true">' + Feel.drawing(a.drawing).replace(/rw-tank/g, "f-tank-" + esc(r.sensor)) + "</div>" : "<div>") + "<p>" + esc(aboutText(a)) + "</p></div>" : "") +
      (way && devAsk === r.sensor ? '<div class="ask"><b>' + way.ask + '</b><div class="keys">' + way.all.map(function (w, i) { return '<button type="button" class="key" data-act="way" data-sensor="' + esc(r.sensor) + '" data-i="' + i + '">' + esc(w.text) + "</button>"; }).join("") + "</div></div>" : "") + "</li>";
  }
  // a new rower by hand: its model, and below it the sensors that fit
  function renderNew(st) {
    var models = st.rower_models;
    setHtml("new-model", '<option value="" disabled selected>Choose…</option>' + models.map(function (m) { return '<option value="' + (m.id || "other") + '">' + esc(m.model) + "</option>"; }).join(""));
    var m = newModel(st), hand = m ? m.hand.filter(function (k) { return k !== "fec" || st.system.ant_dongle; }) : [];
    $("new-name").placeholder = m && m.name || "Hotel rower";
    setHtml("new-about", !m || !m.id ? "" : (m.drawing ? '<div class="rwseen"><div class="mdraw" data-drawing="' + m.drawing + '" aria-hidden="true">' + Feel.drawing(m.drawing).replace(/rw-tank/g, "n-tank") + "</div>" : "<div>") + "<p>" + esc(aboutText(m).trim()) + "</p></div>");
    $("new-sensors").hidden = !m;
    setHtml("new-sensors", "<legend>" + (hand.length > 1 ? "Which sensors does it have?" : "Its sensor") + "</legend>" + hand.map(function (k) {
      var on = cable({ kind: k }) && rowerWith(k);      // there is only one cable
      return '<label class="check"><input type="checkbox" value="' + k + '"' + (hand.length === 1 ? " checked" : "") + "><span>" + esc(hand.length > 1 ? HAND[k][0] : "Its own Bluetooth") + (k === "ftms" && m.id === "waterrower" ? "<small>A tablet that passes the SmartRow on</small>" : on ? "<small>Now on " + esc(on.name) + ", moves to this rower</small>" : "") + "</span></label>";
    }).join("") + (m ? m.later : []).map(function (n) { return '<label class="check off"><input type="checkbox" disabled><span>' + esc(n) + "<small>Not supported yet</small></span></label>"; }).join(""));
  }
  function newModel(st) { var id = $("new-model").value; return id ? st.rower_models.filter(function (m) { return (m.id || "other") === id; })[0] : null; }
  function addSensor(data) {
    var to = rowerShown(last, shownChoice(last).input);
    devAction("rower_add", { rower: to.id, kind: data.kind, sensor: data.sensor, address: data.address, name: data.name, changing: data.changing, hand: data.hand === "true" }).then(function (ok) {
      if (!ok) return;
      rowerInput[to.id] = data.kind; devAdd = null;
      if (ACTIVE.indexOf(last.program.state) < 0) Feel.chooseRower(to.id);
      render();
      toast(data.name + " is now on " + to.name + ".");
    });
  }
  function newRower(name, sensors, known, place) {
    return devAction("rower_new", { name: name, sensors: sensors, known: known, place: place }).then(function (ok) {
      if (!ok) return;
      var id = last.maintenance.current;
      if (sensors.length) rowerInput[id] = sensors[0].kind;
      devAdd = devAsk = null;
      Feel.chooseRower(id);
      $("rw-list").scrollIntoView({ behavior: "smooth", block: "nearest" });
      toast(rowerList(last).filter(function (r) { return r.id === id; })[0].name + " is added and selected.");
    });
  }

  // The straps work like the rowers: tap the one to connect to, no other is taken
  function pickButton(id, name, about, on, running) {
    return '<button type="button" class="pick" data-thing="' + esc(id) + '" aria-pressed="' + on + '"' + (running ? " disabled" : "") + "><span><b>" + esc(name) + "</b><small>" + esc(about) + "</small></span></button>";
  }
  function thingAddress(d) {
    var where = d.match === "name" || d.changing ? "found by its name" : d.address, n = d.ant_number || d.number;
    return n ? "ANT+ #" + n : d.kind === "hr" ? "Bluetooth, " + where : where;
  }
  function strapOwner(st, d) { return ((st.athletes || {}).athletes || []).filter(function (a) { return d.ant_number ? a.hr_strap === d.ant_number : a.hr_strap_bt === d.id; })[0]; }
  function renderThings(st, store, c, running, scan) {
    var dev = DEV[devSel], one = chosen(store, devSel), all = store.saved.filter(function (d) { return d.kind === dev.kind; });
    var any = !all.length && store.modes[devSel] !== "auto" ? "Remembered once you have rowed" : "Takes any " + dev.one + ", known or not";
    drawPicks(all.map(function (d) {
      var owner = strapOwner(st, d);
      return pickButton(d.id, d.nick, thingAddress(d) + (owner ? ", " + owner.name : ""), d === one, running);
    }).join("") + pickButton("", firstOne(devSel), any, !one, running));

    var found = hrFound(st, c, running, scan), live = running ? found[0] : null, row = "";
    function line(name, about, state) {
      return '<li><div class="line"><div class="grow"><b>' + esc(name) + "</b><small>" + esc(about) + (state ? ' <span class="' + (state[0] || "far") + '">' + state[1] + "</span>" : "") + "</small></div></div></li>";
    }
    if (one) {
      var f = found.filter(function (x) { return savedThing(store, x) === one; })[0];
      row = line(one.name, KIND[one.kind] + ", " + thingAddress(one) + (f && f.more ? ", " + f.more : ""), f ? ["use", f.inuse ? "In use" : running ? "Found" : "In range"] : !running && scan.state === "done" && !scan.cancelled ? ["", "Not in range"] : null);
    } else if (live) {
      var known = savedThing(store, live);
      row = line(known ? known.nick : live.name, KIND[live.kind] + ", " + thingAddress(live) + (live.more ? ", " + live.more : ""), live.inuse ? ["use", "In use"] : null);
    } else row = line(all.length ? "Any " + dev.one : "No " + dev.one + " yet", "PiRowFlo takes the first one it finds" + (store.modes[devSel] !== "auto" ? " and remembers it once you have rowed." : ", known or not."));
    var pinned = c && c.ant && c.ant.hr_mode === "pinned";
    var note = pinned ? "This one is fixed in the settings on the Pi, so the choice here is not used." : one && !one.ant_number ? "" : !st.system.ant_dongle ? (one ? "No ANT+ USB stick found, this strap needs it." : "No ANT+ USB stick found, so only Bluetooth straps are found.") : strapOff(st) ? (one ? "ANT+ is off, so this strap isn't used." : "ANT+ is off, so only Bluetooth straps are found.") + ' Turn it on under <a href="#connections">Connections</a>.' : "";
    var html = '<div class="bar"><div><h2>' + esc(one ? one.nick : firstOne(devSel)) + "</h2></div>" + (one ? '<div class="keys"><button type="button" class="key" data-act="name">Rename</button></div>' : "") + '</div><div class="rwblock"><h3>Connection</h3><ul class="rows">' + row + "</ul>" + (note ? '<p class="hint">' + note + "</p>" : "") + '</div><div class="rwblock"><h3>Options for the heart rate</h3>';
    var owner = one && strapOwner(st, one), source = store.hr_source || "auto";
    html += '<div class="opt stack"><b>Heart rate from</b><small>Auto takes the rower\'s own heart rate if it sends one, else the strap\'s.</small><div class="keys" role="group" aria-label="Heart rate from">' + [["auto", "Auto"], ["rower", "Rower"], ["ant", "Strap"]].map(function (x) {
      return '<button type="button" class="key" data-act="source" data-v="' + x[0] + '" aria-pressed="' + (x[0] === source) + '">' + x[1] + "</button>";
    }).join("") + "</div></div>" + '<div class="opt"><div><b>Athlete</b><small>' + (one ? owner ? esc(owner.name) + " is picked when this strap connects." : "Nobody has this strap yet. Give it to an athlete, and PiRowFlo picks that athlete by itself." : "A strap that belongs to an athlete picks that athlete.") + '</small></div><a class="key" href="#athletes">Athletes</a></div>';
    setHtml("rw-part", html + "</div>" + (one ? '<div class="keys"><button type="button" class="key danger" data-act="remove"' + (running ? " disabled" : "") + ">Forget this " + dev.one + "</button></div>" : ""));
  }
  function savedThing(store, r) { return r.number ? savedById(store, r.id) : savedRower(store, r.kind, r.address, r.name); }
  // a strap that a scan found
  function thingRow(r, rows) {
    var near = rows.filter(function (x) { return x.rssi != null; }).sort(function (x, y) { return y.rssi - x.rssi; });
    return '<li><div class="line">' + bars(r.rssi) + '<div class="grow"><b>' + esc(r.saved ? r.saved.nick : r.name) + "</b>" + (near.length > 1 && near[0] === r && r.rssi - near[1].rssi >= 6 ? '<em class="use">Closest to you</em>' : "") + "<small>" + esc(KIND[r.kind] + ", " + thingAddress(r) + (r.more ? ", " + r.more : "")) + "</small></div>" +
      (r.saved ? '<button type="button" class="key" data-act="choose" data-id="' + esc(r.saved.id) + '">Select</button>' : '<button type="button" class="key" ' + r.save + ">Add</button>") + "</div></li>";
  }
  var devAsked = null;      // the choice that is on its way to the Pi, so an older answer doesn't undo it
  function chooseThing(which, id) {
    var ask = devAsked = { which: which, id: id };
    devAdd = null; render();
    return devAction("choose", { which: which, id: id }).then(function (ok) { if (devAsked !== ask) return; devAsked = null; if (!ok) showError(devError); return pollNow().then(render); });
  }
  function addThing(which, body) {
    return devAction("save", body).then(function (ok) {
      if (!ok) return;
      devAdd = null; byHand = false; render();
      $("rw-list").scrollIntoView({ behavior: "smooth", block: "nearest" });
      toast(chosen(last.devices, which).nick + " is added and selected.");
    });
  }

  function saveAttrs(kind, attrs) {
    var a = 'data-act="save" data-kind="' + kind + '"';
    for (var k in attrs) a += " data-" + k + '="' + esc(attrs[k]) + '"';
    return a;
  }

  function rowerFound(st, c, running, scan) {
    var input = (c && c.input) || {};
    var rows = ((running ? c && c.seen : scan.found) || []).map(function (d) {
      return { kind: d.kind, name: d.name || d.address || KIND[d.kind], address: d.address, changing: d.changing, rssi: d.rssi, about: d.about,
        inuse: input.state === "connected" && input.kind === d.kind && ((input.address && input.address.toUpperCase() === d.address) || (d.changing && input.name === d.name)),
        save: saveAttrs(d.kind, { address: d.address, name: d.name, changing: d.changing ? "true" : "false" }) };
    });
    // the S4 is plugged in, not scanned: shown whenever the Pi sees it on USB, running or not
    var s4 = st.system.s4 || (st.system.s4_usb ? { port: st.system.s4_usb } : null);
    if (s4) rows.unshift({ kind: "s4", id: "s4-" + String(s4.serial || "USB").toLowerCase(), name: LABELS.s4, about: (st.on_usb || {}).s4, inuse: input.kind === "s4" && input.state === "connected",
      detail: s4.port, save: saveAttrs("s4", { address: s4.serial || "USB", name: LABELS.s4 }) });
    if (st.system.pm5_usb) rows.unshift({ kind: "pmusb", id: "pmusb", name: st.system.pm5_usb, about: (st.on_usb || {}).pmusb, inuse: input.kind === "pmusb" && input.state === "connected", save: saveAttrs("pmusb", { address: "USB", name: st.system.pm5_usb }) });
    return rows;
  }
  function hrFound(st, c, running, scan) {
    function row(number, maker, bpm, rssi, inuse) {
      var name = (maker ? maker + " " : "") + "HR strap #" + number;
      return { kind: "hr", id: "hr-" + number, number: number, name: name, rssi: rssi, inuse: inuse, more: bpm > 0 ? bpm + " bpm" : "", save: saveAttrs("hr", { ant_number: number, name: name }) };
    }
    function ble(d, bpm, inuse) {
      return { kind: "hr", name: d.name, address: d.address, changing: d.changing, rssi: d.rssi, inuse: inuse, more: bpm > 0 ? bpm + " bpm" : "", save: saveAttrs("hr", { address: d.address, name: d.name, changing: d.changing ? "true" : "false" }) };
    }
    var a = c && c.ant, b = strapNow(c);
    if (running && b && b.state === "connected") return [ble(b, st.live.values && st.live.values.heart_rate, true)];
    if (running) return a && a.hr_number ? [row(a.hr_number, a.hr_maker, st.live.values && st.live.values.heart_rate, -50, a.hr_strap)] : [];
    return (scan.found || []).map(function (d) { return d.ant_number ? row(d.ant_number, d.maker, d.bpm, d.rssi, false) : ble(d); });
  }

  function setSeg(id, value) {
    document.querySelectorAll("#" + id + " button").forEach(function (b) {
      b.setAttribute("aria-pressed", String((b.dataset.v || b.dataset.t) === value));
    });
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
      keepRower(data);
      if (last) { last.devices = data.devices; last.maintenance = data.maintenance; }
      return true;
    }).catch(function (e) { devError = e.message; return false; }).then(function (ok) { render(); return ok; });
  }

  function away() { return window.PiRowFloPages.rowing(); }      // Rowing or Progress is on the screen (pages.js)
  var VIEWS = ["connections", "athletes", "devices", "trainings", "maintenance", "system"];
  function showView() {
    if (away()) { VIEWS.forEach(function (v) { $("view-" + v).hidden = true; }); tFull = tCompare = null; tKept = {}; closeReset(); return; }
    var view = { "#devices": "devices", "#trainings": "trainings", "#maintenance": "maintenance", "#athletes": "athletes", "#system": "system",
                 "#settings": "system" }[location.hash] || "connections", one = /^#training=([\w-]+)$/.exec(location.hash), more = /^#compare=([\w,-]+)$/.exec(location.hash);
    if (one || more) view = "trainings";
    showFull(one && one[1]);
    showCompare(more && more[1]);
    VIEWS.forEach(function (v) { $("view-" + v).hidden = view !== v; });
    if (view !== "trainings") tKept = {};                       // an athlete's settings may change meanwhile
    // comparing: the list is there already, the Pi is needed for the trainings themselves
    if (view === "trainings" && !(more && trainings.length) || view === "system") loadTrainings();
    if (view === "maintenance") loadMaint();
    if (view === "system") loadBackup(); else closeReset();
    document.querySelectorAll(".tabs a").forEach(function (a) {
      if (a.dataset.view === view) { a.setAttribute("aria-current", "page"); setText("here", a.textContent.trim()); } else a.removeAttribute("aria-current");
    });
    if (view === "athletes") { $("me").setAttribute("aria-current", "page"); setText("here", "Athletes"); showAthlete(); }
    else { $("me").removeAttribute("aria-current"); $("ath-form").hidden = true; athEditing = null; }
    openMenu(false);
  }
  function openMenu(open) { $("tabs").classList.toggle("open", open); $("menu").setAttribute("aria-expanded", String(open)); }     // on a phone
  $("menu").addEventListener("click", function () { openMenu(this.getAttribute("aria-expanded") !== "true"); });
  function showLog(on) {  // System page: the log in place of the facts
    setSeg("s-show", on ? "log" : "about");
    $("s-about").hidden = on; $("log").hidden = $("log-keys").hidden = !on;
    if (on) $("log").scrollTop = $("log").scrollHeight;
  }
  document.querySelectorAll("#s-show button").forEach(function (b) { b.addEventListener("click", function () { showLog(b.dataset.v === "log"); }); });
  setSeg("s-show", "about");

  // --- data ---
  // Pushed live values (/api/live), only while PiRowFlo runs and the page is on the screen.
  // Without them (old browser, connection lost) the page keeps its values from the status poll.
  var stream = null, streamTriedAt = 0, pushed = null;
  function followLive() {
    var want = !!window.EventSource && !document.hidden && !behind() && !away() && !!last && ACTIVE.indexOf(last.program.state) >= 0;
    if (stream && (!want || stream.readyState === 2)) { stream.close(); stream = null; }
    if (!want || stream || Date.now() - streamTriedAt < 5000) return;
    streamTriedAt = Date.now();
    stream = new EventSource("/api/live");
    stream.onmessage = function (e) {
      pushed = JSON.parse(e.data);
      if (last && last.live) {
        var before = JSON.stringify([last.live.rower, last.live.workout]);
        usePushed(last);
        if (JSON.stringify([last.live.rower, last.live.workout]) === before) renderLive(); else render();
      }
    };
  }
  function usePushed(st) {  // the pushed values, unless this status answer is newer
    if (pushed && st.live && pushed.time >= st.live.time) {
      st.live.values = pushed.values;
      st.live.workout = pushed.workout;
      st.live.rower = pushed.rower;
    }
  }

  var pollTimer = null, polling = null;
  function behind() { return !!window.PiRowFloFull && window.PiRowFloFull.behind; }     // this page goes on in the full screen frame
  window.addEventListener("pirowflo-behind", followLive);
  function poll() {
    if (behind() || away()) return Promise.resolve();
    if (polling) return polling;
    clearTimeout(pollTimer);
    polling = getStatus().then(function () {
      polling = null;
      try { followLive(); render(); }
      catch (e) { console.error(e); }      // one answer that can't be shown must not stop the page
      var state = last && last.program.state;
      // a little faster while it starts or stops
      pollTimer = setTimeout(poll, document.hidden ? 5000 : state === "STARTING" || state === "STOPPING" ? 500 : 1000);
    });
    return polling;
  }
  function pollNow() { return polling ? polling.then(poll) : poll(); }  // an answer from after this moment

  function getStatus() {
    var known = rowerAsk && rowerAsk.known ? rowerAsk : null;
    return api("GET", "/api/status").then(function (data) {
      var first = !last;
      keepRower(data, known);
      last = data;
      window.PiRowFloPages.status(data);
      if (first && !tLoading) renderTrainings();      // the trainings can be here before the first status
      usePushed(data);
      // follow a choice made on the OLED screen (or on another phone)
      if (data.choice && !rowerAsk && Date.now() - choiceSentAt > 3000 && choice.outputs.length &&
          (data.choice.input !== choice.input || data.choice.outputs.slice().sort().join() !== choice.outputs.slice().sort().join())) {
        choice = { input: data.choice.input, outputs: data.choice.outputs.slice() };
        try { localStorage.setItem("pirowflo-choice", JSON.stringify(choice)); } catch (e) { /* ignore */ }
      }
      var state = data.program.state;
      var wk = data.live && data.live.workout;
      var endKey = wk && wk.state === "ended" ? wk.since + wk.reason : null;
      if (endKey && lastEnd !== null && endKey !== lastEnd) {
        lastEnd = endKey;
        if (wk.short) notSavedToast();
        else { savedToast(wk.reason); markSaved = true; setTimeout(loadTrainings, 3000); }
      }
      if (wk) endedShort = wk.state === "active" && !!wk.short;     // Stop connection now would not save it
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
      last = last ? Object.assign({}, last, { offline: true, supervisor: false, program: { state: "NO SUPERVISOR", outputs: [] } }) : null;
    });
  }

  function loadLog() {
    lastLogAt = Date.now();
    api("GET", "/api/log").then(function (data) {
      var el = $("log");
      $("log-raw").hidden = !data.raw;
      var atBottom = el.scrollTop + el.clientHeight >= el.scrollHeight - 8;
      // "2026-12-12 15:02:11,101 - adapters.ble - INFO - msg" -> "15:02:11 adapters.ble INFO msg"
      var text = (data.text || "").replace(/^\d{4}-\d\d-\d\d (\d\d:\d\d:\d\d),\d+ - /gm, "$1 ").replace(/ - (\w+) - /g, " $1 ");
      // once PiRowFlo stops, the log of the run that just ended stays here
      if (text && data.last) text = "(last run" + (data.program ? ": " + data.program.replace(/^pirowflo_/, "") : "") + ")\n" + text;
      el.textContent = text || (data.program ? "No output yet." : "No program has run yet.");
      if (atBottom) el.scrollTop = el.scrollHeight;
    }).catch(function () { /* the status poll shows connection problems */ });
  }

  function versionText(v) { return (v || "").replace(/(\d{4})-(\d\d)-(\d\d)$/, function (x, y, m, d) { return Dates.day(new Date(y, m - 1, d)); }); }

  // --- the update, step by step (updater/progress.py) ---
  var updAsked = null, updSeen = 0, updRuns = false;
  try { updSeen = Number(localStorage.getItem("pirowflo-update-seen")) || 0; } catch (e) { /* private mode */ }
  var UPD_STEPS = [["check", "Look for a new version"], ["packages", "System packages"], ["modules", "Python modules"], ["setup", "Set up PiRowFlo"], ["restart", "Restart the Pi"]];
  var UPD_WHY = {
    branch: "This Pi is on a test version, and only the normal version can update itself. Switch back to it first: git checkout master",
    changed: "Files of PiRowFlo were changed by hand on this Pi. Nothing was updated.",
    pull: "The new version could not be loaded. Is the Pi connected to the internet? Nothing was changed.",
    "no-git": "PiRowFlo was not installed with git, so it can't update itself.",
    install: "The new version is there, but installing it went wrong. Press Update PiRowFlo to try again.",
    password: "This Pi asks for a password, and this button can't type one. Install once by hand, after that the button works: cd ~/pirowflo && sudo ./install.sh",
    restarted: "The Pi was restarted before the update was finished. Press Update PiRowFlo to try again.",
    ended: "The update ended before it was finished. Press Update PiRowFlo to try again."
  };
  function updateNow() {      // what to show, or null
    var u = last && last.update;
    if (updAsked) {
      if (u && u.since !== updAsked.before) updAsked = null;
      else if (Date.now() - updAsked.at < 30000) return { state: "running", step: "check", seconds: Math.round((Date.now() - updAsked.at) / 1000) };
      else return { state: "stopped", step: "check", why: "start" };
    }
    return u && (u.state === "running" || u.since !== updSeen) ? u : null;
  }
  function renderUpdate() {
    var u = updateNow(), on = !!u && u.state === "running", off = on && last.offline, el = $("upd");
    if (updRuns && u && u.state === "done") { updRuns = false; location.reload(); return; }      // the pages are new too
    if (on) updRuns = true;
    $("btn-update").disabled = on || busy;
    $("btn-shutdown").disabled = on;                    // in the middle of it nothing would start any more
    setText("btn-update", on ? "Updating…" : "Update PiRowFlo");
    if (u) {
      var at = UPD_STEPS.map(function (s) { return s[0]; }).indexOf(off && u.step === "setup" ? "restart" : u.step), changes = u.changes ? u.changes + (u.changes === 1 ? " change" : " changes") : "";
      var head = on ? "Updating PiRowFlo" : u.state === "done" ? "PiRowFlo is updated" : u.state === "current" ? "You already have the newest version" : "The update stopped";
      var note = off ? (at === 4 ? "The Pi is restarting. This page comes back by itself." : "No answer from the Pi at the moment. This page keeps trying.") :
        on ? "Leave the Pi switched on. It takes a few minutes and ends with a restart." :
        u.state === "done" ? [changes, versionText(last.system.version)].filter(Boolean).join(", ") : u.state === "current" ? versionText(last.system.version) : UPD_WHY[u.why] || "It did not start. Please try again, or restart the Pi first.";
      setHtml("upd", '<div class="updhead"><div><h2>' + head + "</h2><p>" + esc(note) + "</p>" + (u.state === "stopped" && u.error ? '<p class="upderr">' + esc(u.error) + "</p>" : "") + "</div>" +
        (on ? '<span class="num" id="upd-time" aria-hidden="true"></span>' : '<button type="button" class="key" id="upd-close">OK</button>') + "</div>" +
        (u.state === "current" ? "" : "<ol>" + UPD_STEPS.map(function (s, i) {
          var is = u.state === "done" || i < at ? "done" : i > at ? "" : on ? "now" : "bad";
          return '<li class="' + is + '"' + (is === "now" ? ' aria-current="step"' : "") + "><i>" + (is === "done" ? ic("check") : "") + "</i><b>" + s[1] + "</b>" +
            (is === "now" && u.now && !off ? "<small>" + esc(u.now) + "</small>" : "") + "</li>";
        }).join("") + "</ol>"));
      if (on) setText("upd-time", clock(off ? Date.now() / 1000 - u.since : u.seconds));
    }
    el.hidden = !u;
  }
  $("upd").addEventListener("click", function (e) {
    if (!e.target.closest("#upd-close")) return;
    updAsked = null; updSeen = last && last.update ? last.update.since : 0;
    try { localStorage.setItem("pirowflo-update-seen", updSeen); } catch (x) { /* private mode */ }
    renderUpdate();
  });

  function action(path, body) {
    busy = true; showError(""); render();
    return api("POST", path, body).catch(function (e) { showError(e.message); })
      .then(pollNow)  // show the new state at once
      .then(function () { busy = false; render(); });
  }

  // --- events ---
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) followLive(); else { streamTriedAt = 0; pollNow(); }
  });
  $("rw-sensors").addEventListener("click", function (e) {
    var b = e.target.closest("[data-input]");
    if (!b) return;
    choice.input = b.dataset.input;
    if (last) rowerInput[rowerShown(last, choice.input).id] = choice.input;
    try { localStorage.setItem("pirowflo-rowers", JSON.stringify(rowerInput)); } catch (e) { /* private mode */ }
    save();
    if (b.dataset.sensor) pick(b.dataset.sensor); else render();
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
  $("ready").addEventListener("click", function () {
    if (last.live && (last.live.rower || {}).ready === "tap") { action("/api/ready", {}); return; }
    toApp = true;
    render();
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
      updAsked = { at: Date.now(), before: last && last.update ? last.update.since : 0 };
      action("/api/update", {}).then(function () {
        if (!$("error").hidden) updAsked = null;         // it says why there
        renderUpdate();
        $("upd").scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
    }
  });
  $("btn-shutdown").addEventListener("click", function () {
    if (confirm("Shut down the Raspberry Pi? Wait for the green light to stop before unplugging it.")) {
      action("/api/shutdown", {});
    }
  });
  document.querySelectorAll("[data-dev]").forEach(function (b) {
    b.addEventListener("click", function () { devSel = b.dataset.dev; devAdd = devAsk = null; byHand = false; devError = ""; render(); });
  });
  $("dev-list").addEventListener("click", function (e) {
    var b = e.target.closest("button[data-act]");
    if (!b) return;
    var act = b.dataset.act;
    if (act === "save") {
      addThing(devSel, { kind: b.dataset.kind, address: b.dataset.address, ant_number: b.dataset.ant_number ? Number(b.dataset.ant_number) : undefined, name: b.dataset.name, changing: b.dataset.changing });
    } else if (act === "choose") {
      chooseThing(devSel, b.dataset.id);
    } else if (act === "new") {
      var way = ways[b.dataset.sensor];
      if (way.all.length < 2) newRower(way.name, way.all[0].sensors);
      else { devAsk = devAsk === b.dataset.sensor ? null : b.dataset.sensor; render(); }
    } else if (act === "way") {
      var chosen = ways[b.dataset.sensor];
      newRower(chosen.name, chosen.all[Number(b.dataset.i)].sensors);
    } else if (act === "add") {
      addSensor(b.dataset);
    }
  });
  $("scan").addEventListener("click", function () {
    var what = DEV[devSel].scan, now = last && last.scan && last.scan[what];
    if (now && now.state === "running") {
      now.stopping = true;
      render();
      api("POST", "/api/scan/cancel", { what: what }).then(function (data) { last.scan = data.scan; }).catch(function (e) { devError = e.message; }).then(render);
      return;
    }
    var running = last && ACTIVE.indexOf(last.program.state) >= 0;
    var rowing = running && last.live && last.live.workout && last.live.workout.state === "active";
    if (rowing && !confirm("You are rowing. Stop the connection and scan? The session is saved.")) return;
    devError = "";
    scanStop = !!running;
    render();
    // the program and the scan need the same radio, so the connection stops first
    (running ? api("POST", "/api/stop", {}) : Promise.resolve()).then(function () {
      return api("POST", "/api/scan", { what: what });
    }).then(function (data) {
      if (last) last.scan = data.scan;
    }).catch(function (e) { devError = e.message; }).then(function () { scanStop = false; return pollNow(); }).then(render);
  });
  // the rowers
  function openAdd(what) {
    var scan = last && last.scan && last.scan[DEV[devSel].scan] || {};
    devAdd = what; devAsk = null; byHand = false; devError = "";
    render();
    $("scan-part").scrollIntoView({ behavior: "smooth", block: "nearest" });
    if (last && ACTIVE.indexOf(last.program.state) < 0 && scan.state !== "running") $("scan").click();
  }
  $("rw-list").addEventListener("click", function (e) {
    var thing = e.target.closest("button[data-thing]"), b = e.target.closest("button[data-rower]");
    if (thing) chooseThing(devSel, thing.dataset.thing || null);
    if (!b) return;
    if (b.dataset.rower) Feel.chooseRower(b.dataset.rower);
    devAdd = null; render();
  });
  matchMedia("(max-width: 860px)").addEventListener("change", function () { if (last) render(); });
  $("rw-new").addEventListener("click", function () { openAdd(devSel); });
  $("by-hand").addEventListener("click", function () {
    byHand = true;
    if (devAdd === "hr") { $("strap-form").reset(); render(); $("strap-name").focus(); return; }
    $("new-name").value = $("new-place").value = ""; $("new-model").value = ""; render(); $("new-name").focus();
  });
  $("strap-cancel").addEventListener("click", function () { byHand = false; render(); });
  $("strap-form").addEventListener("submit", function (e) {
    e.preventDefault();
    addThing("hr", { kind: "hr", ant_number: Number($("strap-number").value), name: $("strap-name").value.trim() || null });
  });
  $("new-cancel").addEventListener("click", function () { byHand = false; render(); });
  $("new-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var m = newModel(last);
    newRower($("new-name").value.trim() || m.name || "Rower", [].map.call($("new-sensors").querySelectorAll("input:checked"), function (x) { return { kind: x.value, hand: true, name: HAND[x.value][1] || HAND[x.value][0] }; }), m.id, $("new-place").value);
  });
  $("known-kind").addEventListener("change", function () { renderKnown(last); });
  $("known-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var k = $("known-kind").value;
    if (k) addSensor({ kind: k, name: HAND[k][1] || HAND[k][0], hand: "true" });
  });
  $("new-model").addEventListener("change", function () { renderNew(last); });
  $("add-cancel").addEventListener("click", function () { devAdd = null; devError = ""; render(); });
  $("rw-sensor").addEventListener("click", function () { devSel = "rower"; openAdd("sensor"); });
  function thingAct(b) {
    var act = b.dataset.act, d = chosen(last.devices, devSel);
    if (act === "source") devAction("hr_source", { source: b.dataset.v });
    else if (act === "name") {
      var nick = prompt("Name for " + d.nick, d.nick);
      if (nick !== null) devAction("rename", { id: d.id, nick: nick });
    } else if (act === "remove" && confirm("Forget " + d.nick + "?")) devAction("remove", { id: d.id });
  }
  $("rw-part").addEventListener("click", function (e) {
    var b = e.target.closest("button[data-act]");
    if (!b) return;
    if (devSel !== "rower") { thingAct(b); return; }
    var act = b.dataset.act, id = rowerShown(last, shownChoice(last).input).id, r = rowerList(last).filter(function (x) { return x.id === id; })[0], on = b.getAttribute("aria-checked") !== "true";
    if (act === "sensor") openAdd("sensor");
    else if (act === "name") {
      var name = prompt("Name for " + r.name, r.name);
      if (name !== null) devAction("rower_name", { rower: id, name: name });
    } else if (act === "place") {
      var place = prompt("Where is " + r.name + "? For example at home or the name of a hotel. Empty: no location.", r.place);
      if (place !== null) devAction("rower_place", { rower: id, place: place });
    } else if (act === "water") {
      var c3 = r.sensors.some(function (x) { return x.label === "C3 sensor" || /^WP1500-C3/i.test(x.name); });
      var level = prompt("Litres of water in the tank of " + r.name + ", " + r.water_range.join(" to ") + "." + (r.looks === "waterrower" ? "" : " Empty: not known.") +
        (c3 ? " The C3 sensor fits its watts to it (firmware 1.2 or newer)." : ""), r.water_l ? r.water_l : "");
      if (level !== null) devAction("rower_water", { rower: id, litres: level.trim() }).then(function (ok) { if (!ok) alert(devError); });
    } else if (act === "apart") devAction("rower_apart", { rower: id, on: !on });
    else if (act === "maint") devAction("rower_maint", { rower: id, on: on });
    else if (act === "drop") {
      if (confirm("Remove " + b.dataset.name + " from " + r.name + "? The metres and the trainings stay.")) devAction("rower_drop", { rower: id, sensor: b.dataset.sensor });
    } else if (act === "remove" && confirm("Forget " + r.name + "? Its sensors, metres and maintenance dates go too. Its trainings stay.")) {
      devAction("rower_remove", { rower: id }).then(function (ok) { if (ok) Feel.chooseRower(last.maintenance.current); });
    }
  });
  // --- Trainings view: sessions saved as FIT files on the Pi ---
  var PAGE = 20;
  function recallSel() { try { return sessionStorage.getItem("pirowflo-training"); } catch (e) { return null; } }     // back from the summary
  var trainings = [], tUsed = 0, tMaxBytes = 0, tShown = PAGE, tSel = recallSel(), tDetail = null, tLoading = false, tTotals = null, tListed = [];
  // filter: all, or one calendar week (Monday to Sunday) / month, offset 0 = the current one
  var tUnit = "all", tOffset = 0, tSort = "date";
  try { tUnit = localStorage.getItem("pirowflo-trainings-unit") || "all"; } catch (e) { /* private mode */ }

  function km(m) { return thousands(Math.round(m)) + " m"; }   // distances always in metres
  function metres(m) { return thousands(m) + "<i> m</i>"; }
  function hm(s) {  // 1 h 05 min / 25 min
    s = Math.round(s || 0);
    var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
    return h ? h + " h " + String(m).padStart(2, "0") + " min" : m + " min";
  }
  function sessionsText(n) { return n + (n === 1 ? " training" : " trainings"); }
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
    if (unit === "month") return Dates.month(r[2]);
    return Dates.range(r[2], new Date(r[3].getFullYear(), r[3].getMonth(), r[3].getDate() - 1));
  }
  var tAthlete = "";  // "" = there are no athletes
  function athleteOf(t) {     // the trainings of a removed athlete are with those of the guest
    return t.athlete && athleteStore().athletes.some(function (a) { return a.id === t.athlete.id; }) ? t.athlete.id : "guest";
  }
  function byAthlete() {
    return tAthlete ? trainings.filter(function (t) { return athleteOf(t) === tAthlete; }) : trainings;
  }
  // one kind of training: 5.000 m, 30 min, HIIT ..., External app (nothing started on the rowing
  // page, an app or watch was connected) or Just row; the list offers what this athlete has rowed
  var tWhat = "";
  function whatKeys() {
    var order = ["free", "app", "distance", "time", "pyramid", "hiit", "steps"], seen = {};
    byAthlete().forEach(function (t) { seen[t.what] = t; });
    var some = byAthlete().some(function (t) { return t.record; });
    if (tWhat === "records" ? !some : !seen[tWhat]) tWhat = "";
    var kinds = Object.keys(seen).sort(function (a, b) { return order.indexOf(a.split("-")[0]) - order.indexOf(b.split("-")[0]) || (a.split("-")[1] || 0) - (b.split("-")[1] || 0); });
    setHtml("t-what", '<option value="">All kinds</option>' + (some ? '<option value="records">Records</option>' : "") + kinds.map(function (k) { return '<option value="' + esc(k) + '">' + esc(kindName(seen[k])) + "</option>"; }).join(""));
    if ($("t-what").value !== tWhat) $("t-what").value = tWhat;
  }
  function filtered() {
    var list = byAthlete();
    if (tWhat) list = list.filter(function (t) { return tWhat === "records" ? t.record : t.what === tWhat; });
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
      setHtml(p[1], metres(x.m));
      setText(p[1] + "s", sessionsText(x.n) + ", " + hm(x.s));
    });
    var t = tTotals;
    if (t) {
      var mine = tAthlete ? (t.athletes || {})[tAthlete] : t;
            if (mine) {
        setText("ts-all-t", "Since " + dayText(mine.since));
        setHtml("ts-all", metres(mine.distance_m));
        setText("ts-alls", sessionsText(mine.sessions) + ", " + hm(mine.duration_s));
      } else {
        setText("ts-all-t", "In total"); setHtml("ts-all", metres(0)); setText("ts-alls", sessionsText(0));
      }
      setText("odo-dist", km(t.distance_m) + " in " + sessionsText(t.sessions));
      setText("odo-since", "Since " + dayText(t.since));
      setText("odo-time", [hm(t.duration_s), thousands(t.strokes) + " strokes", thousands(t.kcal) + " kcal"].join(", "));
    }
  }

  function tenths(s) {  // pace: m:ss.t
    if (!(s > 0)) return "–";
    var m = Math.floor(s / 60), r = s - m * 60;
    return m + ":" + (r < 10 ? "0" : "") + r.toFixed(1);
  }
  // The rower a training was made on: its name, or else what it was connected with
  function rowedOn(t) { return t.rowed_on || LABELS[t.interface] || "Rower"; }
  function rowedWith(t) { var by = t.sensor || LABELS[t.interface]; return rowedOn(t) + (t.rowed_on && by && t.rowed_on !== by ? " (" + by + ")" : ""); }
  var OUT = "Not counted for Progress, FTP, VO2max and your records";       // a rower with Count in Progress off (Devices)
  function tDate(t) { return Dates.day(new Date(t * 1000), true); }
  function tHour(t) { return Dates.time(new Date(t * 1000)); }
  function tError(msg) { var el = $("t-error"); el.textContent = msg || ""; el.hidden = !msg; }

  function mb(b) { return b >= 1e9 ? (b / 1e9).toFixed(1).replace(".0", "") + " GB" : b >= 10e6 ? Math.round(b / 1e6) + " MB" : (b / 1e6).toFixed(1) + " MB"; }

  function loadTrainings() {
    if (tLoading) return;
    tLoading = true;
    api("GET", "/api/trainings").then(function (data) {
      trainings = data.trainings || [];
      tAsked = {}; tPastAsked = {};                  // brings those fetched before up to date
      trainings.forEach(function (t) { if (t.id === tSel) fetchPast(t); });
      var t0 = trainings[0];
      if (t0 && markSaved) toastedId = t0.id;        // its pop-up came when the session ended
      else if (t0 && expectSave && t0.id !== toastedId && (t0.start + t0.duration_s) * 1000 > expectSave - 120000) {
        toastedId = t0.id; savedToast("stop", t0);     // saved by Stop connection
      } else if (expectSave && endedShort) notSavedToast();
      if (expectSave) endedShort = false;
      markSaved = false; expectSave = 0;
      tUsed = data.used_bytes || 0;
      tMaxBytes = data.max_bytes || 0;
      tTotals = data.totals || null;
      $("sw-protect").setAttribute("aria-checked", String(data.protect !== false));
      tError("");
      if (tSel && !trainings.some(function (t) { return t.id === tSel; })) { tSel = null; tDetail = null; }
      if (tFull && !tSel) location.replace("#trainings");               // deleted
      if (tSel && !tDetail) selectTraining(tSel);
    }).catch(function (e) { tError("Could not load the trainings: " + e.message); })
      .then(function () { tLoading = false; renderTrainings(); loadCompare(); });
  }

  function renderTrainings() {
    athleteKeys();
    var mine = byAthlete();
    if ($("view-trainings").classList.contains("tload")) {      // the places are held until all of it is there, then it builds up once
      if (!last || tTotals === null && $("t-error").hidden) return;
      if (mine.length && !tDetail && !tFull) {
        if (!mine.some(function (t) { return t.id === tSel; })) selectTraining(mine[0].id);
        return;
      }
      $("view-trainings").classList.remove("tload");
    }
    if (last && trainings.length && !tFull && !tPicked && !mine.some(function (t) { return t.id === tSel; })) {      // the panel shows one from the list
      tSel = null; tDetail = null;
      if (mine.length) { selectTraining(mine[0].id); return; }
    }
    renderStats();
    whatKeys();
    if ($("t-unit").value !== tUnit) $("t-unit").value = tUnit;
    if ($("t-sort").value !== tSort) $("t-sort").value = tSort;
    var list = filtered();
    $("t-period").hidden = tUnit === "all";
    if (tUnit !== "all") {
      var r = periodRange(tUnit, tOffset), sum = sumOf(list);
      setText("t-range", tOffset === 0 ? (tUnit === "week" ? "This week, " : "This month, ") + rangeLabel(tUnit, r) : rangeLabel(tUnit, r));
      var oldest = trainings.length ? trainings[trainings.length - 1].start : Date.now() / 1000;
      $("t-prev").disabled = r[0] <= oldest;
      $("t-next").disabled = tOffset >= 0;
      setText("t-sum", sessionsText(sum.n) + (sum.n ? ", " + km(sum.m) + ", " + hm(sum.s) + (sum.m > 0 ? ", " + tenths(sum.s * 500 / sum.m) + " /500 m" : "") : ""));
    }
    renderExport(list);
    var order = tPicked && picked();
    $("view-trainings").classList.toggle("choosing", !!tPicked);
    $("t-compare").setAttribute("aria-pressed", String(!!tPicked));
    var several = trainings.some(function (t) { return rowedOn(t) !== rowedOn(trainings[0]); });      // with one rower there is nothing to tell apart
    var rows = sorted(list).slice(0, tShown).map(function (t) {
      var at = order ? order.indexOf(t) : -1;
      return '<li><button type="button" class="trow' + (at >= 0 ? " c" + (at + 1) : "") + '" data-id="' + esc(t.id) + '" aria-pressed="' + (order ? at >= 0 : t.id === tSel) + '">' + (order ? '<span class="box">' + ic("check") + "</span>" : "") + '<span class="day"><b>' + esc(tDate(t.start)) + '</b>' + (t.apart ? '<small title="' + OUT + '">Not counted</small>' : "") + '</span><span class="kind' + (t.record ? " best" : "") + '" title="' + esc(whatName(t)) + '">' + esc(whatName(t)) + (t.record ? STAR : "") + (several ? "<small>" + esc(rowedOn(t)) + "</small>" : "") + '</span><span class="num">' + thousands(t.distance_m) + '<i> m</i></span><span class="num">' + clock(t.duration_s) + '</span><span class="num">' + (t.pace_s > 0 ? clock(t.pace_s) : "–") +
        '</span><span class="num">' + (tSort === "tss" ? (t.tss != null ? Math.round(t.tss) : "–") + "<i> TSS</i>" : (t.avg_watts || "–") + "<i> W</i>") + "</span></button></li>";
    });
    if (!rows.length) rows.push('<li class="empty">' + (trainings.length ? (tWhat === "records" ? "No record" : "No training" + (tWhat ? " of this kind" : "")) + (tUnit === "all" ? " for this athlete" : " in this " + tUnit) + "." :
      "No trainings yet. Start rowing: when you stop (or rest for 5 minutes, or reset the monitor) the training is saved here with a FIT file.") + "</li>");
    Feel.list(function () { setHtml("t-list", rows.join("")); });
    $("t-head").hidden = !list.length || !!order;
    $("t-head").lastElementChild.textContent = tSort === "tss" ? "Load" : "Power";
    setText("t-count", trainings.length ? trainings.length + " saved, " + mb(tUsed) + " of " + mb(tMaxBytes) + " used. When it is full, the oldest go first." : "");
    $("t-more").hidden = tShown >= list.length;
    renderDetail();
    tListed = sorted(list).slice(0, tShown).map(function (t) { return t.id; });
    fetchListed(tListed);
  }

  // Download all trainings of the list (athlete, kind and week, month or all time) as one ZIP: the
  // button opens a line with the choice between the two kinds of FIT files
  var tExport = false;
  function renderExport(list) {
    var n = list.length, strokes = list.filter(function (t) { return t.rowing_fit; }).length;
    if (!n) tExport = false;
    $("t-get").disabled = !n;
    $("t-get").setAttribute("aria-expanded", String(tExport));
    setText("t-get-text", n ? "Download " + n : "Download");
    $("t-get").setAttribute("aria-label", "Download " + sessionsText(n));
    $("t-export").hidden = !tExport;
    if (!tExport) return;
    setText("tx-title", "Download " + sessionsText(n) + " as one ZIP file");
    setText("tx-note", strokes === n ? "Which files do you want?" : !strokes ? "Rowing FIT is not possible: " + (n === 1 ? "this training has" : "these trainings have") + " no saved strokes." :
      "Rowing FIT has only " + strokes + " of the " + n + ": " + (n - strokes === 1 ? "one older training has" : (n - strokes) + " older trainings have") + " no saved strokes.");
    $("tx-fit").href = exportUrl("fit");
    if (strokes) { $("tx-rowing").href = exportUrl("rowing"); $("tx-rowing").removeAttribute("aria-disabled"); }
    else { $("tx-rowing").removeAttribute("href"); $("tx-rowing").setAttribute("aria-disabled", "true"); }
  }
  function exportUrl(kind) {
    var q = ["kind=" + kind];
    if (tAthlete) q.push("athlete=" + encodeURIComponent(tAthlete));
    var name = [];      // of the file: 12-2026-5000m
    if (tUnit !== "all") {
      var r = periodRange(tUnit, tOffset), first = Dates.file(r[2]);
      q.push("from=" + r[0], "to=" + r[1]);
      name.push(tUnit === "month" ? String(r[2].getMonth() + 1).padStart(2, "0") + "-" + r[2].getFullYear() : first + "-to-" + Dates.file(new Date(r[3].getFullYear(), r[3].getMonth(), r[3].getDate() - 1)));
    }
    if (tWhat) {
      var w = tWhat.split("-");
      q.push("what=" + tWhat);
      name.push(w[0] === "distance" ? w[1] + "m" : w[0] === "time" ? Math.round(w[1] / 60) + "min" : { free: "just-row", app: "external-app" }[w[0]] || w[0]);
    }
    if (name.length) q.push("period=" + name.join("-"));
    return "/api/trainings/export?" + q.join("&");
  }

  var STAR = '<svg class="recstar" viewBox="0 0 24 24" role="img" aria-label="Your record"><title>Your record</title><path d="M12 2.5l2.8 6 6.6.8-4.9 4.5 1.3 6.5L12 17l-5.8 3.3 1.3-6.5-4.9-4.5 6.6-.8z"/></svg>';
  // What was rowed, as on the rowing page: 5.000 m, 30 min, HIIT ...
  function kindName(t) {
    return t.kind === "distance" && t.target ? thousands(t.target) + " m" : t.kind === "time" && t.target ? Math.round(t.target / 60) + " min" :
      { pyramid: "Pyramid", hiit: "HIIT", steps: "Own steps" }[t.kind] || (t.what === "app" ? "External app" : "Just row");
  }

  var BLOCKS = { hiit: true, pyramid: true, steps: true };      // made of parts, the numbers are of the hard ones
  // The name you gave it, else the kind with its blocks. Below it in the details: what exactly was rowed
  function whatName(t) { return t.name || kindName(t) + (t.about ? ", " + t.about.split(",")[0] : ""); }
  function titleHtml(t, who) { return esc((t.name || kindName(t)) + who) + (t.about ? "<small>" + esc((t.name ? kindName(t) + ", " : "") + t.about) + "</small>" : ""); }

  // The trainings in the list are fetched ahead, a few at a time, so that a tap shows one at once
  var tKnown = {}, tAsked = {}, tAsking = false, AHEAD = 10;
  function fetchListed(ids) {
    if (tAsking || location.hash.indexOf("#training") !== 0) return;
    ids = ids.filter(function (id) { return !tAsked[id]; }).slice(0, AHEAD);
    if (!ids.length) return;
    tAsking = true;
    ids.forEach(function (id) { tAsked[id] = true; });
    api("GET", "/api/trainings/some?ids=" + ids.join(",")).then(function (data) {
      data.trainings.forEach(function (d) { tKnown[d.id] = d; });
    }).catch(function () { /* a tap fetches it itself */ }).then(function () { tAsking = false; fetchListed(tListed); });
  }

  function selectTraining(id) {
    var known = tKnown[id];
    tSel = id;
    if (known) tDetail = known;
    trainings.forEach(function (t) { if (t.id === id) fetchPast(t); });
    try { sessionStorage.setItem("pirowflo-training", id); } catch (e) { /* private mode */ }
    api("GET", "/api/trainings/" + encodeURIComponent(id)).then(function (data) {
      if (tSel === id) { tDetail = tKnown[id] = data; renderTrainings(); if (coached(data)) compared(data).catch(function () { /* the full page says so */ }); }
    }).catch(function (e) { tError("Could not load the training: " + e.message); if (tFull) location.replace("#trainings"); });
    renderTrainings();
  }

  // What a summary (rowing.js) needs besides the training: all rows of its athlete. Fetched once per
  // athlete, so that the button opens the summary at once.
  var tPast = {}, tPastAsked = {};
  function rowerOf(t) { return t.athlete ? t.athlete.id : "guest"; }
  function fetchPast(t) {
    var who = rowerOf(t);
    if (!tPastAsked[who]) tPastAsked[who] = api("GET", "/api/rowing?training=" + encodeURIComponent(t.id)).then(function (data) { tPast[who] = data; })
      .catch(function () { delete tPastAsked[who]; /* the summary fetches it itself */ });
    return tPastAsked[who];
  }
  window.PiRowFloPages.ahead = function (id) {
    var d = tKnown[id], past = d && d.rowing && tPast[rowerOf(d)];
    return past ? { training: d, rowing: past } : null;
  };
  // Tapped before that is here: this page stays on the screen until it is, but no longer than 2 s,
  // and the button says so
  var tOpening = null, tOpen = false;
  function openSummary(e, link, id) {
    if (tOpen || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || window.PiRowFloPages.ahead(id)) { tOpening = null; return; }
    e.preventDefault();
    if (tOpening === id) return;                                    // tapped twice
    link.style.minWidth = link.offsetWidth + "px";                   // the other buttons stay where they are
    link.textContent = "Opening…";
    link.setAttribute("aria-busy", "true");
    var late = new Promise(function (go) { setTimeout(go, 2000); });
    tOpening = id;
    Promise.race([fetchPast(tKnown[id] || tDetail), late]).then(function () {
      if (!link.isConnected) link = document.querySelector('[data-summary="' + id + '"]');      // the panel was drawn again
      else { link.removeAttribute("aria-busy"); link.textContent = "Summary"; link.style.minWidth = ""; }
      var still = tOpening === id && !away() && tSel === id && link;      // nothing else was opened
      if (tOpening === id) tOpening = null;
      if (still) { tOpen = true; link.click(); tOpen = false; }
    });
  }

  // One training over the whole page (#training=<id>): its numbers, graphs and zones, without the list and the menu
  var tFull = null, tFromList = false, tListY = 0;
  function showFull(id) {
    var was = tFull;
    tFull = id;
    if (!id) Feel.opened(null);
    document.body.classList.toggle("one", !!id);
    if (id && id !== tSel) selectTraining(id); else if (id || was) renderDetail();
    if (id && !was) window.scrollTo(0, 0);
    if (!id && was) { window.scrollTo(0, tFromList ? tListY : 0); tFromList = false; }
  }
  function openFull(id) { tFromList = true; tListY = window.scrollY; location.hash = "#training=" + encodeURIComponent(id); }
  function leaveFull() { if (tFromList) history.back(); else location.replace("#trainings"); }

  // --- Comparing: two to four trainings ticked in the list (tPicked, their ids; null = not choosing),
  // then side by side on a page of their own (#compare=<id>,<id>), drawn by compare.js ---
  var tPicked = null, tCompare = null, tCompared = "", tKept = {}, tKeeping = Promise.resolve();      // tKept: id -> [the training, its graphs] once the Pi has sent them
  function byId(id) { return trainings.filter(function (t) { return t.id === id; })[0]; }
  function picked() { return trainings.filter(function (t) { return tPicked.indexOf(t.id) >= 0; }); }      // newest first, as its colour is given
  // Fetched when it is ticked, so that the page is there at once; one after the other: a Pi Zero has little to spare
  function keep(id) {
    var url = "/api/trainings/" + encodeURIComponent(id), into = tKept;
    if (!into[id]) {
      into[id] = tKeeping.then(function () {
        return Promise.all([api("GET", url), api("GET", url + "/graphs").catch(function () { return null; })]);
      });
      tKeeping = into[id].catch(function () { delete into[id]; });      // asked for again by the page
    }
    return into[id];
  }
  function choose(ids) {
    var was = !!tPicked;
    tPicked = ids;
    if (ids) { ids.forEach(keep); tExport = false; }
    renderTrainings();
    if (was !== !!ids) Feel.picking(!!ids);
  }
  function tick(id) {
    var at = tPicked.indexOf(id);
    if (at >= 0) tPicked.splice(at, 1); else if (picked().length < PiRowFloCompare.MOST) { tPicked.push(id); keep(id); } else toast("Up to four trainings at once. Take one out first.");
    renderTrainings();
  }
  function renderPick() {
    var order = picked(), first = byId(tPicked[0]), tips = [], n = order.length;
    var like = !first || first.what === "free" || first.what === "app" ? [] : byAthlete().filter(function (t) { return t.what === first.what && t !== first; });
    function tip(name, t) { if (t && tPicked.indexOf(t.id) < 0 && !tips.some(function (x) { return x[1] === t; })) tips.push([name, t]); }
    if (first) {
      tip("The " + kindName(first) + " before", like.filter(function (t) { return t.start < first.start; })[0]);
      tip("Your fastest other " + kindName(first), like.filter(function (t) { return t.pace_s > 0; }).sort(function (a, b) { return a.pace_s - b.pace_s; })[0]);
      tip("Your first " + kindName(first), like[like.length - 1]);
    }
    setHtml("t-pick", '<div><h2>Compare trainings</h2><p class="hint">Tick two to four in the list, of any kind.</p></div><ul class="chosen">' + order.map(function (t, i) {
      return "<li>" + PiRowFloCompare.mark(i) + "<div><b>" + esc(whatName(t)) + "</b><small>" + esc(tDate(t.start) + ", " + tHour(t.start)) + '</small></div><span class="num">' + clock(t.duration_s) + '</span><button type="button" class="x" data-tick="' + esc(t.id) + '" aria-label="Take out ' + esc(tDate(t.start)) + '">×</button></li>';
    }).join("") + (n < 2 ? '<li class="free">' + (n ? "Tick one more" : "Nothing ticked yet") + "</li>" : "") + "</ul>" +
      (tips.length && n < PiRowFloCompare.MOST ? '<section class="sugg"><h3>Or add quickly</h3>' + tips.map(function (x) { return '<button type="button" class="key" data-tick="' + esc(x[1].id) + '"><span>' + esc(x[0]) + "</span><span>" + esc(tDate(x[1].start)) + ", " + clock(x[1].duration_s) + "</span></button>"; }).join("") + "</section>" : "") +
      '<div class="gobar"><button type="button" class="key" data-pick="cancel">Cancel</button><button type="button" class="key pri" data-pick="go"' + (n < 2 ? " disabled" : "") + ">Compare" + (n > 1 ? " " + n + " trainings" : "") + "</button></div>");
  }
  function showCompare(ids) {
    var was = tCompare;
    tCompare = ids ? ids.split(",").slice(0, PiRowFloCompare.MOST) : null;
    if (ids) document.body.classList.add("one");
    $("t-cmp").hidden = !ids;
    if (ids && tCompared !== ids) {
      $("t-cmp").classList.add("wait");
      setText("c-title", tCompare.length + " trainings");
      setText("c-verdict", "Loading the trainings…");
    }
    if (ids) { if (!was) window.scrollTo(0, 0); if (trainings.length) loadCompare(); }
    else if (was) { window.scrollTo(0, tFromList ? tListY : 0); tFromList = false; tCompared = ""; }
  }
  function loadCompare() {
    if (!tCompare || tCompared === tCompare.join()) return;
    var ids = tCompare.join(), rows = trainings.filter(function (t) { return tCompare.indexOf(t.id) >= 0; });
    if (rows.length < 2) { if (!tLoading) location.replace("#trainings"); return; }        // deleted
    tCompared = ids;
    Promise.all(rows.map(function (t) { return keep(t.id); })).then(function (got) {
      if (!tCompare || tCompare.join() !== ids) return;
      $("t-cmp").classList.remove("wait");
      PiRowFloCompare.draw(rows.map(function (t, i) {
        return { d: got[i][0], g: got[i][1], what: t.what, kind: whatName(t), type: t.kind, day: tDate(t.start), hour: tHour(t.start), rower: rowedWith(t) };
      }));
    }).catch(function (e) { tCompared = ""; if (tCompare && tCompare.join() === ids) { tError("Could not load the trainings: " + e.message); location.replace("#trainings"); } });
  }
  function leaveCompare() { if (tFromList) history.back(); else location.replace("#trainings"); }
  $("t-compare").addEventListener("click", function () { choose(tPicked ? null : tSel ? [tSel] : []); });
  $("c-back").addEventListener("click", leaveCompare);
  $("c-change").addEventListener("click", function () { var ids = tCompare.slice(); leaveCompare(); choose(ids); });
  $("t-pick").addEventListener("click", function (e) {
    var b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.tick) { tick(b.dataset.tick); return; }
    var ids = picked().map(function (t) { return t.id; });
    choose(null);
    if (b.dataset.pick === "go") { tFromList = true; tListY = window.scrollY; location.hash = "#compare=" + ids.join(); }
  });

  function renderDetail() {
    $("t-pick").hidden = !tPicked; $("td-one").hidden = !!tPicked;
    if (tPicked && !tFull) { $("t-detail").hidden = false; $("view-trainings").classList.remove("single"); $("t-full").hidden = true; renderPick(); return; }
    var d = tDetail && tDetail.id === tSel ? tDetail : null;
    if (!d && tSel && trainings.length && !$("t-detail").hidden) return;     // keeps the one before until this one is here
    $("t-detail").hidden = !d;
    $("view-trainings").classList.toggle("single", !d);
    if (!d) return;
    var row = trainings.filter(function (t) { return t.id === d.id; })[0] || d, dash = "–";
    setHtml("td-title", titleHtml(row, d.athlete && d.athlete.id !== tAthlete ? ", " + d.athlete.name : ""));
    setText("td-when", tDate(d.start) + ", " + tHour(d.start) + ", " + rowedOn(d));
    ["td-out", "tf-out"].forEach(function (id) { setText(id, row.apart ? OUT + ", as set for this rower on Devices." : ""); $(id).hidden = !row.apart; });
    var dist = thousands(d.distance_m), time = clock(d.duration_s), long = dist.length + time.length;
    $("td-huge").className = "huge num" + (long > 12 ? " longer" : long > 10 ? " long" : "");
    setHtml("td-huge", "<span>" + dist + "<i> m</i></span><span>" + time + "</span>");
    setHtml("td-stats", stat(tenths(d.pace_s), "/500 m", "Pace") + stat(d.avg_watts || dash, "W", "Power") + stat(d.avg_hr || dash, "bpm", "Heart rate") + stat(spmOf(d.avg_spm), "spm", "Stroke rate"));
    setHtml("td-charts", charts(d));
    setHtml("td-acts", summaryKey(d) + '<button type="button" class="key pri" data-open>Details</button>' + files(d));
    Feel.training(d.id);
    $("t-full").hidden = !tFull;
    if (!tFull) return;
    setHtml("tf-title", $("td-title").innerHTML);
    setText("tf-when", $("td-when").textContent);
    setHtml("tf-acts", summaryKey(d) + '<button type="button" class="key" data-compare>Compare</button>' + files(d));
    var kg = wattsPerKg(d), beat = wattsPerBeat(d);
    $("tf-stats").classList.toggle("more", !!(kg || beat));
    setHtml("tf-stats", stat(dist, "m", "Distance") + stat(time, "", "Time") + stat(tenths(d.pace_s), "/500 m", "Pace") + stat(spmOf(d.avg_spm), "spm", "Stroke rate") +
      stat(d.avg_watts || dash, "W", "Power") + (kg && stat(kg, "W/kg", "Power per kg")) + stat(d.avg_hr || dash, "bpm", "Heart rate") + (beat && stat(beat, "W/bpm", "Watts per beat")));
    drawGraphs(d);
    var curves = (forceOf(d) ? forceNumbers(forceOf(d), d.rowing.type) : "") + powerCurve(d);
    setHtml("tf-curves", curves);
    $("tf-curves").hidden = !curves;
    setHtml("tf-zones", zonesOf(d));
    setHtml("tf-numbers", allNumbers(d));
    drawTrainer();
    showDown();
    Feel.opened(d.id, !!row.record);
  }

  // The trainer (rowing-trainer.js) as the last part of the full page, as in the summary. Nothing of it
  // while it is off (System page), or for a training without force curves or without its seconds
  var coach = { id: "", sizes: "", data: null, box: -1, slow: true, fault: -1 };
  var coachKept = {};         // what the Pi worked out: it takes a Pi Zero some seconds, so it is asked for with the tap in the list already
  function coached(d) { return !!d && !!forceOf(d) && !!last && !!last.trainer && last.trainer !== "off"; }
  function compared(d) {
    var key = d.id + " " + window.athleteSizes(last);
    if (!coachKept[key]) {
      coachKept[key] = api("GET", "/api/trainings/" + encodeURIComponent(d.id) + "/trainer");
      coachKept[key].catch(function () { delete coachKept[key]; });       // asked for again the next time
    }
    return coachKept[key];
  }
  function drawTrainer() {
    var el = $("tf-trainer"), d = tFull && tDetail && tDetail.id === tFull ? tDetail : null, on = coached(d);
    if (!tFull && coach.failed) coach.id = "";
    if (on && (coach.id !== d.id || coach.sizes !== window.athleteSizes(last))) {
      if (coach.id !== d.id) coach = { id: d.id, data: null, box: -1, slow: coach.slow, fault: -1 };
      coach.sizes = window.athleteSizes(last);
      var mine = coach;
      compared(d).then(function (data) { mine.data = data; }, function (e) { mine.failed = e.message; }).then(drawTrainer);
    }
    el.hidden = !on || !coach.data && coach.failed === "no force curves";
    if (el.hidden) return;
    if (!coach.data) {
      setHtml("tf-trainer", '<h3>Trainer *</h3><p class="soft" role="status">' + (coach.failed ? "Could not load the trainer: " + esc(coach.failed) + ". Go back and open the training again." : "Comparing your strokes. This can take a few seconds.") + "</p>");
      return;
    }
    var room = getComputedStyle(el), W = Math.floor(el.clientWidth - parseFloat(room.paddingLeft) - parseFloat(room.paddingRight)), small = W < 900;
    var wide = Math.max(W, coach.fault >= 0 ? 1160 : 1080);      // a smaller tablet gets the same page, drawn a little smaller
    var t = coach.data.none ? coach.data : window.RowingTrainer.page(coach.data, coach.box), o = { rower: (last.figure || "off") !== "off", slow: coach.slow, fault: coach.fault, right: coach.right, id: "-full", high: 400 };
    var V = window.RowingViews;
    setHtml("tf-trainer", (small ? "" : '<div class="bar"><h3>Trainer *</h3><div class="keys">' + V.trainerKeys(t, o, false) + "</div></div>") + (small ? V.trainerPage(t, true, Math.min(W, 640) + 44, o) : '<div style="zoom: ' + (W / wide).toFixed(4) + '">' + V.trainerPage(t, false, wide, o) + "</div>"));
  }
  $("tf-trainer").addEventListener("click", function (e) {
    var b = e.target.closest("[data-do]"), a = b && b.dataset.do.split(":");
    if (!b) return;
    if (a[0] === "box") coach.box = Number(a[1]);
    if (a[0] === "slow") coach.slow = !coach.slow;
    var turn = a[0] === "fault" && (coach.fault < 0 || Number(a[1]) < 0);
    if (a[0] === "right") coach.right = !coach.right; else if (turn) coach.right = false;
    if (a[0] === "fault") coach.fault = Number(a[1]);
    drawTrainer();
    if (turn) this.scrollIntoView({ block: "start" });
    var same = this.querySelector('[data-do="' + b.dataset.do + '"]') || this.querySelector("button");
    if (same) same.focus({ preventScroll: true });           // it was drawn again
  });
  window.addEventListener("resize", drawTrainer);

  function summaryKey(d) {  // the page that comes up after rowing; older trainings have none
    return d.rowing ? '<a class="key" data-summary="' + esc(d.id) + '" href="/rowing#t=' + encodeURIComponent(d.id) + '">Summary</a>' : "";
  }
  function files(d) {  // take it along (feel.js opens the list of files), or delete it by holding the button
    var url = "/api/trainings/" + encodeURIComponent(d.id);      // the Pi gives the files their names
    return '<button type="button" class="key dl" aria-haspopup="menu" aria-expanded="false" aria-controls="dl-menu" data-dl="' + url + '"' + (d.rowing_fit ? ' data-rfit="1"' : "") + '><span class="txt"><svg class="ic" aria-hidden="true"><use href="icons.svg#i-download"/></svg>Download</span><span class="ok" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg></span></button>' +
      '<button type="button" class="key danger" data-hold data-del="' + esc(d.id) + '" aria-label="Delete, keep it pressed"><span class="holdfill" aria-hidden="true">Delete</span>Delete</button>';
  }

  // The button that leads down to the zones and the numbers, as long as they are below the edge of the screen
  function showDown() { $("tf-more").hidden = !tFull || $("tf-zones").getBoundingClientRect().top < window.innerHeight * 0.7; }
  window.addEventListener("scroll", showDown, { passive: true });
  window.addEventListener("resize", showDown);
  $("tf-down").addEventListener("click", function () { $("tf-zones").scrollIntoView({ behavior: "smooth", block: "start" }); });
  $("tf-back").addEventListener("click", leaveFull);

  var NOW = '<p class="gnow"></p>';      // the values at the cursor of a curve
  curveCursor($("tf-curves"), function (i, path) {
    return path.ownerSVGElement.querySelector('[data-i="1"]') ? '<i class="sw" style="--c: ' + (i ? "var(--text)" : "var(--accent)") + '"></i>' + (i ? "Strongest " : "Average ") : "";
  });
  function heading(text) { return '<div class="bar"><h3>' + text + "</h3></div>"; }

  function charts(d) {
    var force = forceOf(d), W = force ? 206 : 436, short = paceSteps(d.splits || []).length < 2 && powerChart(d, W);      // with a force curve the two charts share the width
    var first = short ? heading(force ? "Power over time" : "Power over the session") + short : heading("Time for every 500 m") + paceChart(d.splits || [], W);
    var html = force ? '<div class="pair"><div>' + first + "</div><div>" + heading("Average force curve") + forceChart(force, d.rowing.type) + "</div></div>" : "<div>" + first + "</div>";
    var ld = d.load || {}, z = ld.hr_zones || ld.power_zones, p = z && !ld.hr_zones ? "p" : "h";
    if (!z) return html + '<p class="hint">' + (d.athlete ? "No zones: they need your max heart rate and a strap" + (d.max_watts ? ", or your FTP" : "") + " (tap your name at the top)." : "No zones: this was rowed as Guest.") + "</p>";
    var s = z.time_s.slice();
    if (p === "h" && s.length === 6) { s[1] += s[0]; s.shift(); }             // below zone 1 counts as zone 1
    var total = s.reduce(function (a, b) { return a + b; }, 0) || 1;
    return html + "<div>" + heading(p === "h" ? "Time in heart rate zones" : "Time in power zones") + '<div class="zonebar">' + s.map(function (sec, i) {
      return sec ? '<div style="flex: ' + (100 * sec / total).toFixed(1) + ' 1 2.7rem"><i class="' + p + "z" + (i + 1) + '"></i>Zone ' + (i + 1) + "<b>" + clock(sec) + "</b></div>" : "";
    }).join("") + "</div></div>";
  }

  function forceOf(d) { return d.rowing && d.rowing.force; }   // only from a SmartRow or a PM5

  function forceChart(force, type) {  // the average stroke, over the way of the handle
    var a = force.avg, W = 206, left = a.peak < 1000 ? 30 : 36, base = 88, long = Math.max(CURVE_M, a.len), blocks = BLOCKS[type];
    var X = function (m) { return left + m / long * (W - left); }, Y = function (n) { return base - n / (a.peak || 1) * 60; };
    var x = X(a.f.indexOf(Math.max.apply(null, a.f)) * 0.0625), cm = Math.round(a.len * 100) + " cm";
    var axis = forceTicks(a.peak, 4).map(function (n) {
      return (n ? '<path d="M' + left + " " + Y(n).toFixed(1) + 'H206" stroke="var(--band-line)" stroke-opacity="0.55"/>' : "") + '<text x="' + (left - 5) + '" y="' + (Y(n) + 4.5).toFixed(1) + '" text-anchor="end" font-size="13" fill="var(--band-muted)">' + n + "</text>";
    }).join("");
    return '<svg class="paces" viewBox="0 0 206 108" role="img" aria-label="Average force curve' + (blocks ? " of the hard blocks" : "") + ", " + thousands(force.count) + " strokes. Peak " + a.peak + " newton, stroke length " + cm + '">' + axis +
      '<path d="' + strokePath(a, X, Y) + '" fill="var(--accent)" fill-opacity="0.26" stroke="var(--accent)" stroke-width="3" stroke-linejoin="round"/><path d="M' + left + " " + base + 'H206" stroke="var(--band-line)"/>' +
      '<circle cx="' + x.toFixed(1) + '" cy="' + Y(a.peak) + '" r="4.5" fill="var(--text)"/><text x="' + Math.max(left + 24, x).toFixed(1) + '" y="18" text-anchor="middle" font-size="16" font-weight="600" fill="var(--text)">' + a.peak + " N</text>" +
      (blocks ? '<text x="0" y="106" font-size="14" fill="var(--band-muted)">Hard blocks</text>' : "") +
      '<text x="' + Math.min(W - 24, X(a.len)).toFixed(1) + '" y="106" text-anchor="middle" font-size="16" fill="var(--soft)">' + cm + "</text></svg>";
  }

  function forceNumbers(force, type) {  // the average stroke over the strongest one, and their numbers side by side
    var a = force.avg, b = force.best;
    function line(name, one, two) { return "<div><span>" + name + "</span><b>" + one + "</b><b>" + two + "</b></div>"; }
    return "<section>" + heading("Average force curve in newtons") + NOW + forceGraph(force, 436, 248, 15) + '<div class="strokes"><div><span>' + thousands(force.count) + " strokes" + (type === "steps" ? ", without easy steps" : BLOCKS[type] ? ", hard blocks" : "") + '</span><span class="avg">Average</span><span class="best">Strongest</span></div>' +
      line("Peak force", a.peak + " N", b.peak + " N") + line("Peak comes at", a.at + " %", b.at + " %") +
      line("Stroke length", Math.round(a.len * 100) + " cm", Math.round(b.len * 100) + " cm") + line("Work per stroke", a.work + " J", b.work + " J") + "</div></section>";
  }

  function powerCurve(d) {  // the best average power for each length of time
    var best = bestPowers(d.rowing || {}).filter(function (b) { return b[1] > 0; });
    if (best.length < 2) return "";
    return "<section>" + heading("Power curve, best average in watts") + NOW + powerGraph((gLines[d.id] || {}).curve || [], best, 436, 230, 15) + "</section>";
  }

  function paceSteps(splits) { return splits.filter(function (x) { return x.pace_s > 0 && (x.full || x.lap_m >= 100); }); }

  function powerChart(d, W) {  // for a row too short for the pace of every 500 m
    var r = d.rowing, pts = r && r.watts_line;
    if (!pts || pts.length < 2 || !r.max_watts) return "";
    var top = pts.reduce(function (a, p, i) { return p[1] > pts[a][1] ? i : a; }, 0), end = pts[pts.length - 1][0];
    var X = function (t) { return (t / end * W).toFixed(1); }, Y = function (v) { return (88 - v / r.max_watts * 62).toFixed(1); };
    var line = pts.map(function (p, i) { return (i ? "L" : "M0 " + Y(p[1]) + "L") + X(p[0]) + " " + Y(i === top ? r.max_watts : p[1]); }).join(""), x = X(pts[top][0]);
    return '<svg class="paces" viewBox="0 0 ' + W + ' 108" role="img" aria-label="Power over the session. Average ' + r.watts + " watts, peak " + r.max_watts + ' watts"><path d="' + line + "L" + W + ' 88L0 88Z" fill="var(--accent)" fill-opacity="0.22"/>' +
      '<path d="M0 88H' + W + '" stroke="var(--band-line)"/><path d="' + line + '" fill="none" stroke="var(--accent)" stroke-width="3" stroke-linejoin="round"/>' +
      '<circle cx="' + x + '" cy="' + Y(r.max_watts) + '" r="4.5" fill="var(--text)"/><text x="' + Math.max(28, Math.min(W - 28, x)) + '" y="15" text-anchor="middle" font-size="16" font-weight="600" fill="var(--text)">' + r.max_watts + " W</text>" +
      '<text x="0" y="106" font-size="16" fill="var(--soft)">0:00</text><text x="' + W + '" y="106" text-anchor="end" font-size="16" fill="var(--soft)">' + clock(end) + "</text></svg>";
  }

  function paceChart(splits, W) {  // one bar for every 500 m, faster is lower
    var s = paceSteps(splits);
    if (s.length < 2) return '<p class="hint">Too short for a chart.</p>';
    return paceBars(s.map(function (x) { return x.pace_s; }), s.map(function (x) { return thousands(x.full ? Math.round(x.distance_m / 500) * 500 : x.distance_m); }), "Metres", W, W < 300 ? 130 : 170, W < 300 ? 13 : 14);
  }

  // --- the graphs of the full page: one below the other over the same time, with one cursor for all ---
  var gLines = {}, gShown = [], gSeconds = 0;        // training id -> its values (null = its seconds were not saved)

  function drawGraphs(d) {
    if (!(d.id in gLines)) {
      gLines = {}; gLines[d.id] = undefined;
      api("GET", "/api/trainings/" + encodeURIComponent(d.id) + "/graphs").catch(function () { return null; }).then(function (data) {
        if (d.id in gLines) { gLines[d.id] = data; renderDetail(); }
      });
    }
    if (gLines[d.id] === undefined) { if (gShown.id !== d.id) setHtml("tf-graphs", Feel.emptyGraphs); return; }
    if (gShown.id === d.id) return;
    var g = gLines[d.id], zones = (d.load || {}).hr_zones, x = d.extras || {};
    // [from second, to second, value]; without the seconds, one step for every 500 m
    function steps(key, split) {
      if (g) return g[key].map(function (v, i) { return [i * g.step, Math.min(g.seconds, (i + 1) * g.step), v]; });
      var from = 0;
      return (d.splits || []).map(function (s) { var one = [from, s.total_s, split(s)]; from = s.total_s; return one; });
    }
    gSeconds = g ? g.seconds : d.duration_s;
    gShown = [
      { name: "Pace", unit: "/500 m", text: clock, avg: d.pace_s, down: true, least: 5, pts: steps("pace_s", function (s) { return s.pace_s; }) },
      { name: "Power", unit: "W", text: Math.round, avg: d.avg_watts, whole: true, least: 10, pts: steps("watts", function (s) { return s.watts; }) },
      { name: "Force", unit: "N", text: Math.round, avg: x.stroke_length_cm ? x.work_j / x.stroke_length_cm * 100 : 0, least: 10, pts: g ? steps("force") : [] },
      { name: "Heart rate", unit: "bpm", text: Math.round, avg: d.avg_hr, whole: true, least: 10, zones: zones, pts: steps("hr", function (s) { return s.hr; }) },
      { name: "Stroke rate", unit: "spm", text: function (v) { return v.toFixed(1); }, avg: d.avg_spm, least: 5, pts: steps("spm", function (s) { return s.spm; }) },
      { name: "Distance per stroke", unit: "m", text: function (v) { return v.toFixed(2); }, avg: d.strokes ? d.distance_m / d.strokes : 0, least: 1, dots: true, pts: (g && g.strokes || []).map(function (s) { return [s[1], s[1], s[2], s[0]]; }) },
      { name: "Pull and recovery", unit: "", text: ratio, avg: x.drive_s ? x.recovery_s / x.drive_s : 0, pull: true, pts: g ? steps("pull").map(function (p, i) { return [p[0], p[1], p[2] && g.recovery[i] ? g.recovery[i] / p[2] : null, p[2], g.recovery[i]]; }) : [] }
    ].filter(function (x) { return x.avg > 0 && x.pts.some(function (p) { return p[2] > 0; }); });
    gShown.id = d.id;
    setHtml("tf-graphs", gShown.map(function (x) { return x.dots ? dotGraph(x) : x.pull ? pullGraph(x) : graph(x); }).join("") + pullBars(g && g.rhythm || []));
    Feel.graphs(d.id);
  }

  function spmOf(v) { return v ? v.toFixed(1) : "–"; }
  function ratio(v) { return "1 : " + v.toFixed(1); }

  function graph(x) {
    var v = x.pts.map(function (p) { return p[2]; }).filter(function (n) { return n != null; }).sort(function (a, b) { return a - b; });
    var at = function (q) { return v[Math.round((v.length - 1) * q)]; }, lo = Math.min(at(0.02), x.avg), hi = Math.max(at(x.whole ? 1 : 0.98), x.avg);     // the odd first stroke doesn't squeeze the rest
    var step = (x.down ? [1, 2, 5, 10, 15, 30, 60, 120, 300, 600] : [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000]).filter(function (n) { return n >= x.least && Math.ceil(hi / n) - Math.floor(lo / n) <= 4; })[0] || 1000;
    lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step; if (hi === lo) hi += step;
    var X = function (t) { return (t / gSeconds * 1000).toFixed(1); }, share = function (n) { return Math.max(0, Math.min(1, (n - lo) / (hi - lo))); };
    var Y = function (n) { return (x.down ? share(n) : 1 - share(n)) * 100; }, line = "", area = {}, up = false;
    x.pts.forEach(function (p) {
      if (p[2] == null) { up = false; return; }
      var y = Y(p[2]).toFixed(1), z = x.zones ? zoneOf(p[2], x.zones.highs) : 0;
      line += (up ? "L" : "M") + X(p[0]) + " " + y + "H" + X(p[1]); up = true;
      area[z] = (area[z] || "") + "M" + X(p[0]) + " 100V" + y + "H" + X(p[1]) + "V100Z";
    });
    var colour = function (z) { return +z ? "var(--z" + z + ")" : "var(--accent)"; };
    return frame(x, lo, hi, step, Y, times(),
      Object.keys(area).map(function (z) { return '<path d="' + area[z] + '" fill="' + colour(z) + '" fill-opacity="' + (+z ? 0.75 : 0.3) + '"/>'; }).join("") +
      '<path class="gline" d="' + line + '"' + (x.zones ? ' style="stroke: var(--text)"' : "") + '/><path class="gmean" d="M0 ' + Y(x.avg).toFixed(1) + 'H1000"/>');
  }

  function times() {  // the ticks of the time below a graph
    var every = [5, 10, 20, 30, 60, 120, 300, 600, 900, 1800, 3600].filter(function (n) { return gSeconds / n <= 7; })[0] || 7200, out = "";
    for (var t = 0; t < gSeconds * 0.96; t += every) out += '<span style="left: ' + (t / gSeconds * 100).toFixed(2) + '%">' + clock(t) + "</span>";
    return out;
  }

  // What every graph has: name, scale from lo to hi, average, cursor. ticks: below it; body: the drawing, 1000 x 100
  function frame(x, lo, hi, step, Y, ticks, body, key) {
    var grid = "", names = "", n;
    for (n = 0; n <= Math.round((hi - lo) / step); n++) {
      var y = Y(lo + n * step).toFixed(1);
      grid += "M0 " + y + "H1000"; names += '<span style="top: ' + y + '%">' + (x.down ? clock(lo + n * step) : +(lo + n * step).toFixed(1)) + "</span>";
    }
    var avg = "Average " + x.text(x.avg) + " " + x.unit;
    return '<section class="graph"><div class="bar"><h3>' + x.name + "</h3>" + (key || "") + '<span class="gnow"></span><span class="gavg">' + avg + '</span></div><div class="gbox"><div class="gy" aria-hidden="true">' + names + '</div><div class="gplot">' +
      '<svg viewBox="0 0 1000 100" preserveAspectRatio="none" role="img" aria-label="' + x.name + " over the session. " + avg + '"><path class="ggrid" d="' + grid + '"/>' + body + '</svg><i class="gcur" hidden></i></div><div class="gbig" aria-hidden="true"><b class="num">' + x.text(x.avg) + "<i> " + x.unit + '</i></b>Average</div></div><div class="gx" aria-hidden="true">' + ticks + "</div></section>";
  }

  // One dot for every stroke, and the average of the strokes around it as a line. pts: [second, second, value, stroke]
  function dotGraph(x) {
    var v = x.pts.map(function (p) { return p[2]; }).sort(function (a, b) { return a - b; }), last = x.pts[x.pts.length - 1][3];
    var lo = Math.floor(v[Math.floor(v.length * 0.02)]), hi = Math.ceil(v[Math.ceil(v.length * 0.98) - 1]);
    if (hi === lo) hi++;
    var step = [1, 2, 5, 10, 20, 50, 100, 200, 500].filter(function (n) { return Math.ceil(hi / n) - Math.floor(lo / n) <= 4; })[0] || 1000;
    lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
    var X = function (p) { return (p[3] / last * 1000).toFixed(1); }, Y = function (n) { return (1 - Math.max(0, Math.min(1, (n - lo) / (hi - lo)))) * 100; };
    var every = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000].filter(function (n) { return last / n <= 7; })[0] || 5000, ticks = "";
    for (var n = 0; n < last * 0.96; n += every) ticks += '<span style="left: ' + (n / last * 100).toFixed(2) + '%">' + thousands(n) + "</span>";
    var line = x.pts.map(function (p, i) {
      var near = x.pts.slice(Math.max(0, i - 7), i + 8), sum = near.reduce(function (a, q) { return a + q[2]; }, 0);
      return X(p) + " " + Y(sum / near.length).toFixed(1);
    });
    return frame(x, lo, hi, step, Y, ticks, '<path class="gdots" d="' + x.pts.map(function (p) { return "M" + X(p) + " " + Y(p[2]).toFixed(1) + "h0"; }).join("") + '"/><path class="gline over" d="M' + line.join("L") + '"/>',
      '<small class="gkey">One dot for every stroke</small>');
  }

  // The seconds of the pull with the recovery on top of it. pts: [from, to, ratio, pull, recovery]
  function pullGraph(x) {
    var top = Math.ceil(x.pts.reduce(function (a, p) { return Math.max(a, p[2] ? p[3] + p[4] : 0); }, 1)), step = top > 5 ? 2 : 1, low = "", high = "";
    if (top % step) top++;
    var Y = function (n) { return (1 - n / top) * 100; }, X = function (t) { return (t / gSeconds * 1000).toFixed(1); };
    x.pts.forEach(function (p) {
      if (!p[2]) return;
      var a = Y(p[3]).toFixed(1), b = Y(p[3] + p[4]).toFixed(1), to = X(p[1]);
      low += "M" + X(p[0]) + " 100V" + a + "H" + to + "V100Z"; high += "M" + X(p[0]) + " " + a + "V" + b + "H" + to + "V" + a + "Z";
    });
    return frame(x, 0, top, step, Y, times(), '<path d="' + high + '" fill="var(--part-next)"/><path d="' + low + '" fill="var(--accent)"/>', PULLS);
  }
  var PULLS = '<small class="gkey"><i class="sw" style="--c: var(--accent)"></i>Pull <i class="sw" style="--c: var(--part-next)"></i>Recovery, in seconds</small>';

  function pullBars(rows) {  // the same as one bar for every 500 m, or longer pieces of a long row
    if (!rows.length) return "";
    var pieces = pullPieces(rows); rows = pieces.rows;
    var most = Math.max.apply(null, rows.map(function (r) { return r[1] + r[2]; }));
    var part = function (s, c) { return '<b class="' + c + '" style="width: ' + (s / most * 100).toFixed(1) + '%">' + s.toFixed(1) + " s</b>"; };
    return '<section class="pulls"><div class="bar"><h3>Pull and recovery for every ' + thousands(pieces.metres) + " m</h3>" + PULLS + "</div>" + rows.map(function (r) {
      return "<div><span>" + thousands(r[0]) + ' m</span><span class="pbar">' + part(r[1], "pull") + part(r[2], "rec") + '</span><b class="num">' + ratio(r[2] / r[1]) + "</b><span>" + (r[3] ? spmOf(r[3]) + " spm" : "") + "</span></div>";
    }).join("") + '<p class="hint">The faster you stroke, the shorter the recovery gets. Elite rowers in <a href="https://ojs.ub.uni-konstanz.de/cpa/article/view/5293" target="_blank" rel="noopener noreferrer">a study</a> on a rowing machine: 1&nbsp;:&nbsp;2.0 at 20&nbsp;spm, 1&nbsp;:&nbsp;1.7 at 26&nbsp;spm and 1&nbsp;:&nbsp;1.3 at 34&nbsp;spm.</p></section>';
  }

  function zoneOf(hr, highs) {  // below zone 1 counts as zone 1
    var h = highs.length === 6 ? highs.slice(1) : highs, i = 0;
    while (i < h.length - 1 && hr > h[i]) i++;
    return i + 1;
  }

  // The cursor: the values at one moment, in every graph
  function pointGraphs(e) {
    var plot = e.target.closest(".graph") && e.target.closest(".graph").querySelector(".gplot").getBoundingClientRect(), share = plot && (e.clientX - plot.left) / plot.width;
    if (!plot || share < 0 || share > 1) return hideCursor();
    var graphs = [].slice.call($("tf-graphs").querySelectorAll(".graph")), on = gShown[graphs.indexOf(e.target.closest(".graph"))], t = share * gSeconds;
    function strokeAt(x, k, at) { return x.pts.reduce(function (a, q) { return Math.abs(q[k] - at) < Math.abs(a[k] - at) ? q : a; }, x.pts[0]); }
    if (on.dots) t = strokeAt(on, 3, share * on.pts[on.pts.length - 1][3])[0];            // that one goes by strokes, the others by time
    graphs.forEach(function (el, i) {
      var x = gShown[i], p = x.dots ? strokeAt(x, 0, t) : x.pts.filter(function (q) { return t >= q[0] && t <= q[1]; })[0], cur = el.querySelector(".gcur");
      cur.hidden = false; cur.style.left = 100 * (x.dots ? p[3] / x.pts[x.pts.length - 1][3] : t / gSeconds) + "%";
      el.querySelector(".gnow").textContent = (x.dots ? "Stroke " + thousands(p[3]) : clock(t)) + "  " + (!p || p[2] == null ? "–" : x.pull ? p[3].toFixed(1) + " s and " + p[4].toFixed(1) + " s, " + ratio(p[2]) : x.text(p[2]) + " " + x.unit);
    });
  }
  function hideCursor() {
    $("tf-graphs").querySelectorAll(".gcur").forEach(function (el) { el.hidden = true; });
    $("tf-graphs").querySelectorAll(".gnow").forEach(function (el) { el.textContent = ""; });
  }
  $("tf-graphs").addEventListener("pointermove", pointGraphs);
  $("tf-graphs").addEventListener("pointerdown", pointGraphs);
  $("tf-graphs").addEventListener("pointerleave", function (e) { if (e.pointerType === "mouse") hideCursor(); });     // on a tablet the values stay after a tap

  function zonesOf(d) {
    var ld = d.load || {}, guest = "This was rowed as Guest.";
    var r = d.rowing || {}, hz = r.hr_zones || {};                           // the summary's averages, so both pages say the same
    function share(value, of, what, unit) { return value && of ? '<p class="hint zavg">Average is ' + Math.round(100 * value / of) + " % of your " + what + ", " + of + " " + unit + "</p>" : ""; }
    function part(name, z, which, why, avg) { return "<section>" + heading(name) + (z ? zoneLines(z, which) + avg : '<p class="hint">' + (d.athlete ? why : guest) + "</p>") + "</section>"; }
    return part("Time in heart rate zones", ld.hr_zones, "h", "Needs a strap and your max heart rate (tap your name at the top).", share(r.hr, hz.max_hr, "maximum", "bpm")) +
      part("Time in power zones", ld.power_zones, "p", d.max_watts ? "Needs your FTP (tap your name at the top)." : "The rower sent no power.", share(r.watts || d.avg_watts, ld.ftp, "FTP", "W"));
  }

  function allNumbers(d) {
    var x = d.extras || {}, ld = d.load || {}, dash = "–", facts = [], force = forceOf(d), kg = wattsPerKg(d), beat = wattsPerBeat(d);
    function fact(name, value) { if (value) facts.push("<div><dt>" + name + "</dt><dd>" + value + "</dd></div>"); }
    fact("Rowed on", esc(rowedWith(d) + (d.water_l ? ", " + d.water_l + " L water" : "")));
    fact("Sent to", (d.outputs || []).map(function (o) { return LABELS[o] || esc(o); }).join(" and "));
    fact("Connected app", (d.apps || []).map(esc).join(", "));
    fact("Strokes", d.strokes && thousands(d.strokes));
    fact("Calories", d.kcal && d.kcal + " kcal");
    fact(d.vo2max ? "VO2max *" : "VO2max", d.vo2max ? d.vo2max.toFixed(1) + " ml/kg/min" : d.vo2max_why && '<span class="why">' + esc(d.vo2max_why) + "</span>");
    fact("Average power", d.avg_watts && d.avg_watts + " W");
    fact("Max power", d.max_watts && d.max_watts + " W");
    fact("Power per kg", kg && kg + " W/kg");
    fact("Max heart rate", d.max_hr && d.max_hr + " bpm");
    fact("Watts per beat", beat && beat + " W/bpm");
    fact("Normalized power (NP)", ld.np && ld.np + " W");
    fact("Intensity (IF), FTP " + ld.ftp + " W", ld.intensity && ld.intensity.toFixed(2));
    fact("Training load (TSS)", ld.tss != null && String(Math.round(ld.tss)));
    fact("Average stroke length", x.stroke_length_cm && Math.round(x.stroke_length_cm) + " cm");
    fact("Average pull", x.drive_s && x.drive_s.toFixed(1) + " s");
    fact("Average recovery", x.drive_s && x.recovery_s.toFixed(1) + " s");
    fact("Average time per stroke", x.drive_s && (x.drive_s + x.recovery_s).toFixed(1) + " s");
    fact("Average pull to recovery", x.drive_s && ratio(x.recovery_s / x.drive_s));
    fact("Average work per stroke", x.work_j && x.work_j + " J");
    fact(force ? "Highest peak force" : "Peak force", x.force_n && x.force_n + " N");

    var splits = d.splits || [];
    var paces = splits.filter(function (s) { return s.full && s.pace_s > 0; }).map(function (s) { return s.pace_s; });
    var best = paces.length ? Math.min.apply(null, paces) : 0, worst = paces.length ? Math.max.apply(null, paces) : 0;
    var table = '<div class="split head"><span>Split</span><span>Pace</span><span></span><span>Total</span><span>spm</span><span>W</span><span>bpm</span></div>';
    splits.forEach(function (s, i) {
      // bar: the fastest full split full, the slowest a fifth
      var w = !(s.pace_s > 0) ? 0 : (worst > best ? 20 + 80 * (worst - s.pace_s) / (worst - best) : 100);
      w = Math.max(0, Math.min(100, w));
      table += '<div class="split"><span>' + thousands(s.full ? (i + 1) * 500 : s.distance_m) + " m</span><b>" + tenths(s.pace_s) + '</b><span class="meter"><i class="' +
        (s.full && paces.length > 1 && worst > best ? (s.pace_s === best ? "best" : s.pace_s === worst ? "worst" : "") : "") + '" style="width: ' + w.toFixed(0) + '%"></i></span><span>' +
        clock(s.total_s) + "</span><span>" + spmOf(s.spm) + "</span><span>" + (s.watts || dash) + "</span><span>" + (s.hr || dash) + "</span></div>";
    });
    return "<section>" + heading("All numbers") + '<dl class="facts">' + facts.join("") + "</dl>" + (d.vo2max ? '<p class="hint vosrc">' + vo2Source(d.vo2max_sex) + "</p>" : "") + "</section>" + (splits.length ? "<section>" + heading("500 m splits") + table + "</section>" : "");
  }

  function zoneLines(z, which) {  // highest zone first, as in Garmin Connect
    var total = z.time_s.reduce(function (a, b) { return a + b; }, 0) || 1;
    var most = Math.max.apply(null, z.time_s) || 1, start = which === "h" && z.time_s.length === 6 ? 0 : 1, rows = [];                 // heart rate: zone 0 = below zone 1
    z.time_s.forEach(function (sec, i) {
      var n = i + start, share = Math.round(100 * sec / total);
      if (n === 0 && !sec) return;
      var from = i ? z.highs[i - 1] + 1 : 0, last = i === z.time_s.length - 1;
      rows.push('<div class="zline' + (which === "p" ? " named" : "") + '"><span>' + (n === 0 ? "Below 1" : which === "p" ? "<i>Zone </i>" + n + " " + POWER_NAMES[i] : "Zone " + n) + '</span><span class="zfrom">' + (!i ? "up to " + z.highs[0] : last ? "from " + from : from + " to " + z.highs[i]) + (which === "h" ? " bpm" : " W") + '</span><span class="meter"><i class="' + which + "z" + n + '" style="width: ' + (100 * sec / most).toFixed(1) + '%"></i></span><b>' + clock(sec) + "</b><span>" + (sec && !share ? "&lt;1" : share) + " %</span></div>");
    });
    return rows.reverse().join("");
  }

  function deleteTraining(id) {
    var t = trainings.filter(function (x) { return x.id === id; })[0];
    api("POST", "/api/trainings/delete", { id: id }).then(function () {
      if (tSel === id) { tSel = null; tDetail = null; }
      delete tKnown[id];
      toast("Training deleted");
      if (tFull) leaveFull();
      loadTrainings();
    }).catch(function (e) { tError("Could not delete: " + e.message); });
  }

  $("view-trainings").addEventListener("click", function (e) {
    var del = e.target.closest("[data-del]");
    if (del) { deleteTraining(del.dataset.del); return; }
    var link = e.target.closest("[data-summary]");
    if (link) { openSummary(e, link, link.dataset.summary); return; }
    if (e.target.closest("[data-open]")) { openFull(tSel); return; }
    if (e.target.closest("[data-compare]")) { var one = tSel; leaveFull(); choose([one]); return; }
    var row = e.target.closest("[data-id]");
    if (row && tPicked) tick(row.dataset.id);
    else if (row) {
      selectTraining(row.dataset.id);
      if (window.matchMedia("(max-width: 860px)").matches) $("t-detail").scrollIntoView({ behavior: "smooth", block: "start" });
    }
  });
  $("t-more").addEventListener("click", function () { tShown += PAGE; renderTrainings(); });
  $("t-unit").addEventListener("change", function () {
    tUnit = this.value; tOffset = 0; tShown = PAGE;
    try { localStorage.setItem("pirowflo-trainings-unit", tUnit); } catch (e) { /* private mode */ }
    renderTrainings();
  });
  $("t-what").addEventListener("change", function () {
    var before = tWhat;
    tWhat = this.value; tShown = PAGE;
    // the records of all time, not only those of this week; any other kind goes back to the period from before
    if (tWhat === "records") { tUnit = "all"; tOffset = 0; }
    else if (before === "records") { try { tUnit = localStorage.getItem("pirowflo-trainings-unit") || "all"; } catch (e) { /* private mode */ } }
    renderTrainings();
  });
  $("t-sort").addEventListener("change", function () { tSort = SORTS[this.value] ? this.value : "date"; tShown = PAGE; renderTrainings(); });
  $("t-prev").addEventListener("click", function () { tOffset--; tShown = PAGE; renderTrainings(); });
  $("t-next").addEventListener("click", function () { if (tOffset < 0) tOffset++; tShown = PAGE; renderTrainings(); });
  function openExport(on) { tExport = on; if (on) tPicked = null; renderTrainings(); }
  $("t-get").addEventListener("click", function () { openExport(!tExport); });
  $("tx-cancel").addEventListener("click", function () { openExport(false); $("t-get").focus(); });
  ["tx-fit", "tx-rowing"].forEach(function (id) {
    $(id).addEventListener("click", function () { setTimeout(function () { openExport(false); }, 0); toast("The download starts"); });      // after the browser took the link
  });
  $("odo-reset").addEventListener("click", function () {
    if (!confirm("Reset the rowing totals to zero? The saved trainings and their FIT files stay.")) return;
    api("POST", "/api/trainings/reset-totals", {}).then(function (data) {
      tTotals = data.totals; renderStats(); toast("Totals reset");
    }).catch(function (e) { toast("Could not reset: " + e.message, 7000); });
  });

  $("sw-protect").addEventListener("click", function () {
    var sw = this, on = sw.getAttribute("aria-checked") !== "true";
    api("POST", "/api/trainings/protect", { on: on }).then(function (data) {
      sw.setAttribute("aria-checked", String(data.protect)); toast("Power cut protection is " + (data.protect ? "on" : "off"));
    }).catch(function (e) { toast("Could not save: " + e.message); });
  });

  // --- Maintenance (optional, off by default): checks, water, lifetime km, spare parts ---
  var maint = null;            // /api/maintenance
  var mSel = null;             // rower shown
  var mEdit = {};              // checks, rower or water: the form shown in place of the checks
  var mLog = null;             // {check, all}: the dates shown in the list of checks; was: the one being changed
  var mPart = null;            // the part of the drawing shown below it: a check, or "water"
  var mLoading = false;
  var TYPE_SUB = { waterrower: "Water, chlorine, level, parts drawings", water: "Any other brand: water and level", air: "Fan cleaning, chain oiling",
                   magnetic: "Mechanical checks", other: "Mechanical checks" };

  function mError(msg) {
    var el = $("m-error");
    el.textContent = msg || ""; el.hidden = !msg;
    if (msg) $("m-cols").hidden = false;
  }
  function dayText(t) { return t ? Dates.day(new Date(t * 1000)) : "–"; }
  function dateValue(t) {  // for the date fields: 2026-12-23
    var d = t ? new Date(t * 1000) : new Date();
    return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
  }
  function fromDate(v) { return v ? Math.round(new Date(v + "T12:00:00").getTime() / 1000) : null; }
  function dayTime(v) { return v === dateValue() ? Date.now() / 1000 : fromDate(v); }   // today is now, another day its noon
  function ruleText(c) {
    var p = [];
    if (c.km) p.push(thousands(c.km * 1000) + " m");
    if (c.weeks) p.push(c.weeks > 1 ? c.weeks + " weeks" : c.km ? "1 week" : "week");
    else if (c.months) p.push(c.months + (c.months === 1 ? " month" : " months"));
    return p.length ? "Every " + p.join(" or ") : "No interval";
  }
  function dueText(c) {  // what is left until the metres or the time are up, whichever comes first
    if (c.state === "paused") return "Paused";
    if (c.frac >= 1) return "Overdue";
    if (!c.km && !c.every_s) return "–";
    var m = c.km * 1000 - c.since_m;
    if (c.km && (!c.every_s || c.since_m / (c.km * 1000) >= c.since_s / c.every_s)) return "in " + thousands(m >= 10000 ? Math.floor(m / 1000) * 1000 : m) + " m";
    var days = Math.ceil((c.every_s - c.since_s) / 86400), weeks = Math.floor(days / 7), months = Math.floor(days / 30.44);
    return "in " + (days < 14 ? days + (days === 1 ? " day" : " days") : days < 61 ? weeks + " weeks" : months + " months");
  }

  function secondsLeft(c) {  // for metres: at the pace they were rowed since the last time
    return Math.min(c.every_s ? c.every_s - c.since_s : Infinity, c.km && c.since_m ? (c.km * 1000 / c.since_m - 1) * c.since_s : Infinity);
  }
  function firstDue(a, b) {  // overdue ones first, the longest overdue on top; then the one that is due first; paused last
    var group = function (c) { return c.state === "paused" ? 2 : c.state === "overdue" ? 0 : 1; }, x = secondsLeft(a), y = secondsLeft(b);
    return group(a) - group(b) || (group(a) === 1 && x !== y ? (x < y ? -1 : 1) : b.frac - a.frac);
  }

  function loadMaint() {
    if (mLoading) return;
    mLoading = true;
    api("GET", "/api/maintenance").then(function (data) { keepMaint(data); mError(""); })
      .catch(function (e) { mError("Could not load maintenance: " + e.message); })
      .then(function () { mLoading = false; renderMaint(); });
  }
  function mAction(action, body) {
    body = body || {};
    if (mSel && body.rower === undefined) body.rower = mSel;
    return api("POST", "/api/maintenance/" + action, body).then(function (data) {
      keepMaint(data.maintenance); mError("");
      if (last && last.maintenance) last.maintenance.enabled = maint.enabled;
      renderMaint(); render();
      return true;
    }).catch(function (e) { mError(e.message); toast("Could not save: " + e.message, 7000); return false; });
  }

  function keepMaint(data) {      // only the rowers that have it on
    maint = data;
    maint.rowers = data.rowers.filter(function (r) { return r.maint; });
  }

  function curRower() {
    if (!maint || !maint.rowers.length) return null;
    var id = mSel || maint.current;
    var r = maint.rowers.filter(function (x) { return x.id === id; })[0] || maint.rowers.filter(function (x) { return x.id === maint.current; })[0] || maint.rowers[0];
    mSel = r.id;
    return r;
  }

  function renderMaint() {
    var on = !!(maint && maint.enabled);
    $("m-off").hidden = !maint || on;
    $("m-band").hidden = $("m-cols").hidden = !on;
    if (!on) return;
    var r = curRower();
    // the rower as a drop-down, only with more than one
    $("m-band").classList.toggle("many", maint.rowers.length > 1); if (r) Feel.mRowers(r, maint);
    var drawn = !!r && r.drawing;   // the other types keep the list of checks
    $("m-band").classList.toggle("drawn", drawn);
    $("m-cols").classList.toggle("drawn", drawn);
    $("m-stage").hidden = !drawn;
    if (!r) {
      setText("m-next", "No rower yet"); setText("m-when", "–"); setHtml("m-odo", ""); setHtml("m-side", "");
      setHtml("m-main", '<p class="hint">Row one session with PiRowFlo and your rower shows up here, with its metres.</p>');
      return;
    }
    var due = r.type ? r.checks.filter(function (c) { return c.on; }).sort(firstDue) : [];
    var next = due[0] && due[0].state !== "paused" && (due[0].km || due[0].every_s) ? due[0] : null;
    if (drawn && mPart !== "water" && !due.some(function (c) { return partOf(c) === mPart; })) mPart = due[0] ? partOf(due[0]) : "water";
    setText("m-next", next ? "Next: " + next.label : r.type ? "Checks" : "First");
    setText("m-when", next ? dueText(next) : r.type ? "All off" : "Pick your rower");
    setHtml("m-odo", stat(thousands(r.odometer_m), "m", "Rowed on this rower") + stat(thousands(r.strokes), "", "Strokes"));
    setHtml("m-main", !r.type ? pickType(r) : mEdit.rower ? rowerForm(r) : mEdit.water ? waterForm(r) : mEdit.checks ? checksForm(r) : drawn ? partInfo(r, due) : checksList(due));
    if (drawn) { setHtml("m-stage", rowerDrawing(r, due)); Feel.drawn(r.id, r.drawing); }
    setHtml("m-side", r.type ? rowerFacts(r) : "");
  }

  Feel.pickRower = function (id) {   // only shown: the one to row on is chosen on Devices
    mSel = id; mEdit = {}; mLog = null; mPart = null;
    renderMaint();
  };
  function mTitle(text, id, button, pri) {
    return '<div class="bar"><h2>' + text + '</h2><button type="button" class="' + (pri ? "key pri" : "link") + '" id="' + id + '">' + button + "</button></div>";
  }

  // The rower as a line drawing: a WaterRower, another water rower or a fan rower. Drawn from back to front: every part is
  // filled with the background, so it hides what is behind it. Coordinates are the drawing's own.
  // Part: where its label's line ends on the drawing, where the line starts at the label (narrow: on a
  // phone or an upright tablet, with the labels in a row above and a row below the drawing), and the
  // label's place in app.css.
  var PARTS = {
    water: {
      seat: { at: [325, 534], from: [310, 370], narrow: [290, 0], place: "top1" },
      strap: { at: [905, 393], from: [730, 280], narrow: [690, 0], place: "top2" },
      bolts: { at: [1108, 427], from: [1375, 427], narrow: [1130, 0], place: "right1" },
      rail: { at: [205, 527], from: [205, 665], narrow: [205, 800], place: "low1" },
      chlorine: { at: [735, 600], from: [505, 706], narrow: [650, 800], place: "low2" },
      water: { at: [955, 612], from: [1375, 612], narrow: [900, 800], place: "right2" }
    },
    wp1500: {
      seat: { at: [543, 395], from: [380, 350], narrow: [290, 0], place: "top1" },
      strap: { at: [939, 304], from: [750, 280], narrow: [690, 0], place: "top2" },
      bolts: { at: [1073, 364], from: [1375, 427], narrow: [1130, 0], place: "right1" },
      rail: { at: [309, 422], from: [205, 665], narrow: [205, 800], place: "low1" },
      chlorine: { at: [824, 517], from: [505, 706], narrow: [650, 800], place: "low2" },
      water: { at: [1011, 510], from: [1375, 612], narrow: [900, 800], place: "right2" }
    },
    fan: {
      seat: { at: [441, 444], from: [380, 350], narrow: [290, 0], place: "top1" },
      chain: { at: [826, 403], from: [700, 280], narrow: [690, 0], place: "top2" },
      fan: { at: [1023, 422], from: [1375, 427], narrow: [1060, 0], place: "right1" },
      rail: { at: [290, 424], from: [195, 665], narrow: [290, 800], place: "low1" },
      strap: { at: [747, 471], from: [505, 706], narrow: [650, 800], place: "low2" },
      bolts: { at: [1067, 655], from: [1375, 612], narrow: [1010, 800], place: "right2" }
    }
  };
  // Checks without a place of their own on the drawing are with another one, under one label
  var WITH = { belt: "strap", recoil: "strap", bungee: "strap", battery: "bolts" };
  var TOGETHER = { strap: "Strap and bungee", bolts: "Bolts and batteries" };
  function partOf(c) { return WITH[c.id] || c.id; }
  function paint(kind, r, part, state) { return kind === "fan" ? fanRower(part, state) : (kind === "wp1500" ? boxRower : waterRower)(r, part); }
  function fill(d) { return '<path d="' + d + '"/>'; }
  function open(d) { return '<path class="open" d="' + d + '"/>'; }
  function thin(d) { return '<path class="open thin" d="' + d + '"/>'; }
  function dots(list) { return list.map(function (c) { return '<ellipse cx="' + c[0] + '" cy="' + c[1] + '" rx="' + c[2] + '" ry="' + (c[3] || c[2]) + '"/>'; }).join(""); }
  function waterRower(r, part) {
    var level = 640 - ((r.water_l || 17) - 10) * 7;   // the surface of the water
    var shell = "M688 530Q689 505 704 494Q722 482 748 482L800 489L880 500L995 510V630Q920 640 840 637Q760 634 722 620Q690 602 688 575L683 562V549L688 548Z";
    return '<defs><clipPath id="m-tank"><path d="' + shell + '"/></clipPath></defs><g>' +
      // far rail with its wheel
      dots([[1148, 695, 23, 26]]) + fill("M258 504L360 519L480 535L612 558L1108 630L1134 634Q1154 637 1154 660V702Q1152 714 1134 715L1108 711L258 570Z") +
      thin("M1130 634Q1142 638 1142 656V700Q1142 712 1132 715") + dots([[1127, 697, 4, 5]]) + "</g>" +
      part("rail", open("M258 504L360 519L480 535L612 558") + thin("M258 513L360 526L480 543L612 567")) +
      // seat, far side
      part("seat", fill("M461 508Q471 509 472 520V529H461Z")) +
      "<g>" + fill("M375 470H461V530L449 534L375 521Z") + thin("M449 468V534") + open("M357 513L383 512M357 528L441 518M357 533L441 524") + dots([[442, 521, 3]]) +
      // handle, foot board, heel rest and foot strap
      fill("M745 412L655 419Q645 420 645 429Q646 440 662 439L732 434L752 415Z") + fill("M749 403Q751 397 758 398Q764 400 764 404L754 416Q747 411 749 403Z") +
      fill("M572 566L577 566L596 579L614 566L600 590L582 585Z") + fill("M637 512Q640 507 650 506L645 516Q637 515 637 512Z") +
      fill("M764 403L774 415L779 417L749 460L738 464L726 484L690 530V608L596 590L613 567L628 540L640 518Q650 499 660 482Q668 470 680 461Q698 449 720 440Q742 430 764 403Z") +
      thin("M774 415Q758 432 740 447Q728 454 715 458Q702 463 690 473Q678 484 670 495L655 520L636 555L614 592") +
      open("M640 519Q612 545 614 566Q619 586 636 597M627 543Q621 562 646 597M626 546Q645 557 686 541M621 558Q640 571 684 562") +
      // shelf, the box and the top beam
      fill("M738 464L820 462L994 480V510L880 500L800 489L726 481Z") + thin("M738 464L800 469L880 482L994 491") +
      fill("M779 416L834 421V469L820 470L752 463Q748 462 750 459Z") + thin("M820 420V470M781 428L810 432Q813 455 797 460Q780 454 781 428Z") + "</g>" +
      part("strap", fill("M860 450V470Q874 477 890 472L914 474V450Z") + fill("M830 430V448Q850 456 910 452V430Z") + dots([[873, 430, 45, 6]]) +
        fill("M938 436L996 447V458L938 452Z") + fill("M940 457L996 468V477L940 474Z") + fill("M910 436Q925 432 940 436V474Q925 480 914 474V454H910Z") + open("M910 454Q925 458 940 454")) +
      "<g>" + fill("M774 398L790 394L995 407V418Z") + fill("M766 399Q768 397 776 398L995 417V435L773 415Z") +
      // near rail, its feet
      fill("M154 582L156 597L162 598L171 601L180 602H189L191 599V588Z") + thin("M163 586V598M171 588V601M180 590V602") +
      fill("M793 702V721L806 724L819 727L834 731H847L849 728V712Z") + thin("M806 706V724M819 708V727M833 710V731") +
      fill("M130 518L133 516L260 534L360 547L480 568L600 587L690 602L880 636L1000 655Q1020 659 1020 680V722Q1019 738 1004 742L960 737L800 705L340 620L142 580Q131 577 130 570Z") +
      thin("M1000 656Q1010 663 1010 680V737") + "</g>" +
      part("rail", open("M133 516L260 534L360 547L480 568L600 587L690 602") + thin("M130 519L260 539L360 552L480 573L600 592L690 606")) +
      // seat, near side
      "<g>" + fill("M256 505L274 508V515L256 513Z") + fill("M272 466H357V542L345 544L272 536Z") + thin("M344 476V543") + "</g>" +
      part("seat", fill("M267 512H278Q287 515 287 526V537L267 538Z") + dots([[267, 525, 10, 13], [267, 525, 4, 5]]) + fill("M325 521H336Q344 526 344 535V545L325 547Z") + dots([[325, 534, 10, 13], [325, 534, 4, 5]])) +
      "<g>" + fill("M262 446Q264 443 272 443H305Q322 444 330 448H338Q350 440 365 438Q400 433 425 439L437 442L465 438Q470 439 471 446L473 461Q472 466 463 467L360 476Q335 478 322 476L268 469Q258 467 259 459Z") +
      thin("M262 446L280 447Q290 453 300 452Q314 446 332 449L437 442") + "</g>" +
      // tank with its paddle
      part("chlorine", fill(shell)) +
      '<g data-part="water" clip-path="url(#m-tank)" class="mwater' + (r.dyed ? " dyed" : "") + '">' + fill("M665 " + level + "A175 14 0 0 0 1015 " + level + "V660H665Z") + dots([[840, level, 175, 14]]) + "</g>" +
      '<g class="paddle">' + thin("M834 511V634M834 511H868M864 520V633M885 518V622M885 518H908Q921 520 922 532V630Q906 628 897 620") + "</g>" +
      part("chlorine", open(shell) + thin("M683 549Q720 562 800 568Q900 574 995 566M683 562Q720 576 800 583Q910 590 995 579M702 499Q760 497 830 508")) +
      '<text x="762" y="547" text-anchor="middle">' + (r.water_l || "–") + " L</text>" +
      // uprights and the front pulley
      "<g>" + fill("M1062 402L1100 396Q1110 398 1110 408V700Q1108 716 1096 718L1084 721L1062 718Z") + thin("M1100 510L1097 704Q1096 716 1086 720") + "</g>" +
      part("strap", dots([[1061, 425, 23, 33]]) + open("M788 394L1040 391Q1062 390 1076 402")) +
      "<g>" + fill("M994 406L1003 395L1010 394H1050Q1062 396 1064 408L1069 518V712Q1067 727 1045 730L1020 727V680Q1020 660 1003 656L994 654Z") + thin("M1060 519L1054 710Q1053 726 1043 729") +
      // tablet holder and the arm
      fill("M855 72H881V102H855Z") + thin("M864 74V100M872 74V100") + fill("M850 100H883V186H850Z") + fill("M841 62H887L891 73H856L842 68Z") + fill("M832 184H860V191L852 194H834Z") + fill("M864 188H882V194H866Z") +
      fill("M1032 368H1038V394H1032Z") + fill("M1074 362H1080V389H1074Z") +
      fill("M858 150L866 137H875L886 149H894L888 137H897L912 155Q935 172 946 183L1000 243L1105 362Q1116 374 1112 386L1102 389L1092 386L1074 368L1003 283Q995 275 988 282L1063 365Q1072 376 1072 385L1066 392H1054L1032 373L960 288L900 215L886 195Q875 170 866 158Z") +
      fill("M901 165Q908 163 918 171Q935 183 948 198L983 239Q972 235 962 237Q957 242 953 240L912 194Q902 180 901 165Z") + thin("M905 181Q932 191 962 236M876 138Q882 164 900 190L936 238L990 302L1054 376M977 266Q990 272 1003 265L1096 374M977 266L988 282") +
      '<ellipse class="thin" cx="981" cy="253" rx="12" ry="6" transform="rotate(35 981 253)"/>' + dots([[867, 150, 5]]) +
      // brackets with the knobs
      fill("M1062 418L1100 416V438L1066 441Z") + fill("M1102 389L1113 378L1115 400L1110 412H1100Z") + fill("M1099 420L1113 421L1112 511H1098Z") + fill("M1044 386Q1044 377 1053 377Q1061 378 1061 386V424L1069 430L1071 517L1064 519L1043 516Z") + thin("M1061 424V518") +
      fill("M1060 406L1071 405V423L1061 422Z") + dots([[1071, 414, 7, 9]]) + fill("M1101 403L1111 402V420L1102 420Z") + dots([[1111, 411, 7, 9]]) +
      // front wheel
      fill("M979 699L993 696Q1009 703 1010 722Q1010 742 996 750L981 753Z") + dots([[979, 726, 19, 27], [978, 726, 14, 21], [977, 725, 4, 5]]) + "</g>" +
      part("bolts", dots([[137, 560, 4, 5], [163, 565, 4, 5], [590, 617, 4, 5], [577, 636, 4, 5], [952, 680, 5, 6], [952, 712, 5, 6], [1053, 385, 5], [1095, 382, 5], [1066, 431, 5], [1065, 508, 5], [1108, 427, 5], [1107, 503, 5]]));
  }
  function boxRower(r, part) {      // a water rower with its paddle under a closed cover, from the side
    var level = 470.1 - ((r.water_l || 11) - 11) * 6;   // the surface of the water
    var shell = "M800.6 415.1L791.2 430.3L790.1 442Q780.7 446.7 780.7 454.9Q783 463 787.7 468.9L790.1 494.6Q793.6 504 807.6 509.9Q847.4 529.7 894.2 539.1L964.4 540.3Q1011.2 534.4 1034.6 516.9Q1047.5 504 1048.6 480.6Q1059.2 471.2 1060.3 463Q1058 452.5 1051 446.7L1048.6 440.8Q1045.1 433.8 1034.6 424.4L1032.3 416.2Z";
    return '<defs><clipPath id="m-tank"><path d="' + shell + '"/></clipPath></defs>' +
      // rear foot and its post
      "<g>" + fill("M145.4 508.7L250.7 459.5L269.4 452.5L285.8 453.7Q290.5 454.9 291.6 459.5L294 475.9L283.5 480.6L262.4 480.6L182.8 514.5V526.2L161.8 536.8H129L125.5 532.1V515.7Q125.5 511 130.2 509.9L159.4 499.3Z") + thin("M125.5 516.9Q126.7 511 131.4 511H152.4Q155.9 512.2 155.9 516.9V536.8M250.7 459.5L265.9 460.7Q270.6 463 270.6 468.9V479.4M159.4 499.3L173.5 504Q182.8 507.5 182.8 515.7") + fill("M195.7 419.8H219.1L226.1 477.1L207.4 482.9L203.9 481.8Z") + thin("M209.8 420.9L216.8 479.4") + "</g>" +
      // base with the front foot, the frame and the bungee's cord
      "<g>" + fill("M701.1 504L730.4 502.8L1069.7 516.9V543.8L824 535.6L693 527.4Z") + thin("M730.4 511L1069.7 523.9") + fill("M1049.8 505.2L1065 522.7H1088.4L1107.1 537.9L1143.4 575.4Q1146.9 582.4 1144.6 589.4L1137.6 601.1L1129.4 607L1095.4 604.6L1084.9 599.9L1074.4 584.7V574.2L1055.7 547.3Z") + thin("M1049.8 507.5L1090.8 574.2H1135.2Q1142.2 575.4 1144.6 583.6M1090.8 574.2Q1084.9 576.5 1084.9 583.6V599.9") + fill("M1069.7 422.1H1088.4L1077.9 525.1L1061.5 511Z") + fill("M882.5 534.4H950.4V559L948 562.5H900Q884.8 560.2 881.3 553.1Z") + "</g>" +
      part("strap", thin("M1063.8 422.1L1056.8 463L1046.3 518")) +
      // tank with its paddle
      part("chlorine", fill(shell)) +
      '<g data-part="water" clip-path="url(#m-tank)" class="mwater' + (r.dyed ? " dyed" : "") + '">' + fill("M770 " + level + "A150 12 0 0 0 1070 " + level + "V555H770Z") + dots([[920, level, 150, 12]]) + "</g>" +
      '<g class="paddle">' + thin("M836.9 487.6V454.9Q838 445.5 852.1 444.3H877.8V487.6M904.7 445.5Q904.7 471.2 897.7 485.3M919.9 445.5Q919.9 471.2 929.3 487.6M948 424.4L942.2 487.6M981.9 424.4L977.3 463Q973.8 477.1 966.7 488.8") + "</g>" +
      part("chlorine", open(shell) + thin("M780.7 454.9Q791.2 471.2 847.4 485.3Q917.6 495.8 999.5 490Q1052.2 480.6 1060.3 464.2M781.9 460.7Q794.8 477.1 847.4 490.5Q917.6 501.1 999.5 495.2Q1048.6 486.4 1059.2 470.1M807.6 419.8Q847.4 442 929.3 445.5Q1005.3 443.2 1033.4 424.4")) +
      '<text x="919.9" y="530.9" text-anchor="middle">' + (r.water_l || "–") + " L</text>" +
      // frame around the cover, the cover, the pulley on top
      "<g>" + fill("M814.6 365.9Q861.4 319.1 901.2 316.2H1036.9Q1067.4 319.1 1088.4 342.5Q1114.2 368.3 1111.8 403.4L1095.4 527.4H1072L1086.1 424.4L824 410.4Z") + fill("M1070.9 526.2L1095.4 525.1L1104.8 535.6L1083.7 537.9Z") + fill("M786.6 417.4V405.7L833.4 361.3Q873.1 327.3 901.2 327.3H1041.6Q1067.4 329.7 1086.1 348.4Q1104.8 368.3 1104.8 396.4V412.7Q1102.5 424.4 1090.8 426.8L987.8 425.6L894.2 420.9Z") + "</g>" +
      part("strap", open("M983.1 294.6L894.2 313.3Q870.8 319.1 852.1 330.8L821.7 349.6M983.1 298.1L895.4 316.8") + fill("M978.4 315.6V299.2L984.3 294.6Q987.8 287.6 998.3 287.6Q1006.5 287.6 1012.4 293.4L1036.9 316.2H983.1Z") + thin("M983.1 315.6L984.3 295.7") + dots([[1000.7, 306.3, 4]])) +
      // monitor
      "<g>" + fill("M824 325L875.5 273.5Q882.5 268.8 888.3 273.5L895.4 284Q897.7 289.9 894.2 293.4L880.2 303.9L874.3 302.8L838 339Q833.4 341.4 829.8 337.9L818.1 327.3Z") + thin("M824 325L836.9 337.9M829.8 332L884.8 278.2M840.4 315.6L876.6 280.5L881.3 285.2L846.2 320.3Z") + thin("M825.2 307.4L818.1 315.6V327.3") + "</g>" +
      // rail, with its end cap
      "<g>" + fill("M171.1 406.9L196.9 399.3L250.7 402.2L478.8 423.3L631 439.6L625.1 461.9L492.9 452.5L178.2 419.8Z") + "</g>" +
      part("rail", open("M171.1 406.9L196.9 399.3L250.7 402.2L478.8 423.3L631 439.6M205.1 411.6L480 438.5L625.1 451.4")) +
      "<g>" + fill("M171.1 406.9L189.9 409.2L205.1 411.6V422.1L173.5 418.6Z") + "</g>" +
      // seat on its rollers
      part("seat", fill("M506.9 446.7L607.5 444.3V459.5H586.5L584.1 464.2L576 466.6L566.6 464.2L511.6 458.4L506.9 454.9Z") + dots([[523.3, 456, 4.1], [576, 460.7, 4.1]])) +
      "<g>" + fill("M478.8 436.1Q481.2 420.9 496.4 412.7L524.5 397.5Q533.8 392.9 545.5 395.2Q566.6 402.2 590 402.2Q607.5 402.2 616.9 405.7Q632.1 413.9 636.8 424.4Q635.6 431.5 628.6 438.5L620.4 446.7Q590 451.4 557.2 451.4Q519.8 450.2 494.1 444.3Q478.8 440.8 478.8 436.1Z") + thin("M480 431.5Q498.7 430.3 519.8 435Q549 440.8 580.6 435Q607.5 427.9 635.6 423.3M514 409.2Q510.4 419.8 524.5 429.1Q549 436.1 578.3 427.9") + "</g>" +
      // front foot, far foot board, the end of the rail with its knob
      "<g>" + fill("M645 542.6Q646.2 534.4 655.5 532.1H670.7L685.9 508.7L700 508.7L683.6 547.3L680.1 553.1L676.6 559H655.5L653.2 552Q645 548.5 645 542.6Z") + thin("M670.7 532.1Q682.4 534.4 683.6 546.1") + fill("M712.8 445.5L787.7 369.4L792.4 375.3L730.4 447.8Z") + fill("M723.4 420.9L730.4 412.7L742.1 415.1L733.9 431.5L726.9 429.1Z") + fill("M623.9 449L635.6 435L693 439.6L728.1 443.2L722.2 454.9L712.8 459.5L701.1 473.6L685.9 480.6L677.8 472.4L668.4 472.4L625.1 465.4Z") + thin("M623.9 449L683.6 453.7V472.4M683.6 453.7L691.8 439.6M683.6 453.7L716.4 456") + fill("M667.2 429.1H681.3V436.1L676.6 437.3V445.5H668.4V437.3L666 436.1Z") + fill("M656.7 420.9Q660.2 416.2 674.2 415.1Q688.3 416.2 690.6 420.9L689.4 426.8Q674.2 436.1 657.9 425.6Z") + thin("M657.9 422.1Q674.2 427.9 689.4 422.1") + "</g>" +
      // near foot board with its heel rest and strap
      "<g>" + fill("M650.8 502.8Q660.2 480.6 675.4 478.8L695.3 480.6L710.5 468.9L725.7 481.8L701.1 501.7L664.9 529.7L645 507.5Z") + thin("M645 507.5L650.8 502.8Q660.2 500.5 668.4 504Q677.8 504 684.8 497L702.3 480.6") + fill("M710.5 468.9L784.2 392.9L790.1 405.7L786.6 417.4L774.9 430.3L771.3 444.3L757.3 456H752.6L723.4 484.1Z") + thin("M717.5 475.9L781.9 409.2L784.2 394M722.2 463L728.1 468.9M733.9 450.8L739.8 457.2M745.6 438.5L751.5 444.3M757.3 426.8L763.2 432M769 414.5L773.7 419.8M774.9 430.3L763.2 442L757.3 456") + fill("M704.7 464.2L712.8 460.7L731.6 501.7L717.5 505.2L702.3 478.3Z") + "</g>" +
      // handle in its holder
      "<g>" + fill("M794.8 339Q797.1 335.5 805.3 335.5L813.5 336.7L827.5 351.9L814.6 367.1L807.6 365.9L805.3 349.6L793.6 347.2L792.4 344.9L798.3 343.7Z") + fill("M797.1 348.4L806.4 351.9L802.9 365.9L790.1 392.9L783 390.5L792.4 368.3Z") + dots([[799.4, 378.8, 9.9], [799.4, 378.8, 6.1]]) + "</g>" +
      part("bolts", dots([[866.1, 358.9, 4.2], [1010, 344.9, 4.2], [1073.2, 363.6, 4.2], [1063.8, 419.8, 4.2], [807.6, 413.9, 4.2], [1084.9, 532.1, 4.2], [213.3, 477.1, 3.5], [664.9, 547.3, 3.5], [674.2, 463, 3.5]]));
  }
  function fanRower(part, state) {
    return "<g>" + fill("M159.1 440.9L182.2 445.7V510.1L182.8 519.2L161.6 520.4Z") + fill("M140.3 525.2L219.2 501L220.4 522.2L155.5 537.4Z") + thin("M155.5 528.3L220.4 508.8") + fill("M201.6 448.2L220.4 451.8L199.8 516.1L177.3 523.4Z") + fill("M203.4 504.6L218 501L236.2 504.6V515.5L232.6 519.8L221 522.2L219.2 509.5Z") + thin("M219.2 509.5L236.2 504.6") + fill("M121.5 530.1L138.5 524.6L155.5 528.3V539.8L140.9 545.9L126.4 544.6L121.5 540.4Z") + thin("M121.5 530.1L140.3 532.5V545.9M140.3 532.5L155.5 528.3") + "</g>" +
      // front foot with its two wheels, and the legs
      "<g>" + fill("M998.2 685.4L1048 661.7L1114.7 629L1138.4 633.2V644.7L1043.1 687.8L1026.1 692.1Z") + thin("M1038.3 679.9L1138.4 634.4") + fill("M1114.1 627.2L1128 621.1L1142.6 623.5L1139 644.7L1133.5 644.7V633.2L1115.3 629.6Z") + dots([[1160.8, 633.2, 10.9, 10.3]]) + fill("M1139 643.5Q1137.7 621.1 1153.5 617.4L1161.4 612.6Q1172.9 613.8 1178.4 623.5L1177.8 630.8L1159.6 638.7L1142.6 642.9Z") + dots([[1026.1, 700, 10.9, 10.3]]) + fill("M978.2 692.1L992.1 685.4L1006.7 686.6L1005.5 709.7L1001.8 712.7L981.8 709.1L978.2 706.6Z") + thin("M978.2 692.1L1003.1 696.3V712.1") + fill("M1004.9 709.7Q1003.7 683.6 1018.8 681.1L1031 676.9Q1040.7 678.7 1044.9 688.4V696.3L1026.1 704.8Z") + fill("M973.9 485.8H993.4L1062.5 648.4L1071.6 650.2L1074.7 661.7L1048 657.5Q1043.1 655.7 1041.9 650.8Z") + thin("M979.4 492.5L1048 649.6") + fill("M1120.8 367.5L1130.5 363.2L1114.1 470.6L1092.2 652.6L1074 662.3L1098.9 461.5Z") + thin("M1105.6 491.9L1086.8 640.5") + fill("M1106.2 312.9L1128 305L1148.1 332.9L1146.2 353.5L1124.4 362L1120.8 367.5L1107.4 318.9Z") + thin("M1112.3 311.7L1131.1 339L1126.2 360.8M1131.1 339L1148.1 332.9") + "</g>" +
      // monitor and its arm
      "<g>" + fill("M823.5 189.7L882.9 283.8L889 286.2V292.3L884.8 297.7V312.9L916.9 303.8L912.7 270.4L901.1 263.7L849 181.2L847.7 171.5L833.2 167.9Z") + thin("M831.4 176.4L833.8 183.7L869.6 240.7M875 250.4L887.2 267.4L907.2 275.3") + fill("M804.7 107.8L841.1 100.5Q844.1 100.5 844.1 103V126.6L850.8 127.2V163.6L844.7 166.1L825.9 169.1L814.4 170.3L805.3 168.5Z") + thin("M805.3 107.8L812.6 108.4L844.1 101.7M812.6 108.4V169.7M814.4 129.7L825.9 130.9L850.8 127.2M825.9 130.9V168.5M832 131.5V168.5") + fill("M813.8 178.2Q808.9 176.4 804.7 181.8L806.5 183L815 181.2Z") + dots([[821.7, 180.6, 9.1, 10.3]]) + fill("M818.6 253.4L833.2 250.4L842.9 248.6L855 250.4L859.9 249.2L867.2 245.5L874.4 250.4L867.2 259.5L850.2 260.7L835 269.2L833.8 267.4L851.4 258.9L821.1 256.5Z") + open("M877.5 243.1L891.4 238.9") + dots([[892.6, 240.1, 4.2, 4.9], [871.4, 245.5, 6.1, 6.1], [897.5, 287.4, 6.7, 6.7]]) + "</g>" +
      // front beam, with the bungee inside it
      "<g>" + fill("M679.1 471.2L879.3 397.8H916.9V438.5L685.2 522.2Z") + "</g>" +
      '<g data-part="strap" class="dash p-strap' + state("strap") + '">' + open("M698.5 490.6L886.6 423.9") + "</g>" +
      // rail and its end cap
      "<g>" + fill("M159.1 405.1L166.4 403.3L191.9 397.2L261.7 406.9L334.5 419.1L516.5 451.2L616.6 468.2L590.5 517.9L516.5 505.8L431.6 491.3L310.2 468.8L159.1 443.3Z") + "</g>" +
      part("rail", open("M191.9 397.2L261.7 406.9L334.5 419.1L516.5 451.2L616.6 468.2M166.4 404.5L249.5 417.2L310.2 427.5L370.9 437.3L431.6 447.6L516.5 462.7L594.1 475.5")) +
      "<g>" + fill("M156.1 398.4L182.8 393L188.9 394.2L192.5 397.2L168.8 405.1H159.7L156.1 403.9Z") + thin("M156.1 398.4L164.6 399.6L168.8 405.1M164.6 399.6L187.1 393.6") + "</g>" +
      // seat on its rollers
      part("seat", fill("M387.9 436L398.2 454.2L407.3 455.5L419.4 460.9L431.6 444.5L428.5 436Z") + fill("M434 438.5L442.5 450L444.9 449.4Q461.9 442.1 469.2 437.9Q472.8 433 466.7 428.8Z") + dots([[441.3, 443.9, 4.2, 5.5], [408.5, 451.2, 4.9, 4.9]])) +
      "<g>" + fill("M337.5 428.2L341.8 406.9Q343.6 403.3 356.3 401.5Q370.9 405.1 378.2 405.1Q386.7 402.7 392.7 393Q404.2 383.9 420.6 383.9Q437.6 388.7 464.9 393.6Q489.2 394.8 494 398.4Q497.1 400.9 500.1 419.1L471 428.2Q446.7 438.5 433.4 440.3Q416.4 440.9 404.2 439.7Q364.8 434.8 340.5 430Q337.5 430 337.5 428.2Z") + thin("M341.8 406.9L356.3 408.7Q370.9 413 398.2 414.8Q425.5 422.1 438.8 420.9Q461.9 410.6 486.2 408.1Q495.9 403.9 495.3 400.9") + "</g>" +
      // foot rest
      "<g>" + fill("M683.9 522.2L713.7 512.5L710.6 525.2L698.5 535.5L683.3 541.6L665.1 546.5L674.2 530.1Z") + fill("M550.5 526.4L571.1 519.2L590.5 517.9L563.8 546.5L557.7 537.4Z") + fill("M640.9 468.8Q656 449.4 674.2 448.2Q679.1 449.4 675.4 455.5L659.1 470Z") + fill("M588.7 479.7Q590.5 473.7 600.2 475.5L606.3 473.7L620.8 468.2L633 470L640.3 474.9L610.5 508.8L592.9 491.9Z") + thin("M604.5 473.7L616.6 495.5M595.4 490L609.3 504.6") + fill("M554.1 556.8L583.2 528.3L607.5 507L637.8 473.7L648.7 467.6L681.5 470L685.2 532.5L674.2 530.1L662.1 540.4L665.1 548.3L662.1 551.3L613.6 558.6L562 561.6Q555.3 561 554.1 556.8Z") + thin("M563.8 556.2L616.6 504L643.9 472.4M643.9 474.9L685.2 531.9M625.7 508.8L671.8 531.3M620.8 516.1L663.3 539.2M625.7 508.8L620.8 516.1") + "</g>" +
      // chain and handle
      part("chain", open("M771.3 423.3L883.5 382")) +
      "<g>" + fill("M774.9 423.9H795.6Q800.4 425.1 802.2 426.9L783.4 433L771.3 431.2Z") + fill("M722.8 433Q731.9 428.2 738.5 427.5L750.1 422.7L764 423.9L771.3 421.5L774.9 430L782.2 432.4L748.2 444.5L728.8 449.4L726.4 438.5Z") + fill("M674.2 477.3Q664.5 474.9 665.7 465.2Q668.2 457.3 677.9 453L722.8 433Q728.8 436 728.8 448.2L695.5 463.9Q680.3 473.7 674.2 477.3Z") + "</g>" +
      // fan in its housing
      "<g>" + fill("M941.2 256.5Q971.5 246.1 997 246.1Q1044.3 249.2 1077.7 279.5Q1112.3 318.9 1113.5 370.5Q1112.3 422.1 1086.8 452.4Q1062.5 479.7 1014 491.9L977.6 370.5Z") + thin("M995.8 247.4Q1050.4 256.5 1081.9 285.6Q1108.6 322 1110.4 373.6Q1109.8 406.9 1103.8 426.3") + '<ellipse cx="985.5" cy="372.9" rx="106.8" ry="121.9" transform="rotate(-20 985.5 372.9)"/>' + thin("M977.6 250.4Q1032.2 256.5 1062.5 289.2Q1096.5 328 1097.7 379.6Q1097.7 410 1089.2 433") + fill("M912.1 272.2Q913.9 262.5 929 255.9L953.3 249.8L958.2 252.8Q935.1 258.3 913.3 277.1Z") + fill("M1038.9 271.6Q1044.3 265.6 1051.6 265.6L1065.6 261.3Q1074.7 263.7 1079.5 270.4L1085 280.7L1083.1 285.6L1066.2 290.4L1057.7 294.1Q1049.2 279.5 1038.9 275.3Z") + fill("M1081.3 436.6L1088.6 433L1102.6 431.2L1106.2 425.1L1110.4 431.2Q1109.8 443.3 1102 449.4L1081.9 457.9Q1073.4 461.5 1068.6 457.3Q1079.5 449.4 1081.3 436.6Z") + thin("M876.9 358.4L897.5 354.1L905.4 366.3L877.5 362M882.3 410H907.8L915.1 428.8") + "</g>" +
      part("fan", '<ellipse class="thin" cx="978.2" cy="376" rx="79.5" ry="89.8" transform="rotate(-14 978.2 376)"/>' + '<ellipse cx="973.3" cy="377.2" rx="64.9" ry="75.2" transform="rotate(-14 973.3 377.2)"/>' + '<ellipse class="thin" cx="973.3" cy="377.2" rx="53.4" ry="61.9" transform="rotate(-14 973.3 377.2)"/>' + '<ellipse class="thin" cx="973.3" cy="377.2" rx="41.9" ry="48.5" transform="rotate(-14 973.3 377.2)"/>' + '<ellipse class="thin" cx="973.3" cy="377.2" rx="30.3" ry="35.2" transform="rotate(-14 973.3 377.2)"/>' + '<ellipse class="thin" cx="973.3" cy="377.2" rx="18.8" ry="21.8" transform="rotate(-14 973.3 377.2)"/>' + '<ellipse cx="972.7" cy="377.2" rx="10.3" ry="12.1" transform="rotate(-14 972.7 377.2)"/>' + thin("M945.4 311.1L968.5 364.5M982.4 389.9L1001.8 443.3M910.8 366.9L962.4 375.4M984.9 379L1038.3 388.1M1009.1 322L979.4 366.9M938.1 433L966.7 388.7")) +
      part("bolts", dots([[210.7, 451.8, 4.2, 4.2], [688.8, 495.5, 4.2, 4.2], [675.4, 540.4, 4.2, 4.2], [893.2, 437.3, 4.2, 4.2], [897.5, 287.4, 4.2, 4.2], [871.4, 245.5, 4.2, 4.2], [821.7, 180.6, 4.2, 4.2], [1052.8, 655.7, 4.2, 4.2], [1067.4, 649, 4.2, 4.2], [1067.4, 658.1, 4.2, 4.2], [1054.6, 275.9, 4.2, 4.2], [1084.4, 450, 4.2, 4.2], [1020.7, 698.7, 4.2, 4.2], [1155.3, 633.2, 4.2, 4.2]]));
  }
  Feel.drawing = function (kind) {      // the rower alone, for the Connections page and until the Pi has answered
    var part = function (id, html) { return '<g class="p-' + id + '">' + html + "</g>"; };
    return '<svg viewBox="110 52 1080 710">' + paint(kind, {}, part, function () { return ""; }).replace(/<text.*?<\/text>/, "").replace(/m-tank/g, "rw-tank") + "</svg>";
  };
  function rowerDrawing(r, list) {
    var by = {};
    var several = {};
    list.forEach(function (c) { var id = partOf(c); if (by[id]) several[id] = true; else by[id] = c; });   // the first one due
    var water = r.water_state === "ok" ? "water" : r.water_state;
    var state = function (id) { return by[id] ? " " + by[id].state : ""; };
    var part = function (id, html) { return '<g data-part="' + id + '" class="p-' + id + state(id) + '">' + html + "</g>"; };
    var kind = r.drawing, parts = PARTS[kind];
    var svg = '<svg viewBox="110 52 1080 710" aria-hidden="true">' + paint(kind, r, part, state) + "</svg>";
    var ids = Object.keys(parts).filter(function (id) { return id === "water" || by[id]; });
    svg += '<svg class="leads" viewBox="110 52 1080 710" aria-hidden="true">' + ids.map(function (id) {
      var p = parts[id], a = p.at;
      return '<g data-part="' + id + '" class="' + (id === "water" ? water : by[id].state) + '"><path class="wide" d="M' + p.from + "L" + a + '"/><path class="narrow" d="M' + p.narrow + "L" + a + '"/><circle cx="' + a[0] + '" cy="' + a[1] + '" r="9"/></g>';
    }).join("") + "</svg>";
    return '<dl class="stats modo">' + stat(thousands(r.odometer_m), "m", "Rowed on this rower") + "</dl>" + '<div class="mdraw">' + svg + '</div><div class="mtags">' + ids.map(function (id) {
      var c = by[id], days = r.days_in_tank;
      return '<button type="button" class="mtag at-' + parts[id].place + " " + (c ? c.state : water) + '" data-part="' + id + '" aria-pressed="' + (mPart === id) + '"><span>' + (several[id] ? TOGETHER[id] : c ? esc(c.label) : "Water") + "</span><b>" +
        (c ? dueText(c) : days === null ? "Date not set" : days + (days === 1 ? " day old" : " days old")) + "</b></button>";
    }).join("") + "</div>";
  }
  function countedFrom(c, day) { return (c.log.some(function (x) { return x.at === c.done_at; }) ? "Last done " : c.id === "chlorine" && curRower().water_changed ? "New water " : "Counting since ") + day(c.done_at); }
  function doneLog(c) {  // the days the check was done, newest first, each to change or remove; water: only dates
    var water = c.id === "water", open = mLog && mLog.check === c.id ? mLog : {}, few = 3, shown = open.all ? c.log : c.log.slice(0, few);
    var form = function (t, m) {   // t 0: a date to add
      return '<li class="edit"><div class="fields dated">' + Dates.field("ml-date", "Date", t ? dateValue(t) : "") +
        (water ? "" : '<label>Metres on the rower then<input type="number" id="ml-m" min="0" step="1" value="' + (m >= 0 ? m : "") + '"></label>') +
        '<span class="keys"><button type="button" class="key pri" data-logsave="' + t + '">Save</button><button type="button" class="key" data-logcancel>Cancel</button></span></div></li>';
    };
    return '<ul class="mlog" data-log="' + c.id + '" aria-label="' + esc(c.label) + ', dates done">' + shown.map(function (x) {
      var t = x.at, m = Math.round(x.m), day = dayText(t);
      if (open.was === t) return form(t, m);
      return "<li><span>" + day + (m >= 0 ? "<small>at " + thousands(m) + " m</small>" : "") + '</span><span class="keys"><button type="button" class="link" data-logedit="' + t + '" aria-label="Change ' + day + '">Change</button><button type="button" class="link danger" data-logremove="' + t + '" aria-label="Remove ' + day + '">Remove</button></span></li>';
    }).join("") + (open.was === 0 ? form(0) : "") + '</ul><div class="mall">' + (water || open.was === 0 ? "" : '<button type="button" class="link" data-logadd="' + c.id + '">Add a date</button>') + (c.log.length > few ? '<button type="button" class="link" data-logall="' + c.id + '">' + (open.all ? "Show fewer dates" : "Show all " + c.log.length + " dates") + "</button>" : "") + "</div>";
  }
  function partInfo(r, list) {  // below the drawing: the chosen part, with Done
    if (mPart === "water") return waterFacts(r);
    var here = list.filter(function (x) { return partOf(x) === mPart; }), c = here[0];
    if (here.length !== 1) return checksList(here, TOGETHER[mPart]);
    var dyed = c.state === "paused";
    return mTitle(esc(c.label), "m-edit-checks", "Change intervals") + '<div class="mpart"><div><p class="num ' + c.state + '">' + dueText(c).replace(/^in /, "Due in ") + '</p>' +
      '<div class="meter"><i class="' + (c.state === "overdue" ? "over" : c.state === "soon" ? "due" : "") + '" style="width: ' + (dyed ? 0 : Math.max(1.5, Math.min(100, c.frac * 100)).toFixed(1)) + '%"></i></div>' +
      '<p class="hint">' + (dyed ? "Water dyed blue: don't add chlorine" : ruleText(c) + (c.done_at ? ". " + countedFrom(c, dayText) + ", " + thousands(c.since_m) + " m ago." : ".")) + "</p></div>" +
      (dyed ? "" : '<button type="button" class="key pri" data-done="' + c.id + '" aria-label="' + esc(c.label) + ' done">Done</button>') + "</div>" + doneLog(c);
  }

  function checksList(list, title) {
    return mTitle(title || "Checks", "m-edit-checks", "Change intervals") + (list.map(function (c) {
      var dyed = c.state === "paused", open = !!mLog && mLog.check === c.id;
      return '<div class="mcheck"><div><b>' + esc(c.label) + "</b><small>" + (dyed ? "Water dyed blue: don't add chlorine" : ruleText(c)) + "</small>" +
        '<button type="button" class="link" data-logopen="' + c.id + '" aria-expanded="' + open + '">' + (c.log.length ? "Last done " + dayText(c.log[0].at) : "Not done yet") + "</button>" + "</div>" +
        '<div class="meter"><i class="' + (c.state === "overdue" ? "over" : c.state === "soon" ? "due" : "") + '" style="width: ' + (dyed ? 0 : Math.max(1.5, Math.min(100, c.frac * 100)).toFixed(1)) + '%"></i></div>' +
        '<div class="due">' + dueText(c) + "</div>" + (dyed ? "<span></span>" : '<button type="button" class="key" data-done="' + c.id + '" aria-label="' + esc(c.label) + ' done">Done</button>') + "</div>" + (open ? doneLog(c) : "");
    }).join("") || '<p class="hint">All checks are off. Turn some on under Change intervals.</p>');
  }
  function guideText(r) {  // where the times come from
    return isWater(r) ? '<p class="hint">Source of the standard times: <a href="' + esc(maint.guide_url) + '" target="_blank" rel="noopener">' + esc(maint.guide) + "</a>.</p>" : "";
  }
  function checksForm(r) {
    return mTitle("Change intervals", "m-edit-checks", "Done", true) + '<p class="hint">A check is due after the metres or the time, whichever comes first. 0 is not used. Checks due every 1 to 3 weeks are only shown here, not as a note on Connections.</p>' + r.checks.map(function (c) {
      return '<div class="mcheck edit" data-check="' + c.id + '"><b>' + esc(c.label) + '</b><div class="nums"><input type="number" min="0" max="100000000" step="1000" data-f="km" value="' + (c.km * 1000) + '" aria-label="' + esc(c.label) + ', metres"> m or ' +
        '<input type="number" min="0" max="120" step="1" data-f="time" value="' + (c.weeks || c.months) + '" aria-label="' + esc(c.label) + ', time"> ' +
        '<select data-f="unit" aria-label="' + esc(c.label) + ', weeks or months">' + options({ weeks: "weeks", months: "months" }, c.weeks ? "weeks" : "months") + '</select> <button type="button" class="key save" data-save-check>Save</button></div>' +
        '<button type="button" class="switch" role="switch" aria-checked="' + c.on + '" data-toggle-check aria-label="' + esc(c.label) + '"><i></i></button></div>';
    }).join("");
  }

  function pickType(r) {
    return "<h2>What kind of rower is it?</h2><p class=\"hint\">" + (r.has_s4 ? "PiRowFlo reads an S4 Monitor, so this is most likely a WaterRower. The checks depend on it." : "The checks depend on it.") + '</p><div class="mtypes">' +
      Object.keys(maint.types).map(function (t) {
        return '<button type="button" class="pick" data-type="' + t + '" aria-pressed="' + (r.suggested === t) + '"><span><b>' + esc(maint.types[t]) + "</b><small>" + TYPE_SUB[t] + "</small></span></button>";
      }).join("") + "</div>";
  }

  function isWater(r) { return r.type === "waterrower" || r.type === "water"; }
  function options(names, value) {
    return Object.keys(names).map(function (k) { return '<option value="' + k + '"' + (k === value ? " selected" : "") + ">" + esc(names[k]) + "</option>"; }).join("");
  }
  function levelField(id, r) {
    return '<label>Water level, L<input id="' + id + '" type="number" min="' + r.water_range[0] + '" max="' + r.water_range[1] + '" step="0.1" value="' + (r.water_l || (r.type === "waterrower" ? 17 : "")) + '"></label>';
  }
  function rowerForm(r) {
    return mTitle(esc(r.name), "mr-cancel", "Close") + '<div class="form"><div class="fields"><label>Name<input id="mr-name" maxlength="40" value="' + esc(r.name) + '"></label>' +
      '<label>Type<select id="mr-type">' + options(maint.types, r.type) + "</select></label>" +
      (r.type === "waterrower" ? '<label>Model<select id="mr-model"><option value="">Not set</option>' + options(maint.models, r.model) + "</select></label>" : "") + (isWater(r) ? levelField("mr-water", r) : "") +
      '<button type="button" class="key pri" id="mr-save">Save</button></div>' +
      (isWater(r) ? '<p class="hint">' + (r.type === "waterrower" ? "17 L is standard for a WaterRower, never above 19 L (see the sticker on the tank)." : "If you know it: see the scale on the tank.") + " The level is saved with every training.</p>" : "") +
      '<section class="form"><div><h3>Metres on this rower</h3><p class="hint">Counted by PiRowFlo since ' + Dates.month(new Date(r.since * 1000)) + ", " + sessionsText(r.sessions) + ".</p></div>" +
      '<div class="fields"><label>Metres before PiRowFlo<input id="mo-start" type="number" min="0" step="1" value="' + Math.round(r.start_m) + '"></label><button type="button" class="key" id="mo-save">Save metres</button>' +
      '<button type="button" class="key danger" id="mo-reset">Reset lifetime</button></div></section><p class="hint">The sensors, other rowers and the switch for Maintenance are on the <a href="#devices">Devices</a> page.</p></div>';
  }
  function waterForm(r) {
    return mTitle("New water", "mw-cancel", "Close") + '<div class="form"><div class="fields dated">' + Dates.field("mw-date", "Date", dateValue()) + levelField("mw-level", r) +
      '<label class="check"><input type="checkbox" id="mw-dyed"' + (r.dyed ? " checked" : "") + '>Water dyed blue</label><button type="button" class="key pri" id="mw-save">Save water change</button></div>' +
      '<p class="hint">The days in the tank and the chlorine tablet start again. Treat the new water as <a href="' + esc(maint.water_help) + '" target="_blank" rel="noopener">WaterRower says</a>.</p></div>';
  }

  function waterFacts(r) {
    return mTitle("Water", "mw-log", "New water") + "<p>" + (r.water_l ? r.water_l + " L, " : "") + (r.water_changed ? "new on " + dayText(r.water_changed) + " (" + r.days_in_tank + (r.days_in_tank === 1 ? " day" : " days") + " ago)" : "last change not logged") +
      ". " + r.tablets + (r.tablets === 1 ? " chlorine tablet" : " chlorine tablets") + " since.</p>" +
      '<div class="msensor"><span>Water dyed blue</span><button type="button" class="switch" role="switch" aria-checked="' + r.dyed + '" id="mw-dyedsw" aria-label="Water dyed blue"><i></i></button></div>' +
      (r.dyed ? '<p class="mwarn">Don\'t add chlorine to dyed water. Its reminder is paused.' + (r.water_state === "ok" ? "" : " Dyed water is changed every year.") + "</p>" : "") +
      (r.water_log.length ? doneLog({ id: "water", label: "New water", log: r.water_log.map(function (t) { return { at: t }; }).reverse() }) : "");
  }
  function rowerFacts(r) {
    var model = r.type === "waterrower" && r.model ? maint.models[r.model].replace(/ \(.*/, "") : "", names = r.sensors.map(function (x) { return x.name; });
    var html = "<section>" + mTitle(esc(r.name), "m-edit-rower", "Edit") + "<p>" + esc(maint.types[r.type]) + (model ? ", " + esc(model) : "") +
      (names.length ? ", with " + esc(names.length > 1 ? names.slice(0, -1).join(", ") + " and " + names[names.length - 1] : names[0]) : "") + ".</p></section>";
    html += guideText(r);
    if (r.type === "waterrower") {
      var link = function (url, text) { return '<a href="' + esc(url) + '" target="_blank" rel="noopener">' + text + ic("external-link") + "</a>"; };
      html += '<section class="help"><h2>Help and spare parts</h2><div class="links">' + (r.parts_url ? link(r.parts_url, "Parts drawings") : "") + link(maint.water_help, "Water treatment") + "</div>" +
        (r.parts_url ? "" : '<p class="hint">Pick your model under Edit to get its parts drawings.</p>') + "</section>";
    }
    return html;
  }

  function renderDueNote(st) {
    var m = st && st.maintenance;
    var due = m && m.enabled ? m.due || [] : [];
    $("due-note").hidden = !due.length;
    if (due.length) {
      setHtml("due-text", "<b>" + esc(due[0].text) + "</b>" + due.slice(1).map(function (d) { return "<span> · " + esc(d.text) + "</span>"; }).join(""));
    }
    var on = !!(m && m.enabled);
    setText("maint-on", (function (all) { return all.length ? "On for " + all.map(function (r) { return r.name; }).join(", ") + "." : "Off."; })(rowerList(st).filter(function (r) { return r.maint; })));
    $("sw-note-row").hidden = !on;
    if (m) $("sw-note").setAttribute("aria-checked", String(m.note !== false));
  }

  $("sw-note").addEventListener("click", function () {
    var on = this.getAttribute("aria-checked") !== "true";
    mAction("settings", { note: on }).then(function (ok) {
      if (ok && last && last.maintenance) { last.maintenance.note = on; render(); }
    });
  });
  // --- Backup (System tab): one file with everything saved, see adapters/backup.py ---
  var bk = null, bkSending = null, bkError = "", bkTimer = null, bkState = "";     // bkSending: % of the upload

  function count(n, one, many) { return thousands(n) + " " + (n === 1 ? one : many); }
  function loadBackup() {
    clearTimeout(bkTimer);
    if ($("view-system").hidden) return;
    var again = function () { bkTimer = setTimeout(loadBackup, bk && bk.restore.state === "restoring" ? 1000 : 5000); };
    if (document.hidden || behind()) { again(); return; }
    api("GET", "/api/backup").then(function (data) {
      bk = data;
      var state = data.restore.state;
      if (bkState === "restoring" && state === "done") { toast("Backup restored"); loadTrainings(); }
      bkState = state;
      renderBackup();
    }).catch(function () { /* the next time */ }).then(again);
  }
  function renderBackup() {
    if (!bk) return;
    var job = bk.restore, found = job.state === "ready" && bkSending === null ? job.found : null, going = job.state === "restoring";
    var fresh = job.time && bk.now - job.time < 600, title, text, bar = null, error = bkError;
    var running = !!last && ACTIVE.indexOf(last.program.state) >= 0;
    if (bkSending !== null) {
      title = bkSending < 100 ? "Sending the file, " + bkSending + " %" : "Checking the file…";
      text = "Nothing is changed yet."; bar = bkSending;
    } else if (going) {
      title = job.total ? "Restoring training " + Math.min(job.done + 1, job.total) + " of " + job.total : "Restoring…";
      text = "Leave the Pi on. If the power fails, restore the same file again."; bar = job.total ? job.done / job.total * 100 : 0;
    } else if (found) {
      title = "Backup" + (found.created ? " of " + tDate(found.created) : "");
      text = count(found.trainings, "training", "trainings") + ", " + count(found.athletes, "athlete", "athletes") + ". " +
        (found.add ? thousands(found.add) + " will be added to this Pi" : "All trainings are on this Pi already") +
        (found.left_out ? ", the " + thousands(found.left_out) + " oldest don't fit" : "") + ". " +
        "No training is deleted. “Restore everything” also takes the athletes, totals, saved devices, maintenance and other settings from the backup, in place of those on this Pi.";
    } else {
      var days = bk.last ? Math.round((new Date(bk.now * 1000).setHours(0, 0, 0, 0) - new Date(bk.last * 1000).setHours(0, 0, 0, 0)) / 864e5) : 0;
      title = fresh && job.state === "done" ? "Restored, " + count(job.result.added, "training", "trainings") + " added" :
        !bk.last ? "No backup yet" : "Last backup " + (days < 1 ? "today" : days === 1 ? "yesterday" : days + " days ago") +
        (bk.new ? ", " + count(bk.new, "new training", "new trainings") + " since" : "");
      text = "One file with all trainings, athletes, devices, maintenance and settings. Keep it on another device. It holds personal data." +
        (running ? " Stop the connection to restore a backup." : "");
      if (fresh && job.state === "error") error = error || "The restore stopped: " + job.error;
    }
    setText("b-title", title); setText("b-text", text); setText("b-error", error);
    $("b-error").hidden = !error;
    $("b-bar").hidden = bar === null; if (bar !== null) $("b-bar").value = bar;
    $("b-keys").hidden = bkSending !== null || going || !!found;
    $("b-ask").hidden = !found;
    $("b-put").disabled = $("b-all").disabled = $("b-add").disabled = running;
    $("b-add").hidden = !!found && !found.add;
    renderReset();
  }
  $("b-get").addEventListener("click", function () { bkError = ""; setTimeout(loadBackup, 1500); });
  $("b-put").addEventListener("click", function () { $("b-file").value = ""; $("b-file").click(); });
  $("b-file").addEventListener("change", function () {
    var file = this.files[0], x = new XMLHttpRequest();        // fetch can't tell how far an upload is
    if (!file) return;
    bkError = ""; bkSending = 0; renderBackup();
    var end = function (error) { bkSending = null; bkError = error || ""; renderBackup(); loadBackup(); };
    x.open("POST", "/api/backup/upload");
    x.setRequestHeader("Content-Type", "application/zip");
    x.upload.onprogress = function (e) { if (e.lengthComputable) { bkSending = Math.floor(e.loaded / e.total * 100); renderBackup(); } };
    x.onload = function () {
      var data = {};
      try { data = JSON.parse(x.responseText); } catch (e) { /* shown below */ }
      if (x.status === 200 && data.found) bk.restore = { state: "ready", found: data.found };
      end(x.status === 200 ? "" : data.error || "HTTP " + x.status);
    };
    x.onerror = function () { end("The file could not be sent to the Pi."); };
    x.send(file);
  });
  function restoreBackup(settings) {
    var found = bk && bk.restore.found;
    if (!found) return;
    bkError = "";
    api("POST", "/api/backup/restore", { key: found.key, settings: settings }).then(function () {
      bkState = "restoring"; bk.restore = { state: "restoring", done: 0, total: found.add };
    }).catch(function (e) { bkError = e.message; }).then(function () { renderBackup(); loadBackup(); });
  }
  $("b-all").addEventListener("click", function () { restoreBackup(true); });
  $("b-add").addEventListener("click", function () { restoreBackup(false); });
  $("b-cancel").addEventListener("click", function () {
    var found = bk && bk.restore.found;
    bkError = "";
    if (found) api("POST", "/api/backup/cancel", { key: found.key }).catch(function () { /* the file is replaced next time */ }).then(loadBackup);
  });

  // --- Full reset to default (System tab): a red warning first, its second button does it ---
  var rOpen = false, rBusy = false, rError = "", rWait = 0;      // rWait: not before this time

  function renderReset() {
    var running = !!last && ACTIVE.indexOf(last.program.state) >= 0, n = bk ? bk.trainings : 0;
    $("r-row").hidden = rOpen; $("r-warn").hidden = !rOpen;
    if (!rOpen) return;
    setText("r-text", (n > 1 ? "All " + thousands(n) + " trainings" : "All trainings") + ", athletes, totals, saved devices, maintenance and other settings are deleted from this Pi. This can't be undone.");
    setText("r-tip", bk && bk.sending ? "The backup is being downloaded…" : "Tip: make a backup first. " +
      (!bk ? "" : !bk.last ? "There is none yet." : bk.new ? count(bk.new, "training is", "trainings are") + " not in a backup yet." :
        "The last one is of " + tDate(bk.last) + ". Settings you changed since are not in it."));
    var error = running ? "Stop the connection first." : rError;
    setText("r-error", error); $("r-error").hidden = !error;
    setText("r-yes", rBusy ? "Deleting…" : "Yes, delete everything");
    $("r-yes").disabled = running || rBusy || !!(bk && bk.sending) || Date.now() < rWait;
    $("r-cancel").disabled = rBusy;
  }
  function resetWaits(ms) { rWait = Date.now() + ms; renderReset(); setTimeout(renderReset, ms + 20); }
  function closeReset() { if (rBusy) return; rOpen = false; rError = ""; renderReset(); }
  $("r-open").addEventListener("click", function () {
    rOpen = true; rError = "";
    resetWaits(1000);                                  // a double tap must not go through
    $("r-warn").focus({ preventScroll: true }); $("r-warn").scrollIntoView({ block: "nearest" });
    loadBackup();
  });
  $("r-cancel").addEventListener("click", function () { closeReset(); $("r-open").focus(); });
  $("r-get").addEventListener("click", function () { rError = ""; resetWaits(3000); setTimeout(loadBackup, 1500); });    // the download has to begin first
  $("r-yes").addEventListener("click", function () {
    rBusy = true; rError = ""; renderReset();
    api("POST", "/api/reset", { confirm: true }).then(function () {
      ["localStorage", "sessionStorage"].forEach(function (name) {       // colour, night or day, last training set…
        try {
          var s = window[name];
          Object.keys(s).forEach(function (k) { if (k.indexOf("pirowflo-") === 0) s.removeItem(k); });
        } catch (e) { /* private mode */ }
      });
      try { sessionStorage.setItem("pirowflo-reset", "1"); } catch (e) { /* no pop-up then */ }
      location.reload();
    }).catch(function (e) { rBusy = false; rError = e.message; renderReset(); });
  });
  try {
    if (sessionStorage.getItem("pirowflo-reset")) { sessionStorage.removeItem("pirowflo-reset"); toast("PiRowFlo is reset to default", 7000); }
  } catch (e) { /* private mode */ }

  $("view-maintenance").addEventListener("change", function (e) {
    var t = e.target.dataset.partOf ? Dates.changed(e.target) : e.target;
    if (t.id === "ml-date" && t.value && $("ml-m")) {      // the odometer's value on that day, still to be corrected by hand
      var day = t.value;
      $("ml-m").value = "";
      api("GET", "/api/maintenance/metres?rower=" + encodeURIComponent(mSel) + "&at=" + dayTime(day)).then(function (data) {
        if ($("ml-m") && $("ml-date").value === day && !$("ml-m").value && data.m !== null) $("ml-m").value = data.m;
      }).catch(function () {});               // left empty, the Pi fills it in when saving
    }
  });
  $("view-maintenance").addEventListener("click", function (e) {
    var t = e.target.closest("button, [data-part]");
    if (!t) return;
    var r = curRower();
    if (t.dataset.part) { mPart = t.dataset.part; mEdit = {}; mLog = null; renderMaint(); $("m-main").scrollIntoView({ block: "nearest" }); return; }
    if (t.dataset.type) { mAction("rower", { type: t.dataset.type }); return; }
    if (t.dataset.done) {
      // no question: it can be undone, with the time the Pi has written down for it
      var id = t.dataset.done, times = function (x) { return x.checks.filter(function (c) { return c.id === id; })[0].log.map(function (e) { return e.at; }); };
      var before = times(r), refill = Feel.meter(t);
      mAction("done", { check: id }).then(function (ok) {
        if (!ok) return;
        refill();
        var at = times(maint.rowers.filter(function (x) { return x.id === r.id; })[0]).filter(function (x) { return before.indexOf(x) < 0; })[0];
        Feel.undo("Done today, date saved", function () { mAction("remove_done", { rower: r.id, check: id, was: at }); });
      });
      return;
    }
    var log = t.closest("[data-log]"), check = log && log.dataset.log, d = t.dataset;
    if (d.logopen) { mLog = mLog && mLog.check === d.logopen ? null : { check: d.logopen }; renderMaint(); return; }
    if (d.logall) { mLog = { check: d.logall, all: !(mLog && mLog.check === d.logall && mLog.all) }; renderMaint(); return; }
    if (d.logedit) { mLog = { check: check, all: !!mLog && mLog.check === check && mLog.all, was: Number(d.logedit) }; renderMaint(); document.querySelector("[data-part-of=ml-date]").focus(); return; }
    if (d.logadd) { mLog = { check: d.logadd, all: !!mLog && mLog.check === d.logadd && mLog.all, was: 0 }; renderMaint(); document.querySelector("[data-part-of=ml-date]").focus(); return; }
    if ("logcancel" in d) { mLog.was = null; renderMaint(); return; }
    if (d.logsave) {
      var day = $("ml-date").value, was = Number(d.logsave);
      if (!day) { toast("Choose a day, month and year"); return; }
      if (day > dateValue()) { toast("This date is still to come"); return; }
      var at = was && day === dateValue(was) ? was : dayTime(day);
      (check === "water" ? mAction("change_water", { was: was, at: at }) : mAction(was ? "change_done" : "done", { check: check, was: was, at: at, m: $("ml-m").value }))
        .then(function (ok) { if (ok) { if (mLog) mLog.was = null; renderMaint(); toast("Saved"); } });
      return;
    }
    if (d.logremove) {
      if (confirm("Remove " + dayText(Number(d.logremove)) + "? " + (check === "water" ? "The water" : "The check") + " then counts from the date before it again."))
        mAction(check === "water" ? "remove_water" : "remove_done", { check: check, was: Number(d.logremove) }).then(function (ok) { if (ok) toast("Date removed"); });
      return;
    }
    var row = t.closest("[data-check]");
    if (row && t.hasAttribute("data-toggle-check")) {
      mAction("check", { check: row.dataset.check, on: t.getAttribute("aria-checked") !== "true" }); return;
    }
    if (row && t.hasAttribute("data-save-check")) {
      var time = row.querySelector('[data-f="time"]').value, weeks = row.querySelector('[data-f="unit"]').value === "weeks";
      mAction("check", { check: row.dataset.check, km: Number(row.querySelector('[data-f="km"]').value) / 1000, months: weeks ? 0 : time, weeks: weeks ? time : 0 }); return;
    }
    switch (t.id) {
      case "m-edit-checks": mEdit = { checks: !mEdit.checks }; renderMaint(); break;
      case "m-edit-rower": mEdit = { rower: true }; renderMaint(); break;
      case "mr-save":
        var body = { name: $("mr-name").value, type: $("mr-type").value };
        if ($("mr-model")) body.model = $("mr-model").value;
        if ($("mr-water")) body.water_l = $("mr-water").value;
        mAction("rower", body).then(function (ok) { if (ok) { mEdit.rower = false; renderMaint(); } });
        break;
      case "mr-cancel": mEdit.rower = false; renderMaint(); break;
      case "mo-save":
        mAction("rower", { start_km: Number($("mo-start").value) / 1000 }).then(function (ok) { if (ok) toast("Metres saved"); });
        break;
      case "mo-reset":
        if (confirm("Reset the lifetime distance, time and strokes of " + curRower().name + " to zero? Counting starts again today. " +
            "The checks keep their distance since last done, and your saved trainings stay."))
          mAction("reset_odometer", {}).then(function (ok) { if (ok) toast("Lifetime reset"); });
        break;
      case "mw-log": mEdit = { water: true }; renderMaint(); break;
      case "mw-cancel": mEdit.water = false; renderMaint(); break;
      case "mw-save":
        if ($("mw-date").value > dateValue()) { toast("This date is still to come"); break; }
        mAction("water", { at: fromDate($("mw-date").value), water_l: $("mw-level").value, dyed: $("mw-dyed").checked })
          .then(function (ok) { if (ok) { mEdit.water = false; renderMaint(); toast("Water change saved"); } });
        break;
      case "mw-dyedsw": mAction("rower", { dyed: t.getAttribute("aria-checked") !== "true" }); break;
    }
  });
  // --- Athletes: who rows, optional max heart rate / zones / FTP (stored on the Pi) ---
  var athShown = false;   // the page was opened before the athletes were known
  var athEditing = null;  // null = form closed, "" = new athlete, else the id

  function athleteStore() { return (last && last.athletes) || { current: "guest", athletes: [] }; }
  function athleteName(id) {
    if (id === "guest") return "Guest";
    var a = athleteStore().athletes.filter(function (x) { return x.id === id; })[0];
    return a ? a.name : "Athlete";
  }
  function strapName(store, number) {
    var ble = String(number).indexOf("hr-") === 0, d = store && savedById(store, ble ? number : "hr-" + number);
    if (!d) return ble ? "Bluetooth strap" : "strap #" + number;
    if (ble) return d.nick + " (Bluetooth)";
    return d.nick.indexOf("#" + number) >= 0 ? d.nick : d.nick + " (#" + number + ")";  // no "#N (#N)"
  }
  function athleteFacts(a, devs) {
    var p = [];
    if (a.max_hr) p.push("Max HR " + a.max_hr + (a.hr_zones ? " (own zones)" : ""));
    if (a.ftp) p.push("FTP " + a.ftp + " W");
    if (a.weight_kg) p.push(a.weight_kg + " kg");
    if (a.height_cm) p.push(a.height_cm + " cm");
    [a.hr_strap, a.hr_strap_bt].forEach(function (s) { if (s) p.push(strapName(devs, s)); });
    return p.join(", ") || "No zones yet";
  }

  // Whose trainings the list shows: the athlete at the top of the page
  function athleteKeys() {
    var store = athleteStore();
    if (last) tAthlete = store.athletes.length ? store.current : "";
  }

  function rowAs(store, id) { return store.current === id ? "" : '<button type="button" class="key" data-ath="' + esc(id) + '">Select</button>'; }
  function renderAthletes(st) {
    var before = tAthlete;
    athleteKeys();
    if (tAthlete !== before) { tShown = PAGE; renderTrainings(); }
    var store = athleteStore(), devs = st.devices;
    if (location.hash === "#athletes" && $("ath-form").hidden && !athShown) { athShown = true; showAthlete(); }
    setHtml("ath-list", (store.athletes.map(function (a) {
      return '<li class="line"><div class="grow"><b>' + esc(a.name) + "</b>" + (store.current === a.id ? "<em>Rows now</em>" : "") + "<small>" + esc(athleteFacts(a, devs)) + '</small></div>' + rowAs(store, a.id) + '<button type="button" class="key" data-ath-edit="' + esc(a.id) +
        '">Edit</button></li>';
    }).join("") || '<li class="hint">No athletes yet, trainings are saved for Guest. Add one to get heart rate and power zones.</li>') +
      (store.athletes.length ? '<li class="line"><div class="grow"><b>Guest</b>' + (store.current === "guest" ? "<em>Rows now</em>" : "") + "<small>For visitors, without zones and VO2max</small></div>" + rowAs(store, "guest") + "</li>" : ""));
  }
  function showAthlete() {  // the athletes page opens with the settings of the current one
    if (!last || athEditing !== null) return;
    var store = athleteStore();
    if (store.current !== "guest" || !store.athletes.length) openAthForm(store.current === "guest" ? "" : store.current, true);
  }

  function athError(msg) { var el = $("ath-error"); el.textContent = msg || ""; el.hidden = !msg; }
  // Power zones of the FTP typed in the form (the same split the rower process uses)
  function renderPowerZones() {
    var ftp = Number($("ath-form").elements.ftp.value);
    if (!(ftp >= 30)) { setHtml("ath-pz", '<span class="muted small">Enter an FTP to see your 7 power zones.</span>'); return; }
    var w = POWER_ZONES.map(function (p) { return Math.floor(ftp * p / 100 + 0.5); }), rows = [];
    for (var z = 1; z <= 7; z++) {     // low to high, like the heart rate zone fields above
      var lo = z === 1 ? 0 : w[z - 2] + 1, hi = z === 7 ? null : w[z - 1];
      rows.push('<span class="pz"><i class="pz' + z + '"></i>Z' + z + " " + (z === 1 ? "up to " + hi : hi === null ? "over " + w[5] : lo + "–" + hi) + " W</span>");
    }
    setHtml("ath-pz", rows.join(""));
  }
  $("ath-form").elements.ftp.addEventListener("input", renderPowerZones);

  function openAthForm(id, quiet) {
    var store = athleteStore(), f = $("ath-form");
    var a = id ? store.athletes.filter(function (x) { return x.id === id; })[0] : null;
    athEditing = id || "";
    athError("");
    setText("ath-form-title", a ? "Edit " + a.name : "New athlete");
    f.elements.name.value = a ? a.name : "";
    f.elements.max_hr.value = a && a.max_hr ? a.max_hr : "";
    ["ftp", "weight_kg", "height_cm", "sex"].forEach(function (k) { f.elements[k].value = a && a[k] ? a[k] : ""; });
    for (var i = 1; i <= 5; i++) f.elements["z" + i].value = a && a.hr_zones ? a.hr_zones[i - 1] : "";
    renderPowerZones();
    var devs = (last && last.devices) || { saved: [] };
    ["hr_strap", "hr_strap_bt"].forEach(function (k) {
      var ids = devs.saved.filter(function (d) { return d.kind === "hr" && !d.ant_number === (k === "hr_strap_bt"); }).map(function (d) { return d.ant_number || d.id; });
      if (a && a[k] && ids.indexOf(a[k]) < 0) ids.push(a[k]);      // forgotten on Devices
      f.elements[k].innerHTML = '<option value="">None</option>' + ids.map(function (s) { return '<option value="' + esc(s) + '">' + esc(strapName(devs, s).replace(" (Bluetooth)", "")) + "</option>"; }).join("");
      f.elements[k].value = a && a[k] ? String(a[k]) : "";
    });
    $("ath-reset").hidden = $("ath-remove").hidden = !a;
    zonePlaceholders();
    f.hidden = false;
    if (!quiet) f.elements.name.focus();     // opens the keyboard on a tablet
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

  window.addEventListener("pirowflo-athletes", function (e) { if (last) { last.athletes = e.detail; render(); renderTrainings(); } });      // picked at the top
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
                 weight_kg: f.elements.weight_kg.value || null, height_cm: f.elements.height_cm.value || null, sex: f.elements.sex.value || null,
                 hr_strap: f.elements.hr_strap.value || null, hr_strap_bt: f.elements.hr_strap_bt.value || null, hr_zones: any ? zones.map(Number) : null };
    if (athEditing) body.id = athEditing;
    athAction(athEditing ? "update" : "add", body).then(function () {
      f.hidden = true; athEditing = null;
      var missing = [body.weight_kg ? "" : "weight", body.sex ? "" : "sex"].filter(Boolean).join(" and ");
      toast(body.name + " saved" + (missing ? ". For VO2max, " + missing + (missing.length > 6 ? " are" : " is") + " still missing" : ""), missing ? 7000 : undefined);
    }).catch(function (err) { athError(err.message); });
  });
  $("ath-reset").addEventListener("click", function () {
    var id = athEditing;
    if (!id || !confirm("Reset the totals of " + athleteName(id) + " to zero? The saved trainings stay.")) return;
    api("POST", "/api/trainings/reset-totals", { athlete: id }).then(function (data) {
      tTotals = data.totals; renderStats(); toast("Totals of " + athleteName(id) + " reset");
    }).catch(function (err) { athError(err.message); });
  });
  $("view-athletes").addEventListener("click", function (e) {
    var b = e.target.closest("[data-ath]");
    if (b) { athAction("current", { id: b.dataset.ath }).catch(function (err) { toast(err.message, 7000); }); return; }
    b = e.target.closest("[data-ath-edit]");
    if (b) { openAthForm(b.dataset.athEdit); return; }
  });
  $("ath-remove").addEventListener("click", function () {
    var id = athEditing;
    if (!id || !confirm("Remove " + athleteName(id) + "? Their saved trainings stay.")) return;
    athAction("remove", { id: id }).then(function () { $("ath-form").hidden = true; athEditing = null; }).catch(function (err) { athError(err.message); });
  });

  // --- Settings: how times and dates are written (for all devices, saved on the Pi: dates.js) ---
  function markDates() {
    setSeg("o-clock", Dates.format().clock);
    setSeg("o-dates", Dates.format().dates);
  }
  [["o-clock", "clock"], ["o-dates", "dates"]].forEach(function (o) {
    document.querySelectorAll("#" + o[0] + " button").forEach(function (b) {
      b.addEventListener("click", function () {
        var f = {};
        f[o[1]] = b.dataset.v;
        api("POST", "/api/dates", f).then(function (data) { Dates.pick(data.dates); }).catch(function (e) { toast("Could not save: " + e.message); });
      });
    });
  });
  window.addEventListener("pirowflo-dates", function () {
    markDates();
    if (away()) return;                 // drawn afresh when these pages come back
    render(); renderTrainings();
    tCompared = ""; loadCompare();
    if (maint && !$("ml-date") && !$("mw-date")) renderMaint();     // a date being filled in stays
  });
  markDates();

  // --- Settings: when the screensaver of the small screen starts ---
  function markSaver(screen) {         // no small screen: no setting
    $("o-saver-row").hidden = !screen;
    if (screen) setSeg("o-saver", String(screen.saver_minutes));
  }
  document.querySelectorAll("#o-saver button").forEach(function (b) {
    b.addEventListener("click", function () {
      api("POST", "/api/screen", { saver_minutes: Number(b.dataset.v) }).then(function (data) { markSaver(data.screen); }).catch(function (e) { toast("Could not save: " + e.message); });
    });
  });

  // --- Settings: the Pi's own Wi-Fi where there is no known one (adapters/hotspot.py) ---
  var hotAsked = false;                 // switched on without a password yet: the form comes first
  function markHotspot(h) {
    if (!h) return;
    $("sw-hot").setAttribute("aria-checked", String(h.emergency));
    setText("hot-text", h.active ? "On the air now as " + h.name + ", at http://" + h.ip :
      "For example for a hotel rower. No known Wi-Fi for 2 minutes? The Pi makes its own: " + h.name + ", at http://" + h.ip);
    $("hot-form").hidden = !h.emergency && !hotAsked;
    $("hot-pw").placeholder = h.has_password ? "Saved, type a new one" : "At least 8 characters";
    $("hot-show").hidden = !h.has_password;
    setText("hot-note", h.has_password ? "The small screen uses this password too. A new one counts from the next start of this Wi-Fi." :
      "Write it down for on the way. It turns on when you save.");
  }
  function hotSave(body) {
    $("hot-error").hidden = true;
    return api("POST", "/api/hotspot", body).then(function (data) {
      hotAsked = false; if (last) last.hotspot = data.hotspot;
      markHotspot(data.hotspot);
    }).catch(function (e) { $("hot-error").textContent = e.message; $("hot-error").hidden = false; $("hot-form").hidden = false; });
  }
  $("sw-hot").addEventListener("click", function () {
    var h = last && last.hotspot;
    if (!h) return;
    if (!h.emergency && !h.has_password) { hotAsked = !hotAsked; markHotspot(h); if (hotAsked) $("hot-pw").focus(); return; }
    hotSave({ emergency: !h.emergency });
  });
  $("hot-show").addEventListener("click", function () {
    api("POST", "/api/hotspot/password", {}).then(function (data) { $("hot-pw").value = data.password || ""; $("hot-error").hidden = true; })
      .catch(function (e) { $("hot-error").textContent = e.message; $("hot-error").hidden = false; });
  });
  $("hot-make").addEventListener("click", function () {   // without letters that look alike, as on the small screen
    var from = "bcdefhjkmnprtuwxy34678", out = "", n = new Uint8Array(1);
    while (out.length < 9) { crypto.getRandomValues(n); if (n[0] < 242) out += from[n[0] % 22]; }
    $("hot-pw").value = out;
  });
  $("hot-form").addEventListener("submit", function (e) {
    e.preventDefault();
    hotSave({ emergency: true, password: $("hot-pw").value }).then(function () { if ($("hot-error").hidden) { $("hot-pw").value = ""; toast("Password saved"); } });
  });

  // --- Settings: the trainer (trainings/trainer.py) ---
  function markTrainer(s) {            // s.figure: the rower beside the curve (rowing-figure.js)
    var mode = s.trainer || "off", figure = s.figure || "off", live = mode === "live", hr = live && figure === "always";
    setSeg("o-trainer", mode);
    $("o-figure-row").hidden = mode === "off";
    setSeg("o-figure", !live && figure === "always" ? "tip" : figure);
    $("o-figure").querySelector('[data-v="always"]').hidden = !live;        // after the row there is only on or off
    setText("o-figure-tip", live ? "To correct me" : "On");
    setText("o-figure-note", figure === "off" ? "Only the trainer, with its tips and curves." : !live ? "The rower repeats your strokes in slow motion, in the summary and on the details page." :
      hr ? "The rower repeats every stroke you make, with or without a tip." : "The rower comes with a tip for 5 strokes, to correct your posture. Then the heart rate graph is back.");
    $("o-figure-hr").hidden = !hr;
  }
  document.querySelectorAll("#o-trainer button, #o-figure button").forEach(function (b) {
    b.addEventListener("click", function () {
      var one = b.closest("#o-trainer") ? { mode: b.dataset.v } : { figure: b.dataset.v };
      api("POST", "/api/trainer", one).then(function (data) { if (last) { last.trainer = data.trainer; last.figure = data.figure; } markTrainer(data); }).catch(function (e) { toast("Could not save: " + e.message); });
    });
  });

  // --- Settings: day / night mode and the colour (per browser) ---
  function markTheme() {
    document.querySelectorAll("#theme button").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.t === window.PiRowFloTheme.choice()));
    });
    document.querySelectorAll("#colour button").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.c === window.PiRowFloTheme.colour()));
    });
  }
  document.querySelectorAll("#theme button").forEach(function (b) {
    b.addEventListener("click", function () { window.PiRowFloTheme.set(b.dataset.t); markTheme(); });
  });
  document.querySelectorAll("#colour button").forEach(function (b) {
    b.addEventListener("click", function () { window.PiRowFloTheme.setColour(b.dataset.c); markTheme(); });
  });
  window.addEventListener("storage", markTheme);
  markTheme();

  window.addEventListener("hashchange", showView);
  // To or from Rowing and Progress. Back here it starts afresh: what ended there needs no pop-up here
  window.addEventListener("pirowflo-page", function () {
    showView(); followLive();
    if (away()) return;
    last = window.PiRowFloPages.latest() || last;
    lastEnd = lastState = null; expectSave = 0; markSaved = endedShort = false;
    streamTriedAt = 0;
    render(); pollNow();
  });
  showView();

  $("advanced-tunnel").textContent = "ssh -L 9001:localhost:9001 <user>@" + location.hostname;

  render();
  poll();
})();
