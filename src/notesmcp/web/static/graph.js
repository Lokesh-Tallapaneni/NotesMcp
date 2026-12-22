/* Tree (parent/child hierarchy, from the tree route a level at a time) and Map (dependency columns, from the graph map views). */
(function () {
  "use strict";
  var NM = window.NM;
  var host = document.getElementById("view");
  var kind = host.getAttribute("data-kind");
  var open = {};
  var data = null;

  function byId(d) { var m = {}; (d || data).nodes.forEach(function (n) { m[n.id] = n; }); return m; }
  // A note is drawn as a page, as in Inbox and Search: the ring means an open task.
  function icon(n) { return n.status === "placeholder" ? NM.status("placeholder") : NM.itemIcon(n, n); }
  function due(n) {
    if (n.status === "overdue") return '<span class="due-over">' + NM.overdueLabel(n.days_overdue) + "</span>";
    return n.due_at ? "<span>" + NM.esc(NM.day(n.due_at)) + "</span>" : "";
  }

  /* The project, Map's Graph or List and Tree's Needs attention live in the address, so a reload or a
     shared link (the project page opens /tree?project=…) shows the same thing. */
  var address = new URLSearchParams(location.search);
  var filter = address.get("show") === "attention" ? "attention" : "all";
  var treeQ = (address.get("q") || "").trim();
  var MAP_ZOOM_MIN = 0.4, MAP_ZOOM_MAX = 2.5, MAP_ZOOM_STEP = 1.25, MAP_ZOOM_KEY = "nm.mapZoom";
  // The zoom you pick is there on your next visit.
  var mapZoom = (function () {
    var kept = 1;
    try { kept = Number(localStorage.getItem(MAP_ZOOM_KEY)) || 1; } catch (e) { kept = 1; }
    return Math.max(MAP_ZOOM_MIN, Math.min(MAP_ZOOM_MAX, kept));
  })();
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
  /* The tree is read one level at a time from the tree route: the top level first (200 a page),
     an item's children when it is opened, each with "N more". */
  var TREE_PAGE = 200;
  // A small tree opens fully on first load, as before paging; a large one starts collapsed.
  var TREE_OPEN_ALL = 20;
  // A project, filter or refresh starts a new tree object; a child or "No parent" answer for an older one is dropped.
  function newTree(autoOpen) { return { top: null, loose: null, kids: {}, loading: {}, autoOpen: autoOpen || 0 }; }
  var tree = newTree();
  function openSmall(nodes) {
    nodes.forEach(function (n) {
      if (n.children && tree.autoOpen > 0 && !(n.id in open)) { tree.autoOpen--; open[n.id] = true; fetchKids(n.id, false); }
    });
  }
  function treeQuery(extra, cursor) {
    return Object.assign({ limit: TREE_PAGE, attention: filter === "attention" ? "true" : null, project_id: project || null, q: treeQ || null, cursor: cursor }, extra);
  }
  // Under a search the rows on the way to a match open by themselves.
  function openMatches(nodes) {
    if (!treeQ) return;
    nodes.forEach(function (n) { if (n.match_below && !open[n.id]) { open[n.id] = true; fetchKids(n.id, false); } });
  }
  function addPage(slot, d) {
    if (!slot) return { nodes: d.items, next: d.next_cursor, total: d.total, loose_total: d.loose_total };
    slot.nodes = slot.nodes.concat(d.items); slot.next = d.next_cursor; slot.total = d.total;
    return slot;
  }
  // One page of rows under ``key`` (a parent id, or "__loose"), written only into the tree that asked.
  // ``quiet`` leaves the drawing to the caller, which draws once after a batch of parts.
  function fetchPart(key, query, put, quiet) {
    var t = tree;
    if (t.loading[key]) return Promise.resolve();
    t.loading[key] = true;
    return NM.server.graph.tree(query).then(function (d) { if (t === tree) put(d); })
      .catch(function (e) { if (t === tree) document.getElementById("err").textContent = "Could not load: " + e.message; })
      .then(function () { if (t !== tree) return; t.loading[key] = false; if (!quiet) render(); });
  }
  function fetchKids(id, more, quiet) {
    var have = tree.kids[id];
    return fetchPart(id, treeQuery({ parent_id: id }, more && have ? have.next : null), function (d) {
      tree.kids[id] = more ? addPage(have, d) : addPage(null, d);
      openSmall(d.items);
      openMatches(d.items);
    }, quiet);
  }
  function fetchLoose(more, quiet) {
    var have = tree.loose;
    return fetchPart("__loose", treeQuery({ loose: "true" }, more && have ? have.next : null), function (d) {
      tree.loose = more ? addPage(have, d) : addPage(null, d);
    }, quiet);
  }
  function fetchTree(more) {
    var cursor = more && tree.top ? tree.top.next : null, first = !tree.top;
    return NM.server.graph.tree(treeQuery({}, cursor)).then(function (d) { return { d: d, more: more, first: first }; });
  }
  function paintTree(r) {
    var d = r.d, more = r.more, first = r.first;
    if (more) tree.top = addPage(tree.top, d);
    else {
      // A new answer starts a new tree, so parts still on their way for the old one are dropped.
      var shown = tree.top ? tree.scope : null;
      tree = newTree(tree.autoOpen);
      tree.scope = [project, filter, treeQ].join("|");
      tree.top = addPage(null, d);
      if (first && d.total <= TREE_OPEN_ALL) {
        tree.autoOpen = TREE_OPEN_ALL;
        if ((d.loose_total || 0) <= TREE_PAGE) open.__loose = true;
        d.items.forEach(function (n) { if (n.children) { tree.autoOpen--; open[n.id] = true; } });
      }
      if (treeQ && d.loose_total) open.__loose = true;
      openMatches(d.items);
      // A refresh re-reads what was open, so the rows a person opened stay open. A refresh of the tree on screen reads
      // them all at once and draws once, keeping the rows shown until then; a new project, filter or search draws at once.
      var batch = shown === tree.scope;
      var parts = Object.keys(open).filter(function (id) { return open[id] && id !== "__loose"; }).map(function (id) { return fetchKids(id, false, batch); });
      if (open.__loose) parts.push(fetchLoose(false, batch));
      if (batch && parts.length) {
        var asked = tree;
        Promise.all(parts).then(function () { if (asked === tree) render(); });
        return;
      }
    }
    render();
  }
  function relText(list, count, verb) {
    if (!count) return "";
    return "<div>" + verb + " " + names(list) + (count > list.length ? " and " + (count - list.length) + " more" : "") + "</div>";
  }
  function renderTree() {
    if (!tree.top) return;
    // Redrawing replaces the rows: keep keyboard focus on the toggle that was pressed.
    var active = document.activeElement, keep = active && active.getAttribute ? active.getAttribute("data-toggle") : null;
    var manySources = !!(NM.sourceNames && NM.sourceNames.length > 1), cols = manySources ? 5 : 4;
    function moreRow(attr, value, left, depth) {
      return '<tr><td colspan="' + cols + '" style="padding-left:' + (14 + depth * 22) + 'px"><div class="load-more"><button type="button" class="btn" ' + attr + '="' + NM.esc(value) + '">Show ' + Math.min(TREE_PAGE, left) + ' more</button><span class="meta"> ' + left + " not shown</span></div></td></tr>";
    }
    function row(n, depth) {
      var toggle = n.children ? '<button class="btn quiet s-54fd089" data-toggle="' + NM.esc(n.id) + '" aria-expanded="' + !!open[n.id] + '" aria-label="Toggle ' + NM.title(n.title) + '">' + (open[n.id] ? "▾" : "▸") + "</button>" : '<span class="s-8526a24"></span>';
      // An empty bar says nothing, so the bar is drawn once something below is done; the count stays as text.
      var bar = n.done_below ? '<div class="bar s-db4cf10" aria-hidden="true"><i class="pos" style="width:' + Math.round(n.done_below / n.total_below * 100) + '%"></i></div>' : "";
      var prog = n.total_below ? '<div class="hstack center">' + bar + '<span class="nums meta s-86abdab">' + n.done_below + " / " + n.total_below + "</span></div>" : "";
      var rel = relText(n.waits_on, n.waits_on_count, "Waits on") + relText(n.holds_up, n.holds_up_count, "Holds up");
      // On a phone the due date, ref and progress go in a meta line under the title, so the arrow, icon and title share one line.
      var phoneMeta = [due(n), NM.refTag(n.ref), n.total_below ? n.done_below + "/" + n.total_below : ""].filter(Boolean).join(" · ");
      return '<tr><td style="padding-left:' + (14 + depth * 22) + 'px"><div class="s-b88d181 tree-line">' + toggle + icon(n) + '<div class="tree-text"><a class="title link link-quiet" href="/item/' + encodeURIComponent(n.id) + '">' + NM.title(n.title) + '</a> <span class="tree-ref">' + NM.refTag(n.ref) + "</span>" + (phoneMeta ? '<div class="meta tree-meta">' + phoneMeta + "</div>" : "") + '</div></div></td><td class="t-prog">' + prog + '</td><td class="nums">' + due(n) + '</td><td class="meta t-rel">' + rel + "</td>" + (manySources ? "<td>" + NM.srcTag(n.source) + "</td>" : "") + "</tr>";
    }
    function walk(n, depth) {
      var out = row(n, depth);
      if (!open[n.id] || !n.children) return out;
      var k = tree.kids[n.id];
      if (!k) { if (!tree.loading[n.id]) fetchKids(n.id, false); return out + '<tr><td colspan="' + cols + '" class="meta" style="padding-left:' + (36 + depth * 22) + 'px">Loading…</td></tr>'; }
      out += k.nodes.map(function (c) { return walk(c, depth + 1); }).join("");
      if (k.next != null) out += moreRow("data-more-kids", n.id, k.total - k.nodes.length, depth + 1);
      return out;
    }
    var body = tree.top.nodes.map(function (n) { return walk(n, 0); }).join("");
    if (tree.top.next != null) body += moreRow("data-more-top", "1", tree.top.total - tree.top.nodes.length, 0);
    var looseTotal = tree.top.loose_total || 0;
    if (looseTotal) {
      body += '<tr><td colspan="' + cols + '" class="s-e167b7a"><button class="btn quiet s-54fd089" data-toggle="__loose" aria-expanded="' + !!open.__loose + '">' + (open.__loose ? "▾" : "▸") + '</button> <b>No parent</b> <span class="meta">' + looseTotal + " items</span></td></tr>";
      // Thousands of rows at once freeze the page: the loose items come a page at a time.
      if (open.__loose) {
        if (!tree.loose) { fetchLoose(false); body += '<tr><td colspan="' + cols + '" class="meta">Loading…</td></tr>'; }
        else {
          body += tree.loose.nodes.map(function (n) { return row(n, 0); }).join("");
          if (tree.loose.next != null) body += moreRow("data-more-loose", "1", tree.loose.total - tree.loose.nodes.length, 0);
        }
      }
    }
    var empty = treeQ ? "Nothing in the tree matches “" + NM.esc(treeQ) + "”." + ' <a class="btn quiet" href="/search?q=' + encodeURIComponent(treeQ) + '">Search everything</a>' : filter === "attention" ? "Nothing needs attention." : "Nothing here yet. Give an item a parent to see a hierarchy.";
    host.innerHTML = body ? '<section class="panel s-a632715"><table class="grid tree-grid"><thead><tr><th>Work item</th><th>Progress</th><th>Due</th><th>Waits on · holds up</th>' + (manySources ? "<th>Source</th>" : "") + '</tr></thead><tbody>' + body + "</tbody></table></section>" : '<div class="panel"><div class="empty">' + empty + "</div></div>";
    document.querySelectorAll("[data-filter]").forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-filter") === filter ? "true" : "false"); });
    if (keep) { var again = host.querySelector('[data-toggle="' + keep + '"]'); if (again) again.focus(); }
  }

  /* ---------------- map ---------------- */
  var MAX_CARDS = 120;
  // One column per step of a chain, so the map reads left to right to the last thing waiting.
  function columnHead(step) { return step === 0 ? "Can start now or in progress" : step === 1 ? "Waiting" : "Waiting · step " + (step + 1); }
  /* ---------------- map controls: Graph / List and a project filter ---------------- */
  var RAIL = NM.below("rail"), narrow = RAIL.matches, project = address.get("project") || "";
  /* A phone hides the Graph / List switch, so it always shows List; a wider screen follows the link's choice. */
  function pickedView() {
    if (narrow) return "list";
    return ["graph", "list"].indexOf(address.get("view")) >= 0 ? address.get("view") : "graph";
  }
  var view = pickedView();
  function paintViewSwitch() {
    document.querySelectorAll("[data-view]").forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-view") === view)); });
  }
  function keepAddress() {
    var q = new URLSearchParams();
    if (project) q.set("project", project);
    if (kind === "map" && address.get("view") !== null) q.set("view", view);
    if (kind === "tree" && filter === "attention") q.set("show", "attention");
    if (kind === "tree" && treeQ) q.set("q", treeQ);
    var s = q.toString();
    history.replaceState(null, "", location.pathname + (s ? "?" + s : ""));
  }
  function pickProject(id) {
    project = id;
    var sel = document.getElementById("graph-project");
    if (sel) sel.value = id;
    keepAddress();
    if (kind === "tree") { tree = newTree(); open = {}; }
    else data = null;
    load();
  }
  /* A large map starts as one card per project (from /api/ui/map/clusters); Expand loads that project. */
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
      return '<tr><td><div class="map-line">' + icon(n) + '<a class="title link link-quiet" href="/item/' + encodeURIComponent(n.id) + '">' + NM.title(n.title) + '</a></div></td><td class="meta prose">Waits on</td><td>' + (blockers[n.id] || []).map(function (b) { return '<a class="link link-quiet" href="/item/' + encodeURIComponent(b) + '">' + NM.title(L.map[b].title) + "</a>"; }).join(", ") + "</td></tr>";
    }).join("");
    return '<div class="panel"><table class="grid stack-grid"><thead><tr><th>Item</th><th></th><th>Must finish first</th></tr></thead><tbody>' + rows + "</tbody></table></div>" + (narrow ? '<p class="meta u-mt-12">The graph view needs a wider screen.</p>' : "");
  }

  function renderMap() {
    if (clusters && !data) { host.innerHTML = clusterCards(); return; }
    // A picked project's map is still on its way; its answer draws it.
    if (!data) return;
    var D = scoped(), L = links(D), blockers = {}, hasEdge = {};
    D.blocks.forEach(function (e) {
      if (!L.map[e[0]] || !L.map[e[1]]) return;
      (blockers[e[1]] = blockers[e[1]] || []).push(e[0]);
      hasEdge[e[0]] = hasEdge[e[1]] = true;
    });
    var related = D.nodes.filter(function (n) { return hasEdge[n.id]; });
    var unrelated = D.nodes.length - related.length;
    document.getElementById("sub").textContent = "";
    var back = clusters ? '<p class="u-mb-12"><button type="button" class="btn quiet" data-clusters>← All projects</button></p>' : "";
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
        var chip = '<a class="btn s-64bfbdc" href="/item/' + encodeURIComponent(n.id) + '">' + icon(n) + NM.title(n.title) + (n.status === "overdue" ? ' <span class="meta due-over">' + n.days_overdue + " days</span>" : "") + "</a>";
        return chip + (idx < chain.length - 1 ? '<span class="meta prose">' + (idx === chain.length - 2 ? "stuck on" : "waits on") + "</span>" : "");
      });
      banner = '<div class="panel s-9d7afc8"><div class="s-25b151f">Longest wait · ' + chain.length + ' steps</div><div class="wait-chain">' + pieces.join("") + "</div></div>";
    }
    // A board of hundreds of cards is tens of thousands of pixels tall; draw the ones that matter most.
    var drawn = related;
    if (related.length > MAX_CARDS) {
      var weight = function (n) { return (onChain[n.id] ? 1e6 : 0) + (n.status === "overdue" ? 1e4 : 0) + (L.holds[n.id] || []).length * 100 + depth[n.id]; };
      drawn = related.slice().sort(function (a, b) { return weight(b) - weight(a); }).slice(0, MAX_CARDS);
    }
    var cols = [];
    drawn.forEach(function (n) { var c = depth[n.id]; (cols[c] = cols[c] || []).push(n); });
    var W = 240, H = 102, GX = 100, GY = 20, TOP = 34, pos = {}, boxes = "", heads = "";
    for (var ci = 0; ci < cols.length; ci++) {
      if (!cols[ci]) continue;
      heads += '<text x="' + (20 + ci * (W + GX)) + '" y="20" class="map-head" fill="var(--ink-2)">' + columnHead(ci) + "</text>";
      cols[ci].forEach(function (n, ri) {
        var x = 20 + ci * (W + GX), y = TOP + ri * (H + GY);
        pos[n.id] = { x: x, y: y };
        var color = n.status === "overdue" ? "var(--signal)" : n.status === "waiting" ? "var(--wait)" : n.status === "done" ? "var(--positive)" : "var(--line-strong)";
        var full = NM.plainTitle(n.title), t = titleLines(full, 26);
        var l2 = n.status === "overdue" ? NM.overdueLabel(n.days_overdue) : n.waiting_on ? "Waits on " + n.waiting_on : n.due_at ? NM.day(n.due_at) : "No due date";
        var l3 = (L.holds[n.id] || []).length ? "Holds up " + L.holds[n.id].length : "";
        boxes += '<a href="/item/' + encodeURIComponent(n.id) + '" aria-label="' + NM.esc([full, l2, l3].filter(Boolean).join(", ")) + '"><title>' + NM.esc(full) + '</title><rect x="' + x + '" y="' + y + '" width="' + W + '" height="' + H + '" rx="8" fill="var(--surface)" stroke="' + color + '" stroke-width="' + (n.status === "open" ? 1 : 2) + '"/>' +
          icon(n).replace("<svg ", '<svg x="' + (x + 12) + '" y="' + (y + 12) + '" width="16" height="16" ') +
          '<text class="map-title" fill="var(--ink)">' + t.map(function (line, i) { return '<tspan x="' + (x + 34) + '" y="' + (y + 26 + i * 18) + '">' + NM.esc(line) + "</tspan>"; }).join("") + "</text>" +
          '<text x="' + (x + 14) + '" y="' + (y + 66) + '" class="map-line" fill="' + (n.status === "overdue" ? "var(--signal)" : "var(--ink-2)") + '">' + NM.esc(l2) + "</text>" +
          '<text x="' + (x + 14) + '" y="' + (y + 86) + '" class="map-line" fill="var(--ink-3)">' + NM.esc(l3) + "</text></a>";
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
    var key = '<div class="meta s-483a008"><span class="s-9f45477"><span>→ Must finish first</span><span class="s-dd8612f">→ On the longest wait</span></span><span>' + (drawn.length < related.length ? "Showing " + drawn.length + " of " + related.length + " items with dependencies: the longest wait, overdue work and the biggest blockers first. Pick a project or use List to see all." : "Showing the " + related.length + " items that have dependencies.") + (unrelated ? " " + unrelated + " others have none." : "") + "</span></div>";
    var zoomBar = '<div class="map-zoom s-dd0036b"><span class="meta" id="zoom-pct" aria-live="polite">' + Math.round(mapZoom * 100) + '%</span><button type="button" class="btn" data-zoom="out">Zoom out</button><button type="button" class="btn" data-zoom="in">Zoom in</button><button type="button" class="btn quiet" data-zoom="fit">Fit</button><button type="button" class="btn quiet" data-zoom="reset">Reset</button></div>';
    host.innerHTML = back + banner + zoomBar + '<div class="panel s-c5e0e08" id="map-panel" tabindex="0" aria-label="Dependency map. Drag or scroll to move around; plus and minus zoom, 0 resets."><svg viewBox="0 0 ' + width + " " + height + '" data-w="' + width + '" data-h="' + height + '" width="' + Math.round(width * mapZoom) + '" height="' + Math.round(height * mapZoom) + '" role="group" aria-label="Dependency map"><defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0 10 5 0 10z" fill="var(--ink-3)"/></marker><marker id="arrh" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0 10 5 0 10z" fill="var(--signal)"/></marker></defs>' + heads + arrows + boxes + "</svg></div>" + key;
    fitTitles(W - 34 - 12);
  }
  /* A card title on at most two lines, broken between words; fitTitles trims what the font makes too wide. */
  function titleLines(text, per) {
    var words = text.split(/\s+/).filter(Boolean), first = "";
    while (words.length && (first + " " + words[0]).trim().length <= per) first = (first + " " + words.shift()).trim();
    if (!first) { var chars = Array.from(text); first = chars.slice(0, per).join(""); words = [chars.slice(per).join("")]; }
    var rest = words.join(" ");
    return rest ? [first, NM.clip(rest, per + 4)] : [first];
  }
  function fitTitles(max) {
    host.querySelectorAll("text.map-title tspan").forEach(function (line, i, all) {
      var last = i === all.length - 1 || all[i + 1].parentNode !== line.parentNode;
      var chars = Array.from(line.textContent);
      if (line.getComputedTextLength() <= max) return;
      if (chars[chars.length - 1] === "…") chars.pop();
      while (chars.length > 1 && line.getComputedTextLength() > max) { chars.pop(); line.textContent = chars.join("") + "…"; }
      // A first line cut mid-word has its end on the second line, so only the last line needs the ellipsis.
      if (!last && line.textContent.slice(-1) === "…") line.textContent = chars.join("");
    });
  }

  function render() { if (kind === "tree") renderTree(); else renderMap(); }
  /* Map: a small graph comes whole (only items with dependencies); a large one as project
     clusters, and a project's own map when one is picked. */
  // Resolves to what to draw; NM.page draws only the newest answer.
  function loadMap() {
    var one = project ? NM.server.graph.map(project) : null;
    if (one) return one.then(function (d) { d.project = project; return { map: { data: d, clusters: null } }; });
    return NM.server.graph.clusters().then(function (c) {
      if (c.total > c.threshold) return { map: { data: null, clusters: c } };
      return NM.server.graph.map().then(function (d) { return { map: { data: d, clusters: null } }; });
    });
  }
  var refresh = NM.page({
    host: function () { return document.getElementById("err"); },
    load: function (more) { return kind === "tree" ? fetchTree(!!more) : loadMap(); },
    render: function (r) {
      if (r && r.map) { data = r.map.data; clusters = r.map.clusters; render(); }
      else if (r) paintTree(r);
      document.getElementById("err").textContent = "";
    },
    failed: function (e, retry) { NM.loadFailed(host, e, retry, kind === "tree" ? "the tree" : "the map"); },
  });
  var load = refresh.load;
  // "More" on the tree reloads through the wrapper too, so an older answer can never draw over a newer one.
  function loadTree(more) { return load(more); }

  document.addEventListener("click", function (e) {
    var t = e.target.closest("[data-toggle]");
    if (t) { var id = t.getAttribute("data-toggle"); open[id] = !open[id]; render(); return; }
    if (e.target.closest("[data-more-loose]")) { fetchLoose(true); return; }
    if (e.target.closest("[data-more-top]")) { loadTree(true); return; }
    var mk = e.target.closest("[data-more-kids]");
    if (mk) { fetchKids(mk.getAttribute("data-more-kids"), true); return; }
    var f = e.target.closest("[data-filter]");
    if (f) { filter = f.getAttribute("data-filter"); keepAddress(); loadTree(false); return; }
    var x = e.target.closest("[data-expand]");
    if (x) { pickProject(x.getAttribute("data-expand")); return; }
    if (e.target.closest("[data-clusters]")) { pickProject(""); return; }
    var v = e.target.closest("[data-view]");
    if (v) { view = v.getAttribute("data-view"); address.set("view", view); keepAddress(); paintViewSwitch(); render(); return; }
    // Expand all opens every row now on screen that has children; theirs open on demand in turn.
    var more = e.target.closest("[data-row-more]");
    if (more) { NM.rowMenu(more, "Tree actions", [["expand-all", "Expand all"], ["collapse-all", "Collapse all"]]); return; }
    if (e.target.id === "expand" && tree.top) {
      var shown = tree.top.nodes.slice();
      Object.keys(tree.kids).forEach(function (id) { if (open[id]) shown = shown.concat(tree.kids[id].nodes); });
      shown.forEach(function (n) { if (n.children) open[n.id] = true; });
      render();
    }
    if (e.target.id === "collapse") { open = {}; tree.autoOpen = 0; render(); }
  });
  document.addEventListener("change", function (e) { if (e.target.id === "graph-project") pickProject(e.target.value); });
  /* Find in tree: the server keeps each match with its parents and children, so a search reads
     the matches, not the whole tree. */
  var treeSearch = document.getElementById("tree-q"), searchTimer = null;
  if (treeSearch) {
    treeSearch.value = treeQ;
    treeSearch.addEventListener("input", function () {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(function () {
        var next = treeSearch.value.trim();
        if (next === treeQ) return;
        treeQ = next; tree = newTree(); open = {};
        keepAddress(); loadTree(false);
      }, 250);
    });
  }
  /* The key is shown on demand: what each icon means, and how progress counts. */
  var keyButton = document.getElementById("tree-key"), keyClosedAt = 0;
  if (keyButton) keyButton.addEventListener("click", function () {
    // A second press closes it: the popover's outside-click handler has just done so.
    if (Date.now() - keyClosedAt < 400) return;
    var panel = document.createElement("div");
    panel.className = "menu tree-key-pop"; panel.setAttribute("role", "dialog"); panel.setAttribute("aria-label", "Key");
    panel.innerHTML = '<ul class="tree-key-list">' + LEGEND.map(function (l) { return "<li>" + NM.status(l[0]) + l[1] + "</li>"; }).join("") + "<li>" + NM.noteIcon() + "Note</li></ul>" +
      '<p class="meta">Progress counts the tasks underneath, checklist tasks inside a story included.</p>';
    keyButton.setAttribute("aria-expanded", "true");
    NM.popover(panel, {
      anchor: keyButton, arrows: false,
      at: function (m) { var r = keyButton.getBoundingClientRect(); return { left: r.right - m.offsetWidth, top: r.bottom + 6 }; },
      onClose: function () { keyClosedAt = Date.now(); keyButton.setAttribute("aria-expanded", "false"); },
    });
  });
  if (kind === "map") {
    paintViewSwitch();
    RAIL.addEventListener("change", function (e) { narrow = e.matches; view = pickedView(); paintViewSwitch(); render(); });
  }
  document.querySelectorAll("[data-filter]").forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-filter") === filter)); });
  NM.server.projects.all({ include_archived: false }).then(function (r) {
    var sel = document.getElementById("graph-project");
    sel.innerHTML = '<option value="">All projects</option><option value="none">No project</option>' + NM.projectOptions(r.items, project);
    sel.value = project;
  }).catch(function () {});
  /* Map zoom and pan: buttons, Ctrl+wheel, + - 0 keys on the focused map, and dragging to move around.
     The drawing itself is untouched; only its displayed size changes, so links and focus keep working. */
  // The whole map inside the panel's width and the window below the panel's top.
  function fitZoom() {
    var panel = document.getElementById("map-panel"), svg = panel && panel.querySelector("svg");
    if (!svg) return mapZoom;
    var pad = 16, room = window.innerHeight - panel.getBoundingClientRect().top - pad;
    var byWidth = (panel.clientWidth - pad) / Number(svg.getAttribute("data-w"));
    var byHeight = room / Number(svg.getAttribute("data-h"));
    return Math.min(byWidth, Math.max(byHeight, MAP_ZOOM_MIN));
  }
  function setMapZoom(next, cx, cy) {
    var panel = document.getElementById("map-panel"), svg = panel && panel.querySelector("svg");
    if (!svg) return;
    var z = Math.max(MAP_ZOOM_MIN, Math.min(MAP_ZOOM_MAX, next));
    if (z === mapZoom) return;
    var ratio = z / mapZoom, ax = cx == null ? panel.clientWidth / 2 : cx, ay = cy == null ? panel.clientHeight / 2 : cy;
    var left = (panel.scrollLeft + ax) * ratio - ax, top = (panel.scrollTop + ay) * ratio - ay;
    mapZoom = z;
    try { localStorage.setItem(MAP_ZOOM_KEY, String(z)); } catch (e) { /* private mode: the zoom lasts this visit */ }
    svg.setAttribute("width", String(Math.round(Number(svg.getAttribute("data-w")) * z)));
    svg.setAttribute("height", String(Math.round(Number(svg.getAttribute("data-h")) * z)));
    panel.scrollLeft = left; panel.scrollTop = top;
    var pct = document.getElementById("zoom-pct");
    if (pct) pct.textContent = Math.round(z * 100) + "%";
  }
  document.addEventListener("click", function (e) {
    var z = e.target.closest("[data-zoom]");
    if (!z) return;
    var how = z.getAttribute("data-zoom");
    setMapZoom(how === "in" ? mapZoom * MAP_ZOOM_STEP : how === "out" ? mapZoom / MAP_ZOOM_STEP : how === "fit" ? fitZoom() : 1);
  });
  document.addEventListener("keydown", function (e) {
    if (e.target.id !== "map-panel" || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "+" || e.key === "=") { e.preventDefault(); setMapZoom(mapZoom * MAP_ZOOM_STEP); }
    else if (e.key === "-") { e.preventDefault(); setMapZoom(mapZoom / MAP_ZOOM_STEP); }
    else if (e.key === "0") { e.preventDefault(); setMapZoom(1); }
  });
  document.addEventListener("wheel", function (e) {
    var panel = e.target.closest && e.target.closest("#map-panel");
    if (!panel || !e.ctrlKey) return;
    e.preventDefault();
    var box = panel.getBoundingClientRect();
    setMapZoom(mapZoom * Math.exp(-e.deltaY * 0.002), e.clientX - box.left, e.clientY - box.top);
  }, { passive: false });
  var drag = null, dragged = false;
  document.addEventListener("pointerdown", function (e) {
    var panel = e.target.closest && e.target.closest("#map-panel");
    if (!panel || e.button !== 0 || e.pointerType === "touch") return;
    drag = { x: e.clientX, y: e.clientY, left: panel.scrollLeft, top: panel.scrollTop, panel: panel };
    dragged = false;
  });
  document.addEventListener("pointermove", function (e) {
    if (!drag) return;
    var dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!dragged && Math.abs(dx) + Math.abs(dy) < 5) return;
    dragged = true;
    drag.panel.style.cursor = "grabbing";
    drag.panel.scrollLeft = drag.left - dx;
    drag.panel.scrollTop = drag.top - dy;
  });
  document.addEventListener("pointerup", function () { if (drag) drag.panel.style.cursor = "grab"; drag = null; });
  /* A drag that ends on a card is not a click on it. */
  document.addEventListener("click", function (e) {
    if (!dragged) return;
    dragged = false;
    if (e.target.closest && e.target.closest("#map-panel")) { e.preventDefault(); e.stopPropagation(); }
  }, true);
  load();
})();
