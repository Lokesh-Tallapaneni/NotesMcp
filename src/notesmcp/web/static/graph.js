/* Tree (parent/child hierarchy) and Map (dependency columns with arrows), both from /api/v1/graph. */
(function () {
  "use strict";
  var NM = window.NM;
  var host = document.getElementById("view");
  var kind = host.getAttribute("data-kind");
  var open = {};
  var data = null;

  function byId(d) { var m = {}; (d || data).nodes.forEach(function (n) { m[n.id] = n; }); return m; }
  function due(n) {
    if (n.status === "overdue") return '<span class="due-over">' + n.days_overdue + " day" + (n.days_overdue === 1 ? "" : "s") + " overdue</span>";
    return n.due_at ? "<span>" + NM.esc(NM.day(n.due_at)) + "</span>" : "";
  }

  var filter = "all";
  var LOOSE_PAGE = 200, looseShown = LOOSE_PAGE;
  var LEGEND = [["done", "Done"], ["overdue", "Overdue"], ["waiting", "Waiting"], ["open", "Open"], ["placeholder", "Not synced"]];

  function links(d) {
    d = d || data;
    var map = byId(d), blockers = {}, holds = {};
    d.blocks.forEach(function (e) {
      if (!map[e[0]] || !map[e[1]]) return;
      (blockers[e[1]] = blockers[e[1]] || []).push(map[e[0]]);
      (holds[e[0]] = holds[e[0]] || []).push(map[e[1]]);
    });
    return { map: map, blockers: blockers, holds: holds };
  }
  function names(list) { return list.map(function (x) { return NM.title(x.title); }).join(", "); }

  /* ---------------- tree ---------------- */
  function renderTree() {
    var L = links(), kids = {}, roots = [];
    data.nodes.forEach(function (n) {
      if (n.parent_id && L.map[n.parent_id]) (kids[n.parent_id] = kids[n.parent_id] || []).push(n);
      else roots.push(n);
    });
    function tally(n) {
      var t = { done: 0, total: 0 };
      (kids[n.id] || []).forEach(function (c) { var x = tally(c); t.total += 1 + x.total; t.done += (c.status === "done" ? 1 : 0) + x.done; });
      return t;
    }
    var keep = null;
    if (filter === "attention") {
      keep = {};
      var mark = function (n) { var hit = n.status === "overdue" || n.status === "waiting"; (kids[n.id] || []).forEach(function (c) { if (mark(c)) hit = true; }); if (hit) keep[n.id] = true; return hit; };
      roots.forEach(mark);
    }
    // With one source the Source column would be empty on every row, so it is left out.
    var manySources = !!(NM.sourceNames && NM.sourceNames.length > 1);
    function row(n, depth) {
      var c = kids[n.id] || [], t = tally(n);
      var toggle = c.length ? '<button class="btn quiet" style="min-height:0;height:24px;padding:0 6px" data-toggle="' + n.id + '" aria-expanded="' + !!open[n.id] + '" aria-label="Toggle ' + NM.title(n.title) + '">' + (open[n.id] ? "▾" : "▸") + "</button>" : '<span style="display:inline-block;width:30px"></span>';
      var prog = t.total ? '<div style="display:flex;gap:8px;align-items:center"><div class="bar" style="width:100px" aria-hidden="true"><i class="pos" style="width:' + Math.round(t.done / t.total * 100) + '%"></i></div><span class="nums meta" style="white-space:nowrap">' + t.done + " / " + t.total + "</span></div>" : "";
      var bl = L.blockers[n.id] || [], hd = L.holds[n.id] || [];
      var rel = (bl.length ? "<div>Waits on " + names(bl) + "</div>" : "") + (hd.length ? "<div>Holds up " + names(hd) + "</div>" : "");
      return '<tr><td style="padding-left:' + (14 + depth * 22) + 'px"><div style="display:flex;align-items:center;gap:6px">' + toggle + NM.status(n.status) + '<a class="title" href="/item/' + encodeURIComponent(n.id) + '">' + NM.title(n.title) + "</a>" + '<span class="meta">' + (n.status === "placeholder" ? "not synced" : n.is_task ? "Task" : "Note") + "</span>" + "</div></td><td class=\"t-prog\">" + prog + '</td><td class="nums">' + due(n) + '</td><td class="meta t-rel">' + rel + "</td>" + (manySources ? "<td>" + NM.srcTag(n.source, n.ref) + "</td>" : "") + "</tr>";
    }
    function walk(n, depth) {
      if (keep && !keep[n.id]) return "";
      var out = row(n, depth);
      if (open[n.id]) out += (kids[n.id] || []).map(function (x) { return walk(x, depth + 1); }).join("");
      return out;
    }
    var withKids = roots.filter(function (n) { return kids[n.id]; });
    var loose = roots.filter(function (n) { return !kids[n.id] && (!keep || keep[n.id]); });
    document.getElementById("sub").textContent = "Epics, features, stories and tasks. Progress counts the tasks underneath.";
    var body = withKids.map(function (n) { return walk(n, 0); }).join("");
    if (loose.length) {
      var cols = manySources ? 5 : 4;
      body += '<tr><td colspan="' + cols + '" style="background:var(--sidebar)"><button class="btn quiet" style="min-height:0;height:24px;padding:0 6px" data-toggle="__loose" aria-expanded="' + !!open.__loose + '">' + (open.__loose ? "▾" : "▸") + '</button> <b>No parent</b> <span class="meta">' + loose.length + " items</span></td></tr>";
      // Thousands of rows at once freeze the page; draw them a page at a time, like the Tasks list.
      if (open.__loose) {
        body += loose.slice(0, looseShown).map(function (n) { return row(n, 0); }).join("");
        if (loose.length > looseShown) body += '<tr><td colspan="' + cols + '"><div class="load-more"><button type="button" class="btn" data-more-loose>Show ' + Math.min(LOOSE_PAGE, loose.length - looseShown) + ' more</button><span class="meta"> ' + looseShown + " of " + loose.length + " shown</span></div></td></tr>";
      }
    }
    var legend = '<div style="display:flex;gap:16px;flex-wrap:wrap;margin:0 0 14px">' + LEGEND.map(function (l) { return '<span style="display:inline-flex;gap:6px;align-items:center" class="meta">' + NM.status(l[0]) + l[1] + "</span>"; }).join("") + "</div>";
    host.innerHTML = body ? legend + '<section class="panel" style="overflow:auto"><table class="grid tree-grid"><thead><tr><th>Work item</th><th>Progress</th><th>Due</th><th>Waits on · holds up</th>' + (manySources ? "<th>Source</th>" : "") + '</tr></thead><tbody>' + body + '</tbody></table></section><p class="meta" style="padding:12px 4px">Checklist tasks inside a story roll up into its progress here.</p>' : legend + '<div class="panel"><div class="empty">' + (keep ? "Nothing needs attention." : "Nothing here yet. Give an item a parent to see a hierarchy.") + "</div></div>";
    document.querySelectorAll("[data-filter]").forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-filter") === filter ? "true" : "false"); });
  }

  /* ---------------- map ---------------- */
  var MAX_CARDS = 120;
  var COLS = ["Can start now or in progress", "Waiting", "Waiting on waiting items"];
  /* ---------------- map controls: Graph / List and a project filter ---------------- */
  var narrow = window.matchMedia("(max-width: 600px)").matches, view = narrow ? "list" : "graph", project = "";
  /* A large map starts as one card per project (from /graph?clusters=1); Expand loads that project. */
  var clusters = null;
  function clusterCards() {
    var c = clusters;
    document.getElementById("sub").textContent = c.total + " items have dependencies, too many for one board. Pick a project to see its map.";
    return '<div class="cluster-grid" role="list">' + c.clusters.map(function (k) {
      var key = k.project_id || "none";
      return '<article class="panel cluster-card" role="listitem" aria-labelledby="cl-' + NM.esc(key) + '"><h2 class="h2" id="cl-' + NM.esc(key) + '">' + NM.esc(k.path) + '</h2>' +
        '<p class="meta">' + k.nodes + (k.nodes === 1 ? " item" : " items") + " · " + k.open + " open · " +
        '<span class="' + (k.blocked ? "due-wait" : "") + '">' + k.blocked + " waiting</span>" + (k.overdue ? ' · <span class="due-over">' + k.overdue + " overdue</span>" : "") + "</p>" +
        '<button type="button" class="btn" data-expand="' + NM.esc(key) + '">Expand<span class="sr-only"> ' + NM.esc(k.path) + "</span></button></article>";
    }).join("") + "</div>";
  }
  function scoped() {
    if (!project || data.view === "map" && data.project) return data;
    var keep = {};
    data.nodes.forEach(function (n) { if (n.project_id === project) keep[n.id] = true; });
    return { nodes: data.nodes.filter(function (n) { return keep[n.id]; }), blocks: data.blocks.filter(function (e) { return keep[e[0]] && keep[e[1]]; }) };
  }
  function listView(related, blockers, L) {
    var rows = related.filter(function (n) { return (blockers[n.id] || []).length; }).map(function (n) {
      return "<tr><td>" + NM.status(n.status) + ' <a class="title" href="/item/' + encodeURIComponent(n.id) + '">' + NM.title(n.title) + '</a></td><td class="meta">waits on</td><td>' + (blockers[n.id] || []).map(function (b) { return '<a class="link" href="/item/' + encodeURIComponent(b) + '">' + NM.title(L.map[b].title) + "</a>"; }).join(", ") + "</td></tr>";
    }).join("");
    return '<div class="panel"><table class="grid"><thead><tr><th>Item</th><th></th><th>Must finish first</th></tr></thead><tbody>' + rows + "</tbody></table></div>" + (narrow ? '<p class="meta" style="margin-top:12px">The graph view needs a wider screen.</p>' : "");
  }

  function renderMap() {
    if (clusters && !data) { host.innerHTML = clusterCards(); return; }
    var D = scoped(), L = links(D), blockers = {}, hasEdge = {};
    D.blocks.forEach(function (e) {
      if (!L.map[e[0]] || !L.map[e[1]]) return;
      (blockers[e[1]] = blockers[e[1]] || []).push(e[0]);
      hasEdge[e[0]] = hasEdge[e[1]] = true;
    });
    var related = D.nodes.filter(function (n) { return hasEdge[n.id]; });
    var unrelated = D.nodes.length - related.length;
    document.getElementById("sub").textContent = "What must finish before what. Read left to right.";
    var back = clusters ? '<p style="margin:0 0 12px"><button type="button" class="btn quiet" data-clusters>← All projects</button></p>' : "";
    if (!related.length) { host.innerHTML = '<div class="panel"><div class="empty">No dependencies' + (project ? " in this project" : " yet") + '. Mark one item as blocking another to see the map.</div></div>'; return; }
    if (view === "list") { host.innerHTML = back + listView(related, blockers, L); return; }
    var depth = {};
    function d(id, seen) {
      if (depth[id] != null) return depth[id];
      if (seen[id]) return 0;
      seen[id] = true;
      var bs = blockers[id] || [];
      depth[id] = bs.length ? 1 + Math.max.apply(null, bs.map(function (b) { return d(b, seen); })) : 0;
      return depth[id];
    }
    related.forEach(function (n) { d(n.id, {}); });
    var tail = related.reduce(function (a, b) { return depth[b.id] > depth[a.id] ? b : a; }, related[0]);
    var chain = [tail], onChain = {};
    onChain[tail.id] = true;
    while ((blockers[chain[chain.length - 1].id] || []).length) {
      var cur = chain[chain.length - 1], best = null;
      blockers[cur.id].forEach(function (b) { if (!best || depth[b] > depth[best]) best = b; });
      if (onChain[best]) break;
      onChain[best] = true;
      chain.push(L.map[best]);
    }
    var hot = {};
    for (var k = 0; k + 1 < chain.length; k++) hot[chain[k + 1].id + ">" + chain[k].id] = true;
    var banner = "";
    if (chain.length > 1) {
      var pieces = chain.map(function (n, idx) {
        var chip = '<a class="btn" style="gap:6px;text-decoration:none" href="/item/' + encodeURIComponent(n.id) + '">' + NM.status(n.status) + NM.title(n.title) + (n.status === "overdue" ? ' <span class="meta due-over">' + n.days_overdue + " days</span>" : "") + "</a>";
        return chip + (idx < chain.length - 1 ? '<span class="meta">' + (idx === chain.length - 2 ? "stuck on" : "waits on") + "</span>" : "");
      });
      banner = '<div class="panel" style="padding:14px 16px;margin-bottom:16px;border-color:var(--signal)"><div style="color:var(--signal);font-weight:600;font-size:16px;margin-bottom:10px">Longest wait · ' + chain.length + ' steps</div><div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">' + pieces.join("") + "</div></div>";
    }
    // A board of hundreds of cards is tens of thousands of pixels tall; draw the ones that matter most.
    var drawn = related;
    if (related.length > MAX_CARDS) {
      var weight = function (n) { return (onChain[n.id] ? 1e6 : 0) + (n.status === "overdue" ? 1e4 : 0) + (L.holds[n.id] || []).length * 100 + depth[n.id]; };
      drawn = related.slice().sort(function (a, b) { return weight(b) - weight(a); }).slice(0, MAX_CARDS);
    }
    var cols = [];
    drawn.forEach(function (n) { var c = Math.min(depth[n.id], 2); (cols[c] = cols[c] || []).push(n); });
    var W = 240, H = 84, GX = 100, GY = 20, TOP = 34, pos = {}, boxes = "", heads = "";
    for (var ci = 0; ci < cols.length; ci++) {
      if (!cols[ci]) continue;
      heads += '<text x="' + (20 + ci * (W + GX)) + '" y="20" font-size="12" font-weight="500" fill="var(--ink-2)">' + COLS[ci] + "</text>";
      cols[ci].forEach(function (n, ri) {
        var x = 20 + ci * (W + GX), y = TOP + ri * (H + GY);
        pos[n.id] = { x: x, y: y };
        var color = n.status === "overdue" ? "var(--signal)" : n.status === "waiting" ? "var(--wait)" : n.status === "done" ? "var(--positive)" : "var(--line-strong)";
        var t = NM.clip(NM.plainTitle(n.title), 23);
        var l2 = n.status === "overdue" ? n.days_overdue + " days overdue" : n.waiting_on ? "Waits on " + n.waiting_on : n.due_at ? NM.day(n.due_at) : "No due date";
        var l3 = (L.holds[n.id] || []).length ? "Holds up " + L.holds[n.id].length : "";
        boxes += '<a href="/item/' + encodeURIComponent(n.id) + '"><rect x="' + x + '" y="' + y + '" width="' + W + '" height="' + H + '" rx="8" fill="var(--surface)" stroke="' + color + '" stroke-width="' + (n.status === "open" ? 1 : 2) + '"/>' +
          NM.status(n.status).replace("<svg ", '<svg x="' + (x + 12) + '" y="' + (y + 12) + '" width="16" height="16" ') +
          '<text x="' + (x + 34) + '" y="' + (y + 26) + '" font-size="14" font-weight="500" fill="var(--ink)">' + NM.esc(t) + "</text>" +
          '<text x="' + (x + 14) + '" y="' + (y + 48) + '" font-size="12" fill="' + (n.status === "overdue" ? "var(--signal)" : "var(--ink-2)") + '">' + NM.esc(l2) + "</text>" +
          '<text x="' + (x + 14) + '" y="' + (y + 68) + '" font-size="12" fill="var(--ink-3)">' + NM.esc(l3) + "</text></a>";
      });
    }
    var arrows = "";
    D.blocks.forEach(function (e) {
      var a = pos[e[0]], b = pos[e[1]];
      if (!a || !b) return;
      var isHot = hot[e[0] + ">" + e[1]];
      var x1 = a.x + W, y1 = a.y + H / 2, x2 = b.x, y2 = b.y + H / 2, mx = (x1 + x2) / 2;
      // Both cards in one column: loop out to the right instead of cutting back across the cards.
      var shape = a.x === b.x
        ? "M" + x1 + " " + y1 + " C" + (x1 + GX / 2) + " " + y1 + " " + (x1 + GX / 2) + " " + y2 + " " + (x1 + 6) + " " + y2
        : "M" + x1 + " " + y1 + " C" + mx + " " + y1 + " " + mx + " " + y2 + " " + (x2 - 6) + " " + y2;
      arrows += '<path d="' + shape + '" fill="none" stroke="' + (isHot ? "var(--signal)" : "var(--ink-3)") + '" stroke-width="' + (isHot ? 2 : 1.5) + '" marker-end="url(#' + (isHot ? "arrh" : "arr") + ')"/>';
    });
    var maxRows = Math.max.apply(null, cols.map(function (c) { return (c || []).length; }));
    var width = 40 + cols.length * (W + GX), height = TOP + 20 + maxRows * (H + GY);
    var key = '<div style="display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap;padding:12px 4px" class="meta"><span style="display:inline-flex;gap:16px"><span>→ Must finish first</span><span style="color:var(--signal)">→ On the longest wait</span></span><span>' + (drawn.length < related.length ? "Showing " + drawn.length + " of " + related.length + " items with dependencies: the longest wait, overdue work and the biggest blockers first. Pick a project or use List to see all." : "Showing the " + related.length + " items that have dependencies.") + (unrelated ? " " + unrelated + " others have none." : "") + "</span></div>";
    host.innerHTML = back + banner + '<div class="panel" style="overflow:auto;padding:8px"><svg viewBox="0 0 ' + width + " " + height + '" width="' + width + '" height="' + height + '" role="group" aria-label="Dependency map"><defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0 10 5 0 10z" fill="var(--ink-3)"/></marker><marker id="arrh" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0 10 5 0 10z" fill="var(--signal)"/></marker></defs>' + heads + arrows + boxes + "</svg></div>" + key;
  }

  function render() { if (kind === "tree") renderTree(); else renderMap(); }
  /* Map: a small graph comes whole (only items with dependencies); a large one as project
     clusters, and a project's own map when one is picked. */
  function loadMap() {
    var one = project ? NM.api("/api/v1/graph?view=map&project_id=" + encodeURIComponent(project)) : null;
    if (one) return one.then(function (d) { d.project = project; data = d; render(); });
    return NM.api("/api/v1/graph?clusters=1").then(function (c) {
      if (c.total > c.threshold) { clusters = c; data = null; render(); return; }
      clusters = null;
      return NM.api("/api/v1/graph?view=map").then(function (d) { data = d; render(); });
    });
  }
  function load() {
    if (kind === "map") return loadMap().then(function () { document.getElementById("err").textContent = ""; }).catch(function (e) { document.getElementById("err").textContent = "Could not load: " + e.message; });
    return NM.api("/api/v1/graph").then(function (d) { var first = !data; data = d; document.getElementById("err").textContent = ""; if (first && kind === "tree") { d.nodes.forEach(function (n) { open[n.id] = true; }); open.__loose = true; } render(); }).catch(function (e) { document.getElementById("err").textContent = "Could not load: " + e.message; });
  }

  document.addEventListener("click", function (e) {
    var t = e.target.closest("[data-toggle]");
    if (t) { var id = t.getAttribute("data-toggle"); open[id] = !open[id]; render(); return; }
    if (e.target.closest("[data-more-loose]")) { looseShown += LOOSE_PAGE; render(); return; }
    var f = e.target.closest("[data-filter]");
    if (f) { filter = f.getAttribute("data-filter"); render(); return; }
    var x = e.target.closest("[data-expand]");
    if (x) { project = x.getAttribute("data-expand"); var sel = document.getElementById("map-project"); if (sel) sel.value = project === "none" ? "" : project; load(); return; }
    if (e.target.closest("[data-clusters]")) { project = ""; data = null; var s2 = document.getElementById("map-project"); if (s2) s2.value = ""; load(); return; }
    var v = e.target.closest("[data-view]");
    if (v) { view = v.getAttribute("data-view"); document.querySelectorAll("[data-view]").forEach(function (b) { b.setAttribute("aria-pressed", String(b === v)); }); render(); return; }
    if (e.target.id === "expand" && data) { data.nodes.forEach(function (n) { open[n.id] = true; }); open.__loose = true; render(); }
    if (e.target.id === "collapse") { open = {}; render(); }
  });
  document.addEventListener("change", function (e) { if (e.target.id === "map-project") { project = e.target.value; data = null; load(); } });
  if (kind === "map") {
    document.querySelectorAll("[data-view]").forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-view") === view)); });
    NM.api("/api/v1/projects/list", { body: { include_archived: false, limit: 500 } }).then(function (r) {
      var sel = document.getElementById("map-project");
      if (sel) sel.innerHTML = '<option value="">All projects</option>' + NM.projectOptions(r.projects);
    }).catch(function () {});
  }
  load();
  var refresh = NM.live(load, 60000);
  document.addEventListener("nm:changed", refresh);
})();
