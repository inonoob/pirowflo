// PiRowFlo web interface. Plain JavaScript, no framework: polls /api/status once a second.
(function () {
  "use strict";

  var $ = function (id) { return document.getElementById(id); };
  var LABELS = { s4: "S4 Monitor", sr: "SmartRow", ftms: "FTMS rower", ble: "Bluetooth", ant: "ANT+" };
  var ACTIVE = ["RUNNING", "STARTING", "STOPPING", "BACKOFF"];

  var saved = {};
  try { saved = JSON.parse(localStorage.getItem("pirowflo-choice") || "{}"); } catch (e) { /* private mode */ }
  var choice = { input: saved.input || "s4", outputs: saved.outputs || ["ble"] };
  var last = null;      // last /api/status answer
  var busy = false;     // a start/stop request is on its way
  var lastLogAt = 0;
  var lastState = null;

  function save() {
    try { localStorage.setItem("pirowflo-choice", JSON.stringify(choice)); } catch (e) { /* ignore */ }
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
  function thousands(n) { return String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, " "); }
  function setText(id, text) { var el = $(id); if (el.textContent !== text) el.textContent = text; }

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
      run.textContent = "Stop";
      run.className = "btn-run stop";
      run.disabled = busy || prog.state === "STOPPING";
      var since = prog.since ? new Date(prog.since * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
      hint = (prog.input ? LABELS[prog.input] + " → " + prog.outputs.map(function (o) { return LABELS[o]; }).join(" + ") : prog.name) +
        (since ? " · since " + since : "") + ". Stop to change the rower or outputs.";
    } else {
      run.textContent = busy ? "Starting…" : "Start rowing";
      run.className = "btn-run";
      run.disabled = busy || noOutput || !st || !st.supervisor;
      hint = noOutput ? "Pick at least one output." : "Starts PiRowFlo for this rower and these outputs.";
    }
    setText("run-hint", hint);

    if (!st) return;

    // header facts
    var sys = st.system;
    setText("f-host", sys.hostname + ".local" + (sys.ip ? " · " + sys.ip : " · no network"));
    setText("f-wifi", sys.wifi_dbm != null ? "Wi‑Fi " + sys.wifi_dbm + " dBm" : "");
    setText("f-temp", sys.cpu_temp_c != null ? "CPU " + Math.round(sys.cpu_temp_c) + " °C" : "");
    setText("f-up", duration(sys.uptime_s));
    setText("f-version", sys.version || "");

    // live values
    var live = running && st.live && st.live.values && Object.keys(st.live.values).length ? st.live.values : null;
    var dash = "–";
    setText("m-pace", live && live.pace_s > 0 ? clock(live.pace_s) : dash);
    setText("m-spm", live ? String(Math.round(live.spm)) : dash);
    setText("m-watts", live ? String(Math.round(live.watts)) : dash);
    setText("m-dist", live ? thousands(live.distance_m) : dash);
    setText("m-time", live ? clock(live.elapsed_s) : dash);
    setText("m-hr", live && live.heart_rate > 0 ? String(live.heart_rate) : dash);
    setText("live-note", live ? "updates every second" : (running ? "waiting for the rower…" : "start a session to see live data"));

    // connections
    setText("c-hr", live && live.heart_rate > 0 ? live.heart_rate + " bpm" : "No signal");
    renderConnections(running && st.live ? st.live.connections : null, live, running);
    var radios = sys.bluetooth_adapters || [];
    setText("c-bt", radios.length ? radios.map(function (r) { return r.usb ? "USB" : "built-in"; }).join(" + ") : "Not found");
    setText("c-ant", sys.ant_dongle ? "Found" : "Not found");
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
    if (!(live && live.heart_rate > 0)) setText("c-hr", a.enabled && a.hr_strap ? "Strap paired, no beat" : "No signal");
  }

  // --- data ---
  function poll() {
    api("GET", "/api/status").then(function (data) {
      last = data;
      var state = data.program.state;
      // refresh the log when the program changes state, and every 10 s while it runs
      var now = Date.now();
      if (state !== lastState || (ACTIVE.indexOf(state) >= 0 && now - lastLogAt > 10000)) loadLog();
      lastState = state;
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
  $("log-refresh").addEventListener("click", loadLog);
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
  $("advanced").href = location.protocol + "//" + location.hostname + ":9001/";

  render();
  poll();
})();
