/* Popover menus, the snooze menu and the date picker. Loaded after ds.js. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});
  var MONTHS = NM.MONTHS, DAYS = NM.DAYS;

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
  NM.placeMenu = function (menu, left, top) {
    menu.style.left = Math.max(8, Math.min(window.innerWidth - menu.offsetWidth - 8, left)) + "px";
    menu.style.top = Math.max(8, Math.min(window.innerHeight - menu.offsetHeight - 8, top)) + "px";
  };
  /* Show a filled menu: place it, focus its first button, close on an outside click or Escape and give focus
     back to ``opts.anchor``; the arrow keys move between its buttons. Returns ``stop(restoreFocus)``. */
  NM.popover = function (menu, opts) {
    document.body.appendChild(menu);
    var at = opts.at(menu);
    NM.placeMenu(menu, at.left, at.top);
    var items = Array.prototype.slice.call(menu.querySelectorAll("button"));
    if (items.length) items[0].focus();
    function stop(restore) {
      document.removeEventListener("mousedown", away, true);
      document.removeEventListener("keydown", keys, true);
      menu.remove();
      if (restore && opts.anchor && opts.anchor.focus) opts.anchor.focus();
    }
    function away(e) { if (!menu.contains(e.target)) stop(true); }
    function keys(e) {
      var k = items.indexOf(document.activeElement);
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); stop(true); }
      else if (e.key === "ArrowDown" && items.length) { e.preventDefault(); items[(k + 1) % items.length].focus(); }
      else if (e.key === "ArrowUp" && items.length) { e.preventDefault(); items[(k - 1 + items.length) % items.length].focus(); }
    }
    document.addEventListener("mousedown", away, true);
    document.addEventListener("keydown", keys, true);
    return stop;
  };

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
  NM.pickSnooze = function (anchor) {
    return new Promise(function (resolve) {
      var old = document.getElementById("snooze-menu");
      if (old) old.remove();
      var menu = document.createElement("div");
      menu.id = "snooze-menu"; menu.className = "menu"; menu.setAttribute("role", "menu"); menu.setAttribute("aria-label", "Snooze until");
      menu.innerHTML = '<div class="menu-head">Snooze until</div>' + NM.snoozeChoices().map(function (c, i) {
        return '<button type="button" role="menuitem" class="menu-item" data-i="' + i + '"><span>' + c.label + '</span><span class="meta">' + c.detail + "</span></button>";
      }).join("") + '<div class="menu-sep"></div><label class="menu-item"><span>Pick a date…</span><input type="date" id="snooze-date" aria-label="Pick a date" min="' + NM.todayKey() + '"></label>';
      document.body.appendChild(menu);
      var r = anchor.getBoundingClientRect();
      NM.placeMenu(menu, r.left, r.bottom + 6);
      var choices = NM.snoozeChoices();
      function done(v) { document.removeEventListener("mousedown", away, true); document.removeEventListener("keydown", keys, true); menu.remove(); if (anchor.focus) anchor.focus(); resolve(v); }
      function away(e) { if (!menu.contains(e.target)) done(null); }
      function keys(e) {
        var items = Array.prototype.slice.call(menu.querySelectorAll("button.menu-item"));
        var i = items.indexOf(document.activeElement);
        if (e.key === "Escape") { e.preventDefault(); done(null); }
        else if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length].focus(); }
        else if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
      }
      menu.addEventListener("click", function (e) {
        var b = e.target.closest("button.menu-item");
        if (b) done({ until: choices[parseInt(b.getAttribute("data-i"), 10)].until });
      });
      menu.querySelector("#snooze-date").addEventListener("change", function () {
        if (!this.value) return;
        done({ until: NM.atInZone(this.value, 8, 30) });
      });
      document.addEventListener("mousedown", away, true);
      document.addEventListener("keydown", keys, true);
      menu.querySelector("button.menu-item").focus();
    });
  };

  /* --- date picker: type "next thu" or pick from the calendar ------------------------------ */
  var LONG_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  var ymd = NM.ymd = function (d) { return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); };
  var fromYmd = NM.fromYmd = function (s) { var p = s.split("-"); return new Date(+p[0], +p[1] - 1, +p[2]); };
  /* opts: {value: "YYYY-MM-DD" | "", writesTo: a provider title | ""}; resolves {date} | {clear: true} | null. */
  NM.pickDate = function (anchor, opts) {
    opts = opts || {};
    return new Promise(function (resolve) {
      var old = document.getElementById("date-menu");
      if (old) old.remove();
      var selected = opts.value || "";
      var view = fromYmd(selected || NM.todayKey());
      view = new Date(view.getFullYear(), view.getMonth(), 1);
      var typed = null, timer = null, seq = 0;
      var box = document.createElement("div");
      box.id = "date-menu"; box.className = "menu date-menu"; box.setAttribute("role", "dialog"); box.setAttribute("aria-label", "Due date");
      document.body.appendChild(box);
      function place() {
        var r = anchor.getBoundingClientRect();
        box.style.top = Math.max(8, Math.min(window.innerHeight - box.offsetHeight - 8, r.bottom + 6)) + "px";
        box.style.left = Math.max(8, Math.min(window.innerWidth - box.offsetWidth - 8, r.left)) + "px";
      }
      function done(v) { document.removeEventListener("mousedown", away, true); document.removeEventListener("keydown", keys, true); box.remove(); if (anchor.focus) anchor.focus(); resolve(v); }
      function away(e) { if (!box.contains(e.target)) done(null); }
      function keys(e) { if (e.key === "Escape") { e.preventDefault(); done(null); } }
      function calendar() {
        var first = new Date(view.getFullYear(), view.getMonth(), 1);
        var start = new Date(first); start.setDate(1 - ((first.getDay() + 6) % 7));
        var today = NM.todayKey(), cells = "";
        ["M", "T", "W", "T", "F", "S", "S"].forEach(function (d) { cells += '<span class="dp-dow" aria-hidden="true">' + d + "</span>"; });
        for (var i = 0; i < 42; i++) {
          var d = new Date(start); d.setDate(start.getDate() + i);
          var key = ymd(d), out = d.getMonth() !== view.getMonth();
          cells += '<button type="button" class="dp-day' + (out ? " out" : "") + (key === today ? " today" : "") + '" data-day="' + key + '" aria-pressed="' + (key === selected) + '" aria-label="' + d.getDate() + " " + LONG_MONTHS[d.getMonth()] + '">' + d.getDate() + "</button>";
        }
        return '<div class="dp-head"><b>' + LONG_MONTHS[view.getMonth()] + " " + view.getFullYear() + '</b><span><button type="button" class="btn quiet" data-dp-step="-1" aria-label="Previous month">\u2039</button><button type="button" class="btn quiet" data-dp-step="1" aria-label="Next month">\u203a</button></span></div><div class="dp-grid">' + cells + "</div>";
      }
      function paint(keepInput) {
        var val = keepInput ? box.querySelector("#dp-text").value : "";
        box.innerHTML = '<input class="field" id="dp-text" placeholder="Type a date, e.g. next thu" aria-label="Type a date" autocomplete="off"><div class="dp-preview meta" id="dp-preview" role="status"></div>' + calendar() +
          '<div class="dp-foot"><button type="button" class="btn quiet" data-dp-clear>No date</button><span class="meta">' + (opts.writesTo ? "Writes to " + NM.esc(opts.writesTo) : "") + "</span></div>";
        var input = box.querySelector("#dp-text");
        input.value = val;
        input.addEventListener("input", function () {
          clearTimeout(timer);
          var mine = ++seq, text = input.value;
          timer = setTimeout(function () {
            if (!text.trim()) { typed = null; box.querySelector("#dp-preview").textContent = ""; return; }
            NM.server.dates.parse(text).then(function (r) {
              if (mine !== seq) return;
              typed = r.ok ? r : null;
              box.querySelector("#dp-preview").innerHTML = r.ok ? NM.esc(NM.day(r.iso)) + ' <span class="meta">in ' + r.days_from_today + (r.days_from_today === 1 ? " day" : " days") + "</span>" : '<span class="due-over">' + NM.esc(r.reason) + "</span>";
            });
          }, 200);
        });
        input.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); if (typed) done({ date: typed.date }); } });
        place();
      }
      box.addEventListener("click", function (e) {
        var day = e.target.closest("[data-day]");
        if (day) { done({ date: day.getAttribute("data-day") }); return; }
        var step = e.target.closest("[data-dp-step]");
        if (step) { view = new Date(view.getFullYear(), view.getMonth() + parseInt(step.getAttribute("data-dp-step"), 10), 1); paint(true); return; }
        if (e.target.closest("[data-dp-clear]")) done({ clear: true });
      });
      document.addEventListener("mousedown", away, true);
      document.addEventListener("keydown", keys, true);
      paint(false);
      box.querySelector("#dp-text").focus();
    });
  };
})();
