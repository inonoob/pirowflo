(function () {
  "use strict";
  var Feel = (window.PiRowFloFeel = {});
  var OUT = "cubic-bezier(0.23, 1, 0.32, 1)",
    INOUT = "cubic-bezier(0.77, 0, 0.175, 1)",
    stage = document.getElementById("stage");
  var calm = window.matchMedia("(prefers-reduced-motion: reduce)");
  function rise(el, y, ms, delay) {
    if (el)
      el.animate(
        calm.matches
          ? [{ opacity: 0 }, { opacity: 1 }]
          : [
              { opacity: 0, transform: "translateY(" + y + "px)" },
              { opacity: 1, transform: "none" },
            ],
        { duration: ms, delay: delay || 0, easing: OUT, fill: "backwards" },
      );
  }
  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  function fade(el, ms, delay) {
    if (el) el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: ms, delay: delay || 0, easing: "ease", fill: "backwards" });
  }

  // --- from one screen to the next ---
  var from = null;
  document.addEventListener(
    "click",
    function (e) {
      var b = e.target.closest('[data-do="start"]');
      if (b) from = b.getBoundingClientRect();
    },
    true,
  );
  Feel.screen = function (before, now) {
    var a = before.slice(0, -1),
      b = now.slice(0, -1),
      kids = stage.children;
    if (b === "row" && a === "setup" && from && !calm.matches) {
      // the Ready button grows into the band
      var r = kids[1].getBoundingClientRect(),
        W = window.innerWidth,
        H = window.innerHeight,
        over = document.createElement("div");
      over.style.cssText = "position: fixed; inset: 0; z-index: 30; pointer-events: none; background: " + getComputedStyle(kids[1]).backgroundColor;
      document.body.appendChild(over);
      var cut = function (q, round) {
        return "inset(" + q.top + "px " + (W - q.right) + "px " + (H - q.bottom) + "px " + q.left + "px round " + round + "px)";
      };
      over.animate([{ clipPath: cut(from, 10) }, { clipPath: cut(r, 0) }], { duration: 350, easing: INOUT, fill: "forwards" });
      over.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 150, delay: 330, easing: "ease", fill: "forwards" }).onfinish = function () {
        over.remove();
      };
      fade(kids[0], 200, 300);
      Feel.started(kids);
      kids[1].animate([{ opacity: 0 }, { opacity: 1 }], { duration: 1, delay: 330, fill: "backwards" });
      from = null;
    } else if (b === "setup" && a !== "setup") {
      Feel.setup("all");
    } else if (b === "sum" && a !== "sum") {
      var band = kids[bandAt(kids)],
        best = band && /new record/.test(band.textContent);
      Feel.summary(kids, best);
    } else if (b === "msg") {
      // the watch can't wait: there at once
      var alarm = stage.querySelector('[role="alert"]');
      if (alarm && !calm.matches) alarm.animate([{ transform: "scale(0.97)" }, { transform: "scale(1)" }], { duration: 200, easing: OUT });
    } else if (a && b !== "prog")
      [].forEach.call(kids, function (k) {
        fade(k, 200);
      });
  };

  // --- hold to dismiss, hold to delete ---
  var HOLD = 2000,
    holding = null,
    let_ = false;
  function stopHold(done) {
    if (!holding) return;
    var h = holding;
    holding = null;
    clearTimeout(h.timer);
    var now = getComputedStyle(h.fill).clipPath;
    h.anim.cancel();
    if (done) return;
    h.fill.animate([{ clipPath: now }, { clipPath: "inset(0 100% 0 0)" }], { duration: 200, easing: OUT });
    if (Date.now() - h.at < 400)
      h.b.animate([{ transform: "translateX(0)" }, { transform: "translateX(-5px)" }, { transform: "translateX(4px)" }, { transform: "none" }], {
        duration: 220,
        easing: "ease",
      });
    if (Date.now() - h.at < 400) hint(h.b);
  }
  function hint(b) {
    // a short tap says what to do
    var r = b.getBoundingClientRect(),
      t = document.createElement("div"),
      old = document.querySelector(".holdhint");
    if (old) old.remove();
    t.className = "holdhint";
    t.setAttribute("role", "status");
    t.textContent = "Keep it pressed";
    t.style.top = r.bottom + 8 + "px";
    document.body.appendChild(t);
    t.style.left = Math.max(8, Math.min(window.innerWidth - t.offsetWidth - 8, r.left + r.width / 2 - t.offsetWidth / 2)) + "px";
    t.animate(
      [
        { opacity: 0, transform: "scale(0.97)" },
        { opacity: 1, transform: "none" },
      ],
      { duration: 125, easing: OUT },
    );
    setTimeout(function () {
      t.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 125, fill: "forwards" }).onfinish = function () {
        t.remove();
      };
    }, 1600);
  }
  function hold(b) {
    if (holding) return;
    var fill = b.querySelector(".holdfill");
    holding = {
      b: b,
      fill: fill,
      at: Date.now(),
      anim: fill.animate([{ clipPath: "inset(0 100% 0 0)" }, { clipPath: "inset(0 0 0 0)" }], { duration: HOLD, easing: "linear", fill: "forwards" }),
      timer: setTimeout(function () {
        stopHold(true);
        let_ = true;
        b.click();
        let_ = false;
      }, HOLD),
    };
  }
  document.addEventListener("pointerdown", function (e) {
    var b = e.target.closest("[data-hold]");
    if (b && !e.button) {
      hold(b);
    }
  });
  ["pointerup", "pointercancel"].forEach(function (n) {
    document.addEventListener(n, function () {
      stopHold();
    });
  });
  document.addEventListener("pointermove", function (e) {
    if (!holding) return;
    var r = holding.b.getBoundingClientRect();
    if (e.clientX < r.left - 12 || e.clientX > r.right + 12 || e.clientY < r.top - 12 || e.clientY > r.bottom + 12) stopHold();
  });
  document.addEventListener("keydown", function (e) {
    var b = e.target.closest && e.target.closest("[data-hold]");
    if (b && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      if (!e.repeat) hold(b);
    }
  });
  document.addEventListener("keyup", function () {
    stopHold();
  });
  document.addEventListener("contextmenu", function (e) {
    if (e.target.closest("button")) e.preventDefault();
  });

  // --- keep + or - pressed: it goes on, faster and faster ---
  var step = null,
    eat = false;
  document.addEventListener("pointerdown", function (e) {
    var b = e.target.closest('[data-do^="step:"], [data-do^="part-step"]');
    eat = false;
    if (!b || b.disabled || e.button) return;
    var wait = 240,
      who = b.dataset.do;
    step = setTimeout(function go() {
      eat = true;
      let_ = true;
      var now = stage.querySelector('[data-do="' + who + '"]');
      if (now) now.click();
      let_ = false;
      wait = Math.max(110, wait * 0.93);
      step = setTimeout(go, wait);
    }, 400);
  });
  ["pointerup", "pointercancel", "blur"].forEach(function (n) {
    window.addEventListener(n, function () {
      clearTimeout(step);
    });
  });
  document.addEventListener(
    "click",
    function (e) {
      if (let_) return;
      if (e.target.closest("[data-hold]")) {
        e.stopPropagation();
        e.preventDefault();
        return;
      }
      if (eat && e.target.closest('[data-do^="step:"]')) {
        eat = false;
        e.stopPropagation();
        e.preventDefault();
      }
    },
    true,
  );

  // --- the menu of a phone closes with a tap beside it ---
  document.querySelector(".veil").addEventListener("click", function () {
    document.getElementById("tabs").classList.remove("open");
    document.getElementById("menu").setAttribute("aria-expanded", "false");
  });

  // --- a deleted training: it fades, and the others close the gap ---
  var list = document.getElementById("t-list");
  // the trainings come in from top to bottom: when the page opens, and when the list becomes another one
  var falling = [];
  function away(rows) {
    falling.forEach(function (a) {
      a.cancel();
    });
    falling = [];
    var n = 0;
    [].forEach.call(rows, function (li) {
      var y = li.getBoundingClientRect().top;
      if (y > window.innerHeight || y < 0) return;
      var wait = 45 * n++;
      if (!calm.matches)
        falling.push(li.animate([{ transform: "translateY(-16px)" }, { transform: "none" }], { duration: 320, delay: wait, easing: OUT, fill: "backwards" }));
      falling.push(li.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 200, delay: calm.matches ? 0 : wait, easing: "ease-out", fill: "backwards" }));
    });
  }
  // the training beside it builds from left to right: with the page, and with each training you tap
  var panelId = null,
    building = [];
  function panel() {
    building.forEach(function (a) {
      a.cancel();
    });
    building = [];
    var one = document.getElementById("td-one");
    if (one.hidden || !one.offsetWidth || !panelId) return;
    if (calm.matches) {
      fade(one, 150);
      return;
    }
    function run(el, frames, ms, wait, ease) {
      building.push(el.animate(frames, { duration: ms, delay: wait, easing: ease || OUT, fill: "backwards" }));
    }
    function come(el, wait, far) {
      run(el, [{ transform: "translateX(-" + far + "px)" }, { transform: "none" }], 360, wait);
      run(el, [{ opacity: 0 }, { opacity: 1 }], 200, wait, "ease-out");
    }
    [].forEach.call(document.getElementById("td-huge").children, function (e, i) {
      come(e, i * 90, 40);
    });
    [].forEach.call(document.getElementById("td-stats").children, function (e, i) {
      come(e, 70 + i * 55, 28);
    });
    [].forEach.call(document.querySelectorAll("#td-charts svg, #td-charts .zonebar"), function (e, i) {
      if (e.classList.contains("zonebar")) {
        run(e, [{ clipPath: "inset(0 100% 0 0)" }, { clipPath: "inset(0 0 0 0)" }], 420, 110 + Math.min(i, 3) * 130, "cubic-bezier(0.45, 0, 0.2, 1)");
        return;
      }
      run(e, [{ clipPath: "inset(-5% 100% -5% 0)" }, { clipPath: "inset(-5% -2% -5% 0)" }], 420, 110 + Math.min(i, 3) * 130, "cubic-bezier(0.45, 0, 0.2, 1)");
    });
  }
  Feel.training = function (id) {
    if (id === panelId) return;
    panelId = id;
    if (!document.body.classList.contains("one") && !document.getElementById("view-trainings").hidden) panel();
  };
  function rowIds() {
    return [].map.call(list.querySelectorAll("[data-id]"), function (b) {
      return b.dataset.id;
    });
  }
  function real() {
    return [].filter.call(list.children, function (li) {
      return li.querySelector("[data-id]") && li.className !== "ghost";
    });
  }
  new MutationObserver(function () {
    if (!document.getElementById("view-trainings").hidden && !document.body.classList.contains("one")) {
      away(real());
      panel();
    }
  }).observe(document.getElementById("view-trainings"), { attributes: true, attributeFilter: ["hidden"] });
  Feel.list = function (draw) {
    var ids = rowIds();
    gapRows(draw);
    var now = rowIds();
    if (now.join() === ids.join() || document.body.classList.contains("one") || document.getElementById("view-trainings").hidden) return;
    if (
      now.every(function (i) {
        return ids.indexOf(i) >= 0;
      }) &&
      now.length === ids.length - 1
    )
      return; // one deleted: the gap closes
    var more = ids.length && now.slice(0, ids.length).join() === ids.join(); // Show more: only the new ones
    away(more ? real().slice(ids.length) : real());
  };
  function gapRows(draw) {
    var was = {};
    list.querySelectorAll("[data-id]").forEach(function (b) {
      was[b.dataset.id] = { y: b.parentNode.offsetTop, el: b.parentNode };
    });
    var n = Object.keys(was).length;
    draw();
    if (!n) return;
    var here = {};
    list.querySelectorAll("[data-id]").forEach(function (b) {
      here[b.dataset.id] = b.parentNode;
    });
    var gone = Object.keys(was).filter(function (i) {
      return !here[i];
    });
    if (gone.length !== 1 || Object.keys(here).length !== n - 1) return;
    var g = was[gone[0]].el;
    g.className = "ghost";
    g.style.top = was[gone[0]].y + "px";
    g.setAttribute("aria-hidden", "true");
    list.appendChild(g);
    g.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 200, easing: OUT, fill: "forwards" }).onfinish = function () {
      g.remove();
    };
    Object.keys(here).forEach(function (i) {
      var d = was[i] ? was[i].y - here[i].offsetTop : 0;
      if (d && !calm.matches) here[i].animate([{ transform: "translateY(" + d + "px)" }, { transform: "none" }], { duration: 250, easing: OUT });
    });
  }

  // --- connecting: every dot goes from searching to connected, and the line fills between two that are ---
  Feel.chain = function (html) {
    var ul = document.getElementById("chain"),
      t = document.createElement("template");
    t.innerHTML = html;
    var old = [].slice.call(ul.children),
      now = [].slice.call(t.content.children);
    if (old.length !== now.length) {
      ul.textContent = "";
      ul.appendChild(t.content);
      return;
    }
    now.forEach(function (li, i) {
      var o = old[i],
        came = li.className === "ok" && o.className !== "ok";
      if (o.className !== li.className) o.className = li.className;
      ["b", "span"].forEach(function (q) {
        var a = o.querySelector(q),
          b = li.querySelector(q);
        if (a.innerHTML !== b.innerHTML) {
          var beat = / bpm/.test(a.textContent) && / bpm/.test(b.textContent);
          a.innerHTML = b.innerHTML;
          if (!beat) fade(a, 150);
        }
      });
      if (came && !calm.matches)
        o.querySelector("i").animate([{ transform: "scale(0.75)" }, { transform: "scale(1.15)", offset: 0.4 }, { transform: "scale(0.75)" }], {
          duration: 320,
          easing: OUT,
        });
    });
  };
  var line = document.getElementById("ready-line");
  if (line)
    new MutationObserver(function () {
      if (!line.hidden) rise(line, 8, 250);
    }).observe(line, { attributes: true, attributeFilter: ["hidden"] });

  // --- scanning: what is found slides in at once ---
  var bar = null;
  Feel.found = function (draw, scan) {
    var ul = document.getElementById("dev-list"),
      key = function (li) {
        var b = li.querySelector("b");
        return b ? b.textContent : "";
      },
      was = {},
      first = !ul.children.length;
    [].forEach.call(ul.children, function (li) {
      was[key(li)] = li.offsetTop;
    });
    draw();
    var on = scan && scan.state === "running",
      el = document.getElementById("scanbar");
    if (on && !bar) {
      bar = el.animate([{ transform: "scaleX(0)" }, { transform: "scaleX(1)" }], { duration: scan.seconds * 1000, easing: "linear", fill: "forwards" });
      bar.currentTime = Math.max(0, Date.now() - scan.started * 1000);
    }
    if (!on && bar) {
      bar.cancel();
      bar = null;
    }
    if (first) return;
    [].forEach.call(ul.children, function (li) {
      var k = key(li),
        d = k in was ? was[k] - li.offsetTop : null;
      if (d === null) rise(li, 8, 250);
      else if (d && !calm.matches) li.animate([{ transform: "translateY(" + d + "px)" }, { transform: "none" }], { duration: 250, easing: OUT });
    });
  };

  // --- one training over the whole page: the band opens and the numbers come up, once for each opening ---
  var openId = null;
  Feel.emptyGraphs = ["Pace", "Power", "Force", "Heart rate"]
    .map(function (n) {
      return (
        '<section class="graph gsk" aria-hidden="true"><div class="bar"><h3>' +
        n +
        '</h3><span class="gnow"></span></div><div class="gbox"><div class="gy"></div><div class="gplot"></div><div class="gbig"></div></div><div class="gx"></div></section>'
      );
    })
    .join("");
  // the graphs are drawn from the top left: across and, a little later for each one, down
  function build(wait) {
    if (calm.matches) return;
    [].forEach.call(document.querySelectorAll("#tf-graphs .graph"), function (g, i) {
      var svg = g.querySelector(".gplot svg"),
        big = g.querySelector(".gbig"),
        at = wait + i * 130;
      if (!svg || g.getBoundingClientRect().top > innerHeight) return;
      svg.animate([{ clipPath: "inset(-20% 102% -20% -2%)" }, { clipPath: "inset(-20% -4% -20% -2%)" }], {
        duration: 800,
        delay: at,
        easing: "cubic-bezier(0.45, 0, 0.2, 1)",
        fill: "backwards",
      });
      if (big) {
        big.animate([{ transform: "translateX(-40px)" }, { transform: "none" }], { duration: 400, delay: at + 520, easing: OUT, fill: "backwards" });
        big.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 220, delay: at + 520, fill: "backwards" });
      }
    });
  }
  Feel.graphs = function (id) {
    if (openId === id) build(0);
  };
  Feel.opened = function (id, best) {
    if (!id) {
      openId = null;
      return;
    }
    if (openId === id) return;
    openId = id;
    var band = document.querySelector("#t-full > .band"),
      medal = document.getElementById("tf-medal");
    medal.hidden = !best;
    if (calm.matches) {
      fade(band, 200);
      return;
    }
    band.animate([{ clipPath: "inset(0 100% 0 0)" }, { clipPath: "inset(0 0 0 0)" }], { duration: 400, easing: INOUT });
    [].forEach.call(document.getElementById("tf-stats").children, function (k, i) {
      var wait = 90 + [0, 60, 115, 165, 210, 250, 285, 315][Math.min(i, 7)];
      k.animate([{ transform: "translateX(-" + ((k.offsetWidth * 0.5) | 0) + "px)" }, { transform: "none" }], {
        duration: 480,
        delay: wait,
        easing: OUT,
        fill: "backwards",
      });
      k.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 220, delay: wait, easing: "ease-out", fill: "backwards" });
    });
    if (!document.querySelector("#tf-graphs .gsk")) build(200);
    if (best) {
      medal.animate(
        [
          { opacity: 0, transform: "scale(0.6)" },
          { opacity: 1, transform: "scale(1.12)", offset: 0.55 },
          { opacity: 1, transform: "scale(1)" },
        ],
        { duration: 420, delay: 480, easing: "ease-out", fill: "backwards" },
      );
      var s = document.createElement("i");
      s.className = "sheen";
      band.appendChild(s);
      s.animate([{ transform: "translateX(-100%)" }, { transform: "translateX(100%)" }], { duration: 900, delay: 560, easing: INOUT, fill: "both" }).onfinish =
        function () {
          s.remove();
        };
    }
  };

  // --- maintenance: Done fills the bar up again, and can be undone ---
  Feel.meter = function (b) {
    var box = b.closest(".mpart, .mcheck"),
      m = box && box.querySelector(".meter i"),
      from = m ? m.offsetWidth : 0;
    return function () {
      var i = document.querySelector("#m-main .mpart .meter i");
      if (!i || !from || calm.matches) return;
      i.style.transformOrigin = "0 50%";
      i.animate([{ transform: "scaleX(" + from / Math.max(1, i.offsetWidth) + ")" }, { transform: "none" }], { duration: 300, easing: OUT });
    };
  };
  Feel.undo = function (text, back) {
    var t = document.getElementById("toast");
    t.textContent = text;
    var b = document.createElement("button");
    b.type = "button";
    b.textContent = "Undo";
    t.appendChild(b);
    t.classList.add("show");
    var end = setTimeout(function () {
      t.classList.remove("show");
    }, 7000);
    b.addEventListener("click", function () {
      clearTimeout(end);
      t.classList.remove("show");
      back();
    });
  };

  // --- progress: a tap on a period or a value builds the numbers and the line up again, only what changed ---
  var shownP = "",
    running = [];
  function go(el, frames, ms, wait, ease) {
    running.push(el.animate(frames, { duration: ms, delay: wait, easing: ease || OUT, fill: "backwards" }));
  }
  function slide(el, wait, far) {
    go(el, [{ transform: "translateX(-" + far + "px)" }, { transform: "none" }], 380, wait);
    go(el, [{ opacity: 0 }, { opacity: 1 }], 200, wait, "ease-out");
  }
  var pickedP = -1;
  // a tap on a point: its number comes in from the side the point lies on, and the point itself answers
  function point(band, svg, back) {
    running.forEach(function (a) {
      a.cancel();
    });
    running = [];
    if (calm.matches) {
      fade(band.querySelector(".num"), 150);
      return;
    }
    var box = screenWide() ? band.firstElementChild : band,
      big = box.querySelector(".num"),
      way = back ? -44 : 44;
    var texts = [].filter.call(box.children, function (e) {
      return e.tagName !== "svg" && !e.contains(big) && !e.querySelector(".num") && e !== box.firstElementChild;
    });
    go(big, [{ transform: "translateX(" + way + "px)" }, { transform: "none" }], 340, 0);
    go(big, [{ opacity: 0 }, { opacity: 1 }], 200, 0, "ease-out");
    texts.forEach(function (e) {
      go(e, [{ transform: "translateX(" + way / 2 + "px)" }, { transform: "none" }], 300, 60);
      go(e, [{ opacity: 0 }, { opacity: 1 }], 180, 60, "ease-out");
    });
    var dots = svg.querySelectorAll("circle"),
      dot = dots[dots.length - 1],
      bar = svg.querySelector('rect[fill="var(--text)"]');
    if (dot) {
      dot.style.transformBox = "fill-box";
      dot.style.transformOrigin = "center";
      go(dot, [{ transform: "scale(0.6)" }, { transform: "scale(1.5)", offset: 0.45 }, { transform: "none" }], 320, 0, "ease-out");
    }
    if (bar) go(bar, [{ clipPath: "inset(100% 0 0 0)" }, { clipPath: "inset(0 0 0 0)" }], 280, 0);
    [].forEach.call(svg.querySelectorAll("text[paint-order], line[stroke='var(--axis)']"), function (m) {
      go(m, [{ opacity: 0 }, { opacity: 1 }], 180, 60, "ease-out");
    });
  }
  // the page opens like the Rowing page: the filters and the band from left to right, then the tiles
  var lastP = null,
    openP = 0,
    emptyP = null;
  window.addEventListener("pirowflo-page", function () {
    requestAnimationFrame(function () {
      if (!lastP || emptyP || !stage.querySelector(".kpi") || !stage.offsetWidth || Date.now() - openP < 400) return;
      shownP = "";
      Feel.progress.apply(null, lastP);
    });
  });
  function arriveP(band) {
    openP = Date.now();
    if (calm.matches) return;
    [].forEach.call(stage.querySelectorAll('select, [data-do^="range:"]'), function (e, i) {
      slide(e, 40 + i * 60, 36);
    });
    go(band, [{ clipPath: "inset(0 100% 0 0)" }, { clipPath: "inset(0 0 0 0)" }], 520, 60, INOUT);
    var tiles = stage.querySelectorAll(".kpi"),
      box = tiles.length && tiles[0].parentNode.getBoundingClientRect();
    [].forEach.call(tiles, function (k) {
      var p = k.getBoundingClientRect();
      slide(k, 260 + ((p.left - box.left) / box.width) * 380 + ((p.top - box.top) / Math.max(1, box.height)) * 220, 36);
    });
  }
  Feel.progress = function (cat, range, kpi, pick) {
    lastP = [cat, range, kpi, pick];
    if (!shownP && !stage.querySelector(".band svg") && !emptyP) {
      // the first time the numbers are still on their way: it builds up once, with them
      stage.style.opacity = "0";
      openP = Date.now();
      emptyP = setTimeout(function () {
        emptyP = -1;
        if (stage.querySelector(".kpi")) Feel.progress.apply(null, lastP);
        stage.style.opacity = "";
      }, 900);
      return;
    }
    if (emptyP && emptyP !== -1) {
      if (!stage.querySelector(".band svg")) return;
      clearTimeout(emptyP);
      emptyP = null;
      stage.style.opacity = "";
    }
    if (emptyP === -1) emptyP = null;
    var arrived = !shownP,
      late = arrived && !calm.matches ? 240 : 0;
    var band = stage.querySelector(".band"),
      svg = band && band.querySelector("svg"),
      key = [cat, range, !!svg].join("|"),
      all = key !== shownP.split("#")[0];
    var was = pickedP;
    pickedP = pick;
    if (shownP === key + "#" + kpi) {
      if (was !== pick && svg) point(band, svg, was < 0 || pick < was);
      return;
    }
    shownP = key + "#" + kpi;
    running.forEach(function (a) {
      a.cancel();
    });
    running = [];
    if (calm.matches) {
      fade(arrived ? stage : band, 150);
      return;
    }
    if (arrived) arriveP(band);
    var side = [].filter.call(screenWide() ? band.firstElementChild.children : band.children, function (e) {
      return e.tagName !== "svg" && !e.querySelector("svg");
    });
    side.forEach(function (e, i) {
      slide(e, late + i * (late ? 70 : 40), 48);
    });
    if (all && !arrived)
      [].forEach.call(stage.querySelectorAll(".kpi"), function (k, i) {
        [].slice.call(k.children, 1).forEach(function (e) {
          slide(e, 60 + (i % 5) * 45 + (i > 4 ? 70 : 0), 28);
        });
      }); // across, and down
    if (!svg) return;
    var W = svg.viewBox.baseVal.width,
      marks = svg.querySelectorAll("path, circle, rect:not(.hit)"),
      T = 600;
    [].forEach.call(marks, function (m) {
      var b = m.getBBox(),
        at = T * Math.max(0, b.x / W);
      if (m.tagName === "path") go(m, [{ clipPath: "inset(-20% 102% -20% -2%)" }, { clipPath: "inset(-20% -4% -20% -2%)" }], T, late, "linear");
      else if (m.tagName === "rect") go(m, [{ clipPath: "inset(100% 0 0 0)" }, { clipPath: "inset(0 0 0 0)" }], 280, late + at * 0.7);
      else go(m, [{ opacity: 0 }, { opacity: 1 }], 140, late + at, "ease-out");
    });
    [].forEach.call(svg.querySelectorAll("text[paint-order], line[stroke='var(--axis)']"), function (m) {
      go(m, [{ opacity: 0 }, { opacity: 1 }], 180, late + T, "ease-out");
    });
  };
  Feel.progressOff = function () {
    shownP = "";
    if (emptyP) {
      clearTimeout(emptyP);
      emptyP = null;
      stage.style.opacity = "";
    }
  };
  function screenWide() {
    return window.innerWidth > 700 && stage.querySelector(".band").children.length < 3;
  }

  // --- the athlete at the top: pick another one here, the settings are the last line ---
  var me = document.getElementById("me"),
    who = document.createElement("div"),
    TICK =
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
  who.className = "dropm";
  who.id = "who";
  who.setAttribute("role", "menu");
  who.setAttribute("aria-label", "Who is rowing");
  document.body.appendChild(who);
  me.setAttribute("aria-controls", "who");
  function shut(back) {
    who.classList.remove("open");
    me.setAttribute("aria-expanded", "false");
    if (back) me.focus();
  }
  function openWho() {
    var a = window.PiRowFloPages.athletes();
    if (!a) return;
    who.textContent = "";
    a.athletes.concat([{ id: "guest", name: "Guest" }]).forEach(function (x) {
      var b = document.createElement("button"),
        t = document.createElement("b");
      b.type = "button";
      b.setAttribute("role", "menuitemradio");
      b.setAttribute("aria-checked", String(x.id === a.current));
      b.dataset.who = x.id;
      t.textContent = x.name;
      b.appendChild(t);
      if (x.id === a.current) b.insertAdjacentHTML("beforeend", TICK);
      who.appendChild(b);
    });
    who.appendChild(document.createElement("hr"));
    var e = document.createElement("button");
    e.type = "button";
    e.className = "edit";
    e.setAttribute("role", "menuitem");
    e.innerHTML =
      '<svg class="ic" aria-hidden="true"><use href="icons.svg#i-settings"/></svg><b>' + (a.athletes.length ? "Edit athletes" : "Add an athlete") + "</b>";
    who.appendChild(e);
    var r = me.getBoundingClientRect(),
      right = Math.max(8, window.innerWidth - r.right);
    who.style.top = r.bottom + 6 + "px";
    who.style.right = right + "px";
    who.style.transformOrigin = "calc(100% - " + Math.round(r.width / 2) + "px) 0";
    document.getElementById("tabs").classList.remove("open");
    document.getElementById("menu").setAttribute("aria-expanded", "false");
    who.classList.add("open");
    me.setAttribute("aria-expanded", "true");
    (who.querySelector('[aria-checked="true"]') || who.firstElementChild).focus({ preventScroll: true, focusVisible: false });
  }
  me.addEventListener("click", function () {
    if (who.classList.contains("open")) shut();
    else openWho();
  });
  document.addEventListener("pointerdown", function (e) {
    if (who.classList.contains("open") && !who.contains(e.target) && !me.contains(e.target)) shut();
  });
  document.addEventListener("keydown", function (e) {
    if (!who.classList.contains("open")) return;
    var all = [].slice.call(who.querySelectorAll("button")),
      i = all.indexOf(document.activeElement);
    if (e.key === "Escape") shut(true);
    else if (e.key === "Tab") shut();
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      all[(i + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length].focus();
    }
  });
  ["resize", "scroll"].forEach(function (n) {
    window.addEventListener(
      n,
      function () {
        shut();
      },
      { passive: true },
    );
  });
  who.addEventListener("click", function (e) {
    var b = e.target.closest("button");
    if (!b) return;
    if (b.className === "edit") {
      shut();
      var l = document.createElement("a");
      l.href = "/#athletes";
      document.body.appendChild(l);
      l.click();
      l.remove();
      return;
    }
    var same = b.getAttribute("aria-checked") === "true";
    shut(true);
    if (same) return;
    window
      .fetch("/api/athletes/current", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: b.dataset.who }) })
      .then(function (r) {
        return r.json();
      })
      .then(function (d) {
        if (!d.athletes) return; // the next status shows who it is
        document.getElementById("me-name").textContent = b.textContent;
        fade(document.getElementById("me-name"), 150);
        window.dispatchEvent(new CustomEvent("pirowflo-athletes", { detail: d.athletes }));
      })
      .catch(function () {
        /* the Pi can't be reached: the pages say so themselves */
      });
  });

  // --- Start connection: it breathes; after the tap the next keys come in one by one, and Stop is red ---
  var keys = document.getElementById("go-keys"),
    runKey = document.getElementById("run"),
    readyKey = document.getElementById("ready"),
    toRowing = document.getElementById("to-rowing"),
    stage0 = "";
  function stageNow() {
    return keys.classList.contains("ask") ? (readyKey.hidden ? "go" : "ask") : runKey.classList.contains("stop") ? "seek" : "start";
  }
  function comeIn(el, from, ms, wait) {
    if (!el || el.hidden) return;
    if (!calm.matches) el.animate([{ transform: from }, { transform: "none" }], { duration: ms, delay: wait, easing: OUT, fill: "backwards" });
    el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: Math.min(ms, 220), delay: wait, easing: "ease-out", fill: "backwards" });
  }
  if (keys)
    new MutationObserver(function () {
      var now = stageNow(),
        was = stage0;
      if (now === was) return;
      stage0 = now;
      if (!was || !runKey.offsetWidth) return;
      if (now === "seek") {
        if (was === "start") runMove();
      } else if (now === "ask" && was !== "go") {
        comeIn(toRowing, "translateX(-2.5rem)", 360, 0);
        comeIn(readyKey, "translateX(-2.5rem)", 360, 90);
      } // Stop has its place already
      else if (now === "go" && was !== "ask") comeIn(toRowing, "translateX(-2.5rem)", 360, 0);
      else if (now === "start") runMove();
    }).observe(keys, { subtree: true, attributes: true, attributeFilter: ["class", "hidden"] });
  if (keys) stage0 = stageNow();
  // the tap on Start: its text flips away, and the button itself moves down and becomes Stop. The other way round with Stop
  var runBox = null;
  function boxOf(e) {
    var a = goBox.getBoundingClientRect(),
      b = e.getBoundingClientRect();
    return { x: b.left - a.left, y: b.top - a.top, w: b.width, h: b.height, colour: getComputedStyle(runKey).backgroundColor };
  }
  function runMove() {
    var a = runBox,
      b = boxOf(runKey);
    runBox = null;
    if (!a || !b.w) return;
    if (calm.matches) {
      fade(runKey, 160);
      return;
    }
    runKey.animate(
      [
        {
          transformOrigin: "0 0",
          transform: "translate(" + (a.x - b.x) + "px, " + (a.y - b.y) + "px) scale(" + a.w / b.w + ", " + a.h / b.h + ")",
          backgroundColor: a.colour,
        },
        { transformOrigin: "0 0", transform: "none", backgroundColor: b.colour },
      ],
      { duration: 460, easing: INOUT },
    );
  }
  // a new step flips in from below, the old one flips up and away, like the next card
  function flipIn(e, wait) {
    e.animate([{ transform: "perspective(30rem) translateY(2.2rem) rotateX(-75deg)" }, { transform: "perspective(30rem) translateY(0) rotateX(0deg)" }], {
      duration: 440,
      delay: wait,
      easing: OUT,
      fill: "backwards",
    });
    e.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 200, delay: wait, easing: "ease-out", fill: "backwards" });
  }
  // front: before the buttons, for the text of a button
  function flipOff(g, front) {
    g.setAttribute("aria-hidden", "true");
    g.classList.add("gone");
    (front ? voidFront : void_).appendChild(g);
    g.animate(
      calm.matches
        ? [{ opacity: 1 }, { opacity: 0 }]
        : [
            { transform: "perspective(30rem) translateY(0) rotateX(0deg)", opacity: 1 },
            { transform: "perspective(30rem) translateY(-2.2rem) rotateX(75deg)", opacity: 0 },
          ],
      { duration: calm.matches ? 160 : 340, easing: "cubic-bezier(0.4, 0, 0.7, 0.4)", fill: "forwards" },
    ).onfinish = function () {
      g.remove();
    };
  }
  runKey.addEventListener(
    "click",
    function () {
      runBox = boxOf(runKey);
    },
    true,
  );
  function label() {
    // the text of the button in its own box, so that it can move on its own
    var text = runKey.textContent,
      old = labelNow;
    if (old && old.isConnected && old.textContent === text) return;
    var was = old && old.place,
      span = document.createElement("span");
    span.className = "runtext";
    span.textContent = text;
    runKey.textContent = "";
    runKey.appendChild(span);
    labelNow = span;
    var v = voidFront.getBoundingClientRect(),
      p = span.getBoundingClientRect(),
      c = getComputedStyle(span);
    span.place = { left: p.left - v.left, top: p.top - v.top, font: c.font, color: c.color };
    if (!old || !p.width) return;
    if (was && old.textContent !== "Starting…") {
      var g = document.createElement("span");
      g.textContent = old.textContent;
      g.style.cssText = "left: " + was.left + "px; top: " + was.top + "px; font: " + was.font + "; color: " + was.color + "; white-space: nowrap";
      flipOff(g, true);
    }
    if (!calm.matches) flipIn(span, was ? 150 : 0);
  }
  // the steps while it connects: the next one flips in and the last one flips away
  var step = document.getElementById("run-hint"),
    goBox = step.parentNode,
    stepWas = null,
    void_ = document.createElement("div");
  void_.className = "void";
  void_.setAttribute("aria-hidden", "true");
  goBox.appendChild(void_);
  var voidFront = void_.cloneNode();
  voidFront.className = "void front";
  goBox.appendChild(voidFront);
  new MutationObserver(label).observe(runKey, { childList: true, characterData: true, subtree: true });
  label();
  function stepNow() {
    if (step.hidden || !step.offsetWidth) return null;
    var a = goBox.getBoundingClientRect(),
      b = step.getBoundingClientRect(),
      c = getComputedStyle(step);
    return {
      text: step.textContent,
      html: step.innerHTML,
      name: step.className,
      css:
        "left: " +
        (b.left - void_.getBoundingClientRect().left) +
        "px; top: " +
        (b.top - a.top) +
        "px; width: " +
        b.width +
        "px; min-height: " +
        b.height +
        "px; font: " +
        c.font +
        "; color: " +
        c.color +
        "; gap: " +
        c.gap +
        "; align-items: " +
        c.alignItems +
        "; display: " +
        c.display,
    };
  }
  new MutationObserver(function () {
    var now = stepNow(),
      was = stepWas;
    stepWas = now;
    if (was && now && was.text === now.text) return;
    if (was) {
      var g = document.createElement("p");
      g.className = was.name;
      g.innerHTML = was.html;
      g.style.cssText = was.css;
      flipOff(g);
    }
    if (!now) return;
    var wait = was ? 150 : 60;
    step.getAnimations().forEach(function (a) {
      a.cancel();
    });
    if (calm.matches) {
      step.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 160 });
      return;
    }
    flipIn(step, wait);
  }).observe(step, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["hidden", "class"] });

  // --- Connections: the rower in a drop-down; its sensors come in from the left when it changes ---
  // r: {id, name, about, drawing: "water", "wp1500", "fan" or "", inputs: what it can be connected with, input: the chosen one,
  // boxes: sensors with a box of their own, as there are several of their kind, all: every rower, s4: plugged in}
  var AT = { water: { s4: [796, 444], sr: [1086, 424], ftms: [770, 432], fec: [770, 432] }, wp1500: { ftms: [857, 307], fec: [857, 307], sr: [1001, 306], s4: [857, 307] }, fan: { ftms: [851, 147], fec: [851, 147], sr: [851, 147], s4: [851, 147] } }; // in the drawing's own units
  Feel.sensorAt = AT;
  var rw = document.getElementById("rw"),
    rwMenu = document.createElement("div"),
    rwNow = null,
    rwKey = "";
  rwMenu.className = "dropm rwmenu";
  rwMenu.id = "rw-menu";
  rwMenu.setAttribute("role", "menu");
  rwMenu.setAttribute("aria-label", "Rower");
  document.body.appendChild(rwMenu);
  Object.keys(AT).forEach(function (k) { AT[k].pmusb = AT[k].pmble = AT[k].fec; });
  Feel.rower = function (r, locked) {
    var stageBox = document.getElementById("rw-stage"),
      first = !rwNow,
      other = !first && rwNow.id !== r.id,
      own = r.boxes.filter(function (x) { return r.inputs.indexOf(x.kind) >= 0; }),
      key = [r.id, r.drawing, r.inputs.join(), own.map(function (x) { return x.id + x.label + x.name; })].join("|");
    rw.disabled = locked;
    stageBox.classList.toggle("locked", locked);
    document.querySelector("#outputs .outs").classList.toggle("locked", locked);
    if (locked) rwShut();
    rwNow = r;
    text(rw.querySelector("b"), r.name);
    text(rw.querySelector("small"), r.about);
    text(document.querySelector('[data-input="s4"] small'), r.s4 ? "Plugged in" : "Not plugged in");
    if (key !== rwKey) ownBoxes(own);
    own.forEach(function (x) {
      var b = document.querySelector('#rw-sensors [data-sensor="' + x.id + '"]');
      b.setAttribute("aria-pressed", String(x.picked && x.kind === r.input));
      b.disabled = locked;
    });
    leadMarks();
    if (key === rwKey) return;
    if (first || rwKey.split("|")[1] !== r.drawing) document.getElementById("rw-draw").innerHTML = r.drawing ? Feel.drawing(r.drawing) : "";
    rwKey = key;
    stageBox.classList.toggle("nodraw", !r.drawing);
    [].forEach.call(document.querySelectorAll("#rw-sensors [data-input]:not([data-sensor])"), function (e) {
      e.hidden = r.inputs.indexOf(e.dataset.input) < 0 || own.some(function (x) { return x.kind === e.dataset.input; });
    });
    var many = document.querySelectorAll(TAGS).length;
    stageBox.classList.toggle("three", many > 2);
    stageBox.classList.toggle("four", many > 3);
    stageBox.classList.toggle("six", many > 5);
    leads();
    if (first) requestAnimationFrame(showC);
    else if (other) {
      comeIn(rw, "translateX(-1rem)", 300, 0);
      rwRoll(0, true);
    }
  };
  var TAGS = "#rw-sensors [data-input]:not([hidden])";
  // a box for each of several sensors of one kind, in the place of the box of that kind
  function ownBoxes(own) {
    [].forEach.call(document.querySelectorAll("#rw-sensors [data-sensor]"), function (e) { e.remove(); });
    own.forEach(function (x) {
      var kind = document.querySelector('#rw-sensors [data-input="' + x.kind + '"]:not([data-sensor])'), b = kind.cloneNode(true);
      b.dataset.sensor = x.id;
      b.hidden = false;
      b.querySelector("b").textContent = x.label;
      b.querySelector("small").textContent = x.name === x.label ? kind.querySelector("small").textContent : x.name;
      kind.before(b);
    });
  }
  function text(el, now) {
    if (el.textContent !== now) el.textContent = now;
  }
  // the lines from the sensors to their place on the rower
  function leads() {
    var stageBox = document.getElementById("rw-stage").getBoundingClientRect(),
      svg = document.getElementById("rw-leads"),
      pic = document.querySelector("#rw-draw svg");
    svg.textContent = "";
    if (!pic || !stageBox.width || !rwNow) return;
    var p = pic.getBoundingClientRect(),
      k = p.width / 1080;
    svg.innerHTML = [].map
      .call(document.querySelectorAll(TAGS), function (t) {
        var at = AT[rwNow.drawing][t.dataset.input],
          x = p.left - stageBox.left + (at[0] - 110) * k,
          y = p.top - stageBox.top + (at[1] - 52) * k;
        return (
          '<g><path d="M' +
          [x, y].map(Math.round) +
          "L" +
          [t.parentNode.offsetLeft + t.offsetLeft, t.parentNode.offsetTop + t.offsetTop + t.offsetHeight / 2].map(Math.round) +
          '"/><circle cx="' +
          Math.round(x) +
          '" cy="' +
          Math.round(y) +
          '" r="5"/></g>'
        );
      })
      .join("");
    leadMarks();
  }
  function leadMarks() {
    var tags = document.querySelectorAll(TAGS);
    [].forEach.call(document.querySelectorAll("#rw-leads g"), function (g, i) {
      g.setAttribute("class", tags[i] && tags[i].getAttribute("aria-pressed") === "true" ? "on" : "");
    });
  }
  var rwAnims = [];
  var labelNow = null;
  // nothing shows half: the page waits for the rower, for a moment
  function showC() {
    document.getElementById("view-connections").classList.add("there");
    buildC();
  }
  setTimeout(function () {
    document.getElementById("view-connections").classList.add("there");
  }, 1500);
  function buildC() {
    // the page from left to right, then the sensors grow out of the rower
    var page = document.getElementById("view-connections");
    if (page.hidden || !page.offsetWidth) return;
    fresh();
    if (calm.matches) {
      fade(page, 180);
      rwRoll();
      return;
    }
    var bands = page.querySelectorAll(".band");
    side(rw, 60, 44, 500);
    side(page.querySelector("#outputs h2"), 260, 32, 460);
    [].forEach.call(page.querySelectorAll(".outrow"), function (e, i) {
      side(e, 330 + i * 110, 40, 500);
    });
    [].forEach.call(bands, function (b) {
      op(b, [{ clipPath: "inset(0 100% 0 0)" }, { clipPath: "inset(0 0 0 0)" }], 480, 160, INOUT);
    });
    [].filter
      .call(goBox.querySelectorAll("#go-keys > *, #ready-line, #run-hint"), function (e) {
        return e.offsetWidth;
      })
      .forEach(function (e, i) {
        side(e, 330 + i * 80, 44, 520);
      });
    if (labelNow) wipe(labelNow, 460, 620);
    side(page.querySelector(".conn h2"), 420, 32, 460);
    [].forEach.call(page.querySelectorAll("#chain > li"), function (e, i) {
      down(e, 500 + i * 75);
    });
    leads();
    rwRoll(140);
  }
  function rwRoll(at, other) {
    // on arrival the rower is drawn from left to right, another rower just fades in; then the lines and the sensors grow out of it
    var late = other ? 0 : at + 480;
    var pic = document.querySelector("#rw-draw svg");
    rwAnims.forEach(function (a) {
      a.cancel();
    });
    rwAnims = [];
    if (!pic || !pic.getBoundingClientRect().width) return;
    function run(el, frames, ms, wait, ease) {
      rwAnims.push(el.animate(frames, { duration: ms, delay: wait, easing: ease || OUT, fill: "backwards" }));
    }
    if (calm.matches) {
      run(document.getElementById("rw-stage"), [{ opacity: 0 }, { opacity: 1 }], 150, 0);
      return;
    }
    if (other) run(pic, [{ opacity: 0 }, { opacity: 1 }], 220, 0, "ease-out");
    else run(pic, [{ clipPath: "inset(-5% 100% -5% 0)" }, { clipPath: "inset(-5% -1% -5% 0)" }], 850, at, "cubic-bezier(0.45, 0, 0.2, 1)");
    [].forEach.call(document.querySelectorAll("#rw-leads g"), function (g, i) {
      var l = g.querySelector("path"),
        c = g.querySelector("circle"),
        len = l.getTotalLength(),
        w = 120 + late;
      c.style.transformBox = "fill-box";
      c.style.transformOrigin = "center";
      run(
        c,
        [
          { opacity: 0, transform: "scale(0.4)" },
          { opacity: 1, transform: "none" },
        ],
        240,
        w,
      );
      run(
        l,
        [
          { strokeDasharray: len + " " + len, strokeDashoffset: len },
          { strokeDasharray: len + " " + len, strokeDashoffset: 0 },
        ],
        300,
        w + 70,
        "cubic-bezier(0.45, 0, 0.2, 1)",
      );
    });
    [].filter
      .call(document.querySelectorAll("#rw-sensors > *"), function (e) {
        return !e.hidden;
      })
      .forEach(function (e, i) {
        run(e, [{ transform: "translateX(-1.25rem)" }, { transform: "none" }], 380, 400 + late);
        run(e, [{ opacity: 0 }, { opacity: 1 }], 200, 400 + late, "ease-out");
      });
  }
  window.addEventListener("resize", leads);
  if (document.fonts) document.fonts.ready.then(leads);
  new MutationObserver(function () {
    if (!document.getElementById("view-connections").hidden) buildC();
  }).observe(document.getElementById("view-connections"), { attributes: true, attributeFilter: ["hidden"] });
  new MutationObserver(leadMarks).observe(document.getElementById("rw-sensors"), { subtree: true, attributes: true, attributeFilter: ["aria-pressed"] });
  // what stands below the list moves with it, where the list opens in the page (phone)
  function rwMove(change) {
    var below = [document.getElementById("rw-draw"), document.getElementById("rw-sensors"), document.getElementById("outputs")],
      was = below.map(function (e) {
        return e.getBoundingClientRect().top;
      });
    change();
    if (calm.matches) return;
    below.forEach(function (e, i) {
      var d = was[i] - e.getBoundingClientRect().top;
      if (d) e.animate([{ transform: "translateY(" + d + "px)" }, { transform: "none" }], { duration: 220, easing: OUT });
    });
  }
  function rwShut(back) {
    if (rwMenu.classList.contains("open"))
      rwMove(function () {
        rwMenu.classList.remove("open");
      });
    rw.setAttribute("aria-expanded", "false");
    if (back) rw.focus();
  }
  function rwOpen() {
    rwMenu.innerHTML =
      rwNow.all
        .map(function (x) {
          return (
            '<button type="button" role="menuitemradio" aria-checked="' +
            (x.id === rwNow.id) +
            '" data-r="' +
            esc(x.id) +
            '"><span><b>' +
            esc(x.name) +
            "</b><small>" +
            esc(x.about) +
            "</small></span>" +
            (x.id === rwNow.id ? TICK : "") +
            "</button>"
          );
        })
        .join("") +
      '<hr><button type="button" class="edit" role="menuitem"><svg class="ic" aria-hidden="true"><use href="icons.svg#i-settings"/></svg><b>Edit rowers</b></button>';
    var b = rw.getBoundingClientRect();
    var narrow = innerWidth <= 700;
    rwMenu.classList.toggle("inpage", narrow);
    if (narrow) rw.after(rwMenu);
    else document.body.appendChild(rwMenu);
    rwMenu.style.cssText = narrow ? "" : "top: " + (b.bottom + 6) + "px; left: " + b.left + "px; width: 17rem";
    rwMenu.offsetWidth;
    rwMove(function () {
      rwMenu.classList.add("open");
    });
    rw.setAttribute("aria-expanded", "true");
    rwMenu.querySelector('[aria-checked="true"]').focus({ preventScroll: true, focusVisible: false });
  }
  rw.addEventListener("click", function () {
    if (rwMenu.classList.contains("open")) rwShut();
    else rwOpen();
  });
  document.addEventListener("pointerdown", function (e) {
    if (rwMenu.classList.contains("open") && !rwMenu.contains(e.target) && !rw.contains(e.target)) rwShut();
  });
  window.addEventListener(
    "scroll",
    function () {
      if (!rwMenu.classList.contains("inpage")) rwShut();
    },
    { passive: true },
  );
  window.addEventListener("resize", function () {
    rwShut();
  });
  document.addEventListener("keydown", function (e) {
    if (!rwMenu.classList.contains("open")) return;
    var all = [].slice.call(rwMenu.querySelectorAll("button")),
      i = all.indexOf(document.activeElement);
    if (e.key === "Escape") rwShut(true);
    else if (e.key === "Tab") rwShut();
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      all[(i + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length].focus();
    }
  });
  rwMenu.addEventListener("click", function (e) {
    var b = e.target.closest("button");
    if (!b) return;
    rwShut(true);
    if (!("r" in b.dataset)) {
      location.hash = "#devices";
      return;
    }
    if (b.dataset.r !== rwNow.id) Feel.chooseRower(b.dataset.r);
  });

  // --- maintenance: with two or more rowers the name is a drop-down, like the one on Connections ---
  var mrw = document.getElementById("m-rw"),
    mrwMenu = document.createElement("div"),
    mrwAll = null;
  mrwMenu.className = "dropm rwmenu mrwmenu";
  mrwMenu.id = "m-rw-menu";
  mrwMenu.setAttribute("role", "menu");
  mrwMenu.setAttribute("aria-label", "Rower");
  document.body.appendChild(mrwMenu);
  // as for the note on Connections: the weekly checks don't count, else there would always be a mark
  function dueOn(r) {
    var on = r.type
        ? r.checks.filter(function (c) {
            return c.on && !(c.weeks > 0 && c.weeks < 4);
          })
        : [],
      states = on
        .map(function (c) {
          return c.state;
        })
        .concat(r.type ? r.water_state : []),
      n = function (s) {
        return states.filter(function (x) {
          return x === s;
        }).length;
      };
    return n("overdue") ? { state: "overdue", text: n("overdue") + " overdue" } : n("soon") ? { state: "soon", text: n("soon") + " due soon" } : null;
  }
  function kindOf(r) {
    var model = r.type === "waterrower" && r.model ? mrwAll.models[r.model].split(" (")[0] : "";
    return r.type ? mrwAll.types[r.type] + (model ? ", " + model : "") : "Kind not set yet";
  }
  Feel.mRowers = function (r, all) {
    mrwAll = all;
    var others = mrw.querySelector(".others"),
      due = all.rowers
        .filter(function (x) {
          return x.id !== r.id && dueOn(x);
        })
        .map(function (x) {
          return { name: x.name, due: dueOn(x) };
        }),
      late = due.some(function (x) {
        return x.due.state === "overdue";
      });
    mrw.dataset.now = r.id;
    text(mrw.querySelector("b"), r.name);
    text(mrw.querySelector("small"), kindOf(r));
    others.hidden = !due.length;
    others.classList.toggle("overdue", late);
    text(others, !due.length ? "" : due.length === 1 ? due[0].name + ": " + due[0].due.text : due.length + " other rowers need care");
  };
  function mrwMove(change) {
    // phone: the list opens in the page, what stands below moves with it
    var below = [document.getElementById("m-stage"), document.getElementById("m-cols")],
      was = below.map(function (e) {
        return e.getBoundingClientRect().top;
      });
    change();
    if (calm.matches || !mrwMenu.classList.contains("inpage")) return;
    below.forEach(function (e, i) {
      var d = was[i] - e.getBoundingClientRect().top;
      if (d) e.animate([{ transform: "translateY(" + d + "px)" }, { transform: "none" }], { duration: 220, easing: OUT });
    });
  }
  function mrwShut(back) {
    if (mrwMenu.classList.contains("open"))
      mrwMove(function () {
        mrwMenu.classList.remove("open");
      });
    mrw.setAttribute("aria-expanded", "false");
    if (back) mrw.focus({ preventScroll: true });
  }
  mrw.addEventListener("click", function () {
    if (mrwMenu.classList.contains("open")) return mrwShut();
    var narrow = innerWidth <= 700,
      b = mrw.getBoundingClientRect();
    mrwMenu.innerHTML =
      mrwAll.rowers
        .map(function (x) {
          var now = x.id === mrw.dataset.now,
            due = dueOn(x);
          return (
            '<button type="button" role="menuitemradio" aria-checked="' + now + '" data-r="' + esc(x.id) + '"><span><b>' + esc(x.name) + "</b><small>" + esc(kindOf(x)) + "</small></span>" +
            (due ? '<span class="due ' + due.state + '">' + due.text + "</span>" : "") +
            '<span class="tk">' + (now ? TICK : "") + "</span></button>"
          );
        })
        .join("") +
      '<hr><button type="button" class="edit" role="menuitem"><svg class="ic" aria-hidden="true"><use href="icons.svg#i-settings"/></svg><b>Edit rowers</b></button>';
    mrwMenu.classList.toggle("inpage", narrow);
    if (narrow) mrw.after(mrwMenu);
    else document.body.appendChild(mrwMenu);
    mrwMenu.style.cssText = narrow ? "" : "top: " + (b.bottom + 6) + "px; left: " + b.left + "px; transform-origin: 3rem 0";
    mrwMenu.offsetWidth;
    mrwMove(function () {
      mrwMenu.classList.add("open");
    });
    mrw.setAttribute("aria-expanded", "true");
    mrwMenu.querySelector('[aria-checked="true"]').focus({ preventScroll: true, focusVisible: false });
  });
  document.addEventListener("pointerdown", function (e) {
    if (mrwMenu.classList.contains("open") && !mrwMenu.contains(e.target) && !mrw.contains(e.target)) mrwShut();
  });
  ["scroll", "resize", "hashchange"].forEach(function (n) {
    window.addEventListener(
      n,
      function () {
        if (n !== "scroll" || !mrwMenu.classList.contains("inpage")) mrwShut();
      },
      { passive: true },
    );
  });
  document.addEventListener("keydown", function (e) {
    if (!mrwMenu.classList.contains("open")) return;
    var all = [].slice.call(mrwMenu.querySelectorAll("button")),
      i = all.indexOf(document.activeElement),
      to = { ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: all.length - 1 }[e.key];
    if (e.key === "Escape") mrwShut(true);
    else if (e.key === "Tab") mrwShut();
    else if (to !== undefined) {
      e.preventDefault();
      all[(to + all.length) % all.length].focus();
    }
  });
  mrwMenu.addEventListener("click", function (e) {
    var b = e.target.closest("button");
    if (!b) return;
    mrwShut(true);
    if (!b.dataset.r) {
      location.hash = "#devices";
      return;
    }
    if (b.dataset.r === mrw.dataset.now) return;
    fresh();
    rolling.forEach(function (a) {
      a.cancel();
    });
    drawnId = null; // the parts come out of the rower again, also when it is the one from before
    Feel.pickRower(b.dataset.r);
    [mrw.querySelector("b"), mrw.querySelector("small"), document.querySelector("#m-stage .mdraw > svg")].forEach(function (x) {
      fade(x, 200);
    });
    if (document.getElementById("m-stage").hidden) {
      // a rower without a drawing: its number and page come in from the left
      ["m-next", "m-when", "m-odo"].forEach(function (id) {
        comeIn(document.getElementById(id), "translateX(-1rem)", 300, 0);
      });
      requestAnimationFrame(buildM);
    }
  });

  // --- maintenance: the rower rolls in from the left, then its parts one after the other ---
  var drawnId = null,
    rolling = [];
  // number, page and parts start together and are finished at the same moment
  var MEND = 950,
    EVEN = "cubic-bezier(0.45, 0, 0.2, 1)";
  function buildM() {
    var cols = document.getElementById("m-cols");
    if (cols.hidden || calm.matches) return;
    ["m-main", "m-side"].forEach(function (id, x) {
      var box = document.getElementById(id);
      while (box.children.length === 1 && box.firstElementChild.children.length > 1) box = box.firstElementChild;
      [].filter
        .call(box.children, function (e) {
          var p = e.getBoundingClientRect();
          return p.width && p.top < innerHeight + 60;
        })
        .forEach(function (e, i) {
          var at = Math.min(x * 120 + i * 70, 500),
            ms = MEND - at;
          op(e, [{ translate: i ? "0 -18px" : "-36px 0" }, { translate: "0 0" }], ms, at, EVEN);
          op(e, [{ opacity: 0 }, { opacity: 1 }], ms * 0.8, at, EVEN);
        });
    });
  }
  function roll() {
    // from the rower outwards: the rower stands there all the time, then the points, the lines and the labels at their ends
    var stage = document.getElementById("m-stage"),
      draw = stage.querySelector(".mdraw");
    rolling.forEach(function (a) {
      a.cancel();
    });
    rolling = [];
    if (!draw || !draw.offsetWidth) return;
    if (calm.matches) {
      fade(stage, 150);
      return;
    }
    function run(el, frames, ms, wait, ease) {
      if (el) rolling.push(el.animate(frames, { duration: ms, delay: wait, easing: ease || OUT, fill: "backwards" }));
    }
    fresh();
    requestAnimationFrame(buildM);
    var pic = draw.querySelector("svg"),
      lines = draw.querySelectorAll(".leads g"),
      p = pic.getBoundingClientRect(),
      mx = p.left + p.width * 0.5,
      my = p.top + p.height * 0.62;
    [].forEach.call(stage.querySelectorAll(".modo > *"), function (e) {
      run(e, [{ translate: "-3rem 0" }, { translate: "0 0" }], MEND, 0, EVEN);
      run(e, [{ clipPath: "inset(-10% 100% -10% 0)" }, { clipPath: "inset(-10% -1% -10% 0)" }], MEND, 0, EVEN);
    });
    [].map
      .call(stage.querySelectorAll(".mtag"), function (e, i) {
        var g = lines[i],
          c = g.querySelector("circle"),
          d = c.getBoundingClientRect(),
          t = e.getBoundingClientRect(),
          x = d.left + d.width / 2,
          y = d.top + d.height / 2;
        return { e: e, g: g, c: c, far: Math.hypot(x - mx, y - my), dx: x - (t.left + t.width / 2), dy: y - (t.top + t.height / 2) };
      })
      .forEach(function (o) {
        // all of them at the same moment, so they are finished together
        var wait = 0,
          n = Math.hypot(o.dx, o.dy) || 1;
        o.c.style.transformBox = "fill-box";
        o.c.style.transformOrigin = "center";
        run(
          o.c,
          [
            { opacity: 0, transform: "scale(0.4)" },
            { opacity: 1, transform: "scale(1.35)", offset: 0.6 },
            { opacity: 1, transform: "none" },
          ],
          320,
          wait,
          "ease-out",
        );
        [].forEach.call(o.g.querySelectorAll("path"), function (l) {
          var len = l.getTotalLength();
          run(
            l,
            [
              { strokeDasharray: len + " " + len, strokeDashoffset: -len },
              { strokeDasharray: len + " " + len, strokeDashoffset: 0 },
            ],
            560,
            wait + 120,
            EVEN,
          );
        });
        run(
          o.e,
          [
            { translate: ((o.dx / n) * 26).toFixed(1) + "px " + ((o.dy / n) * 26).toFixed(1) + "px", scale: 0.92 },
            { translate: "0px 0px", scale: 1 },
          ],
          MEND - 400,
          wait + 400,
          EVEN,
        );
        run(o.e, [{ opacity: 0 }, { opacity: 1 }], (MEND - 400) * 0.8, wait + 400, EVEN);
      });
  }
  // the rower is there before the Pi has answered
  // (the kind it had the last time; without one the page waits)
  document.addEventListener("DOMContentLoaded", function () {
    var m = document.getElementById("m-stage"),
      kind = null;
    try {
      kind = localStorage.getItem("pirowflo-drawing");
    } catch (e) {
      /* private mode */
    }
    if (!kind) return;
    ["m-band", "m-cols"].forEach(function (id) {
      document.getElementById(id).classList.add("drawn");
    });
    document.getElementById("m-band").hidden = m.hidden = false;
    if (window.innerWidth > 860 && !m.children.length)
      m.innerHTML = '<div class="mdraw">' + Feel.drawing(kind).replace(/rw-tank/g, "m0-tank") + "</div>";
  });
  Feel.drawn = function (id, kind) {
    try {
      localStorage.setItem("pirowflo-drawing", kind);
    } catch (e) {
      /* private mode */
    }
    if (id === drawnId || document.getElementById("view-maintenance").hidden) return;
    drawnId = id;
    roll();
  };
  new MutationObserver(function () {
    if (!document.getElementById("view-maintenance").hidden && drawnId) roll();
  }).observe(document.getElementById("view-maintenance"), { attributes: true, attributeFilter: ["hidden"] });

  // --- Compare: the list builds from top to bottom, what you picked beside it from left to right ---
  Feel.picking = function (on) {
    if (document.body.classList.contains("one")) return;
    away(real());
    if (!on) {
      panel();
      return;
    }
    if (!calm.matches)
      [].forEach.call(document.querySelectorAll("#t-pick > *"), function (e, i) {
        comeIn(e, "translateX(-2rem)", 360, 70 + i * 80);
      });
  };

  // --- one Download button: a short list says what each file is for ---
  var dl = document.createElement("div"),
    dlKey = null;
  dl.className = "dropm dlmenu";
  dl.id = "dl-menu";
  dl.setAttribute("role", "menu");
  dl.setAttribute("aria-label", "Download");
  document.body.appendChild(dl);
  function dlShut(back) {
    dl.classList.remove("open");
    if (dlKey) {
      dlKey.setAttribute("aria-expanded", "false");
      if (back) dlKey.focus();
    }
  }
  function dlOpen(b) {
    dlKey = b;
    dlY = scrollY;
    dl.innerHTML =
      '<a role="menuitem" href="' +
      b.dataset.dl +
      '.fit" download><span><b>FIT</b><small>For Garmin Connect, Strava and other apps</small></span></a>' +
      '<a role="menuitem" ' +
      (b.dataset.rfit ? 'href="' + b.dataset.dl + '.rowing.fit" download' : 'aria-disabled="true" tabindex="-1"') +
      "><span><b>Rowing FIT</b><small>" +
      (b.dataset.rfit ? "Every single stroke, after the open rowing standard" : "Not for this one: its strokes were not saved one by one") +
      "</small></span></a>";
    var r = b.getBoundingClientRect(),
      w = Math.min(352, innerWidth - 20),
      x = Math.max(10, Math.min(innerWidth - w - 10, r.right - w));
    dl.style.cssText =
      "top: " + (r.bottom + 6) + "px; left: " + x + "px; right: auto; width: " + w + "px; transform-origin: " + (r.left + r.width / 2 - x) + "px 0";
    dl.offsetWidth;
    dl.classList.add("open");
    b.setAttribute("aria-expanded", "true");
    dl.querySelector("a").focus({ preventScroll: true, focusVisible: false });
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-dl]");
    if (b) {
      if (dl.classList.contains("open") && dlKey === b) dlShut();
      else dlOpen(b);
      return;
    }
    var a = e.target.closest("#dl-menu a");
    if (!a) return;
    if (a.getAttribute("aria-disabled")) {
      e.preventDefault();
      return;
    }
    var k = dlKey;
    dlShut(true);
    k.classList.add("got");
    setTimeout(function () {
      k.classList.remove("got");
    }, 1800); // the browser takes over from here
  });
  document.addEventListener("pointerdown", function (e) {
    if (dl.classList.contains("open") && !dl.contains(e.target) && !dlKey.contains(e.target)) dlShut();
  });
  document.addEventListener("keydown", function (e) {
    if (!dl.classList.contains("open")) return;
    var all = [].slice.call(dl.querySelectorAll("a[href]")),
      i = all.indexOf(document.activeElement);
    if (e.key === "Escape") dlShut(true);
    else if (e.key === "Tab") dlShut();
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      all[(i + 1) % all.length].focus();
    }
  });
  var dlY = 0;
  window.addEventListener(
    "scroll",
    function () {
      if (Math.abs(scrollY - dlY) > 24) dlShut();
    },
    { passive: true },
  );
  window.addEventListener("resize", function () {
    dlShut();
  });
  window.addEventListener("hashchange", function () {
    dlShut();
  });

  // --- Compare and Summary: the same feel as the training details ---
  var opening = [];
  function op(el, frames, ms, wait, ease) {
    if (el) opening.push(el.animate(frames, { duration: ms, delay: wait, easing: ease || OUT, fill: "backwards" }));
  }
  function side(el, wait, far, ms) {
    op(el, [{ translate: "-" + far + "px 0" }, { translate: "0 0" }], ms || 440, wait);
    op(el, [{ opacity: 0 }, { opacity: 1 }], (ms || 440) / 2, wait, "ease-out");
  }
  function sweep(el, wait, ms, ease) {
    op(el, [{ clipPath: "inset(-20% 102% -20% -2%)" }, { clipPath: "inset(-20% -4% -20% -2%)" }], ms || 800, wait, ease || "cubic-bezier(0.45, 0, 0.2, 1)");
  }
  // thin things (a bar, a line of text) get a straight edge: a slanted one looks like a triangle
  function wipe(el, wait, ms) {
    op(el, [{ clipPath: "inset(-10% 100% -10% 0)" }, { clipPath: "inset(-10% -1% -10% 0)" }], ms, wait, "cubic-bezier(0.3, 0.6, 0.3, 1)");
  }
  function seen(el) {
    var r = el.getBoundingClientRect();
    return r.width && r.top < innerHeight;
  }
  function fresh() {
    opening.forEach(function (a) {
      a.cancel();
    });
    opening = [];
  }
  // what: "all" when the page opens, "base" when it is compared with another one, "over" when only the graphs change
  Feel.compared = function (what) {
    fresh();
    var page = document.getElementById("t-cmp"),
      band = page.querySelector(".band"),
      at = what === "all" ? 200 : 0;
    if (calm.matches) {
      fade(what === "over" ? document.getElementById("c-graphs") : page, 180);
      return;
    }
    if (what === "all") {
      op(band, [{ clipPath: "inset(0 100% 0 0)" }, { clipPath: "inset(0 0 0 0)" }], 400, 0, INOUT);
      side(document.getElementById("c-verdict"), 90, 40);
      side(document.getElementById("c-legend"), 260, 24);
    }
    if (what !== "over")
      [].forEach.call(page.querySelectorAll("#c-rows .krow, #c-table tr"), function (row, y) {
        if (seen(row))
          [].forEach.call(row.children, function (c, x) {
            side(c, (what === "all" ? 110 : 0) + Math.min(x, 9) * 38 + Math.min(y, 6) * 45, row.classList.contains("names") ? 16 : 36);
          });
      });
    [].filter.call(page.querySelectorAll("#c-graphs .graph"), seen).forEach(function (g, i) {
      sweep(g.querySelector(".gplot svg"), at + i * 130);
      side(g.querySelector(".gbig"), at + i * 130 + 420, 32);
    });
  };
  function lower() {
    var k = stage.lastElementChild,
      l = k.lastElementChild;
    return k.querySelector('[data-do^="tab:"]') ? l : k;
  } // below the row of buttons
  function body(box, wait) {
    // the lower half of the summary: its numbers, then its graphs
    if (!box) return;
    var b = box.getBoundingClientRect();
    sweep(box, wait, 1050, "cubic-bezier(0.4, 0.3, 0.3, 1)"); // all of it from left to right, and the numbers slide to their place as it reaches them
    [].filter.call(box.querySelectorAll(".num, h2"), seen).forEach(function (n) {
      var x = (n.getBoundingClientRect().left - b.left) / Math.max(1, b.width);
      side(n, wait + Math.max(0, x) * 560, 30, 620);
    });
  }
  // the coloured band comes first on a phone, on a tablet the row with the date is above it
  function bandAt(kids) {
    return kids[0].querySelector(".num") ? 0 : 1;
  }
  Feel.summary = function (kids, best) {
    fresh();
    if (calm.matches) {
      [].forEach.call(kids, function (k) {
        fade(k, 200);
      });
      return;
    }
    var at = bandAt(kids),
      band = kids[at];
    op(band, [{ clipPath: "inset(0 100% 0 0)" }, { clipPath: "inset(0 0 0 0)" }], 600, 0, INOUT);
    [].slice.call(band.querySelectorAll(".num, h2")).forEach(function (n, i) {
      side(n, 150 + i * 80, i ? 28 : 56, 620);
    });
    [].forEach.call(kids[at + 1].children, function (k, i) {
      side(k, 300 + Math.min(i, 6) * 85, (k.offsetWidth * 0.5) | 0, 620);
    });
    [].forEach.call(stage.querySelectorAll('[data-do^="tab:"]'), function (b, i) {
      side(b, 380 + i * 70, 40, 520);
    });
    side(stage.querySelector('[data-do="done"]'), 200, 40, 520);
    body(lower(), 480);
    if (!best) return;
    var medal = band.querySelector(".medal");
    op(
      medal,
      [
        { opacity: 0, transform: "scale(0.6)" },
        { opacity: 1, transform: "scale(1.12)", offset: 0.55 },
        { opacity: 1, transform: "scale(1)" },
      ],
      420,
      820,
      "ease-out",
    );
    var s = document.createElement("i");
    s.className = "sheen";
    band.appendChild(s);
    s.animate([{ transform: "translateX(-100%)" }, { transform: "translateX(100%)" }], { duration: 900, delay: 900, easing: INOUT, fill: "both" }).onfinish =
      function () {
        s.remove();
      };
  };
  document.addEventListener("click", function (e) {
    var t = e.target.closest('#stage [data-do^="tab:"]');
    if (!t) return;
    requestAnimationFrame(function () {
      fresh();
      if (calm.matches) fade(lower(), 150);
      else if (t.dataset.do === "tab:coach") coach(lower(), "all");
      else body(lower(), 0);
    });
  });

  // --- the trainer: your easy stroke stands there, your own curve draws over it, then what is missing, then the tips ---
  function coach(box, what) {
    if (!box) return;
    if (calm.matches) {
      fade(box, 150);
      return;
    }
    var at = 0,
      all = function (q) {
        return [].slice.call(box.querySelectorAll(q));
      },
      graph = box.querySelector('svg[aria-label^="Force curve"]'),
      LINE = "cubic-bezier(0.45, 0, 0.2, 1)";
    if (what === "all") {
      all('[data-do^="box:"]').forEach(function (b, i) {
        side(b, i * 45, 24, 380);
      });
      at = 260;
      if (graph) op(graph, [{ opacity: 0 }, { opacity: 1 }], 220, 120, "ease-out");
      all("[data-rower]").forEach(function (m) {
        op(m, [{ opacity: 0 }, { opacity: 1 }], 260, 200, "ease-out");
      });
    }
    if (graph) {
      var draw = function (p, wait, ms) {
        op(p, [{ clipPath: "inset(-5% 100% -5% 0)" }, { clipPath: "inset(-5% -2% -5% 0)" }], ms, wait, LINE);
      };
      [].forEach.call(graph.querySelectorAll(':scope > path[fill="var(--accent)"]'), function (p) {
        draw(p, at, 800);
      });
      [].forEach.call(graph.querySelectorAll(":scope > path[mask], :scope > g"), function (p) {
        op(p, [{ opacity: 0 }, { opacity: 1 }], 300, at + 720, "ease-out");
      });
      [].forEach.call(graph.querySelectorAll(":scope > text[paint-order]"), function (p) {
        op(p, [{ opacity: 0 }, { opacity: 1 }], 220, at + 420, "ease-out");
      });
    }
    var tips =
      graph &&
      all(".col").filter(function (c) {
        return c.querySelector(":scope > h2") && !c.querySelector("svg, button");
      })[0];
    if (tips)
      [].forEach.call(tips.children, function (c, i) {
        side(c, at + (what === "all" ? 240 : 60) + i * 90, 32, 460);
      });
  }
  function fault(box, open) {
    // a common mistake: the good stroke stands there, the wrong one draws over it
    if (!box) return;
    if (calm.matches) {
      fade(box, 150);
      return;
    }
    var graph = box.querySelector("svg[viewBox='0 0 420 208']"),
      at = open ? 160 : 0;
    if (open)
      [].forEach.call(box.querySelectorAll('[data-do^="fault:"], [data-do="right"]'), function (b, i) {
        side(b, i * 40, 22, 360);
      });
    if (graph)
      [].forEach.call(graph.querySelectorAll('path[fill="var(--fault-wrong)"], path[stroke="var(--fault-wrong)"]'), function (p) {
        op(p, [{ clipPath: "inset(-5% 100% -5% 0)" }, { clipPath: "inset(-5% -2% -5% 0)" }], 800, at, "cubic-bezier(0.45, 0, 0.2, 1)");
      });
    [].forEach.call(box.querySelectorAll("[data-rower-box]"), function (b, i) {
      side(b, at + 120 + i * 140, 36, 520);
    });
    var text = box.querySelector(".scroll");
    if (text)
      [].forEach.call(text.children, function (c, i) {
        side(c, at + 80 + i * 80, 28, 440);
      });
  }
  document.addEventListener(
    "click",
    function (e) {
      // before the page itself: it draws the buttons again, then this one is gone
      var t = e.target.closest('[data-do^="box:"], [data-do^="fault:"], [data-do="right"]'),
        full = t && t.closest("#tf-trainer");
      if (!t || (!full && !t.closest("#stage"))) return;
      var d = t.dataset.do,
        inside = !!t.closest("[data-fault-box]");
      requestAnimationFrame(function () {
        fresh();
        var box = full || lower();
        if (d === "fault:-1") coach(box, "all");
        else if (d[0] === "b") coach(box, "box");
        else fault(box, !inside);
      });
    },
    true,
  );

  // --- the row begins: the button has opened into the band, now everything comes in from left to right ---
  Feel.started = function (kids) {
    fresh();
    var at = 300,
      band = kids[1];
    [].forEach.call(band.firstElementChild.children, function (c, i) {
      side(c, at + i * 110, 60);
    });
    [].slice.call(band.children, 1).forEach(function (c, i) {
      wipe(c, at + 80 + i * 60, 600);
    });
    [].slice.call(kids, 2).forEach(function (k, n) {
      var wait = at + 90 + n * 90,
        pic = k.querySelector("svg");
      if (pic && k.classList.contains("band")) {
        sweep(k.firstElementChild, wait, 750, "cubic-bezier(0.3, 0.6, 0.3, 1)");
        [].slice.call(k.children, 1).forEach(function (c, i) {
          sweep(c, wait + 160 + i * 100, 650, "cubic-bezier(0.3, 0.6, 0.3, 1)");
        });
      } else
        [].forEach.call(k.children, function (c, i) {
          side(c, wait + i * 65, 36);
        });
    });
  };

  // --- System and Devices: the band and the headings from left to right, options and lists from top to bottom ---
  function down(el, wait) {
    op(el, [{ translate: "0 -18px" }, { translate: "0 0" }], 420, wait);
    op(el, [{ opacity: 0 }, { opacity: 1 }], 240, wait, "ease-out");
  }
  function downAll(list, at, step) {
    [].filter
      .call(list, function (e) {
        var r = e.getBoundingClientRect();
        return r.width && r.top < innerHeight + 60;
      })
      .forEach(function (e, i) {
        down(e, at + Math.min(i, 14) * step);
      });
  }
  function arrive(page) {
    fresh();
    if (calm.matches) {
      fade(page, 180);
      return;
    }
    var all = function (q) {
      return page.querySelectorAll(q);
    };
    op(page.querySelector(".band"), [{ clipPath: "inset(0 100% 0 0)" }, { clipPath: "inset(0 0 0 0)" }], 450, 0, INOUT);
    [].filter.call(all("#devs > *, #s-stats > *, .syskeys"), seen).forEach(function (e, i) {
      side(e, 140 + i * 90, 44, 520);
    });
    [].forEach.call(page.querySelector(".cols").children, function (col, x) {
      // the left column first, each from top to bottom
      var at = 260 + x * 170,
        head = col.firstElementChild;
      side(head, at, 32, 460);
      downAll(col.querySelectorAll(".modes > *, #dev-list > *, .opt, .next-h, .facts > *"), at + 110, 70);
    });
  }
  // a page builds up when it is opened; the first time its values are still on their way, and nothing shows half
  function whenOpened(id, filled, build) {
    var page = document.getElementById(id),
      full = document.getElementById(filled);
    function come() {
      if (page.hidden) return;
      var since = Date.now();
      (function wait() {
        var ready = page.hidden || full.children.length > 0 || Date.now() - since > 1500;
        page.style.opacity = ready ? "" : "0";
        if (!ready) setTimeout(wait, 40);
        else if (!page.hidden) build(page);
      })();
    }
    new MutationObserver(come).observe(page, { attributes: true, attributeFilter: ["hidden"] });
    come();
  }
  whenOpened("view-system", "s-stats", arrive);
  // Devices: the names and headings from left to right, the lists from top to bottom, the drawing from left to right.
  // what: "page" when it opens, "device" for another card at the top, "part" when only the right side changes
  function devices(page, what) {
    fresh();
    var part = document.getElementById("rw-part"),
      add = document.getElementById("scan-part"),
      right = part.hidden ? add : part,
      at = what === "page" ? 260 : 0;
    if (calm.matches) {
      fade(what === "page" ? page : what === "device" ? page.querySelector(".cols") : right, 180);
      return;
    }
    if (what === "page") {
      op(page.querySelector(".band"), [{ clipPath: "inset(0 100% 0 0)" }, { clipPath: "inset(0 0 0 0)" }], 450, 0, INOUT);
      [].filter.call(page.querySelectorAll("#devs > *"), seen).forEach(function (e, i) {
        side(e, 140 + i * 90, 44, 520);
      });
    }
    if (what !== "part") {
      side(document.getElementById("dev-q"), at, 32, 460);
      downAll(page.querySelectorAll("#rw-list > .pick, #rw-pick > .keys, #rw-locked"), at + 110, 70);
      at += 170;
    }
    // in the order of the page, on a phone the part stands between the known ones
    [].filter
      .call(right.querySelectorAll(".bar > *, h3, .mdraw, .rwleads, .rows > li, .opt, .rwblock > .keys, .rwblock > .hint, :scope > :not(.bar, .rwblock, .rows)"), function (e) {
        return seen(e) && getComputedStyle(e).display !== "none";
      })
      .forEach(function (e, i) {
        var wait = at + Math.min(i, 14) * 60;
        if (e.matches(".bar > *, h3")) side(e, wait, 32, 460);
        else if (e.matches(".mdraw")) sweep(e, wait, 700);
        else if (e.matches(".rwleads")) sweep(e, wait + 380, 350);
        else down(e, wait);
      });
  }
  whenOpened("view-devices", "rw-list", function (page) {
    devices(page, "page");
  });
  var devNow = null;
  Feel.devices = function (dev, right) {
    // called with every new status, builds only when something else is shown
    var was = devNow,
      page = document.getElementById("view-devices");
    devNow = [dev, right];
    if (!was || page.hidden || (was[0] === dev && was[1] === right)) return;
    devices(page, was[0] === dev ? "part" : "device");
  };
  document.getElementById("s-show").addEventListener("click", function () {
    requestAnimationFrame(function () {
      fresh();
      if (calm.matches) return;
      downAll(document.querySelectorAll("#s-about .facts > *"), 0, 45);
      var log = document.querySelector("#log-keys:not([hidden])");
      if (log) {
        side(log, 0, 24);
        wipe(document.getElementById("log"), 0, 600);
      }
    });
  });

  // --- switches: the knob flows across ---
  function flow(knob, on) {
    if (!knob || calm.matches || !knob.offsetWidth) return;
    var w = knob.offsetWidth,
      k = knob.offsetHeight,
      free = w - k,
      cut = function (a, b, y) {
        return "inset(" + y + "px " + (on ? a : b) + "px " + y + "px " + (on ? b : a) + "px round " + (k / 2 - y) + "px)";
      }; // a: what is free in front of the knob, b: behind it
    knob.getAnimations().forEach(function (a) {
      a.cancel();
    });
    knob.animate(
      [
        { clipPath: cut(free, 0, 0), easing: "cubic-bezier(0.4, 0, 0.6, 1)" },
        { clipPath: cut(free * 0.12, free * 0.22, k * 0.11), offset: 0.42, easing: "cubic-bezier(0.3, 0, 0.3, 1)" },
        { clipPath: cut(0, free * 0.86, k * 0.03), offset: 0.76, easing: "ease-out" },
        { clipPath: cut(0, free, 0) },
      ],
      { duration: 440 },
    );
  }
  new MutationObserver(function (list) {
    list.forEach(function (m) {
      var e = m.target,
        now = e.getAttribute(m.attributeName);
      if (now === m.oldValue || !m.oldValue) return;
      if (e.classList.contains("switch")) flow(e.querySelector("i"), now === "true");
      else if (e.classList.contains("outrow")) flow(e.querySelector(".sw2 i"), now === "true");
    });
  }).observe(document.body, { subtree: true, attributes: true, attributeFilter: ["aria-checked", "aria-pressed"], attributeOldValue: true });

  // --- the Rowing page before the row: the kinds from top to bottom, everything else from left to right ---
  var setupAt = 0;
  Feel.setup = function (what) {
    // "all" when the page opens, "type" for another kind, "preset" for another length
    var types = stage.querySelector(".types"),
      band = stage.querySelector(".band");
    if (!types || !band || !band.offsetWidth) return;
    setupAt = Date.now();
    fresh();
    if (calm.matches) {
      fade(what === "all" ? stage : band, 180);
      return;
    }
    var at = what === "all" ? 180 : 0,
      main = types.nextElementSibling || types.parentNode.nextElementSibling,
      box = main.getBoundingClientRect();
    if (what === "all") {
      [].forEach.call(types.children, function (b, i) {
        down(b, 60 + i * 65);
      });
      op(band, [{ clipPath: "inset(-1.2rem 100% 0 0)" }, { clipPath: "inset(-1.2rem 0 0 0)" }], 520, 60, INOUT);
    }
    [].forEach.call(main.querySelectorAll(what === "preset" ? ".num" : "button, .lab, .num, :scope > div:not(:has(button))"), function (e) {
      var r = e.getBoundingClientRect();
      side(e, at + (Math.max(0, r.left - box.left) / box.width) * 420 + (Math.max(0, r.top - box.top) / box.height) * 160, 30, 460);
    });
    wipe(band.querySelector(".plan"), at + 160, 700);
    [].forEach.call(band.querySelectorAll(".num, .num + .soft"), function (e, i) {
      side(e, at + 380 + i * 80, 40, 520);
    });
    if (what === "all") side(band.querySelector(".go"), at + 480, 48, 520);
  };
  window.addEventListener("pirowflo-page", function () {
    requestAnimationFrame(function () {
      if (Date.now() - setupAt > 400) Feel.setup("all");
    });
  });
  document.addEventListener(
    "click",
    function (e) {
      var t = e.target.closest('#stage [data-do^="type:"], #stage [data-do^="preset:"]');
      if (!t || (t.getAttribute("aria-pressed") === "true" && t.dataset.do[0] === "t")) return;
      var what = t.dataset.do.split(":")[0];
      requestAnimationFrame(function () {
        Feel.setup(what);
      });
    },
    true,
  );

  // --- phone: the kinds of training are one button with a list, so the settings get the room ---
  var kinds = document.createElement("div");
  kinds.className = "dropm kinds";
  kinds.setAttribute("role", "menu");
  kinds.setAttribute("aria-label", "Kind of training");
  document.body.appendChild(kinds);
  function kindKey() {
    return stage.querySelector("[data-kind]");
  }
  function kindShut(back) {
    if (!kinds.classList.contains("open")) return;
    kinds.classList.remove("open");
    var k = kindKey();
    if (k) {
      k.setAttribute("aria-expanded", "false");
      if (back) k.focus({ preventScroll: true, focusVisible: false });
    }
  }
  document.addEventListener("click", function (e) {
    var k = e.target.closest("#stage [data-kind]");
    if (!k) return;
    if (kinds.classList.contains("open")) {
      kindShut();
      return;
    }
    kinds.innerHTML = [].map
      .call(stage.querySelectorAll('.types [data-do^="type:"]'), function (b) {
        var on = b.getAttribute("aria-pressed") === "true";
        return (
          '<button type="button" role="menuitemradio" aria-checked="' +
          on +
          '" data-t="' +
          b.dataset.do +
          '"><b>' +
          b.textContent +
          "</b>" +
          (on ? TICK : "") +
          "</button>"
        );
      })
      .join("");
    var r = k.getBoundingClientRect();
    kinds.style.cssText = "top: " + (r.bottom + 6) + "px; left: " + r.left + "px; width: " + r.width + "px; transform-origin: 50% 0";
    kinds.offsetWidth;
    kinds.classList.add("open");
    k.setAttribute("aria-expanded", "true");
    if (!calm.matches)
      [].forEach.call(kinds.children, function (b, i) {
        down(b, i * 35);
      });
    kinds.querySelector('[aria-checked="true"]').focus({ preventScroll: true, focusVisible: false });
  });
  kinds.addEventListener("click", function (e) {
    var b = e.target.closest("button");
    if (!b) return;
    var t = stage.querySelector('.types [data-do="' + b.dataset.t + '"]');
    kindShut(true);
    if (t && t.getAttribute("aria-pressed") !== "true") t.click();
  });
  document.addEventListener("pointerdown", function (e) {
    if (!kinds.contains(e.target) && !e.target.closest("#stage [data-kind]")) kindShut();
  });
  document.addEventListener(
    "scroll",
    function (e) {
      if (e.target !== kinds) kindShut();
    },
    { passive: true, capture: true },
  );
  window.addEventListener("resize", function () {
    kindShut();
  });
  document.addEventListener("keydown", function (e) {
    if (!kinds.classList.contains("open")) return;
    var all = [].slice.call(kinds.children),
      i = all.indexOf(document.activeElement);
    if (e.key === "Escape") kindShut(true);
    else if (e.key === "Tab") kindShut();
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      all[(i + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length].focus();
    }
  });
})();
