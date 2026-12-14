/* Today page: one fetch of the today view, rendered in place; actions re-fetch instead of reloading. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var CHAIN_ROWS = 4;

  function taskRow(t, actions) {
    var meta = [];
    if (t.status === "overdue") meta.push('<span class="due-over">' + NM.overdueLabel(t.days_overdue) + "</span>");
    else if (t.due_at) meta.push("<b>" + NM.esc(NM.day(t.due_at)) + "</b>");
    meta.push(NM.srcTag(t.source, t.ref));
    if (t.project_name) meta.push(NM.esc(t.project_name));
    if (t.status === "waiting") meta.push('<span class="due-wait">waits on ' + t.waiting_on + "</span>");
    if (t.holds_up) meta.push("holds up " + t.holds_up);
    // No tags on Today: the due text and the project are what order the day.
    // The circle completes the task; Snooze shows on hover or focus (always on touch screens).
    var btns = actions ? '<div class="row-actions"><button class="btn quiet" data-act="snooze" data-id="' + NM.esc(t.id) + '">Snooze</button></div>' : "";
    var lead = actions ? '<button type="button" class="status-btn" data-act="done" data-id="' + NM.esc(t.id) + '" aria-label="Complete: ' + NM.title(t.title) + '">' + NM.completeGlyph(t.status) + "</button>" : NM.status(t.status);
    return (
      '<div class="row" data-key="' + NM.esc(t.id) + '">' + lead + '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(t.id) + '">' + NM.title(t.title, "(untitled)") + '</a><div class="meta">' + meta.filter(Boolean).join(" · ") + "</div></div>" + btns + "</div>"
    );
  }

  function empty(msg) { return '<div class="empty">' + msg + "</div>"; }

  /* The blocks keep the height they had last time (this tab), so a populated Today does not jump while it loads. */
  /* A section that may be empty ("hold-sec" around "hold") starts shown again if it had rows last time. */
  var HEIGHT_KEY = "nm-today-heights", BLOCKS = ["act", "proj", "chart", "stats", "hold", "recent", "snz", "pin"];
  var OPTIONAL = { hold: 1, recent: 1, snz: 1, pin: 1 };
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

  // Tasks captured on this visit lead Act now, so a capture never lands behind a long overdue run.
  var ACT_PAGE = 8, actShown = ACT_PAGE, lastData = null, capturedHere = [];
  function capturedFirst(rows) {
    var mine = rows.filter(function (t) { return capturedHere.indexOf(t.id) !== -1; });
    return mine.length ? mine.concat(rows.filter(function (t) { return capturedHere.indexOf(t.id) === -1; })) : rows;
  }

  function render(d) {
    lastData = d;
    // A brand-new workspace shows one "Get started" card instead of nine empty blocks.
    var fresh = !d.act_now.length && !d.planned.length && !d.planned_evening.length && !d.rest_of_week.length && !d.by_project.length && !d.recent.length && !d.pinned_notes.length && !d.back_from_snooze.length;
    $("getstarted").hidden = !fresh;
    $("today-cols").hidden = fresh;
    $("eyebrow").textContent = new Date(d.date + "T12:00:00").toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
    // The server lists at most 100 overdue tasks and says how many it left out; the count covers all.
    var hiddenOverdue = d.overdue_hidden || 0, actTotal = d.act_now.length + hiddenOverdue;
    // An empty Act now is one sentence, not a heading with "0 items" over it.
    $("act-n").textContent = actTotal ? actTotal + " item" + (actTotal === 1 ? "" : "s") : "";
    $("h-act").hidden = !actTotal;
    var act = capturedFirst(d.act_now), actRows = act.slice(0, actShown);
    NM.reconcile($("act"), act.length ? actRows.map(function (t) { return taskRow(t, true); }).join("") + (act.length > actRows.length ? '<div class="load-more"><button type="button" class="btn" id="act-more">Show ' + (act.length - actRows.length) + " more</button></div>" : hiddenOverdue ? '<div class="load-more"><a class="link" href="/tasks">' + hiddenOverdue + " more overdue on Tasks</a></div>" : "") : empty(d.week.open ? "Nothing due. Enjoy the quiet." : "No open tasks. Type one in the box at the top."));

    [["planned", d.planned], ["evening", d.planned_evening]].forEach(function (g) {
      $(g[0] + "-sec").hidden = !g[1].length;
      $(g[0] + "-n").textContent = g[1].length + " item" + (g[1].length === 1 ? "" : "s");
      NM.reconcile($(g[0]), g[1].map(function (t) { return taskRow(t, true); }).join(""));
    });

    // A section with nothing in it is not drawn; the rest of the week lives on Upcoming.
    var chain = d.holding_up.slice().reverse();
    $("hold-sec").hidden = chain.length < 2;
    var shown = chain.slice(0, CHAIN_ROWS), hidden = chain.length - shown.length;
    $("hold").innerHTML = chain.length < 2 ? "" : '<ol class="chain">' + shown.map(function (n, i) {
      var last = i === chain.length - 1;
      return '<li><span class="chain-rel">' + (i ? "waits on" : "") + '</span><a class="chain-link" title="' + NM.esc(NM.plainTitle(n.title)) + '" href="/item/' + encodeURIComponent(n.id) + '">' + NM.status(last ? "overdue" : "waiting") + "<span>" + NM.title(n.title) + "</span></a></li>";
    }).join("") + "</ol>" + '<p class="muted">' + (hidden ? hidden + " more in the chain · " : "") + '<a class="link" href="/map">Open map</a></p>';

    var rows = d.by_project;
    $("proj-sec").hidden = !rows.length;
    var week = d.week;
    $("week-sec").hidden = !(week.done || week.done_last_week || week.open || week.overdue);
    $("proj-n").textContent = d.week.open + " open";
    $("proj").innerHTML = rows.length
      ? '<table class="grid stack-grid"><thead><tr><th>Project</th><th class="num">Open</th><th class="num">Overdue</th><th class="num">Waiting</th><th class="num">Done</th><th class="num">Progress</th><th class="s-b60a1ff">Share of open work</th></tr></thead><tbody>' +
        rows.map(function (r) {
          var total = r.open + r.done, pct = total ? Math.round(r.done / total * 100) : 0, share = d.week.open ? r.open / d.week.open : 0;
          return "<tr><td>" + NM.esc(r.project) + '</td><td class="num">' + NM.cellLabel("Open") + r.open + '</td><td class="num ' + (r.overdue ? "due-over" : "muted") + '">' + NM.cellLabel("Overdue") + r.overdue + '</td><td class="num ' + (r.waiting ? "due-wait" : "muted") + '">' + NM.cellLabel("Waiting") + r.waiting + '</td><td class="num">' + NM.cellLabel("Done") + r.done + '</td><td class="num"><b>' + pct + '%</b></td><td><div class="bar" role="img" aria-label="' + Math.round(share * 100) + '% of open work"><i style="width:' + Math.round(share * 100) + '%"></i></div></td></tr>';
        }).join("") + "</tbody></table>"
      : "";

    var flow = NM.flowSummary(d.created_per_day, d.done_per_day);
    $("more-today").hidden = !rows.length && !flow.created && !flow.done;
    $("lg-c").textContent = flow.created; $("lg-d").textContent = flow.done;
    var caption = '<p class="muted">' + flow.text + "</p>";
    NM.fitChart($("chart"), function (width) { return NM.flowChartDays(d.created_per_day, d.done_per_day, width) + caption; });

    $("stats").innerHTML =
      '<div><div class="meta">Done</div><div class="n">' + d.week.done + '</div><div class="meta">' + d.week.done_last_week + " last week</div>" + (d.week.done_unreviewed ? '<div class="meta" data-unreviewed>' + d.week.done_unreviewed + " by an agent, not yet reviewed</div>" : "") + "</div>" +
      '<div><div class="meta">Open</div><div class="n">' + d.week.open + '</div><div class="meta">tasks</div></div>' +
      '<div><div class="meta">Overdue</div><div class="n ' + (d.week.overdue ? "due-over" : "") + '">' + d.week.overdue + '</div><div class="meta">need you</div></div>';

    $("recent-sec").hidden = !d.recent.length;
    // More than three of the same kind in a row ("created" six times) read as one line.
    $("recent").innerHTML = NM.groupRepeats(d.recent, function (e) { return e.kind; }).map(function (g) {
      var e = g.items[0], icon = '<span class="who" aria-hidden="true">' + ({ created: "+", edited: "~", done: "✓", completed: "✓" }[e.kind] || "·") + "</span>";
      if (g.items.length > 1) {
        var names = g.items.slice(0, 3).map(function (x) { return NM.title(x.item_title, "(untitled)"); }).join(", ");
        return '<div class="row s-fdd09d8">' + icon + '<div class="grow"><b>' + g.items.length + " items " + NM.esc(e.kind) + '</b><div class="meta prose">' + names + (g.items.length > 3 ? " and " + (g.items.length - 3) + " more" : "") + " · " + NM.esc(NM.ago(e.at)) + "</div></div></div>";
      }
      return '<div class="row s-fdd09d8">' + icon + '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(e.item_id) + '">' + NM.title(e.item_title, "(untitled)") + '</a><div class="meta">' + NM.esc(e.kind) + " · " + NM.esc(NM.ago(e.at)) + "</div></div></div>";
    }).join("");

    $("snz-sec").hidden = !d.back_from_snooze.length;
    $("snz").innerHTML = d.back_from_snooze.map(function (t) {
      return '<div class="row s-99fb937">' + NM.status("open") + '<a class="title grow" href="/item/' + encodeURIComponent(t.id) + '">' + NM.title(t.title, "(untitled)") + "</a></div>";
    }).join("");

    $("pin-sec").hidden = !d.pinned_notes.length;
    $("pin").innerHTML = d.pinned_notes.map(function (n) {
      return '<div class="row s-99fb937"><div class="grow"><a class="title" href="/notes?note=' + encodeURIComponent(n.id) + '">' + NM.title(n.title, "(untitled)") + '</a><div class="meta">edited ' + NM.esc(NM.ago(n.updated_at)) + "</div></div></div>";
    }).join("");
    BLOCKS.forEach(function (id) { $(id).style.minHeight = ""; });
    rememberHeights();
    revealBelowAct();
  }

  document.addEventListener("click", function (e) {
    if (!e.target.closest("#act-more") || !lastData) return;
    // The button names how many are left, so it shows all of them.
    actShown = lastData.act_now.length;
    render(lastData);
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
    var ids = closeData.slipped.filter(function (r) { return !r.deadline; }).map(function (r) { return r.id; });
    slip.disabled = true;
    NM.eachLimited(ids, function (id) { return NM.server.items.plan(id, "tomorrow"); }).then(function (res) {
      slip.disabled = false;
      var moved = res.ok.length;
      NM.toast("Planned " + moved + (moved === 1 ? " task" : " tasks") + " for tomorrow" + (res.failed.length ? "; " + res.failed.length + " failed (" + res.failed[0].error.message + ")" : ""), moved ? function () {
        NM.eachLimited(ids, function (id) { return NM.server.items.plan(id, null); }).then(load);
      } : null);
      $("close-dialog").close();
      return load();
    }).catch(function (err) { slip.disabled = false; NM.reportError(err, null); });
  });
  document.addEventListener("toggle", function (e) { if (e.target.id === "more-today" && e.target.open && lastData) render(lastData); }, true);

  /* What sits below or beside "Act now" stays invisible (but laid out) until the first answer, so the list growing
     into its real height moves nothing anyone can see: no layout shift, even on a first visit. */
  function revealBelowAct() { $("today-cols").classList.remove("awaiting"); }

  var refresh = NM.page({
    host: function () { return $("act"); },
    what: "Today",
    load: function () { return NM.server.today.view(); },
    render: render,
    onError: revealBelowAct,
  });
  var load = refresh.load;


  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-act]");
    if (!b) return;
    var id = b.getAttribute("data-id"), kind = b.getAttribute("data-act");
    if (kind === "snooze") {
      NM.pickSnooze(b).then(function (c) {
        if (!c) return;
        snoozeTask(id, c.until);
      });
      return;
    }
    complete(id, b);
  });

  /* The title of a task on the page, so its toast can name it. */
  function titleOf(id) {
    if (!lastData) return "";
    var hit = lastData.act_now.concat(lastData.planned, lastData.planned_evening).filter(function (t) { return t.id === id; })[0];
    return hit ? hit.title : "";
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
    if (!untick) return;
    var title = titleOf(id);
    NM.itemActions.run("done", [id], b).then(function (res) {
      if (!res.ok.length) untick();
      NM.itemActions.report(res, load, { title: title, retry: function () { complete(id, b); } });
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
      NM.toast(NM.addedText(it), function () { NM.itemActions.run("archive", [it.id]).then(load); });
      load(); NM.refreshNav();
    }).catch(function (err) { NM.reportError(err, function () { form.requestSubmit(); }); })
      .then(function () { NM.quickAdd.busyUi(form, input, false); });
  });

  load();
  NM.listKeys(function () { return Array.prototype.slice.call(document.querySelectorAll("#main .row")); });
})();
