/* Today page: one fetch of the today view, rendered in place; actions re-fetch instead of reloading. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  /* One task: complete it with the circle; everything else is in its menu, on every row and always in sight. The
     menu's choices press the row's own hidden controls (NM.rowMenu). */
  function taskRow(t) {
    var id = NM.esc(t.id), name = NM.title(t.title), late = t.status === "overdue", meta = [];
    // The days late sit at the row's end; a phone has no room there, so they lead the line under the title.
    if (late) meta.push('<span class="due-over phone-only">' + NM.overdueLabel(t.days_overdue) + "</span>");
    meta.push(NM.refTag(t.ref), NM.srcTag(t.source, t.external_url));
    if (t.project_name) meta.push(NM.esc(t.project_name));
    if (t.waiting_on) meta.push('<span class="due-wait">waits on ' + t.waiting_on + "</span>");
    if (t.holds_up) meta.push("holds up " + t.holds_up);
    // No tags on Today: the due text and the project are what order the day.
    var acts = ["tomorrow", "date", "snooze", "archive"].filter(function (a) { return a !== "archive" || NM.can(t, "archive"); });
    return '<div class="row" data-key="' + id + '"><button type="button" class="status-btn" data-act="done" data-id="' + id + '" aria-label="Complete: ' + name + '">' + NM.completeGlyph(t.waiting_on ? "waiting" : "open") + "</button>" +
      '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(t.id) + '">' + NM.title(t.title, "(untitled)") + '</a><div class="meta">' + separated(meta.filter(Boolean)) + "</div></div>" +
      (late ? '<span class="due-over due-side phone-hide" title="' + NM.overdueLabel(t.days_overdue) + '">' + t.days_overdue + (t.days_overdue === 1 ? " day" : " days") + "</span>" : "") +
      "<span hidden>" + acts.map(function (a) { return '<button type="button" data-' + a + ' data-act="' + a + '" data-id="' + id + '"></button>'; }).join("") + "</span>" +
      '<button type="button" class="btn quiet row-more" data-menu aria-haspopup="menu" aria-label="Actions for ' + name + '">' + NM.MORE_ICON + "</button></div>";
  }
  // The dot after the days late goes with them: neither shows where the row's end already says it.
  function separated(bits) {
    var first = bits[0] || "", rest = bits.slice(1).join(" · ");
    if (first.indexOf("due-over phone-only") === -1) return bits.join(" · ");
    return first + (rest ? '<span class="phone-only"> · </span>' + rest : "");
  }

  function empty(msg) { return '<div class="empty">' + msg + "</div>"; }

  /* The blocks keep the height they had last time (this tab), so a populated Today does not jump while it loads. */
  /* A section that may be empty ("hold-sec" around "hold") starts shown again if it had rows last time. */
  var HEIGHT_KEY = "nm-today-heights", BLOCKS = ["act", "hold", "snz", "pin"];
  var OPTIONAL = { hold: 1, snz: 1, pin: 1 };
  function reserveHeights() {
    try {
      var saved = JSON.parse(sessionStorage.getItem(HEIGHT_KEY) || "{}");
      BLOCKS.forEach(function (id) {
        if (!saved[id]) return;
        $(id).style.minHeight = saved[id] + "px";
        if (OPTIONAL[id]) $(id + "-sec").hidden = false;
      });
    } catch (_) { /* no storage: the template's own minimum heights apply */ }
  }
  function rememberHeights() {
    var seen = {};
    BLOCKS.forEach(function (id) { seen[id] = Math.round($(id).getBoundingClientRect().height); });
    try { sessionStorage.setItem(HEIGHT_KEY, JSON.stringify(seen)); } catch (_) { /* nothing to keep it in */ }
  }
  reserveHeights();

  // Tasks captured on this visit lead their group, so a capture never lands behind a long run.
  var LATE_PAGE = 5, allLate = false, lastData = null, capturedHere = [];
  function capturedFirst(rows) {
    var mine = rows.filter(function (t) { return capturedHere.indexOf(t.id) !== -1; });
    return mine.length ? mine.concat(rows.filter(function (t) { return capturedHere.indexOf(t.id) === -1; })) : rows;
  }

  function render(d) {
    lastData = d;
    // A brand-new workspace shows one "Get started" card instead of nine empty blocks.
    var fresh = !d.act_now.length && !d.planned.length && !d.planned_evening.length && !d.rest_of_week.length && !d.by_project.length && !d.recent.length && !d.pinned_notes.length && !d.back_from_snooze.length;
    $("getstarted").hidden = !fresh;
    $("today-lists").hidden = fresh;
    // Upcoming is offered only when something is due in the next seven days, with how much.
    var soon = d.rest_of_week.length;
    $("see-upcoming").hidden = !soon;
    $("see-upcoming").textContent = soon ? soon + " due in the next 7 days" : "";
    $("eyebrow").textContent = new Date(d.date + "T12:00:00").toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" }); // day first, as every date here
    // What is due today comes first, then what is late. The server lists at most 100 overdue tasks and says how many
    // it left out; the count covers all.
    var isLate = function (t) { return t.status === "overdue"; }, hiddenOverdue = d.overdue_hidden || 0;
    var due = capturedFirst(d.act_now.filter(function (t) { return !isLate(t); })), late = capturedFirst(d.act_now.filter(isLate));
    var lateRows = allLate ? late : late.slice(0, LATE_PAGE), more = late.length - lateRows.length;
    var group = function (key, name, n, rows) { return rows.length ? '<h2 class="group-head" data-key="' + key + '">' + name + ' <span class="meta">' + n + "</span></h2>" + rows.map(taskRow).join("") : ""; };
    NM.reconcile($("act"), d.act_now.length ? group("due", "Due today", due.length, due) + group("late", "Overdue", late.length + hiddenOverdue, lateRows) +
      (more ? '<div class="load-more"><button type="button" class="btn quiet" id="act-more">Show ' + more + " more</button></div>" : hiddenOverdue ? '<div class="load-more"><a class="link" href="/tasks?tab=overdue">' + hiddenOverdue + " more overdue on Tasks</a></div>" : "")
      : empty(d.week.open ? "Nothing due. Enjoy the quiet." : "No open tasks."));

    [["planned", d.planned], ["evening", d.planned_evening]].forEach(function (g) {
      var sec = $(g[0] + "-sec"), had = !sec.hidden && !!$(g[0]).querySelector("[data-key]");
      if (g[1].length) $(g[0] + "-n").textContent = String(g[1].length);
      NM.reconcile($(g[0]), g[1].map(taskRow).join(""));
      // A section emptied by Complete hides once its last row has faded out, not under it.
      if (g[1].length) sec.hidden = false;
      else if (had) setTimeout(function () { if (!$(g[0]).querySelector("[data-key]")) sec.hidden = true; }, NM.ROW_EXIT_MS);
      else sec.hidden = true;
    });

    // A section with nothing in it is not drawn; the rest of the week lives on Upcoming.
    // The one task at the root of the longest chain, said in a line; the map draws the rest.
    var root = d.holding_up[0], held = d.holding_up.length - 1;
    $("hold-sec").hidden = held < 1;
    $("hold").innerHTML = held < 1 ? "" : NM.status("waiting") + '<span class="grow"><a class="title" href="/item/' + encodeURIComponent(root.id) + '">' + NM.title(root.title, "(untitled)") + "</a><span class=\"meta prose\">holds up " + held + (held === 1 ? " task" : " tasks") + '</span></span><a class="btn" href="/map">Open map</a>';

    $("snz-sec").hidden = !d.back_from_snooze.length;
    $("snz").innerHTML = d.back_from_snooze.map(function (t) {
      return '<div class="row">' + NM.status("open") + '<a class="title grow" href="/item/' + encodeURIComponent(t.id) + '">' + NM.title(t.title, "(untitled)") + "</a></div>";
    }).join("");

    $("pin-sec").hidden = !d.pinned_notes.length;
    $("pin").innerHTML = d.pinned_notes.map(function (n) {
      return '<div class="row"><div class="grow"><a class="title" href="/notes?note=' + encodeURIComponent(n.id) + '">' + NM.title(n.title, "(untitled)") + '</a><div class="meta">edited ' + NM.esc(NM.ago(n.updated_at)) + "</div></div></div>";
    }).join("");
    BLOCKS.forEach(function (id) { $(id).style.minHeight = ""; });
    rememberHeights();
    revealBelowAct();
    place.settle();
  }

  document.addEventListener("click", function (e) {
    if (!e.target.closest("#act-more") || !lastData) return;
    // The button names how many are left, so it shows all of them, and focus goes to the first it brought.
    allLate = true;
    render(lastData);
    var first = $("act").querySelectorAll('[data-key="late"] ~ .row')[LATE_PAGE];
    if (first) first.querySelector("a.title").focus({ preventScroll: true });
  });

  /* --- close the day: what got done, what slipped, what is set for tomorrow --- */
  var closeData = null;
  // Each list shows a screenful and links to the page that holds the rest, as Today's own list does.
  var CLOSE_ROWS = 20;
  function listOf(title, rows, empty, restHref) {
    var shown = rows.slice(0, CLOSE_ROWS), rest = rows.length - shown.length;
    var more = rest > 0 ? '<li><a class="link meta" href="' + restHref + '">Show ' + rest + " more</a></li>" : "";
    return '<h3 class="h3 s-2173cd5">' + NM.esc(title) + " <span class=\"meta\">" + rows.length + "</span></h3>" + (rows.length ? '<ul class="plain s-592d196">' + shown.map(function (r) { return '<li><a class="link" href="/item/' + encodeURIComponent(r.id) + '">' + NM.title(r.title, "(untitled)") + "</a></li>"; }).join("") + more + "</ul>" : '<p class="meta s-1169661">' + NM.esc(empty) + "</p>");
  }
  function openCloseDay() {
    var dlg = $("close-dialog");
    $("close-body").innerHTML = '<div class="skeleton s-69a0fd5"></div>';
    NM.watchSkeleton($("close-body").firstChild);
    $("close-slip").hidden = true;
    if (!dlg.open) dlg.showModal();
    return NM.server.today.close().then(function (c) {
      closeData = c;
      $("close-body").innerHTML = listOf("Done today", c.done, "Nothing finished yet.", "/activity") + listOf("Still open from today", c.slipped, "Nothing slipped.", "/today") + listOf("Set for tomorrow", c.tomorrow, "Nothing planned for tomorrow.", "/upcoming");
      $("close-slip").hidden = !c.slipped.some(function (r) { return !r.deadline; });
    }).catch(function (e) { $("close-body").innerHTML = '<p class="due-over" role="alert">Could not load: ' + NM.esc(e.message) + "</p>"; });
  }
  document.addEventListener("click", function (e) {
    if (e.target.closest("#close-day")) { openCloseDay(); return; }
    if (e.target.closest("#close-done")) { $("close-dialog").close(); return; }
    var slip = e.target.closest("#close-slip");
    if (!slip || !closeData) return;
    var was = {};
    closeData.slipped.forEach(function (r) { if (!r.deadline) was[r.id] = r.plan; });
    var ids = Object.keys(was);
    slip.disabled = true;
    NM.eachLimited(ids, function (id) { return NM.server.items.plan(id, "tomorrow"); }).then(function (res) {
      slip.disabled = false;
      var moved = res.ok.length;
      // Undo puts back the plan each moved task had (today, or an earlier day, evening or not); a failed move is left alone.
      NM.toast("Planned " + moved + (moved === 1 ? " task" : " tasks") + " for tomorrow" + (res.failed.length ? "; " + res.failed.length + " failed (" + res.failed[0].error.message + ")" : ""), moved ? function () {
        NM.eachLimited(res.ok, function (id) { var p = was[id]; return NM.server.items.plan(id, p ? p.day : null, p && p.evening); }).then(function (back) {
          if (back.failed.length) NM.toast("Could not put back " + back.failed.length + (back.failed.length === 1 ? " task" : " tasks") + ": " + back.failed[0].error.message);
          return load();
        });
      } : null);
      $("close-dialog").close();
      return load();
    }).catch(function (err) { slip.disabled = false; NM.reportError(err, null); });
  });

  /* What sits below the first list stays invisible (but laid out) until the first answer, so the list growing
     into its real height moves nothing anyone can see: no layout shift, even on a first visit. */
  function revealBelowAct() { $("today-lists").classList.remove("awaiting"); }

  var refresh = NM.page({
    host: function () { return $("act"); },
    what: "Today",
    load: function () { return NM.server.today.view(); },
    render: render,
    onError: revealBelowAct,
  });
  var load = refresh.load;


  function rows() { return Array.prototype.slice.call(document.querySelectorAll("#main .row:not(.row-out)")); }
  var place = NM.keepPlace($("today-lists"), rows);

  document.addEventListener("click", function (e) {
    var more = e.target.closest("[data-menu]");
    if (more) {
      NM.rowMenu(more, "Task actions", [["tomorrow", "Tomorrow"], ["date", "Pick a date…"], ["snooze", "Snooze…"], ["archive", "Archive"]].filter(function (a) { return more.parentNode.querySelector("[data-" + a[0] + "]"); }));
      return;
    }
    var b = e.target.closest("[data-act]");
    if (!b) return;
    place.mark(b.closest(".row"));
    // The pickers open under the row's menu button, since the control the menu pressed is not on screen.
    var anchor = b.closest(".row").querySelector("[data-menu]");
    var id = b.getAttribute("data-id"), kind = b.getAttribute("data-act");
    if (kind === "tomorrow") { moveDue(id, NM.addDays(NM.todayKey(), 1), b); return; }
    if (kind === "date") {
      NM.pickDate(anchor, { label: "Due date", clearable: false, min: NM.todayKey() }).then(function (c) { if (c && c.date) moveDue(id, c.date, b); });
      return;
    }
    if (kind === "snooze") {
      NM.pickSnooze(anchor).then(function (c) {
        if (!c) return;
        snoozeTask(id, c.until);
      });
      return;
    }
    if (kind === "archive") { run("archive", id, b); return; }
    complete(id, b);
  });

  /* A task on the page, so its toast can name it. */
  function taskOf(id) {
    if (!lastData) return null;
    return lastData.act_now.concat(lastData.planned, lastData.planned_evening).filter(function (t) { return t.id === id; })[0] || null;
  }
  function titleOf(id) { var t = taskOf(id); return t ? t.title : ""; }

  /* A new day for one task keeps its time of day (NM.dueOnDay); Undo puts the old due date back. */
  function moveDue(id, key, b) {
    var t = taskOf(id), was = t ? t.due_at : null;
    b.disabled = true;
    NM.server.items.edit(id, { due: NM.dueOnDay(key, was) }).then(function () {
      var when = key === NM.addDays(NM.todayKey(), 1) ? "tomorrow" : NM.day(NM.atInZone(key, 12, 0).toISOString());
      NM.toast("Due " + when + (t ? ": " + NM.plainTitle(t.title) : ""), function () {
        NM.server.items.edit(id, { due: was }).then(function () { load(); NM.refreshNav(); }, NM.showError);
      });
      load(); NM.refreshNav();
    }).catch(function (err) { b.disabled = false; NM.reportError(err, function () { moveDue(id, key, b); }); });
  }

  function snoozeTask(id, until) {
    var title = titleOf(id);
    NM.itemActions.snooze([id], until).then(function (res) {
      NM.itemActions.reportSnooze(res, until, load, false, function () { snoozeTask(id, until); }, title);
      load(); NM.refreshNav();
    });
  }

  function complete(id, b) {
    var untick = NM.itemActions.tick(b);
    if (untick) run("done", id, b, untick);
  }
  function run(kind, id, b, undoTick) {
    var title = titleOf(id);
    NM.itemActions.run(kind, [id], b).then(function (res) {
      if (!res.ok.length && undoTick) undoTick();
      NM.itemActions.report(res, load, { title: title, retry: function () { if (kind === "done") complete(id, b); else run(kind, id, b); } });
      load(); NM.refreshNav();
    });
  }


  var capture = NM.quickAdd.session();
  var captureChips = NM.captureChips($("capture-input"), $("capture-chips"));
  $("capture").addEventListener("submit", function (e) {
    e.preventDefault();
    var form = $("capture"), input = $("capture-input");
    if (capture.busy()) return;
    NM.quickAdd.busyUi(form, input, true);
    capture.submit(input.value, { ignored: captureChips.ignored() }).then(function (it) {
      if (!it) return;
      capturedHere.push(it.id);
      input.value = "";
      captureChips.reset();
      NM.quickAdd.addedText(it).then(function (text) {
        NM.toast(text, function () { NM.quickAdd.undoAdded(it); });
      });
      load(); NM.refreshNav();
    }).catch(function (err) { NM.reportError(err, function () { form.requestSubmit(); }); })
      .then(function () { NM.quickAdd.busyUi(form, input, false); input.focus(); }); // ready for the next one
  });

  load();
  NM.listKeys(rows);
})();
