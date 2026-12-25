/* Upcoming: agenda / week / month over the due-dated tasks, one fetch per range, no page reloads. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  var WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  // Days are the server's (nav/counts.timezone), like Today: a Date here only carries a calendar day.
  // The view is the address's, else the last one chosen in this browser, else the agenda.
  var MODES = ["agenda", "week", "month"], MODE_KEY = "nm-upcoming-view";
  function firstMode() {
    var asked = new URLSearchParams(location.search).get("view"), kept = null;
    try { kept = localStorage.getItem(MODE_KEY); } catch (_) { /* storage is off: the agenda */ }
    return [asked, kept, "agenda"].filter(function (m) { return MODES.indexOf(m) !== -1; })[0];
  }
  function setMode(mode) {
    state.mode = mode;
    try { localStorage.setItem(MODE_KEY, mode); } catch (_) { /* kept in the address only */ }
    showInAddress();
  }
  function showInAddress() { history.replaceState(history.state, "", location.pathname + "?" + new URLSearchParams({ view: state.mode })); }
  var state = { mode: firstMode(), anchor: null, tasks: [], overdue: 0, oldest: null, undated: 0 }, zone = "UTC";
  showInAddress(); // a remembered view too, so a copied link opens what you see

  function startOfDay(d) { var x = new Date(d); x.setHours(0, 0, 0, 0); return x; }
  function addDays(d, n) { var x = new Date(d); x.setDate(x.getDate() + n); return startOfDay(x); }
  function today() { return NM.fromYmd(NM.ymdIn(zone, new Date())); }
  function dueKey(i) { return NM.ymdIn(zone, new Date(i.due_at)); }
  /* Midnight (or another time) of a day, without an offset: the server reads it in its own zone. */
  function serverTime(d, hhmm) { return NM.ymd(d) + "T" + hhmm + ":00"; }
  function mondayOf(d) { return addDays(d, -((d.getDay() + 6) % 7)); }

  function range() {
    if (state.mode === "week") { var w = mondayOf(state.anchor); return [w, addDays(w, 7)]; }
    if (state.mode === "month") {
      var first = new Date(state.anchor.getFullYear(), state.anchor.getMonth(), 1);
      var gridStart = mondayOf(first);
      var weeks = Math.ceil(((first.getDay() + 6) % 7 + new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate()) / 7);
      return [gridStart, addDays(gridStart, 7 * weeks)];
    }
    var t = today();
    return [t, addDays(t, 60)];
  }

  var pager = null, pagerRange = "";
  NM.wireLoadMore({ more: function () { return pager.more(); } }, function () { state.tasks = pager.items; return withStatuses(state.tasks); });
  function withStatuses(list) {
    var known = NM.statusesNow(list.map(function (i) { return i.id; }));
    if (known) {
      list.forEach(function (i) { i.status = known[i.id].status; i.days_overdue = known[i.id].days_overdue; });
      render();
      return Promise.resolve();
    }
    render();
    return NM.statuses(list.map(function (i) { return i.id; })).then(function (infos) {
      list.forEach(function (i) { if (infos[i.id]) { i.status = infos[i.id].status; i.days_overdue = infos[i.id].days_overdue; } });
      render();
    });
  }
  function fetchAll() {
    return NM.serverZone().then(function (z) { zone = z; if (!state.anchor) state.anchor = today(); return fetchRange(); });
  }
  function fetchRange() {
    var r = range();
    var rangeQuery = "is_task=true&done=false&has_due=true&due_after=" + encodeURIComponent(serverTime(r[0], "00:00")) + "&due_before=" + encodeURIComponent(serverTime(r[1], "00:00")) + "&order_by=due&order=asc&compact=true&with_status=true";
    if (rangeQuery !== pagerRange) { pager = NM.findItemsPager(rangeQuery, 500); pagerRange = rangeQuery; }
    return Promise.all([
      pager.load(),
      // One row is enough for the overdue line: the oldest, and how many there are.
      NM.server.queries.findItems("is_task=true&done=false&has_due=true&due_before=" + encodeURIComponent(serverTime(today(), "00:00")) + "&limit=1&order_by=due&order=asc&compact=true&with_status=true&with_total=true"),
      NM.server.queries.findItems("is_task=true&done=false&has_due=false&limit=1&compact=true&with_total=true"),
    ]).then(function (res) {
      state.tasks = res[0].items;
      state.overdue = res[1].total; state.oldest = res[1].items[0] || null;
      state.undated = res[2].total;
      NM.seedStatuses(res[1].statuses);
      return state.tasks.concat(state.oldest ? [state.oldest] : []);
    });
  }

  function movable(i) { return NM.can(i, "due"); }
  function chip(i) {
    var drag = movable(i) ? ' draggable="true"' : "";
    var tip = movable(i) ? NM.plainTitle(i.title) : NM.plainTitle(i.title) + " (synced: change its date at the source)";
    var tone = i.status === "waiting" ? " wait" : i.status === "overdue" ? " over" : "";
    var said = i.status === "waiting" ? "Waiting: " : i.status === "overdue" ? "Overdue: " : "";
    return '<a class="cal-chip' + tone + (movable(i) ? "" : " locked") + '" href="/item/' + encodeURIComponent(i.id) + '" data-id="' + NM.esc(i.id) + '"' + drag + ' title="' + NM.esc(tip) + '">' + (said ? '<b class="sr-only">' + said + "</b>" : "") + "<span>" + NM.title(i.title) + "</span></a>";
  }

  /* ``day`` null clears the due date (the date picker's No date). */
  function reschedule(id, day) {
    var was = taskOf(id);
    var before = was && was.due_at ? was.due_at : null;
    var due = day ? NM.dueOnDay(NM.ymd(day), before) : null;
    return NM.server.items.edit(id, { due: due }).then(function () {
      NM.toast((due ? "Moved to " + NM.day(due) : "Due date cleared") + (was ? ": " + NM.plainTitle(was.title) : ""), function () {
        NM.server.items.edit(id, { due: before || null }).then(load).catch(function (e) { NM.toast(e.message); return load(); });
      });
      return load();
    }).catch(function (e) {
      NM.reportError(e, function () { reschedule(id, day); });
      return load().then(function () { springBack(document.querySelector('.cal-chip[data-id="' + id + '"]')); });
    });
  }

  function taskOf(id) { return state.tasks.filter(function (t) { return t.id === id; })[0]; }

  function rows() { return Array.prototype.slice.call(document.querySelectorAll("#cal .cal-agenda .row")); }
  // When a row leaves, the next one takes the keyboard's place.
  var place = NM.keepPlace($("cal"), rows);

  function run(kind, id, untick) {
    var was = taskOf(id);
    NM.itemActions.run(kind, [id]).then(function (res) {
      if (!res.ok.length && untick) untick();
      NM.itemActions.report(res, load, { title: was ? was.title : "", retry: function () { run(kind, id); } });
      load(); NM.refreshNav();
    });
  }
  function snooze(id, until) {
    var was = taskOf(id);
    NM.itemActions.snooze([id], until).then(function (res) {
      NM.itemActions.reportSnooze(res, until, load, false, function () { snooze(id, until); }, was ? was.title : "");
      load(); NM.refreshNav();
    });
  }

  function byDay() {
    var m = {};
    state.tasks.forEach(function (i) { var k = dueKey(i); (m[k] = m[k] || []).push(i); });
    return m;
  }

  function grid() {
    var r = range(), days = byDay(), now = NM.ymd(today()), n = Math.round((r[1] - r[0]) / 86400000), out = "";
    // Not an ARIA grid (that promises arrow keys between cells): each day is a labelled group of links, Tab walks them.
    WEEKDAYS.forEach(function (d) { out += '<div class="cal-head" aria-hidden="true">' + d + "</div>"; });
    for (var i = 0; i < n; i++) {
      var d = addDays(r[0], i), key = NM.ymd(d), inMonth = state.mode === "week" || d.getMonth() === state.anchor.getMonth();
      var items = days[key] || [], all = state.mode === "week" || state.openDay === key || items.length <= 3;
      var label = NM.day(key + "T12:00:00") + (items.length ? ", " + items.length + (items.length === 1 ? " task" : " tasks") : "");
      // In a month a day shows three tasks; "+N more" shows the rest in place, and "Show less" folds them again.
      var more = state.mode !== "month" || items.length <= 3 ? ""
        : '<button type="button" class="btn quiet cal-more" data-cal-more="' + key + '" aria-expanded="' + all + '">' + (all ? "Show less" : "+" + (items.length - 3) + " more") + "</button>";
      out += '<div class="cal-cell' + (inMonth ? "" : " out") + (key < now ? " past" : "") + '" role="group" aria-label="' + NM.esc(label) + '" data-day="' + d.getFullYear() + "-" + (d.getMonth() + 1) + "-" + d.getDate() + '"><span class="cal-num' + (key === now ? " today" : "") + '" aria-hidden="true">' + d.getDate() + "</span>" + (all ? items : items.slice(0, 3)).map(chip).join("") + more + "</div>";
    }
    return '<div class="cal-grid is-' + state.mode + '" aria-label="Due dates">' + out + "</div>";
  }

  function agenda() {
    // The same words as Android's Upcoming, with the one next step.
    if (!state.tasks.length) return '<div class="panel"><div class="empty"><b class="empty-title">Nothing scheduled</b><p class="meta">Tasks with a due date show here, day by day.</p><button type="button" class="btn" data-new-item="task">Add a task</button></div></div>';
    var days = byDay();
    return '<section class="panel u-clip cal-agenda" aria-label="Agenda">' + Object.keys(days).sort().map(function (key) {
      return '<div class="ag-day" data-key="' + key + '"><h2 class="ag-date">' + dayName(key) + '</h2><div class="ag-rows">' + days[key].map(row).join("") + "</div></div>";
    }).join("") + "</section>";
  }
  /* "Today", "Tomorrow" or the weekday, over the date. */
  function dayName(key) {
    var d = NM.fromYmd(key), now = NM.ymd(today()), date = d.getDate() + " " + MONTHS[d.getMonth()].slice(0, 3);
    var near = key === now ? "Today" : key === NM.addDays(now, 1) ? "Tomorrow" : "";
    var weekday = new Date(key + "T12:00:00").toLocaleDateString("en-GB", { weekday: "long" });
    return (near || weekday) + "<small>" + (near ? weekday.slice(0, 3) + " " : "") + date + "</small>";
  }

  /* An agenda row: Complete in front and the menu at the end, as on Today. The day is beside the rows, so a row does
     not repeat it. A task whose date is set at its source has no date choices. */
  function row(i) {
    var id = NM.esc(i.id), name = NM.title(i.title), waiting = i.status === "waiting";
    var acts = (movable(i) ? ["tomorrow", "date"] : []).concat("snooze", NM.can(i, "archive") ? ["archive"] : []);
    var facts = [waiting ? '<span class="due-wait">waiting</span>' : "", NM.refTag(i.ref), NM.srcTag(i.source, i.external_url)].filter(Boolean).join(" · ");
    return '<div class="row" data-key="' + id + '"><button type="button" class="status-btn" data-act="done" data-id="' + id + '" aria-label="Complete: ' + name + '">' + NM.completeGlyph(waiting ? "waiting" : "open") + "</button>" +
      '<div class="grow t-main"><a class="title" href="/item/' + encodeURIComponent(i.id) + '">' + NM.title(i.title, "(untitled)") + '</a><div class="meta">' + facts + "</div></div>" +
      "<span hidden>" + acts.map(function (a) { return '<button type="button" data-' + a + ' data-act="' + a + '" data-id="' + id + '"></button>'; }).join("") + "</span>" +
      '<button type="button" class="btn quiet row-more" data-menu aria-haspopup="menu" aria-label="Actions for ' + name + '">' + NM.MORE_ICON + "</button></div>";
  }

  var KEYS = {
    agenda: '<kbd>J</kbd> <kbd>K</kbd> move · <kbd>X</kbd> complete · <kbd>Enter</kbd> open',
    grid: "Drag a task to another day, or press <kbd>D</kbd> on it",
  };

  /* Overdue tasks are Today's work: one line here says how many and leads there. */
  function overdueLine() {
    if (!state.overdue) return "";
    var days = state.oldest && state.oldest.days_overdue;
    return '<div class="panel hold-line od-line"><div class="od-text"><b class="due-over">' + state.overdue + " overdue</b>" +
      (days && state.overdue > 1 ? '<span class="phone-hide">, the oldest by ' + days + (days === 1 ? " day" : " days") + "</span>" : "") + '</div><a class="btn quiet" href="/today">Sort out on Today</a></div>';
  }

  function title() {
    if (state.mode === "month") return MONTHS[state.anchor.getMonth()] + " " + state.anchor.getFullYear();
    if (state.mode === "week") { var w = mondayOf(state.anchor); return w.getDate() + " " + MONTHS[w.getMonth()].slice(0, 3) + " – " + addDays(w, 6).getDate() + " " + MONTHS[addDays(w, 6).getMonth()].slice(0, 3); }
    return "Next 60 days";
  }

  function render() {
    var dated = state.tasks.length;
    $("sub").textContent = [dated ? dated + (pager && pager.next ? "+" : "") + (dated === 1 ? " task" : " tasks") + (state.mode === "agenda" ? " in the next 60 days" : "") : "",
      state.undated ? state.undated + (state.undated === 1 ? " has no due date" : " have no due date") : ""].filter(Boolean).join(" · ");
    $("cal-title").textContent = title();
    NM.announce(title() + ". " + $("sub").textContent);
    document.querySelectorAll("[data-cal-mode]").forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-cal-mode") === state.mode ? "true" : "false"); });
    $("cal-nav").hidden = state.mode === "agenda";
    $("cal").innerHTML = overdueLine() + (state.mode === "agenda" ? agenda() : grid()) + (pager ? pager.footer() : "") +
      (state.tasks.length ? '<p class="meta key-legend">' + KEYS[state.mode === "agenda" ? "agenda" : "grid"] + "</p>" : "");
    place.settle();
  }

  function step(n) {
    if (state.mode === "week") state.anchor = addDays(state.anchor, 7 * n);
    else state.anchor = new Date(state.anchor.getFullYear(), state.anchor.getMonth() + n, 1);
    load();
  }

  document.addEventListener("click", function (e) {
    var menu = e.target.closest("#cal [data-menu]");
    if (menu) {
      NM.rowMenu(menu, "Task actions", [["tomorrow", "Tomorrow"], ["date", "Pick a date…"], ["snooze", "Snooze…"], ["archive", "Archive"]].filter(function (a) { return menu.parentNode.querySelector("[data-" + a[0] + "]"); }));
      return;
    }
    var b = e.target.closest("#cal [data-act]");
    if (b) {
      var at = b.closest(".row"), id = b.getAttribute("data-id"), kind = b.getAttribute("data-act"), anchor = at.querySelector("[data-menu]");
      place.mark(at);
      if (kind === "tomorrow") reschedule(id, addDays(today(), 1));
      else if (kind === "date") NM.pickDate(anchor, { value: dueKey(taskOf(id)) }).then(function (c) { if (c) reschedule(id, c.clear ? null : NM.fromYmd(c.date)); });
      else if (kind === "snooze") NM.pickSnooze(anchor).then(function (c) { if (c) snooze(id, c.until); });
      else {
        var untick = kind === "done" ? NM.itemActions.tick(b) : null;
        if (kind !== "done" || untick) run(kind, id, untick);
      }
      return;
    }
    var more = e.target.closest("[data-cal-more]");
    if (more) {
      var day = more.getAttribute("data-cal-more"), opening = state.openDay !== day;
      state.openDay = opening ? day : null;
      render();
      // Opening lands on the first task that was hidden; folding returns to the button.
      var cell = document.querySelector('[data-cal-more="' + day + '"]').closest(".cal-cell");
      var target = opening ? cell.querySelectorAll(".cal-chip")[3] : cell.querySelector("[data-cal-more]");
      if (target) target.focus();
      return;
    }
    var m = e.target.closest("[data-cal-mode]");
    if (m) { setMode(m.getAttribute("data-cal-mode")); state.anchor = today(); load(); return; }
    var s = e.target.closest("[data-cal-step]");
    if (s) { step(parseInt(s.getAttribute("data-cal-step"), 10)); return; }
    if (e.target.closest("[data-cal-today]")) { state.anchor = today(); load(); }
  });

  var dragging = null;
  function dayOf(cell) { var p = cell.getAttribute("data-day").split("-"); return new Date(+p[0], +p[1] - 1, +p[2]); }
  function springBack(chip) {
    if (!chip) return;
    chip.classList.remove("spring");
    void chip.offsetWidth;
    chip.classList.add("spring");
  }
  document.addEventListener("dragstart", function (e) {
    var locked = e.target.closest && e.target.closest(".cal-chip.locked");
    if (locked) {
      e.preventDefault();
      springBack(locked);
      NM.toast("Synced tasks change date at their source");
      return;
    }
    var c = e.target.closest && e.target.closest(".cal-chip[draggable=true]");
    if (!c) return;
    dragging = c.getAttribute("data-id");
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", dragging);
  });
  document.addEventListener("dragend", function () { dragging = null; document.querySelectorAll(".cal-cell.over").forEach(function (c) { c.classList.remove("over"); }); });
  document.addEventListener("dragover", function (e) {
    var cell = e.target.closest && e.target.closest(".cal-cell");
    if (!cell || !dragging) return;
    e.preventDefault();
    document.querySelectorAll(".cal-cell.over").forEach(function (c) { if (c !== cell) c.classList.remove("over"); });
    cell.classList.add("over");
  });
  document.addEventListener("drop", function (e) {
    var cell = e.target.closest && e.target.closest(".cal-cell");
    if (!cell || !dragging) return;
    e.preventDefault();
    var id = dragging;
    dragging = null;
    reschedule(id, dayOf(cell));
  });
  document.addEventListener("keydown", function (e) {
    var c = document.activeElement;
    if (e.key.toLowerCase() !== "d" || e.metaKey || e.ctrlKey || e.altKey || !c || !c.classList || !c.classList.contains("cal-chip")) return;
    if (c.getAttribute("draggable") !== "true") { NM.toast("Synced tasks change date at their source"); return; }
    e.preventDefault();
    // The same picker as the agenda's menu: typed words ("next thu") or the calendar.
    var task = taskOf(c.getAttribute("data-id"));
    NM.pickDate(c, { value: task && task.due_at ? NM.dayKey(new Date(task.due_at)) : "" }).then(function (p) {
      if (p) reschedule(c.getAttribute("data-id"), p.clear ? null : NM.fromYmd(p.date));
    });
  });

  // J and K walk the agenda's rows (Enter opens, X completes), as on every list.
  NM.listKeys(rows);

  var refresh = NM.page({ host: function () { return $("cal"); }, load: fetchAll, render: withStatuses });
  var load = refresh.load;
  load();
})();
