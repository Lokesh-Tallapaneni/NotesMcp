/* Insights: /api/stats rendered as bar tables and a created-vs-done chart; the range buttons re-fetch. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var projects = {};

  function bars(map, label) {
    var keys = Object.keys(map);
    if (!keys.length) return '<div class="empty">Nothing yet.</div>';
    var max = Math.max.apply(null, keys.map(function (k) { return map[k].total; })) || 1;
    return '<table class="grid"><thead><tr><th>' + label + '</th><th class="num">Open</th><th class="num">Done</th><th style="width:34%">Share</th></tr></thead><tbody>' +
      keys.sort(function (a, b) { return map[b].total - map[a].total; }).map(function (k) {
        var m = map[k];
        return "<tr><td>" + NM.esc(label === "Project" ? projects[k] || k : NM.srcCode(k) + " · " + k) + '</td><td class="num">' + m.open_all + '</td><td class="num">' + m.done + '</td><td><div class="bar"><i class="pos" style="width:' + (m.done / max * 100) + '%"></i><i style="width:' + (m.open_all / max * 100) + '%"></i></div></td></tr>';
      }).join("") + "</tbody></table>";
  }

  function chart(created, done, days) {
    var keys = [];
    for (var i = days - 1; i >= 0; i--) { var d = new Date(); d.setDate(d.getDate() - i); keys.push(d.toISOString().slice(0, 10)); }
    var max = Math.max(1, Math.max.apply(null, keys.map(function (k) { return Math.max(created[k] || 0, done[k] || 0); })));
    var W = 900, H = 190, pad = 28, bw = (W - pad) / keys.length, step = Math.ceil(keys.length / 14);
    var svg = keys.map(function (k, idx) {
      var x = pad + idx * bw, c = (created[k] || 0) / max * (H - 44), dn = (done[k] || 0) / max * (H - 44);
      return '<rect x="' + (x + 1) + '" y="' + (H - 24 - c) + '" width="' + Math.max(1, bw / 2 - 2) + '" height="' + c + '" fill="var(--line-strong)"><title>' + k + " created " + (created[k] || 0) + "</title></rect>" +
        '<rect x="' + (x + bw / 2) + '" y="' + (H - 24 - dn) + '" width="' + Math.max(1, bw / 2 - 2) + '" height="' + dn + '" fill="var(--ink)"><title>' + k + " done " + (done[k] || 0) + "</title></rect>" +
        (idx % step === 0 ? '<text x="' + (x + bw / 2) + '" y="' + (H - 8) + '" font-size="11" fill="var(--ink-3)" text-anchor="middle">' + k.slice(5) + "</text>" : "");
    }).join("");
    return '<svg class="chart" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Created versus done per day"><line x1="' + pad + '" x2="' + W + '" y1="' + (H - 24) + '" y2="' + (H - 24) + '" stroke="var(--line)"/><text x="0" y="14" font-size="11" fill="var(--ink-3)">' + max + "</text>" + svg + "</svg>";
  }

  function load(days) {
    return Promise.all([NM.api("/api/stats?days=" + days), NM.api("/api/list-projects", { body: { include_archived: true, limit: 500 } })]).then(function (r) {
      var s = r[0];
      r[1].projects.forEach(function (p) { projects[p.id] = p.name; });
      $("sub").textContent = s.total + " items in the workspace.";
      $("by-source").innerHTML = bars(s.by_source, "Source");
      $("by-project").innerHTML = bars(s.by_project, "Project");
      var cs = 0, ds = 0;
      Object.keys(s.created_per_day).forEach(function (k) { cs += s.created_per_day[k]; });
      Object.keys(s.done_per_day).forEach(function (k) { ds += s.done_per_day[k]; });
      $("lg-c").textContent = cs; $("lg-d").textContent = ds;
      $("flow").innerHTML = chart(s.created_per_day, s.done_per_day, days);
    }).catch(function (e) { $("by-source").innerHTML = '<div class="empty due-over" role="alert">Could not load: ' + NM.esc(e.message) + "</div>"; });
  }

  function group() {
    var dims = [$("g1").value];
    if ($("g2").value) dims.push($("g2").value);
    $("group-err").textContent = "";
    return NM.api("/api/summarize", { body: { group_by: dims } }).then(function (d) {
      var max = Math.max.apply(null, d.rows.map(function (r) { return r.count; })) || 1;
      $("group-out").innerHTML = d.rows.length ? '<table class="grid"><thead><tr>' + dims.map(function (x) { return "<th>" + NM.esc(x.replace("_", " ")) + "</th>"; }).join("") + '<th class="num">Items</th><th class="num">Open</th><th class="num">Overdue</th><th class="num">Waiting</th><th class="num">Done</th><th style="width:22%">Share</th></tr></thead><tbody>' + d.rows.map(function (r) {
        return "<tr>" + r.group.map(function (g) { return "<td>" + NM.esc(g) + "</td>"; }).join("") + '<td class="num">' + r.count + '</td><td class="num">' + r.open + '</td><td class="num ' + (r.overdue ? "due-over" : "muted") + '">' + r.overdue + '</td><td class="num ' + (r.waiting ? "due-wait" : "muted") + '">' + r.waiting + '</td><td class="num">' + r.done + '</td><td><div class="bar"><i style="width:' + Math.round(r.count / max * 100) + '%"></i></div></td></tr>';
      }).join("") + "</tbody></table>" : '<div class="empty">Nothing to group yet.</div>';
    }).catch(function (e) { $("group-err").textContent = e.message; });
  }
  document.addEventListener("change", function (e) {
    if (e.target.id === "g1" || e.target.id === "g2") {
      if ($("g2").value === $("g1").value) $("g2").value = "";
      group();
    }
  });

  var days = 14;
  document.addEventListener("click", function (e) {
    var b = e.target.closest("#range button");
    if (!b) return;
    days = parseInt(b.getAttribute("data-days"), 10);
    document.querySelectorAll("#range button").forEach(function (x) { x.setAttribute("aria-pressed", x === b ? "true" : "false"); });
    load(days);
  });
  load(days);
  group();
  var refresh = NM.live(function () { load(days); group(); }, 60000);
  document.addEventListener("nm:changed", refresh);
})();
