/* Today page: one fetch to /api/v1/today/view, rendered in place; actions re-fetch instead of reloading. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var CHAIN_ROWS = 4;

  function taskRow(t, actions) {
    var meta = [];
    if (t.status === "overdue") meta.push('<span class="due-over">' + t.days_overdue + " day" + (t.days_overdue === 1 ? "" : "s") + " overdue</span>");
    else if (t.due_at) meta.push("<b>" + NM.esc(NM.day(t.due_at)) + "</b>");
    meta.push(NM.srcTag(t.source, t.ref));
    if (t.project) meta.push(NM.esc(t.project));
    if (t.status === "waiting") meta.push('<span class="due-wait">waits on ' + t.waiting_on + "</span>");
    if (t.holds_up) meta.push("holds up " + t.holds_up);
    // No tags on Today: the due text and the project are what order the day.
    // The circle completes the task; Snooze shows on hover or focus (always on touch screens).
    var btns = actions ? '<div class="row-actions"><button class="btn quiet" data-act="snooze" data-id="' + t.id + '">Snooze</button></div>' : "";
    var lead = actions ? '<button type="button" class="status-btn" data-act="done" data-id="' + t.id + '" aria-label="Complete: ' + NM.title(t.title) + '">' + NM.status(t.status) + "</button>" : NM.status(t.status);
    return (
      '<div class="row" data-key="' + t.id + '">' + lead + '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(t.id) + '">' + NM.title(t.title, "(untitled)") + '</a><div class="meta">' + meta.filter(Boolean).join(" · ") + "</div></div>" + btns + "</div>"
    );
  }

  function empty(msg) { return '<div class="empty">' + msg + "</div>"; }

  /* The count above a bar, when the bar is wide enough to label and not zero. */
  function value(cx, top, n, bw) {
    return n && bw / 2 - 4 >= 12 ? '<text x="' + cx + '" y="' + (top - 4) + '" font-size="12" fill="var(--ink-2)" text-anchor="middle">' + n + "</text>" : "";
  }

  function chart(created, done, W) {
    var days = [];
    for (var i = 13; i >= 0; i--) { var d = new Date(); d.setDate(d.getDate() - i); days.push(d.toISOString().slice(0, 10)); }
    var max = Math.max(1, Math.max.apply(null, days.map(function (k) { return Math.max(created[k] || 0, done[k] || 0); })));
    var H = 170, pad = 28, bw = (W - pad) / days.length, step = Math.max(1, Math.ceil(30 / bw));
    var bars = days.map(function (k, idx) {
      var x = pad + idx * bw, c = (created[k] || 0) / max * (H - 40), dn = (done[k] || 0) / max * (H - 40);
      return '<rect x="' + (x + 3) + '" y="' + (H - 24 - c) + '" width="' + (bw / 2 - 4) + '" height="' + c + '" fill="var(--line-strong)"><title>' + k + " created " + (created[k] || 0) + "</title></rect>" +
        '<rect x="' + (x + bw / 2) + '" y="' + (H - 24 - dn) + '" width="' + (bw / 2 - 4) + '" height="' + dn + '" fill="var(--ink)"><title>' + k + " done " + (done[k] || 0) + "</title></rect>" +
        value(x + 3 + (bw / 2 - 4) / 2, H - 24 - c, created[k] || 0, bw) + value(x + bw / 2 + (bw / 2 - 4) / 2, H - 24 - dn, done[k] || 0, bw) +
        (idx % step === 0 ? '<text x="' + (x + bw / 2) + '" y="' + (H - 8) + '" font-size="12" fill="var(--ink-3)" text-anchor="middle">' + Number(k.slice(8)) + "</text>" : "");
    }).join("");
    return '<svg class="chart" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Created versus done per day">' +
      '<line x1="' + pad + '" x2="' + W + '" y1="' + (H - 24) + '" y2="' + (H - 24) + '" stroke="var(--line)"/>' +
      '<text x="0" y="14" font-size="12" fill="var(--ink-3)">' + max + "</text>" + bars + "</svg>";
  }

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

  var ACT_PAGE = 8, actShown = ACT_PAGE, lastData = null;

  function render(d) {
    lastData = d;
    // A brand-new workspace shows one "Get started" card instead of nine empty blocks.
    var fresh = !d.act_now.length && !d.planned.length && !d.planned_evening.length && !d.rest_of_week.length && !d.by_project.length && !d.recent.length && !d.pinned_notes.length && !d.back_from_snooze.length;
    $("getstarted").hidden = !fresh;
    $("today-cols").hidden = fresh;
    $("eyebrow").textContent = new Date(d.date + "T12:00:00").toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
    // The server lists at most 100 overdue tasks and says how many it left out; the count covers all.
    var hiddenOverdue = d.overdue_hidden || 0, actTotal = d.act_now.length + hiddenOverdue;
    $("act-n").textContent = actTotal + " item" + (actTotal === 1 ? "" : "s");
    var actRows = d.act_now.slice(0, actShown);
    NM.reconcile($("act"), d.act_now.length ? actRows.map(function (t) { return taskRow(t, true); }).join("") + (d.act_now.length > actRows.length ? '<div class="load-more"><button type="button" class="btn" id="act-more">Show ' + (d.act_now.length - actRows.length) + " more</button></div>" : hiddenOverdue ? '<div class="load-more"><a class="link" href="/tasks">' + hiddenOverdue + " more overdue on Tasks</a></div>" : "") : empty(d.week.open ? "Nothing due. Enjoy the quiet." : 'A fresh workspace. <a class="link" href="/welcome">Start here</a>.'));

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
    $("proj-n").textContent = d.week.open + " open";
    $("proj").innerHTML = rows.length
      ? '<table class="grid"><thead><tr><th>Project</th><th class="num">Open</th><th class="num">Overdue</th><th class="num">Waiting</th><th class="num">Done</th><th class="num">Progress</th><th style="width:26%">Share of open work</th></tr></thead><tbody>' +
        rows.map(function (r) {
          var total = r.open + r.done, pct = total ? Math.round(r.done / total * 100) : 0, share = d.week.open ? r.open / d.week.open : 0;
          return "<tr><td>" + NM.esc(r.project) + '</td><td class="num">' + r.open + '</td><td class="num ' + (r.overdue ? "due-over" : "muted") + '">' + r.overdue + '</td><td class="num ' + (r.waiting ? "due-wait" : "muted") + '">' + r.waiting + '</td><td class="num">' + r.done + '</td><td class="num"><b>' + pct + '%</b></td><td><div class="bar" role="img" aria-label="' + Math.round(share * 100) + '% of open work"><i style="width:' + Math.round(share * 100) + '%"></i></div></td></tr>';
        }).join("") + "</tbody></table>"
      : "";

    var cs = 0, ds = 0;
    Object.keys(d.created_per_day).forEach(function (k) { cs += d.created_per_day[k]; });
    Object.keys(d.done_per_day).forEach(function (k) { ds += d.done_per_day[k]; });
    $("lg-c").textContent = cs; $("lg-d").textContent = ds;
    var caption = '<p class="muted">' + (cs > ds ? "More is arriving than finishing: " + cs + " created, " + ds + " done." : cs + " created, " + ds + " done.") + "</p>";
    NM.fitChart($("chart"), function (width) { return chart(d.created_per_day, d.done_per_day, width) + caption; });

    $("stats").innerHTML =
      '<div><div class="meta">Done</div><div class="n">' + d.week.done + '</div><div class="meta">' + d.week.done_last_week + " last week</div>" + (d.week.done_unreviewed ? '<div class="meta" data-unreviewed>' + d.week.done_unreviewed + " by an agent, not yet reviewed</div>" : "") + "</div>" +
      '<div><div class="meta">Open</div><div class="n">' + d.week.open + '</div><div class="meta">tasks</div></div>' +
      '<div><div class="meta">Overdue</div><div class="n ' + (d.week.overdue ? "due-over" : "") + '">' + d.week.overdue + '</div><div class="meta">need you</div></div>';

    $("recent-sec").hidden = !d.recent.length;
    // More than three of the same kind in a row ("created" six times) read as one line.
    $("recent").innerHTML = NM.groupRepeats(d.recent, function (e) { return e.kind; }).map(function (g) {
      var e = g.items[0], icon = '<span class="who" aria-hidden="true">' + ({ created: "+", edited: "~", done: "✓", completed: "✓" }[e.kind] || "·") + "</span>";
      if (g.items.length > 1) {
        var names = g.items.slice(0, 3).map(function (x) { return NM.title(x.title, "(untitled)"); }).join(", ");
        return '<div class="row" style="min-height:48px">' + icon + '<div class="grow"><b>' + g.items.length + " items " + NM.esc(e.kind) + '</b><div class="meta">' + names + (g.items.length > 3 ? " and " + (g.items.length - 3) + " more" : "") + " · " + NM.esc(NM.ago(e.at)) + "</div></div></div>";
      }
      return '<div class="row" style="min-height:48px">' + icon + '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(e.item_id) + '">' + NM.title(e.title, "(untitled)") + '</a><div class="meta">' + NM.esc(e.kind) + " · " + NM.esc(NM.ago(e.at)) + "</div></div></div>";
    }).join("");

    $("snz-sec").hidden = !d.back_from_snooze.length;
    $("snz").innerHTML = d.back_from_snooze.map(function (t) {
      return '<div class="row" style="min-height:44px">' + NM.status("open") + '<a class="title grow" href="/item/' + encodeURIComponent(t.id) + '">' + NM.title(t.title, "(untitled)") + "</a></div>";
    }).join("");

    $("pin-sec").hidden = !d.pinned_notes.length;
    $("pin").innerHTML = d.pinned_notes.map(function (n) {
      return '<div class="row" style="min-height:44px"><div class="grow"><a class="title" href="/notes?note=' + n.id + '">' + NM.title(n.title, "(untitled)") + '</a><div class="meta">edited ' + NM.esc(NM.ago(n.updated_at)) + "</div></div></div>";
    }).join("");
    BLOCKS.forEach(function (id) { $(id).style.minHeight = ""; });
    rememberHeights();
    revealBelowAct();
  }

  document.addEventListener("click", function (e) {
    if (!e.target.closest("#act-more") || !lastData) return;
    actShown += ACT_PAGE;
    render(lastData);
  });

  /* --- close the day: what got done, what slipped, what is set for tomorrow --- */
  var closeData = null;
  function listOf(title, rows, empty) {
    return '<h3 class="h3" style="margin:12px 0 4px">' + NM.esc(title) + " <span class=\"meta\">" + rows.length + "</span></h3>" + (rows.length ? '<ul class="plain" style="margin:0;padding-left:18px">' + rows.map(function (r) { return '<li><a class="link" href="/item/' + encodeURIComponent(r.id) + '">' + NM.title(r.title, "(untitled)") + "</a></li>"; }).join("") + "</ul>" : '<p class="meta" style="margin:0">' + NM.esc(empty) + "</p>");
  }
  function openCloseDay() {
    var dlg = $("close-dialog");
    $("close-body").innerHTML = '<div class="skeleton" style="width:60%"></div>';
    $("close-slip").hidden = true;
    if (!dlg.open) dlg.showModal();
    return NM.api("/api/v1/today/close").then(function (c) {
      closeData = c;
      $("close-body").innerHTML = listOf("Done today", c.done, "Nothing finished yet.") + listOf("Still open from today", c.slipped, "Nothing slipped.") + listOf("Set for tomorrow", c.tomorrow, "Nothing planned for tomorrow.");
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
    NM.eachLimited(ids, function (id) { return NM.api("/api/v1/items/" + id + "/plan", { body: { day: "tomorrow" } }); }).then(function (res) {
      slip.disabled = false;
      var moved = res.ok.length;
      NM.toast("Planned " + moved + (moved === 1 ? " task" : " tasks") + " for tomorrow" + (res.failed.length ? "; " + res.failed.length + " failed (" + res.failed[0].error.message + ")" : ""), moved ? function () {
        NM.eachLimited(ids, function (id) { return NM.api("/api/v1/items/" + id + "/plan", { body: { day: "none" } }); }).then(load);
      } : null);
      $("close-dialog").close();
      return load();
    }).catch(function (err) { slip.disabled = false; NM.reportError(err, null); });
  });
  document.addEventListener("toggle", function (e) { if (e.target.id === "more-today" && e.target.open && lastData) render(lastData); }, true);

  /* What sits below or beside "Act now" stays invisible (but laid out) until the first answer, so the list growing
     into its real height moves nothing anyone can see: no layout shift, even on a first visit. */
  function revealBelowAct() { $("today-cols").classList.remove("awaiting"); }

  function load() {
    return NM.api("/api/v1/today/view").then(render).catch(function (e) {
      revealBelowAct();
      $("act").innerHTML = '<div class="empty due-over" role="alert">Could not load Today: ' + NM.esc(e.message) + ' <button class="btn" id="retry">Retry</button></div>';
      var r = $("retry"); if (r) r.addEventListener("click", load);
    });
  }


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
    var title = titleOf(id);
    b.disabled = true;
    NM.itemActions.run("done", [id], b).then(function (res) {
      if (!res.ok.length) b.disabled = false;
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
      input.value = "";
      captureChips.reset();
      NM.toast(NM.addedText(it), function () { NM.itemActions.run("archive", [it.id]).then(load); });
      load(); NM.refreshNav();
    }).catch(function (err) { NM.reportError(err, function () { form.requestSubmit(); }); })
      .then(function () { NM.quickAdd.busyUi(form, input, false); });
  });

  load();
  var refresh = NM.live(load, 60000);
  document.addEventListener("nm:changed", refresh);
})();
