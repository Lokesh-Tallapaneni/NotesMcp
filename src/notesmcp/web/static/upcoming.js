/* Upcoming: week / month / agenda over the due-dated tasks, one fetch per range, no page reloads. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  var WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  // Days are the server's (nav/counts.timezone), like Today: a Date here only carries a calendar day.
  // A month grid is unreadable at phone width (about 50 px a day), so phones open on the list.
  var PHONE = NM.below("rail").matches;
  var state = { mode: PHONE ? "agenda" : "month", anchor: null, tasks: [], overdue: [], undated: 0 }, zone = "UTC";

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
      return [gridStart, addDays(gridStart, 42)];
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
    var q = "&limit=500&order_by=due&order=asc&compact=true&with_status=true";
    var rangeQuery = "is_task=true&done=false&has_due=true&due_after=" + encodeURIComponent(serverTime(r[0], "00:00")) + "&due_before=" + encodeURIComponent(serverTime(r[1], "00:00")) + "&order_by=due&order=asc&compact=true&with_status=true";
    if (rangeQuery !== pagerRange) { pager = NM.findItemsPager(rangeQuery, 500); pagerRange = rangeQuery; }
    // "Next 14 days" is always counted from today: reuse the loaded range when it covers them, else ask for them.
    var soon = addDays(today(), 14), covered = r[0] <= today() && r[1] >= soon;
    return Promise.all([
      pager.load(),
      NM.server.queries.findItems("is_task=true&done=false&has_due=true&due_before=" + encodeURIComponent(serverTime(today(), "00:00")) + q),
      NM.server.queries.findItems("is_task=true&done=false&has_due=false&limit=1&compact=true&with_total=true"),
      covered ? Promise.resolve(null) : NM.server.queries.findItems("is_task=true&done=false&has_due=true&due_after=" + encodeURIComponent(serverTime(today(), "00:00")) + "&due_before=" + encodeURIComponent(serverTime(soon, "00:00")) + "&limit=100&order_by=due&order=asc&compact=true&with_status=true"),
    ]).then(function (res) {
      state.tasks = res[0].items; state.overdue = res[1].items; state.overdueMore = !!res[1].next_cursor;
      state.undated = res[2].total;
      state.upNext = res[3] ? res[3].items : null;
      NM.seedStatuses(res[1].statuses);
      if (res[3]) NM.seedStatuses(res[3].statuses);
      return res[0].items.concat(res[1].items, state.upNext || []);
    });
  }

  function movable(i) { return NM.can(i, "due"); }
  function chip(i) {
    var drag = movable(i) ? ' draggable="true"' : "";
    var tip = movable(i) ? NM.plainTitle(i.title) : NM.plainTitle(i.title) + " (synced: change its date at the source)";
    var tone = i.status === "waiting" ? " wait" : i.status === "overdue" ? " over" : "";
    return '<a class="cal-chip' + tone + (movable(i) ? "" : " locked") + '" href="/item/' + encodeURIComponent(i.id) + '" data-id="' + NM.esc(i.id) + '"' + drag + ' title="' + NM.esc(tip) + '">' + NM.status(i.status || "open") + "<span>" + NM.title(i.title) + "</span></a>";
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

  function taskOf(id) { return state.tasks.concat(state.overdue).filter(function (t) { return t.id === id; })[0]; }

  // Complete from an agenda row: the circle ticks at once and the toast offers Undo, the flow Today and a project use.
  function complete(id, b) {
    var untick = NM.itemActions.tick(b);
    if (!untick) return;
    var was = taskOf(id);
    NM.itemActions.run("done", [id], b).then(function (res) {
      if (!res.ok.length) untick();
      NM.itemActions.report(res, load, { title: was ? was.title : "", retry: function () { complete(id, b); } });
      load(); NM.refreshNav();
    });
  }

  function byDay() {
    var m = {};
    state.tasks.forEach(function (i) { var k = dueKey(i); (m[k] = m[k] || []).push(i); });
    return m;
  }

  function grid() {
    var r = range(), days = byDay(), now = NM.ymd(today()), n = state.mode === "week" ? 7 : 42, out = "";
    // Not an ARIA grid (that promises arrow keys between cells): each day is a labelled group of links, Tab walks them.
    WEEKDAYS.forEach(function (d) { out += '<div class="cal-head" aria-hidden="true">' + d + "</div>"; });
    for (var i = 0; i < n; i++) {
      var d = addDays(r[0], i), key = NM.ymd(d), inMonth = state.mode === "week" || d.getMonth() === state.anchor.getMonth();
      var items = days[key] || [], all = state.mode === "week" || state.openDay === key || items.length <= 3;
      var label = NM.day(key + "T12:00:00") + (items.length ? ", " + items.length + (items.length === 1 ? " task" : " tasks") : "");
      // In a month a day shows three tasks; "+N more" shows the rest in place, and "Show less" folds them again.
      var more = state.mode !== "month" || items.length <= 3 ? ""
        : '<button type="button" class="btn quiet cal-more" data-cal-more="' + key + '" aria-expanded="' + all + '">' + (all ? "Show less" : "+" + (items.length - 3) + " more") + "</button>";
      out += '<div class="cal-cell' + (inMonth ? "" : " out") + '" role="group" aria-label="' + NM.esc(label) + '" data-day="' + d.getFullYear() + "-" + (d.getMonth() + 1) + "-" + d.getDate() + '"><span class="cal-num' + (key === now ? " today" : "") + '" aria-hidden="true">' + d.getDate() + "</span>" + (all ? items : items.slice(0, 3)).map(chip).join("") + more + "</div>";
    }
    return '<div class="cal-grid" aria-label="Due dates">' + out + "</div>";
  }

  function agenda() {
    // The same words as Android's Upcoming, with the one next step.
    if (!state.tasks.length) return '<div class="panel"><div class="empty"><b class="empty-title">Nothing scheduled</b><p class="meta">Tasks with a due date show here, day by day.</p><button type="button" class="btn" data-new-item="task">Add a task</button></div></div>';
    var groups = {}, order = [];
    state.tasks.forEach(function (i) { var k = NM.day(dueKey(i) + "T12:00:00"); if (!groups[k]) { groups[k] = []; order.push(k); } groups[k].push(i); });
    return '<section class="panel u-clip cal-agenda">' + order.map(function (k) { return '<div class="group-head"><span>' + NM.esc(k) + '</span><span class="muted">' + groups[k].length + "</span></div>" + groups[k].map(row).join(""); }).join("") + "</section>";
  }

  /* An agenda row: Complete in front, as on Today and a project; Reschedule for a task whose date can move here.
     The day is the group's heading, so the row does not repeat it and the title keeps the room. */
  function row(i) {
    var id = NM.esc(i.id), name = NM.esc(NM.plainTitle(i.title));
    var tick = '<button type="button" class="status-btn" data-act="done" data-id="' + id + '" aria-label="Complete: ' + name + '">' + NM.completeGlyph(i.status === "waiting" ? "waiting" : "open") + "</button>";
    var move = movable(i) ? '<span class="row-actions"><button type="button" class="btn quiet" data-resched="' + id + '" aria-label="Reschedule: ' + name + '">Reschedule</button></span>' : "";
    return '<div class="row s-3877ff1">' + tick + '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(i.id) + '">' + NM.title(i.title) + '</a><div class="meta">' + [NM.refTag(i.ref), NM.srcTag(i.source)].filter(Boolean).join(" · ") + "</div></div>" + move + "</div>";
  }

  // The side panel is narrow: the due day goes under the title, which may take two lines.
  function sideRow(i) {
    var due = NM.esc(NM.day(dueKey(i) + "T12:00:00"));
    return '<div class="row s-3877ff1">' + NM.status(i.status === "waiting" ? "waiting" : "open") + '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(i.id) + '" title="' + NM.esc(NM.plainTitle(i.title)) + '">' + NM.title(i.title) + '</a><div class="meta">' + [due, NM.refTag(i.ref), NM.srcTag(i.source)].filter(Boolean).join(" · ") + "</div></div></div>";
  }

  // How to move a task: at the foot of the side list, or under the calendar when there is no side list.
  var MOVE_HINT = '<p class="meta u-mt-12 drag-hint">Drag onto a day or press <kbd>D</kbd>. Synced tasks move at their source; read-only ones cannot</p>';

  // Agenda already lists these days, so the side list is drawn only beside the calendar grids.
  function nextDays() {
    if (state.mode === "agenda") return "";
    var from = NM.ymd(today()), end = NM.ymd(addDays(today(), 14));
    var list = (state.upNext || state.tasks).filter(function (i) { var k = dueKey(i); return k >= from && k < end; });
    if (!list.length) return "";
    return '<aside class="panel s-c572271 cal-side"><div class="section-head"><h2 class="h2">Next 14 days</h2><span class="meta">' + list.length + (list.length === 1 ? " task" : " tasks") + "</span></div>" +
      list.map(sideRow).join("") + MOVE_HINT + "</aside>";
  }

  function banner() {
    // On a phone the banner gives way to a slim chip beside the view switch that opens the overdue list.
    var chip = $("od-chip");
    chip.hidden = !state.overdue.length;
    chip.innerHTML = "<span>" + state.overdue.length + (state.overdueMore ? "+" : "") + " overdue</span>";
    if (!state.overdue.length) return "";
    return '<div class="agent-note s-92494c8 od-banner" role="status"><b class="s-dd8612f">Overdue · ' + state.overdue.length + (state.overdueMore ? "+" : "") + "</b> <span class=\"od-chips\">" + state.overdue.slice(0, 3).map(function (i) { return '<a class="chip s-4ec2269" href="/item/' + encodeURIComponent(i.id) + '">' + NM.title(i.title) + "</a>"; }).join(" ") + (state.overdue.length > 3 ? " and " + (state.overdue.length - 3) + (state.overdueMore ? "+" : "") + " more" : "") + "</span></div>";
  }

  function title() {
    if (state.mode === "month") return MONTHS[state.anchor.getMonth()] + " " + state.anchor.getFullYear();
    if (state.mode === "week") { var w = mondayOf(state.anchor); return w.getDate() + " " + MONTHS[w.getMonth()].slice(0, 3) + " – " + addDays(w, 6).getDate() + " " + MONTHS[addDays(w, 6).getMonth()].slice(0, 3); }
    return "Next 60 days";
  }

  function render() {
    var dated = state.tasks.length, undated = state.undated ? state.undated + (dated ? " more have none" : state.undated === 1 ? " task has no due date" : " tasks have no due date") : "";
    $("sub").textContent = (dated ? dated + (pager && pager.next ? "+" : "") + (dated === 1 ? " task" : " tasks") + " with due dates in this view" : "") + (dated && undated ? " · " : "") + undated;
    $("cal-title").textContent = title();
    NM.announce(title() + ". " + $("sub").textContent);
    document.querySelectorAll("[data-cal-mode]").forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-cal-mode") === state.mode ? "true" : "false"); });
    $("cal-nav").hidden = state.mode === "agenda";
    var side = nextDays();
    $("cal").innerHTML = banner() + '<div class="cal-layout' + (side ? "" : " solo") + '">' + (state.mode === "agenda" ? agenda() : grid()) + side + "</div>" + (!side && state.tasks.length ? MOVE_HINT : "") + (pager ? pager.footer() : "");
  }

  function step(n) {
    if (state.mode === "week") state.anchor = addDays(state.anchor, 7 * n);
    else state.anchor = new Date(state.anchor.getFullYear(), state.anchor.getMonth() + n, 1);
    load();
  }

  document.addEventListener("click", function (e) {
    var done = e.target.closest('#cal [data-act="done"]');
    if (done) { complete(done.getAttribute("data-id"), done); return; }
    var resched = e.target.closest("[data-resched]");
    if (resched) {
      var task = taskOf(resched.getAttribute("data-resched"));
      if (!task) return;
      NM.pickDate(resched, { value: dueKey(task) }).then(function (c) {
        if (c) reschedule(task.id, c.clear ? null : NM.fromYmd(c.date));
      });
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
    if (m) { state.mode = m.getAttribute("data-cal-mode"); state.anchor = today(); load(); return; }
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
    // The same picker as the agenda's Reschedule: typed words ("next thu") or the calendar.
    var task = taskOf(c.getAttribute("data-id"));
    NM.pickDate(c, { value: task && task.due_at ? NM.dayKey(new Date(task.due_at)) : "" }).then(function (p) {
      if (p) reschedule(c.getAttribute("data-id"), p.clear ? null : NM.fromYmd(p.date));
    });
  });

  // J and K walk the agenda's rows (Enter opens, X completes), as on every list.
  NM.listKeys(function () { return Array.prototype.slice.call(document.querySelectorAll("#cal .cal-agenda .row")); });

  var refresh = NM.page({ host: function () { return $("cal"); }, load: fetchAll, render: withStatuses });
  var load = refresh.load;
  load();
})();
