// Day, night or auto, and the colour (both picked on System, kept per browser), for all pages.
// Loaded in the head, so the page has its colours before it draws. The values are in colours.css.
(function () {
  "use strict";
  var COLOURS = ["blue", "wood", "graphite", "raspberry", "violet", "lime", "matrix", "red"];
  var root = document.documentElement, light = window.matchMedia("(prefers-color-scheme: light)");
  function read(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }
  function keep(key, value) { try { localStorage.setItem(key, value); } catch (e) { /* private mode */ } }
  function choice() { return read("pirowflo-theme") || "dark"; }
  function colour() {
    var c = read("pirowflo-colour");
    return COLOURS.indexOf(c) < 0 ? COLOURS[0] : c;
  }
  function apply() {
    var t = choice();
    root.dataset.theme = t === "auto" ? (light.matches ? "day" : "dark") : t;
    root.dataset.colour = colour();
    document.querySelector('meta[name="theme-color"]').content = getComputedStyle(root).getPropertyValue("--bg").trim();
    document.querySelectorAll('link[rel~="icon"], link[rel="apple-touch-icon"]').forEach(function (l) { l.href = "logo-" + colour() + ".png"; });
  }
  window.PiRowFloTheme = {
    choice: choice,
    colour: colour,
    set: function (t) { keep("pirowflo-theme", t); apply(); },
    setColour: function (c) { keep("pirowflo-colour", c); apply(); }
  };
  if (light.addEventListener) light.addEventListener("change", apply);
  window.addEventListener("storage", apply);       // picked in another tab, or in the full screen frame
  apply();
})();
