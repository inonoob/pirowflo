// The full screen button ([data-full]), on the rowing page and on the other pages.
// Browsers end full screen as soon as another page loads. So the pages open in a frame that fills
// the window, and the frame is what goes full screen: it stays while you move between the pages.
(function () {
  "use strict";
  var host = window;           // the page with the frame, seen from inside it
  try { if (window.parent !== window && window.parent.PiRowFloFull) host = window.parent; } catch (e) { /* another site's frame */ }
  var root = document.documentElement;
  if (!host.document.fullscreenEnabled) { root.classList.add("no-full"); return; }

  function isFull() { return !!host.document.fullscreenElement; }
  function mark(page) { if (page && page.documentElement) page.documentElement.classList.toggle("is-full", isFull()); }

  if (host === window) {
    var frame = null;
    window.PiRowFloFull = {
      behind: false,           // true once this page is hidden behind the frame: it then stops asking the Pi for values
      open: function () {
        if (!frame) {
          frame = document.createElement("iframe");
          frame.title = "PiRowFlo";
          frame.referrerPolicy = "no-referrer";       // its first page has no page before it to go back to
          frame.allow = "fullscreen; screen-wake-lock";
          frame.style.cssText = "position: fixed; inset: 0; z-index: 1000; width: 100%; height: 100%; border: 0; background: var(--bg)";
          document.body.appendChild(frame);
        }
        frame.requestFullscreen({ navigationUI: "hide" }).then(function () {
          if (window.PiRowFloFull.behind) return;
          window.PiRowFloFull.behind = true;
          root.style.overflow = "hidden";
          window.dispatchEvent(new Event("pirowflo-behind"));      // a running training is kept for the frame
          frame.src = location.href;
        }).catch(function () {
          if (!window.PiRowFloFull.behind) { frame.remove(); frame = null; }
        });
      }
    };
    document.addEventListener("fullscreenchange", function () {
      mark(document);
      if (!window.PiRowFloFull.behind) return;
      mark(frame.contentDocument);
      frame.contentWindow.focus();
      if (!isFull()) history.replaceState(null, "", frame.contentWindow.location.href);   // so a reload opens the same page
    });
  }
  mark(document);
  document.addEventListener("click", function (e) {
    if (!e.target.closest("[data-full]")) return;
    if (isFull()) host.document.exitFullscreen(); else host.PiRowFloFull.open();
  });
})();
