/* Popover menus, the snooze menu and the date picker. Loaded after ds.js. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});

  /* The projects ``id`` may move into: not itself, nor any project inside it (Projects list and project page). */
  NM.projectMoveTargets = function (projects, id) {
    var byId = {};
    projects.forEach(function (q) { byId[q.id] = q; });
    return projects.filter(function (q) {
      for (var at = q; at; at = byId[at.parent_id]) { if (at.id === id) return false; }
      return true;
    });
  };
  var MONTHS = NM.MONTHS, DAYS = NM.DAYS;

  /* A calendar day key as "25 Dec", read from its parts: never an instant, so no zone can move it. */
  NM.shortDayOfKey = function (key) { return parseInt(key.slice(8), 10) + " " + MONTHS[parseInt(key.slice(5, 7), 10) - 1]; };

  /* The instant that is ``hour``:``minute`` on the day ``key`` by the server's clock. */
  NM.atInZone = function (key, hour, minute) {
    var zoneId = NM.zoneId(), wall = Date.parse(key + "T00:00:00Z") + (hour * 60 + (minute || 0)) * 60000;
    var guess = wall;
    for (var i = 0; i < 2; i++) {
      var p = {};
      new Intl.DateTimeFormat("en-US", { timeZone: zoneId, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })
        .formatToParts(new Date(guess)).forEach(function (x) { p[x.type] = x.value; });
      var shown = Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute);
      guess += wall - shown;
    }
    return new Date(guess);
  };


  /* --- popover menus: one placement rule and one keyboard and focus rule ----------------------- */
  /* Keep the menu inside the window: 8 px from every edge, even in a window shorter than the menu. */
  /* With an ``anchor``, a menu that would run into the bottom bars opens above it instead of covering it. */
  NM.placeMenu = function (menu, left, top, anchor) {
    var bars = Array.prototype.slice.call(document.querySelectorAll(".tabbar, #actions.action-bar"));
    var floor = bars.reduce(function (y, bar) {
      var r = bar.getBoundingClientRect();
      return r.height && getComputedStyle(bar).position === "fixed" ? Math.min(y, r.top) : y;
    }, window.innerHeight);
    var h = menu.offsetHeight, side = "bottom";
    if (anchor && top + h > floor - 8) {
      var above = anchor.getBoundingClientRect().top - h - 6;
      if (above >= 8) { top = above; side = "top"; }
    }
    menu.setAttribute("data-side", side);
    menu.style.left = Math.max(8, Math.min(window.innerWidth - menu.offsetWidth - 8, left)) + "px";
    menu.style.top = Math.max(8, Math.min(floor - h - 8, top)) + "px";
  };
  /* Show a filled menu: place it, focus its first button, close on an outside click or Escape and give focus
     back to ``opts.anchor``; the arrow keys move between its buttons unless ``opts.arrows`` is false.
     ``opts.onClose`` hears a dismissal (outside click, Escape). Returns ``stop(restoreFocus)``.
     Every popover (menus, snooze, date picker) goes through here. */
  NM.popover = function (menu, opts) {
    // Inside an open modal dialog the menu joins the dialog, or it would sit under the dialog's top layer.
    var layer = opts.anchor && opts.anchor.closest ? opts.anchor.closest("dialog[open]") : null;
    (layer || document.body).appendChild(menu);
    var at = opts.at(menu);
    NM.placeMenu(menu, at.left, at.top, opts.anchor);
    var items = Array.prototype.slice.call(menu.querySelectorAll("button"));
    if (items.length) items[0].focus();
    function stop(restore) {
      document.removeEventListener("mousedown", away, true);
      document.removeEventListener("keydown", keys, true);
      menu.remove();
      if (restore && opts.anchor && opts.anchor.focus) opts.anchor.focus();
    }
    function dismiss() { stop(true); if (opts.onClose) opts.onClose(); }
    function away(e) { if (!menu.contains(e.target)) dismiss(); }
    function keys(e) {
      var k = items.indexOf(document.activeElement);
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); dismiss(); }
      else if (opts.arrows === false || !items.length) return;
      else if (e.key === "ArrowDown") { e.preventDefault(); items[(k + 1) % items.length].focus(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); items[(k - 1 + items.length) % items.length].focus(); }
    }
    document.addEventListener("mousedown", away, true);
    document.addEventListener("keydown", keys, true);
    return stop;
  };
  /* A popup menu of choices, placed and keyed by NM.popover (every menu goes through here). Items are
     [key, label, detail] arrays or {key, label, html, detail, hint, checked}: ``html`` replaces the escaped
     label, ``hint`` is a key shown as <kbd>, and ``checked`` makes the menu a radio group that opens on the
     checked choice; null draws a separator. opts: label (for screen readers), items, onPick(key), align
     "left" or "right" under the anchor, or at(menu) to place it; head (a line above the items) and
     headClass; id (an open menu with that id is replaced), className, restoreFocus (focus goes back to the
     anchor after a pick unless false), onClose (dismissed). Returns ``stop(restoreFocus)``. */
  NM.menu = function (anchor, opts) {
    if (opts.id) { var old = document.getElementById(opts.id); if (old) old.remove(); }
    var list = opts.items.map(function (it) { return it === null || !Array.isArray(it) ? it : { key: it[0], label: it[1], detail: it[2] }; });
    var radio = list.some(function (it) { return it && "checked" in it; });
    var menu = document.createElement("div");
    if (opts.id) menu.id = opts.id;
    menu.className = "menu" + (opts.className ? " " + opts.className : "");
    menu.setAttribute("role", "menu");
    menu.setAttribute("aria-label", opts.label);
    menu.innerHTML = (opts.head ? '<div class="' + (opts.headClass || "menu-head") + '">' + NM.esc(opts.head) + "</div>" : "") + list.map(function (it, i) {
      if (!it) return '<div class="menu-sep"></div>';
      return '<button type="button" role="' + (radio ? "menuitemradio" : "menuitem") + '"' + (radio ? ' aria-checked="' + !!it.checked + '"' : "") + ' class="menu-item" data-menu-i="' + i + '" data-key="' + NM.esc(String(it.key)) + '"><span>' + (it.html || NM.esc(it.label)) + "</span>" +
        (it.detail ? '<span class="meta">' + NM.esc(it.detail) + "</span>" : "") + (it.hint ? "<kbd>" + NM.esc(it.hint) + "</kbd>" : "") + "</button>";
    }).join("");
    var box = anchor.getBoundingClientRect();
    var at = opts.at || function (m) { return { left: opts.align === "right" ? box.right - m.offsetWidth : box.left, top: box.bottom + 4 }; };
    var stop = NM.popover(menu, { anchor: anchor, at: at, onClose: opts.onClose });
    var checked = radio && menu.querySelector('[aria-checked="true"]');
    if (checked) checked.focus();
    menu.addEventListener("click", function (e) {
      var b = e.target.closest("[data-menu-i]");
      if (!b) return;
      stop(opts.restoreFocus !== false);
      opts.onPick(list[Number(b.getAttribute("data-menu-i"))].key);
    });
    return stop;
  };
  /* A row's "⋯" menu where its inline actions do not fit: each choice clicks the row's own (hidden) control
     named by ``data-<action>``, so the menu and the buttons share one handler. ``actions`` is [[action, label]]. */
  NM.rowMenu = function (anchor, label, actions) {
    // A card that is not a row (a webhook) marks itself with data-menu-row.
    var row = anchor.closest("tr, .row, .page-head, [data-menu-row]");
    NM.menu(anchor, { id: "row-menu", label: label, items: actions, align: "right", restoreFocus: false, onPick: function (action) {
      var control = row.querySelector("[data-" + action + "]");
      if (control) control.click();
    } });
  };
  /* A star outline; .star-btn[aria-pressed=true] fills it. */
  NM.STAR_ICON = '<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M8 1.6l1.9 4 4.4.5-3.3 3 .9 4.3L8 11.2l-3.9 2.2.9-4.3-3.3-3 4.4-.5z" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/></svg>';
  /* The same dots as the more_button template macro. */
  NM.MORE_ICON = '<svg viewBox="0 0 18 18" width="18" height="18" aria-hidden="true"><circle cx="3.5" cy="9" r="1.5" fill="currentColor"/><circle cx="9" cy="9" r="1.5" fill="currentColor"/><circle cx="14.5" cy="9" r="1.5" fill="currentColor"/></svg>';

  /* --- snooze menu: one place that decides when "later" is ----------------------------------- */
  NM.snoozeChoices = function (now) {
    now = now || new Date();
    var out = [], today = NM.dayKey(now);
    var later = NM.atInZone(today, 17, 0);
    if (later - now > 30 * 60000) out.push({ label: "Later today", detail: "17:00", until: later });
    var tomorrow = NM.addDays(today, 1);
    out.push({ label: "Tomorrow", detail: DAYS[NM.weekdayOf(tomorrow)] + " 08:30", until: NM.atInZone(tomorrow, 8, 30) });
    var monday = NM.addDays(today, (8 - NM.weekdayOf(today)) % 7 || 7);
    out.push({ label: "Next week", detail: DAYS[NM.weekdayOf(monday)] + " " + parseInt(monday.slice(8), 10) + " " + MONTHS[parseInt(monday.slice(5, 7), 10) - 1], until: NM.atInZone(monday, 8, 30) });
    return out;
  };
  NM.snoozeLabel = function (until) { return NM.day(until.toISOString()) + " " + NM.clockIn(until); };
  /* Open the menu under ``anchor``; resolves with {until: Date} or null when dismissed. */
  NM.pickSnooze = function (anchor, label) {
    label = label || "Snooze until";
    return new Promise(function (resolve) {
      var choices = NM.snoozeChoices();
      var items = choices.map(function (c, i) { return { key: i, label: c.label, detail: c.detail }; }).concat([null, { key: "pick", label: "Pick a date…" }]);
      NM.menu(anchor, {
        id: "snooze-menu", label: label, head: label, items: items,
        at: function () { var r = anchor.getBoundingClientRect(); return { left: r.left, top: r.bottom + 6 }; },
        onClose: function () { resolve(null); },
        onPick: function (key) {
          // Any other day is the shared date picker (typed words too), at 08:30 as Tomorrow and Next week are.
          if (key !== "pick") { resolve({ until: choices[key].until }); return; }
          NM.pickDate(anchor, { label: label, clearable: false, min: NM.todayKey() }).then(function (c) {
            resolve(c && c.date ? { until: NM.atInZone(c.date, 8, 30) } : null);
          });
        },
      });
    });
  };

  /* --- date picker: type "next thu" or pick from the calendar ------------------------------ */
  var LONG_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  /* The due to send when one item moves to day ``key``: its time of day kept, else midnight (as the phone). */
  NM.dueOnDay = function (key, dueAt) {
    return key + "T" + (dueAt ? NM.clockIn(new Date(dueAt)) : "00:00") + ":00";
  };
  var ymd = NM.ymd = function (d) { return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); };
  var fromYmd = NM.fromYmd = function (s) { var p = s.split("-"); return new Date(+p[0], +p[1] - 1, +p[2]); };
  var LONG_DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
  var DAY_KEYS = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
  /* The one date picker: type "next thu" or pick from the calendar.
     opts: {value: "YYYY-MM-DD" | "", writesTo: a provider title | "", label: the dialog's name (default "Due date"),
     clearable: false hides No date, min: "YYYY-MM-DD", the first day that can be picked};
     resolves {date} | {clear: true} | null. */
  NM.pickDate = function (anchor, opts) {
    opts = opts || {};
    return new Promise(function (resolve) {
      var old = document.getElementById("date-menu");
      if (old) old.remove();
      var selected = opts.value || "", min = opts.min || "";
      var view = fromYmd(selected || NM.todayKey());
      view = new Date(view.getFullYear(), view.getMonth(), 1);
      var typed = null, timer = null, seq = 0;
      var box = document.createElement("div");
      box.id = "date-menu"; box.className = "menu date-menu"; box.setAttribute("role", "dialog"); box.setAttribute("aria-label", opts.label || "Due date");
      function below() { var r = anchor.getBoundingClientRect(); return { left: r.left, top: r.bottom + 6 }; }
      // The calendar handles its own arrow keys (a day at a time, a week up and down).
      var stop = NM.popover(box, { anchor: anchor, at: below, arrows: false, onClose: function () { resolve(null); } });
      function place() { var at = below(); NM.placeMenu(box, at.left, at.top, anchor); }
      function done(v) { stop(true); resolve(v); }
      function calendar() {
        var first = new Date(view.getFullYear(), view.getMonth(), 1);
        var start = new Date(first); start.setDate(1 - ((first.getDay() + 6) % 7));
        var today = NM.todayKey(), cells = "";
        ["M", "T", "W", "T", "F", "S", "S"].forEach(function (d) { cells += '<span class="dp-dow" aria-hidden="true">' + d + "</span>"; });
        for (var i = 0; i < 42; i++) {
          var d = new Date(start); d.setDate(start.getDate() + i);
          var key = ymd(d), out = d.getMonth() !== view.getMonth(), early = min && key < min;
          cells += '<button type="button" class="dp-day' + (out ? " out" : "") + (key === today ? " today" : "") + '" data-day="' + key + '" aria-pressed="' + (key === selected) + '"' + (early ? " disabled" : "") +
            ' aria-label="' + LONG_DAYS[d.getDay()] + " " + d.getDate() + " " + LONG_MONTHS[d.getMonth()] + " " + d.getFullYear() + '">' + d.getDate() + "</button>";
        }
        return '<div class="dp-head"><b>' + LONG_MONTHS[view.getMonth()] + " " + view.getFullYear() + '</b><span><button type="button" class="btn quiet" data-dp-step="-1" aria-label="Previous month">\u2039</button><button type="button" class="btn quiet" data-dp-step="1" aria-label="Next month">\u203a</button></span></div><div class="dp-grid">' + cells + "</div>";
      }
      /* Only the month redraws, so the typed text stays and focus lands on ``focusing`` (a step button or a day). */
      function showMonth(focusing) {
        box.querySelector("#dp-cal").innerHTML = calendar();
        var again = focusing && box.querySelector(focusing);
        if (again) again.focus();
        place();
      }
      box.innerHTML = '<input class="field" id="dp-text" placeholder="Type a date, e.g. next thu" aria-label="Type a date" autocomplete="off"><div class="dp-preview meta" id="dp-preview" role="status"></div><div id="dp-cal">' + calendar() + "</div>" +
        '<div class="dp-foot">' + (opts.clearable === false ? "<span></span>" : '<button type="button" class="btn quiet" data-dp-clear>No date</button>') + '<span class="meta">' + (opts.writesTo ? "Writes to " + NM.esc(opts.writesTo) : "") + "</span></div>";
      var input = box.querySelector("#dp-text");
      input.addEventListener("input", function () {
        clearTimeout(timer);
        var mine = ++seq, text = input.value;
        timer = setTimeout(function () {
          if (!text.trim()) { typed = null; box.querySelector("#dp-preview").textContent = ""; return; }
          NM.server.dates.parse(text).then(function (r) {
            if (mine !== seq) return;
            var early = min && r.date < min;
            typed = early ? null : r;
            box.querySelector("#dp-preview").innerHTML = early ? '<span class="due-over">Pick today or a later day.</span>'
              : NM.esc(NM.day(r.iso)) + ' <span class="meta">in ' + r.days_from_today + (r.days_from_today === 1 ? " day" : " days") + "</span>";
          }, function (e) {
            if (mine !== seq) return;
            typed = null;
            var reason = (e.details && e.details.reason) || e.message;
            box.querySelector("#dp-preview").innerHTML = '<span class="due-over">' + NM.esc(reason) + "</span>";
          });
        }, 200);
      });
      input.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); if (typed) done({ date: typed.date }); } });
      box.addEventListener("keydown", function (e) {
        var day = e.target.closest && e.target.closest("[data-day]");
        if (!day || !(e.key in DAY_KEYS)) return;
        e.preventDefault();
        var next = fromYmd(day.getAttribute("data-day"));
        next.setDate(next.getDate() + DAY_KEYS[e.key]);
        var key = ymd(next), there = '[data-day="' + key + '"]:not(.out)';
        if (box.querySelector(there)) { box.querySelector(there).focus(); return; }
        view = new Date(next.getFullYear(), next.getMonth(), 1);
        showMonth(there);
      });
      box.addEventListener("click", function (e) {
        var day = e.target.closest("[data-day]");
        if (day) { done({ date: day.getAttribute("data-day") }); return; }
        var step = e.target.closest("[data-dp-step]");
        if (step) {
          var by = step.getAttribute("data-dp-step");
          view = new Date(view.getFullYear(), view.getMonth() + parseInt(by, 10), 1);
          showMonth('[data-dp-step="' + by + '"]');
          return;
        }
        if (e.target.closest("[data-dp-clear]")) done({ clear: true });
      });
      place();
      input.focus();
    });
  };
})();
