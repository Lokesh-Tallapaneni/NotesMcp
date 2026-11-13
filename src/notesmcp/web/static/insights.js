/* Insights: /api/v1/queries/stats rendered as bar tables and a created-vs-done chart; the range buttons re-fetch. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var projects = {};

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
  function pivotHtml(list, label) {
    if (!list.length) return '<div class="empty">No open tasks yet.</div>';
    var max = Math.max.apply(null, list.map(function (m) { return Math.max(m.overdue, m.waiting, m.open); })) || 1;
    var tot = { overdue: 0, waiting: 0, open: 0, total: 0 };
    var body = list.map(function (m) {
      COLS.forEach(function (c) { tot[c[0]] += m[c[0]]; }); tot.total += m.total;
      return "<tr><td>" + NM.esc(label === "Source" ? NM.srcName(m.name) : m.name) + "</td>" + COLS.map(function (c) {
        var n = m[c[0]];
        return '<td class="num">' + (n ? '<span style="display:block;padding:4px 8px;border-radius:4px;background:color-mix(in srgb,var(--ink) ' + Math.round(8 + 14 * n / max) + '%,transparent)">' + n + "</span>" : '<span class="meta" aria-label="0">·</span>') + "</td>";
      }).join("") + '<td class="num"><b>' + m.total + "</b></td></tr>";
    }).join("");
    return '<table class="grid grid-tight"><thead><tr><th>' + NM.esc(label) + "</th>" + COLS.map(function (c) { return '<th class="num">' + c[1] + "</th>"; }).join("") + '<th class="num">Total</th></tr></thead><tbody>' + body +
      '</tbody><tfoot><tr><td><b>Total</b></td>' + COLS.map(function (c) { return '<td class="num"><b>' + tot[c[0]] + "</b></td>"; }).join("") + '<td class="num"><b>' + tot.total + "</b></td></tr></tfoot></table>";
  }
  function csv(list, label) {
    var q = function (v) { return /[",\n]/.test(String(v)) ? '"' + String(v).replace(/"/g, '""') + '"' : String(v); };
    return [[label].concat(COLS.map(function (c) { return c[1]; }), ["Total"])].concat(list.map(function (m) { return [m.name, m.overdue, m.waiting, m.open, m.total]; })).map(function (r) { return r.map(q).join(","); }).join("\n") + "\n";
  }
  var STATUS_COLOR = { overdue: "var(--signal)", waiting: "var(--wait)", open: "var(--line-strong)" };
  function loadWorkload() {
    return NM.api("/api/v1/queries/summarize", { body: { group_by: ["source", "status"], is_task: true } }).then(function (d) {
      var list = pivot(d.rows);
      var max = list.length ? list[0].total : 1;
      $("load").innerHTML = list.length ? list.map(function (m) {
        return '<div style="display:grid;grid-template-columns:140px 1fr 40px;gap:12px;align-items:center;padding:8px 0"><span>' + NM.esc(NM.srcName(m.name)) + '</span><div class="bar" role="img" aria-label="' + m.overdue + " overdue, " + m.waiting + " waiting, " + m.open + ' ready" style="display:flex;overflow:hidden">' + COLS.map(function (c) { return m[c[0]] ? '<i style="width:' + (m[c[0]] / max * 100) + "%;background:" + STATUS_COLOR[c[0]] + '"></i>' : ""; }).join("") + '</div><b class="num">' + m.total + "</b></div>";
      }).join("") : '<div class="empty">No open tasks yet.</div>';
    }).catch(function (e) { $("load").innerHTML = '<div class="empty due-over" role="alert">Could not load: ' + NM.esc(e.message) + "</div>"; });
  }
  function loadWho() {
    return NM.api("/api/v1/activity/feed?limit=200").then(function (d) {
      var since = Date.now() - 7 * 864e5, a = 0, y = 0, accepted = 0, waiting = 0, reverted = 0;
      d.events.forEach(function (e) {
        if (e.refused || new Date(e.at).getTime() < since) return;
        if (e.is_agent) { a++; if (e.review === "accepted") accepted++; else if (e.review === "reverted") reverted++; else if (e.diff) waiting++; } else y++;
      });
      var max = Math.max(a, y, 1);
      var row = function (label, n, color) { return '<div style="display:grid;grid-template-columns:90px 1fr 36px;gap:12px;align-items:center;padding:8px 0"><span>' + label + '</span><div class="bar"><i style="width:' + (n / max * 100) + "%;background:" + color + '"></i></div><b class="num">' + n + "</b></div>"; };
      $("who").innerHTML = row("Agents", a, "var(--agent)") + row("You", y, "var(--ink)") + '<p class="meta" style="margin-top:12px">Agent changes: ' + accepted + " accepted, " + waiting + " waiting for review, " + reverted + " reverted.</p>";
    }).catch(function (e) { $("who").innerHTML = '<div class="empty due-over" role="alert">Could not load: ' + NM.esc(e.message) + "</div>"; });
  }

  function chart(created, done, days, W) {
    var weeks = Math.max(1, Math.ceil(days / 7)), buckets = [];
    for (var w = weeks - 1; w >= 0; w--) {
      var b = { c: 0, d: 0, label: "" };
      for (var k = 6; k >= 0; k--) {
        var day = new Date(); day.setDate(day.getDate() - w * 7 - k);
        var key = day.toISOString().slice(0, 10);
        b.c += created[key] || 0; b.d += done[key] || 0;
        if (k === 6) b.label = day.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
      }
      buckets.push(b);
    }
    var max = Math.max(1, Math.max.apply(null, buckets.map(function (x) { return Math.max(x.c, x.d); })));
    var H = 220, base = H - 34, top = 26, slot = W / buckets.length, bw = Math.min(26, slot / 3);
    var bars = buckets.map(function (x, idx) {
      var cx = slot * idx + slot / 2, ch = x.c / max * (base - top), dh = x.d / max * (base - top);
      return '<rect x="' + (cx - bw - 1) + '" y="' + (base - ch) + '" width="' + bw + '" height="' + ch + '" fill="var(--line-strong)"><title>Created ' + x.c + "</title></rect>" +
        '<rect x="' + (cx + 1) + '" y="' + (base - dh) + '" width="' + bw + '" height="' + dh + '" fill="var(--ink)"><title>Done ' + x.d + "</title></rect>" +
        '<text x="' + (cx - bw / 2 - 1) + '" y="' + (base - ch - 6) + '" font-size="13" font-style="italic" fill="var(--ink-2)" text-anchor="middle">' + x.c + "</text>" +
        '<text x="' + (cx + bw / 2 + 1) + '" y="' + (base - dh - 6) + '" font-size="13" font-style="italic" fill="var(--ink-2)" text-anchor="middle">' + x.d + "</text>" +
        '<text x="' + cx + '" y="' + (H - 10) + '" font-size="13" fill="var(--ink-2)" text-anchor="middle">' + NM.esc(x.label) + "</text>";
    }).join("");
    return '<svg class="chart" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Created versus done per week">' + '<line x1="0" x2="' + W + '" y1="' + base + '" y2="' + base + '" stroke="var(--ink)"/>' + bars + "</svg>";
  }

  function load(days) {
    return Promise.all([NM.api("/api/v1/queries/stats?days=" + days), NM.api("/api/v1/projects/list", { body: { include_archived: true, limit: 500 } })]).then(function (r) {
      var s = r[0];
      r[1].projects.forEach(function (p) { projects[p.id] = p.name; });
      var cs = 0, ds = 0;
      Object.keys(s.created_per_day).forEach(function (k) { cs += s.created_per_day[k]; });
      Object.keys(s.done_per_day).forEach(function (k) { ds += s.done_per_day[k]; });
      $("lg-c").textContent = cs; $("lg-d").textContent = ds;
      NM.fitChart($("flow"), function (width) { return chart(s.created_per_day, s.done_per_day, days, width); });
      $("flow-note").textContent = cs > ds ? "More is coming in than going out: " + cs + " created and " + ds + " done." : cs + " created and " + ds + " done.";
    }).catch(function (e) { $("flow").innerHTML = '<div class="empty due-over" role="alert">Could not load: ' + NM.esc(e.message) + "</div>"; });
  }

  var LABELS = { project: "Project", assignee: "Assignee", source: "Source", tag: "Tag", due_week: "Due" };
  function group() {
    var dim = $("g1").value;
    $("group-err").textContent = "";
    return NM.api("/api/v1/queries/summarize", { body: { group_by: [dim, "status"], is_task: true } }).then(function (d) {
      pivotRows = pivot(d.rows);
      $("pivot").innerHTML = pivotHtml(pivotRows, LABELS[dim]);
      var total = pivotRows.reduce(function (n, m) { return n + m.total; }, 0);
      $("sub").textContent = "Group open work any way you like. Every number comes from the same " + total + " open task" + (total === 1 ? "" : "s") + ".";
    }).catch(function (e) { $("group-err").textContent = e.message; });
  }
  document.addEventListener("change", function (e) {
    if (e.target.id === "g1") group();
  });

  var days = 28;
  document.addEventListener("click", function (e) {
    if (e.target.id === "export-csv") {
      var blob = new Blob([csv(pivotRows, LABELS[$("g1").value])], { type: "text/csv" }), a = document.createElement("a");
      a.href = URL.createObjectURL(blob); a.download = "open-work-by-" + $("g1").value + ".csv"; a.click(); URL.revokeObjectURL(a.href);
      return;
    }
    var b = e.target.closest("#range button");
    if (!b) return;
    days = parseInt(b.getAttribute("data-days"), 10);
    document.querySelectorAll("#range button").forEach(function (x) { x.setAttribute("aria-pressed", x === b ? "true" : "false"); });
    load(days);
  });
  function everything() { return Promise.all([load(days), group(), loadWorkload(), loadWho()]); }
  everything();
  var refresh = NM.live(everything, 60000);
  document.addEventListener("nm:changed", refresh);
})();
