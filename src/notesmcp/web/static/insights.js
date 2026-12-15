/* Insights: The stats route rendered as bar tables and a created-vs-done chart; the range buttons re-fetch. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };

  var COLS = [["overdue", "Overdue"], ["waiting", "Waiting"], ["open", "Ready"]];
  var pivotRows = [];

  function pivot(rows) {
    var by = {};
    rows.forEach(function (r) {
      var k = r.group[0], m = by[k] || (by[k] = { name: k, overdue: 0, waiting: 0, open: 0 });
      if (m[r.group[1]] !== undefined) m[r.group[1]] += r.count;
    });
    return Object.keys(by).map(function (k) { var m = by[k]; m.total = m.overdue + m.waiting + m.open; return m; }).filter(function (m) { return m.total > 0; }).sort(function (a, b) { return b.total - a.total || a.name.localeCompare(b.name); });
  }
  /* The biggest groups first and the totals always in view; the rest open in place, never in an inner scroll. */
  var PIVOT_TOP = 6;
  // Tint range in percent; the top keeps the figure on it at 4.5:1 or more in both themes.
  var HEAT_MIN = 6, HEAT_MAX = 35;
  var pivotAll = false;
  function pivotHtml(list, label) {
    if (!list.length) return '<div class="empty">No open tasks yet.</div>';
    // Each column shades against its own largest count, on a ramp wide enough to tell 1 from 6;
    // one shared maximum left a small column all at the same faint tint.
    var max = {};
    COLS.forEach(function (c) { max[c[0]] = Math.max.apply(null, list.map(function (m) { return m[c[0]]; })) || 1; });
    var tint = function (key, n) { return Math.round(HEAT_MIN + (HEAT_MAX - HEAT_MIN) * n / max[key]); };
    var tot = { overdue: 0, waiting: 0, open: 0, total: 0 };
    list.forEach(function (m) { COLS.forEach(function (c) { tot[c[0]] += m[c[0]]; }); tot.total += m.total; });
    var shown = pivotAll ? list : list.slice(0, PIVOT_TOP), rest = list.length - shown.length;
    var body = shown.map(function (m) {
      return "<tr><td>" + NM.esc(label === "Source" ? NM.srcName(m.name) : m.name) + "</td>" + COLS.map(function (c) {
        var n = m[c[0]];
        return '<td class="num">' + NM.cellLabel(c[1]) + (n ? '<span style="display:block;padding:4px 8px;border-radius:4px;background:color-mix(in srgb,var(' + (c[0] === "overdue" ? "--signal" : "--ink") + ') ' + tint(c[0], n) + '%,transparent)">' + n + "</span>" : '<span class="meta" aria-label="0">·</span>') + "</td>";
      }).join("") + '<td class="num">' + NM.cellLabel("Total") + "<b>" + m.total + "</b></td></tr>";
    }).join("");
    return '<table class="grid grid-tight stack-grid"><thead><tr><th>' + NM.esc(label) + "</th>" + COLS.map(function (c) { return '<th class="num">' + c[1] + "</th>"; }).join("") + '<th class="num">Total</th></tr></thead><tbody>' + body +
      '</tbody><tfoot><tr><td><b>Total</b></td>' + COLS.map(function (c) { return '<td class="num">' + NM.cellLabel(c[1]) + "<b>" + tot[c[0]] + "</b></td>"; }).join("") + '<td class="num">' + NM.cellLabel("Total") + "<b>" + tot.total + "</b></td></tr></tfoot></table>" +
      (rest ? '<div class="load-more"><button type="button" class="btn" id="pivot-more">Show ' + rest + " more</button></div>" : "");
  }
  function csvRows(list, label) {
    return [[label].concat(COLS.map(function (c) { return c[1]; }), ["Total"])].concat(list.map(function (m) { return [m.name, m.overdue, m.waiting, m.open, m.total]; }));
  }
  /* Bars grow and figures count only the first time a panel draws; a range switch or a reload redraws at once. */
  function firstPaint(host) {
    if (host.__painted) return;
    host.__painted = true;
    NM.growIn(host);
  }
  /* Last 7 days: done and created come with the chart's stats, open and overdue with the workload totals. */
  var week = {};
  function setWeek(key, n) {
    week[key] = n;
    document.querySelector('[data-week="' + key + '"]').textContent = n;
    var all = ["done", "created", "open", "overdue"];
    $("week-sec").hidden = all.every(function (k) { return week[k] === 0; });
  }
  function sumDays(perDay, firstKey, lastKey) {
    return Object.keys(perDay).reduce(function (n, day) { return day >= firstKey && day <= lastKey ? n + perDay[day] : n; }, 0);
  }
  function paintWeekFlow(s) {
    var today = NM.todayKey(), from = NM.addDays(today, -6), before = NM.addDays(today, -13), beforeEnd = NM.addDays(today, -7);
    setWeek("done", sumDays(s.done_per_day, from, today));
    setWeek("created", sumDays(s.created_per_day, from, today));
    document.querySelector('[data-week="done-before"]').textContent = sumDays(s.done_per_day, before, beforeEnd) + " the week before";
  }
  function fetchWorkload() {
    return NM.server.queries.summarize({ group_by: ["source", "status"], is_task: true });
  }
  function paintWorkload(d) {
    var list = pivot(d.rows);
    var max = list.length ? list[0].total : 1;
    $("load-sec").hidden = !list.length;
    $("open-sec").hidden = !list.length;
    $("load").innerHTML = list.length ? list.map(function (m) {
      return '<div class="s-7bda88b"><span>' + NM.esc(NM.srcName(m.name)) + '</span><div class="bar s-996b25c" role="img" aria-label="' + m.overdue + " overdue, " + m.waiting + " waiting, " + m.open + ' ready"><span class="bar-fill">' + COLS.map(function (c) { return m[c[0]] ? '<i class="wl-' + c[0] + '" style="width:' + (m[c[0]] / max * 100) + '%"></i>' : ""; }).join("") + '</span></div><b class="num">' + m.total + "</b></div>";
    }).join("") : '<div class="empty">No open tasks yet.</div>';
    // The colours carry meaning, so the legend names them with the totals they stand for.
    var totals = {};
    COLS.forEach(function (c) { totals[c[0]] = list.reduce(function (sum, m) { return sum + m[c[0]]; }, 0); $("lg-" + c[0]).textContent = totals[c[0]]; });
    setWeek("open", totals.overdue + totals.waiting + totals.open);
    setWeek("overdue", totals.overdue);
    document.querySelector('[data-week="overdue"]').classList.toggle("due-over", totals.overdue > 0);
    firstPaint($("load"));
  }
  function fetchWho() {
    return NM.server.inbox.activity(200);
  }
  function paintWho(d) {
    var since = Date.now() - 7 * 864e5, a = 0, y = 0, accepted = 0, waiting = 0, reverted = 0;
    d.items.forEach(function (e) {
      if (e.refused || new Date(e.at).getTime() < since) return;
      if (e.is_agent) { a++; if (e.review === "accepted") accepted++; else if (e.review === "reverted") reverted++; else if (e.diff) waiting++; } else y++;
    });
    var max = Math.max(a, y, 1);
    var row = function (label, n, color) { return '<div class="s-4552b74"><span>' + label + '</span><div class="bar" aria-hidden="true"><span class="bar-fill"><i style="width:' + (n / max * 100) + "%;background:" + color + '"></i></span></div><b class="num">' + n + "</b></div>"; };
    $("who").innerHTML = row("Agents", a, "var(--agent)") + row("You", y, "var(--ink)") + '<p class="meta u-mt-12">Agent changes: ' + accepted + " kept, " + waiting + " applied and waiting for Keep or Undo, " + reverted + " undone.</p>";
    firstPaint($("who"));
  }

  function fetchStats(days) {
    return Promise.all([NM.server.queries.stats(days)]);
  }
  function paintStats(r) {
    var s = r[0];
    paintWeekFlow(s);
    var flow = NM.flowSummary(s.created_per_day, s.done_per_day), first = !$("flow").__painted;
    NM.fitChart($("flow"), function (width) { return NM.flowChartWeeks(s.created_per_day, s.done_per_day, days, width); });
    if (first) {
      firstPaint($("flow"));
      NM.countUp($("lg-c"), flow.created); NM.countUp($("lg-d"), flow.done);
    } else {
      $("lg-c").textContent = flow.created; $("lg-d").textContent = flow.done;
    }
    var unreviewed = s.done_unreviewed ? " (" + s.done_unreviewed + " of the done by an agent, not yet reviewed)" : "";
    $("flow-note").textContent = flow.text + unreviewed;
  }

  var LABELS = { project: "Project", assignee: "Assignee", source: "Source", tag: "Tag", due_week: "Due" };
  function fetchGroup() {
    var dim = $("g1").value;
    $("group-err").textContent = "";
    return NM.server.queries.summarize({ group_by: [dim, "status"], is_task: true }).then(function (d) { return { dim: dim, d: d }; });
  }
  function paintGroup(r) {
    pivotRows = pivot(r.d.rows);
    $("pivot").innerHTML = pivotHtml(pivotRows, LABELS[r.dim]);
    var total = pivotRows.reduce(function (n, m) { return n + m.total; }, 0);
    $("sub").textContent = "Group open work any way you like. Every number comes from the same " + total + " open task" + (total === 1 ? "" : "s") + ".";
  }
  document.addEventListener("change", function (e) {
    if (e.target.id === "g1") { pivotAll = false; pivotPage.load(); }
  });
  document.addEventListener("click", function (e) {
    if (e.target.id !== "pivot-more") return;
    pivotAll = true;
    $("pivot").innerHTML = pivotHtml(pivotRows, LABELS[$("g1").value]);
    // The keyboard carries on at the first row that was hidden, not at the top of the page.
    var next = $("pivot").querySelectorAll("tbody tr")[PIVOT_TOP];
    if (next) { next.tabIndex = -1; next.focus(); }
  });

  var days = 28;
  document.addEventListener("click", function (e) {
    if (e.target.id === "export-csv") {
      NM.downloadCsv(csvRows(pivotRows, LABELS[$("g1").value]), "open-work-by-" + $("g1").value + ".csv");
      return;
    }
    var b = e.target.closest("#range button");
    if (!b) return;
    days = parseInt(b.getAttribute("data-days"), 10);
    document.querySelectorAll("#range button").forEach(function (x) { x.setAttribute("aria-pressed", x === b ? "true" : "false"); });
    statsPage.load();
  });
  // One page object per panel: each keeps only its newest answer and shows its own failure.
  var statsPage = NM.page({ host: function () { return $("flow"); }, load: function () { return fetchStats(days); }, render: paintStats });
  var pivotPage = NM.page({
    host: function () { return $("pivot"); },
    load: fetchGroup,
    render: paintGroup,
    failed: function (e) { $("group-err").textContent = e.message; },
  });
  var workloadPage = NM.page({ host: function () { return $("load"); }, load: fetchWorkload, render: paintWorkload });
  var whoPage = NM.page({ host: function () { return $("who"); }, load: fetchWho, render: paintWho });
  [statsPage, pivotPage, workloadPage, whoPage].forEach(function (page) { page.load(); });
})();
