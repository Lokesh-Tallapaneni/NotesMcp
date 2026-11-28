/* Upcoming: week / month / agenda over the due-dated tasks, one fetch per range, no page reloads. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  var WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  // Days are the server's (nav/counts.timezone), like Today: a Date here only carries a calendar day.
  var state = { mode: "month", anchor: null, tasks: [], overdue: [], undated: 0 }, zone = "UTC";

  function startOfDay(d) { var x = new Date(d); x.setHours(0, 0, 0, 0); return x; }
  function addDays(d, n) { var x = new Date(d); x.setDate(x.getDate() + n); return startOfDay(x); }
  function key(d) { return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); }
  function fromKey(k) { var p = k.split("-"); return new Date(+p[0], +p[1] - 1, +p[2]); }
  function today() { return fromKey(NM.ymdIn(zone, new Date())); }
  function dueKey(i) { return NM.ymdIn(zone, new Date(i.due_at)); }
  /* Midnight (or another time) of a day, without an offset: the server reads it in its own zone. */
  function serverTime(d, hhmm) { return key(d) + "T" + hhmm + ":00"; }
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
  function load() {
    return NM.serverZone().then(function (z) { zone = z; if (!state.anchor) state.anchor = today(); return fetchRange(); });
  }
  function fetchRange() {
    var r = range();
    var q = "&limit=500&order_by=due&order=asc&compact=true&with_status=true";
    var rangeQuery = "is_task=true&done=false&has_due=true&due_after=" + encodeURIComponent(serverTime(r[0], "00:00")) + "&due_before=" + encodeURIComponent(serverTime(r[1], "00:00")) + "&order_by=due&order=asc&compact=true&with_status=true";
    if (rangeQuery !== pagerRange) { pager = NM.findItemsPager(rangeQuery, 500); pagerRange = rangeQuery; }
    return Promise.all([
      pager.load(),
      NM.api("/api/v1/queries/find-items?is_task=true&done=false&has_due=true&due_before=" + encodeURIComponent(serverTime(today(), "00:00")) + q),
      NM.api("/api/v1/queries/find-items?is_task=true&done=false&has_due=false&limit=500&compact=true"),
    ]).then(function (res) {
      state.tasks = res[0].items; state.overdue = res[1].items; state.overdueMore = res[1].has_more;
      state.undated = res[2].items.length + (res[2].has_more ? "+" : "");
      NM.seedStatuses(res[1].statuses);
      return withStatuses(res[0].items.concat(res[1].items));
    }).catch(function (e) {
      $("cal").innerHTML = '<div class="empty due-over" role="alert">Could not load: ' + NM.esc(e.message) + ' <button class="btn" id="retry">Retry</button></div>';
      var b = $("retry"); if (b) b.addEventListener("click", load);
    });
  }

  function movable(i) { return i.source === "local"; }
  function chip(i) {
    var drag = movable(i) ? ' draggable="true"' : "";
    var tip = movable(i) ? NM.plainTitle(i.title) : NM.plainTitle(i.title) + " (synced: change its date at the source)";
    var tone = i.status === "waiting" ? " wait" : i.status === "overdue" ? " over" : "";
    return '<a class="cal-chip' + tone + (movable(i) ? "" : " locked") + '" href="/item/' + encodeURIComponent(i.id) + '" data-id="' + i.id + '"' + drag + ' title="' + NM.esc(tip) + '">' + NM.status(i.status || "open") + "<span>" + NM.title(i.title) + "</span></a>";
  }

  function reschedule(id, day) {
    var due = serverTime(day, "12:00");
    var was = state.tasks.concat(state.overdue).filter(function (t) { return t.id === id; })[0];
    var before = was && was.due_at ? was.due_at : null;
    return NM.api("/api/v1/items/" + id, { method: "PATCH", body: { due: due } }).then(function () {
      NM.toast("Moved to " + NM.day(due) + (was ? ": " + NM.plainTitle(was.title) : ""), function () {
        NM.api("/api/v1/items/" + id, { method: "PATCH", body: before ? { due: before } : { clear_due: true } }).then(load).catch(function (e) { NM.toast(e.message); return load(); });
      });
      return load();
    }).catch(function (e) {
      NM.reportError(e, function () { reschedule(id, day); });
      return load().then(function () { springBack(document.querySelector('.cal-chip[data-id="' + id + '"]')); });
    });
  }

  function byDay() {
    var m = {};
    state.tasks.forEach(function (i) { var k = dueKey(i); (m[k] = m[k] || []).push(i); });
    return m;
  }

  function grid() {
    var r = range(), days = byDay(), now = key(today()), n = state.mode === "week" ? 7 : 42, out = "";
    WEEKDAYS.forEach(function (d) { out += '<div class="cal-head">' + d + "</div>"; });
    for (var i = 0; i < n; i++) {
      var d = addDays(r[0], i), inMonth = state.mode === "week" || d.getMonth() === state.anchor.getMonth();
      var items = days[key(d)] || [];
      out += '<div class="cal-cell' + (inMonth ? "" : " out") + '" data-day="' + d.getFullYear() + "-" + (d.getMonth() + 1) + "-" + d.getDate() + '"><span class="cal-num' + (key(d) === now ? " today" : "") + '">' + d.getDate() + "</span>" + items.slice(0, 3).map(chip).join("") + (items.length > 3 ? '<span class="meta">+' + (items.length - 3) + " more</span>" : "") + "</div>";
    }
    return '<div class="cal-grid" role="grid" aria-label="Due dates">' + out + "</div>";
  }

  function agenda() {
    if (!state.tasks.length) return '<div class="panel"><div class="empty">Nothing scheduled in the next 60 days.</div></div>';
    var groups = {}, order = [];
    state.tasks.forEach(function (i) { var k = NM.day(dueKey(i) + "T12:00:00"); if (!groups[k]) { groups[k] = []; order.push(k); } groups[k].push(i); });
    return '<section class="panel" style="overflow:hidden">' + order.map(function (k) { return '<div class="group-head"><span>' + NM.esc(k) + '</span><span class="muted">' + groups[k].length + "</span></div>" + groups[k].map(row).join(""); }).join("") + "</section>";
  }

  function row(i) {
    return '<div class="row" style="padding:8px 14px">' + NM.status(i.status === "waiting" ? "waiting" : "open") + '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(i.id) + '">' + NM.title(i.title) + '</a><div class="meta">' + NM.srcTag(i.source, "") + '</div></div><span class="nums">' + NM.esc(NM.day(dueKey(i) + "T12:00:00")) + "</span></div>";
  }

  function nextDays() {
    var from = key(today()), end = key(addDays(today(), 14));
    var list = state.tasks.filter(function (i) { var k = dueKey(i); return k >= from && k < end; });
    return '<aside class="panel" style="padding:16px;align-self:start"><div class="section-head"><h2 class="h2">Next 14 days</h2><span class="meta">' + list.length + (list.length === 1 ? " task" : " tasks") + "</span></div>" +
      (list.length ? list.map(row).join("") : '<p class="muted">Nothing due.</p>') + '<p class="meta" style="margin-top:12px">Moving a synced task changes its due date at the source. Read-only sources cannot be moved.</p></aside>';
  }

  function banner() {
    if (!state.overdue.length) return "";
    return '<div class="agent-note" style="margin:0 0 16px;background:var(--signal-soft);flex-wrap:wrap;align-items:center" role="status"><b style="color:var(--signal)">Overdue · ' + state.overdue.length + (state.overdueMore ? "+" : "") + "</b> " + state.overdue.slice(0, 3).map(function (i) { return '<a class="chip" style="color:var(--ink);text-decoration:none" href="/item/' + encodeURIComponent(i.id) + '">' + NM.title(i.title) + "</a>"; }).join(" ") + (state.overdue.length > 3 ? " and " + (state.overdue.length - 3) + (state.overdueMore ? "+" : "") + " more" : "") + "</div>";
  }

  function title() {
    if (state.mode === "month") return MONTHS[state.anchor.getMonth()] + " " + state.anchor.getFullYear();
    if (state.mode === "week") { var w = mondayOf(state.anchor); return w.getDate() + " " + MONTHS[w.getMonth()].slice(0, 3) + " – " + addDays(w, 6).getDate() + " " + MONTHS[addDays(w, 6).getMonth()].slice(0, 3); }
    return "Next 60 days";
  }

  function render() {
    $("sub").textContent = state.tasks.length + (pager && pager.next ? "+" : "") + (state.tasks.length === 1 ? " task" : " tasks") + " with due dates in this view · " + state.undated + " more have none";
    $("cal-title").textContent = title();
    document.querySelectorAll("[data-cal-mode]").forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-cal-mode") === state.mode ? "true" : "false"); });
    $("cal-nav").hidden = state.mode === "agenda";
    $("cal").innerHTML = banner() + '<div class="cal-layout">' + (state.mode === "agenda" ? agenda() : grid()) + nextDays() + "</div>" + (pager ? pager.footer() : "");
  }

  function step(n) {
    if (state.mode === "week") state.anchor = addDays(state.anchor, 7 * n);
    else state.anchor = new Date(state.anchor.getFullYear(), state.anchor.getMonth() + n, 1);
    load();
  }

  document.addEventListener("click", function (e) {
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
    var input = $("date-pick");
    input.onchange = function () { if (input.value) { var p = input.value.split("-"); reschedule(c.getAttribute("data-id"), new Date(+p[0], +p[1] - 1, +p[2])); } input.value = ""; };
    if (input.showPicker) input.showPicker(); else input.focus();
  });

  load();
  var refresh = NM.live(load, 60000);
  document.addEventListener("nm:changed", refresh);
})();
