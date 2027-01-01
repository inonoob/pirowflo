// All pages are in one document, so the menu stays where it is while you move between them.
// Rowing and Progress (rowing.js) are at /rowing, the other pages (app.js) at /#name. A link from
// one to the other changes the address without loading anything; both scripts then get the event
// "pirowflo-page". Loaded in the head, after the style sheets.
(function () {
  "use strict";
  var root = document.documentElement, rowing = null, version = "", loaded = "", newest = null;
  function $(id) { return document.getElementById(id); }
  function atRowing() { return location.pathname === "/rowing"; }

  // Each half has its own style sheet, and only one of them counts at a time
  function dress() {
    rowing = atRowing();
    root.classList.toggle("rowing", rowing);
    $("css-rowing").media = rowing ? "all" : "not all";
    $("css-app").media = $("css-compare").media = rowing ? "not all" : "all";
    document.title = rowing ? "PiRowFlo rowing" : "PiRowFlo";
  }
  function show(y) {
    dress();
    window.dispatchEvent(new Event("pirowflo-page"));
    window.scrollTo(0, y || 0);
  }

  // The parts of the menu that come from the Pi, kept in the browser so that they are there at once
  function drawMenu(m) {
    $("tab-maint").hidden = !m.maint && location.hash !== "#maintenance";
    if ($("me-name").textContent !== m.name) $("me-name").textContent = m.name;
  }
  var kept = "", athletes = null, told = 0;
  window.PiRowFloPages = {
    rowing: function () { return rowing; },
    ahead: function () { return null; },      // what a summary needs, if app.js has it: {training, rowing}
    // a new answer of /api/status, from either script
    status: function (s) {
      newest = { at: Date.now(), status: s };
      version = s.system && s.system.version || version;
      loaded = loaded || version;
      window.PiRowFloDates.use(s.dates);
      // a Pi without internet doesn't know the time, this device does (adapters/clock.py)
      if (s.clock === "unset" && !(Date.now() - told < 20000)) {
        told = Date.now();
        fetch("/api/clock", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ time: told }) }).catch(function () { /* again with a later status */ });
      }
      this.menu(s);
    },
    // what the menu shows of it, also after a tap that changed it
    menu: function (s) {
      athletes = s.athletes || athletes;
      var a = s.athletes || { current: "guest", athletes: [] }, me = a.athletes.filter(function (x) { return x.id === a.current; })[0];
      var m = { maint: !!(s.maintenance && s.maintenance.enabled), name: me ? me.name : "Guest" };
      drawMenu(m);
      if (JSON.stringify(m) === kept) return;
      kept = JSON.stringify(m);
      try { localStorage.setItem("pirowflo-menu", kept); } catch (e) { /* private mode */ }
    },
    athletes: function () { return athletes; },      // {current, athletes}, for the list at the top
    // the last answer, for the script that takes over; null if it is too old
    latest: function () { return newest && Date.now() - newest.at < 6000 ? newest.status : null; },
    restore: function () {    // right after the header
      var m = null;
      try { m = JSON.parse(localStorage.getItem("pirowflo-menu")); } catch (e) { /* the first status brings it */ }
      if (m) drawMenu(m);
    }
  };

  if (location.pathname === "/" && !location.hash) history.replaceState(null, "", "/rowing");      // the address alone opens Rowing
  dress();

  document.addEventListener("click", function (e) {
    var a = e.target.closest("a[href]");
    if (!a || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || a.target || a.hasAttribute("download")) return;
    if (a.origin !== location.origin || a.pathname !== "/rowing" && !(a.pathname === "/" && a.hash)) return;
    if (a.pathname === "/" && !rowing) return;       // only another #name: app.js follows it
    if (version !== loaded) return;                  // PiRowFlo was updated: load the new pages
    e.preventDefault();
    if (a.href !== location.href) {
      history.replaceState(Object.assign({}, history.state, { y: window.scrollY }), "");
      history.pushState({ from: !rowing }, "", a.href);
    }
    show();
  });
  // Back and forward between the two halves (within one of them its own script does it)
  window.addEventListener("popstate", function (e) { if (atRowing() !== rowing) show(e.state && e.state.y); });
}());
