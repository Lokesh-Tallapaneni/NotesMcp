/* Tree (parent/child hierarchy) and Map (dependency columns with arrows), both from /api/graph-view. */
(function () {
  "use strict";
  var NM = window.NM;
  var host = document.getElementById("view");
  var kind = host.getAttribute("data-kind");
  var open = {};
  var data = null;

  function byId() { var m = {}; data.nodes.forEach(function (n) { m[n.id] = n; }); return m; }
  function due(n) {
    if (n.status === "overdue") return '<span class="due-over">' + n.days_overdue + " day" + (n.days_overdue === 1 ? "" : "s") + " overdue</span>";
    return n.due_at ? "<span>" + NM.esc(NM.day(n.due_at)) + "</span>" : "";
  }

  /* ---------------- tree ---------------- */
  function renderTree() {
    var map = byId(), kids = {}, roots = [];
    data.nodes.forEach(function (n) {
      if (n.parent_id && map[n.parent_id]) (kids[n.parent_id] = kids[n.parent_id] || []).push(n);
      else roots.push(n);
    });
    var withKids = roots.filter(function (n) { return kids[n.id]; });
    var loose = roots.filter(function (n) { return !kids[n.id]; });
    function node(n, depth) {
      var c = kids[n.id] || [];
      var done = c.filter(function (x) { return x.status === "done"; }).length;
      var toggle = c.length ? '<button class="btn quiet" style="min-height:0;height:24px;padding:0 6px" data-toggle="' + n.id + '" aria-expanded="' + !!open[n.id] + '" aria-label="Toggle ' + NM.esc(n.title) + '">' + (open[n.id] ? "▾" : "▸") + "</button>" : '<span style="width:30px"></span>';
      var row = '<div class="row" style="padding:4px 14px 4px ' + (14 + depth * 22) + 'px;min-height:40px">' + toggle + NM.status(n.status) + '<div class="grow"><a class="title" href="/item/' + n.id + '">' + NM.esc(n.title) + '</a></div><span class="meta">' + due(n) + (c.length ? " · " + done + "/" + c.length + " done" : "") + "</span>" + NM.srcTag(n.source, "") + "</div>";
      return row + (open[n.id] ? c.map(function (x) { return node(x, depth + 1); }).join("") : "");
    }
    document.getElementById("sub").textContent = data.nodes.length + " items · " + withKids.length + " with children";
    var html = withKids.map(function (n) { return node(n, 0); }).join("");
    if (loose.length) {
      var key = "__loose";
      html += '<div class="group-head"><button class="btn quiet" style="min-height:0;height:24px;padding:0 6px" data-toggle="' + key + '" aria-expanded="' + !!open[key] + '">' + (open[key] ? "▾" : "▸") + "</button><span>Items without a parent</span><span class=\"muted\">" + loose.length + "</span></div>";
      if (open[key]) html += loose.map(function (n) { return node(n, 0); }).join("");
    }
    host.innerHTML = html || '<div class="empty">Nothing here yet. Give an item a parent to see a hierarchy.</div>';
  }

  /* ---------------- map ---------------- */
  function renderMap() {
    var map = byId(), blockers = {}, hasEdge = {};
    data.blocks.forEach(function (e) {
      if (!map[e[0]] || !map[e[1]]) return;
      (blockers[e[1]] = blockers[e[1]] || []).push(e[0]);
      hasEdge[e[0]] = hasEdge[e[1]] = true;
    });
    var related = data.nodes.filter(function (n) { return hasEdge[n.id]; });
    var unrelated = data.nodes.length - related.length;
    document.getElementById("sub").textContent = related.length + " connected items" + (unrelated ? " · " + unrelated + " unrelated hidden" : "");
    if (!related.length) { host.innerHTML = '<div class="empty">No dependencies yet. Mark one item as blocking another to see the map.</div>'; return; }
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
    var cols = [];
    related.forEach(function (n) { (cols[depth[n.id]] = cols[depth[n.id]] || []).push(n); });
    var W = 220, H = 52, GX = 90, GY = 18, pos = {};
    var svgBoxes = "";
    cols.forEach(function (col, ci) {
      (col || []).forEach(function (n, ri) {
        var x = 20 + ci * (W + GX), y = 20 + ri * (H + GY);
        pos[n.id] = { x: x, y: y };
        var color = n.status === "overdue" ? "var(--signal)" : n.status === "waiting" ? "var(--wait)" : n.status === "done" ? "var(--positive)" : "var(--line-strong)";
        svgBoxes += '<a href="/item/' + n.id + '"><rect x="' + x + '" y="' + y + '" width="' + W + '" height="' + H + '" rx="6" fill="var(--surface)" stroke="' + color + '" stroke-width="' + (n.status === "open" ? 1 : 2) + '"/>' +
          '<text x="' + (x + 12) + '" y="' + (y + 22) + '" font-size="13" font-weight="500" fill="var(--ink)">' + NM.esc(n.title.length > 28 ? n.title.slice(0, 27) + "…" : n.title) + "</text>" +
          '<text x="' + (x + 12) + '" y="' + (y + 40) + '" font-size="12" fill="' + (n.status === "overdue" ? "var(--signal)" : "var(--ink-3)") + '">' + NM.esc({ overdue: n.days_overdue + " days overdue", waiting: "Waiting on " + n.waiting_on, done: "Done", open: "Open", placeholder: "Not synced" }[n.status] || "") + "</text></a>";
      });
    });
    var arrows = "";
    data.blocks.forEach(function (e) {
      var a = pos[e[0]], b = pos[e[1]];
      if (!a || !b) return;
      var x1 = a.x + W, y1 = a.y + H / 2, x2 = b.x, y2 = b.y + H / 2, mx = (x1 + x2) / 2;
      arrows += '<path d="M' + x1 + " " + y1 + " C" + mx + " " + y1 + " " + mx + " " + y2 + " " + (x2 - 6) + " " + y2 + '" fill="none" stroke="var(--ink-3)" stroke-width="1.5" marker-end="url(#arr)"/>';
    });
    var maxRows = Math.max.apply(null, cols.map(function (c) { return (c || []).length; }));
    var width = 40 + cols.length * (W + GX), height = 40 + maxRows * (H + GY);
    host.innerHTML = '<div class="meta" style="padding:10px 14px">Arrows point from the item that blocks to the item it holds up.</div><svg viewBox="0 0 ' + width + " " + height + '" width="' + width + '" height="' + height + '" role="img" aria-label="Dependency map"><defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0 10 5 0 10z" fill="var(--ink-3)"/></marker></defs>' + arrows + svgBoxes + "</svg>";
  }

  function render() { if (kind === "tree") renderTree(); else renderMap(); }
  function load() {
    return NM.api("/api/graph-view").then(function (d) { data = d; document.getElementById("err").textContent = ""; render(); }).catch(function (e) { document.getElementById("err").textContent = "Could not load: " + e.message; });
  }

  document.addEventListener("click", function (e) {
    var t = e.target.closest("[data-toggle]");
    if (t) { var id = t.getAttribute("data-toggle"); open[id] = !open[id]; render(); return; }
    if (e.target.id === "expand" && data) { data.nodes.forEach(function (n) { open[n.id] = true; }); open.__loose = true; render(); }
    if (e.target.id === "collapse") { open = {}; render(); }
  });
  load();
  var refresh = NM.live(load, 60000);
  document.addEventListener("nm:changed", refresh);
})();
