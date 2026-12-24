// How dates and times are written on all pages: picked on System, saved on the Pi, so every device
// shows them alike. The browser's own language is never asked, as it would mix in another order.
// Loaded in the head; the last choice is kept in the browser, so the page has it before it draws.
(function () {
  "use strict";
  var MONTHS = "January February March April May June July August September October November December".split(" ");
  var DAYS = "Sun Mon Tue Wed Thu Fri Sat".split(" ");
  var format = { clock: "24", dates: "dmy" }, pickedAt = 0;
  function two(n) { return String(n).padStart(2, "0"); }
  function take(f) {      // true if it is another one
    f = { clock: f && f.clock === "12" ? "12" : "24", dates: f && f.dates === "mdy" ? "mdy" : "dmy" };
    if (f.clock === format.clock && f.dates === format.dates) return false;
    format = f;
    return true;
  }
  try { take(JSON.parse(localStorage.getItem("pirowflo-dates"))); } catch (e) { /* the first status brings it */ }
  function dayFirst() { return format.dates === "dmy"; }
  function month(d) { return MONTHS[d.getMonth()].slice(0, 3); }
  function dayMonth(d) { return dayFirst() ? d.getDate() + " " + month(d) : month(d) + " " + d.getDate(); }
  function use(f) {
    if (!take(f)) return;
    try { localStorage.setItem("pirowflo-dates", JSON.stringify(format)); } catch (e) { /* private mode */ }
    window.dispatchEvent(new Event("pirowflo-dates"));
  }

  var D = window.PiRowFloDates = {
    format: function () { return format; },
    // from /api/status; an answer that was under way during a tap doesn't undo it
    use: function (f) { if (f && Date.now() - pickedAt > 3000) use(f); },
    pick: function (f) { pickedAt = Date.now(); use(f); },
    // "23 Dec 2026", or "Dec 23, 2026": always with the year; weekday: "Wed 23 Dec 2026"
    day: function (d, weekday) {
      var name = weekday ? DAYS[d.getDay()] + (dayFirst() ? " " : ", ") : "";
      return name + dayMonth(d) + (dayFirst() ? " " : ", ") + d.getFullYear();
    },
    // "December 2026"; short: "Dec 2026"
    month: function (d, short) { return (short ? month(d) : MONTHS[d.getMonth()]) + " " + d.getFullYear(); },
    // "21 – 27 Dec 2026", or "Dec 21 – 27, 2026"
    range: function (a, b) {
      var year = a.getFullYear() === b.getFullYear(), same = year && a.getMonth() === b.getMonth();
      var from = !year ? D.day(a) : same && dayFirst() ? a.getDate() : dayMonth(a);
      return from + " – " + (same && !dayFirst() ? b.getDate() + ", " + b.getFullYear() : D.day(b));
    },
    // "18:05", or "6:05 PM"
    time: function (d) {
      var h = d.getHours(), m = two(d.getMinutes());
      return format.clock === "12" ? (h % 12 || 12) + ":" + m + (h < 12 ? " AM" : " PM") : two(h) + ":" + m;
    },
    // for the name of a file: "23-12-2026", or "12-23-2026"
    file: function (d) {
      var day = two(d.getDate()), m = two(d.getMonth() + 1);
      return (dayFirst() ? day + "-" + m : m + "-" + day) + "-" + d.getFullYear();
    },

    // A date to fill in: three lists in the picked order, in place of the browser's own date field.
    // The hidden input with this id has the value, "2026-12-23", or "" while a part is missing.
    field: function (id, label, value) {
      var v = (value || "").split("-"), now = new Date().getFullYear(), years = [], i;
      for (i = now; i >= Math.min(1990, v[0] || now); i--) years.push([i, i]);
      function list(part, name, chosen, options) {
        return '<select data-part-of="' + id + '" data-p="' + part + '" aria-label="' + name + '">' + (chosen ? "" : '<option value="">' + name + "</option>") + options.map(function (o) {
          return '<option value="' + o[0] + '"' + (Number(chosen) === o[0] ? " selected" : "") + ">" + o[1] + "</option>";
        }).join("") + "</select>";
      }
      var days = list("d", "Day", v[2], Array.from({ length: 31 }, function (x, n) { return [n + 1, n + 1]; }));
      var months = list("m", "Month", v[1], MONTHS.map(function (m, n) { return [n + 1, m.slice(0, 3)]; }));
      return '<div class="date" role="group" aria-label="' + label + '"><span>' + label + "</span><div>" + (dayFirst() ? days + months : months + days) + list("y", "Year", v[0], years) +
        '</div><input type="hidden" id="' + id + '" value="' + (value || "") + '"></div>';
    },
    // one of the three lists was changed: brings the hidden input up to date and returns it
    changed: function (select) {
      var box = select.closest(".date"), input = box.querySelector("input"), part = function (p) { return box.querySelector('[data-p="' + p + '"]'); };
      var d = part("d"), m = Number(part("m").value), y = Number(part("y").value);
      if (m && d.value) d.value = Math.min(d.value, new Date(y || 2000, m, 0).getDate());     // 31 Apr is 30 Apr
      input.value = d.value && m && y ? y + "-" + two(m) + "-" + two(d.value) : "";
      return input;
    }
  };
}());
