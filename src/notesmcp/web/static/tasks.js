/* Tasks page: one fetch of the tasks view, then grouping, selection, bulk actions and peek happen in
   the browser; actions call the item APIs and re-fetch. A tab is picked in the browser while every
   task is loaded, and by the server (tasks/view?tab=) once the list is paged, so it never shows only
   the loaded part. "Assigned to me", the source and the text search always run on the server. */
(function () {
  "use strict";
  var NM = window.NM;
  var state = { views: [], activeView: null, data: null, complete: false, tab: "all", group: "project", layout: "list", order: "default", source: "all", showDone: false, mine: false, q: "", sel: new Set(), focus: null, peeking: false, shown: 100 };

  var TABS = [
    ["all", "All open", function () { return true; }],
    ["overdue", "Overdue", function (t) { return t.status === "overdue"; }],
    ["today", "Due today", function (t) { return !t.done && t.due_at && NM.day(t.due_at) === "Today"; }],
    ["waiting", "Waiting", function (t) { return t.status === "waiting"; }],
    ["nodue", "No due date", function (t) { return !t.done && !t.due_at; }],
    // Shown only while chosen: the Ready column of Insights (neither overdue nor waiting) opens it.
    ["open", "Ready", function (t) { return t.status === "open"; }, true],
  ];
  /* One Insights cell (/tasks?project_id=…&tab=…&label=…): the server narrows every page to it, as
     Insights counted it, and a chip names it until it is cleared. */
  var CELL_KEYS = ["project_id", "tag", "due_week", "assignee", "include_snoozed"];
  state.cell = (function () {
    var url = new URLSearchParams(location.search), cell = {}, any = false;
    CELL_KEYS.forEach(function (k) { if (url.get(k)) { cell[k] = url.get(k); any = true; } });
    if (url.get("source")) state.source = url.get("source");
    if (TABS.some(function (t) { return t[0] === url.get("tab"); })) state.tab = url.get("tab");
    ["group", "order", "layout"].forEach(function (k) { if (url.get(k)) state[k] = url.get(k); });
    state.q = url.get("q") || "";
    state.mine = url.get("mine") === "1";
    state.showDone = url.get("done") === "1";
    if (!any) return null;
    cell.label = url.get("label") || "the cell you opened";
    return cell;
  })();
  function paintCell() {
    var host = document.getElementById("cell-chip");
    host.hidden = !state.cell;
    host.innerHTML = state.cell ? '<span class="pill">' + (state.cell.include_snoozed === "false" ? "As counted in Insights: " : "Only ") + "<b>" + NM.esc(state.cell.label) + '</b><button type="button" data-cell-clear aria-label="Show every task">×</button></span>' : "";
  }

  /* What the list is set to stays in the address, so a reload, Back and a copied link show the same list; only what
     differs from the plain list is written. */
  var URL_KEYS = [["tab", "tab", "all"], ["group", "group", "project"], ["order", "order", "default"], ["layout", "layout", "list"], ["source", "source", "all"], ["q", "q", ""], ["mine", "mine", false], ["done", "showDone", false]];
  function writeAddress() {
    var url = new URLSearchParams(location.search);
    URL_KEYS.forEach(function (k) {
      var value = state[k[1]];
      if (value === k[2]) url.delete(k[0]); else url.set(k[0], value === true ? "1" : value);
    });
    var text = url.toString();
    if ("?" + text !== (location.search || "?")) history.replaceState(history.state, "", location.pathname + (text ? "?" + text : ""));
  }
  function syncFields() {
    document.getElementById("filter").value = state.q;
    document.getElementById("assigned-me").checked = state.mine;
    document.getElementById("show-done").checked = state.showDone;
    syncGroupSeg();
  }

  function visible() {
    var tab = TABS.filter(function (t) { return t[0] === state.tab; })[0] || TABS[0];
    // A list the server already narrowed to the tab is not filtered again here.
    var rows = state.data.items.filter(function (t) {
      if (state.data.tab === "all" && !tab[2](t)) return false;
      if (state.source !== "all" && t.source !== state.source) return false;
      if (state.mine && !isMine(t)) return false;
      return true;
    });
    if (state.order === "due") rows.sort(function (a, b) { return (a.due_at || "9999") < (b.due_at || "9999") ? -1 : (a.due_at || "9999") > (b.due_at || "9999") ? 1 : 0; });
    else if (state.order === "priority") rows.sort(function (a, b) { return RANK[a.priority || "none"] - RANK[b.priority || "none"]; });
    else if (state.order === "title") rows.sort(function (a, b) { return a.title.localeCompare(b.title); });
    return rows;
  }

  /* Mine: what a source marks as mine, or a local task under my name (Settings > Your name). */
  var myName = "", seenRemoteMine = false;
  function isMine(t) {
    return t.assigned_to_me || (!!myName && !!t.assignee && t.assignee.trim().toLowerCase() === myName.toLowerCase());
  }
  function syncMineControl() {
    var box = document.getElementById("assigned-me"), label = box && box.closest("label");
    if (!box) return;
    // Sticky: a list narrowed to one tab may hold none of the synced tasks marked as mine.
    if (state.data && state.data.items.some(function (t) { return t.assigned_to_me; })) seenRemoteMine = true;
    box.disabled = !myName && !seenRemoteMine && !state.mine;
    if (label) label.title = box.disabled ? "Set your name in Settings, Appearance, to filter your own tasks" : "";
  }
  NM.server.settings.me().then(function (r) { myName = (r.name || "").trim(); syncMineControl(); if (state.data) renderList(); }).catch(function () { /* the filter stays source-only */ });

  var RANK = { urgent: 0, high: 1, medium: 2, low: 3, none: 4 };
  var ORDERS = [["default", "Default"], ["due", "Due date"], ["priority", "Priority"], ["title", "Title"]];
  var GROUPS = [["project", "Project"], ["status", "Status"], ["source", "Source"], ["due", "Due"], ["none", "None"]];
  /* With one source every row would share one group, so Source is offered only with two or more. */
  function groups() {
    var many = NM.sourceNames && NM.sourceNames.length > 1;
    return GROUPS.filter(function (g) { return g[0] !== "source" || many || state.group === "source"; });
  }
  function opts(attr, list, cur) {
    return '<div class="sheet-opts">' + list.map(function (o) { return '<button type="button" class="chip" ' + attr + '="' + NM.esc(o[0]) + '" aria-pressed="' + (cur === o[0]) + '">' + NM.esc(o[1]) + "</button>"; }).join("") + "</div>";
  }
  /* Every enabled source, not only those among the loaded rows, so a paged list still offers each one. */
  function sourceOptions() {
    var names = (NM.sourceNames || []).concat(state.data.items.map(function (t) { return t.source; }), state.source === "all" ? [] : [state.source]);
    return [["all", "All"]].concat(Array.from(new Set(names)).sort().map(function (s) { return [s, NM.srcName(s)]; }));
  }
  function renderSheet() {
    var sources = sourceOptions();
    document.getElementById("sheet-body").innerHTML =
      '<div class="sheet-sec"><h3>Group by</h3>' + opts("data-sheet-g", groups(), state.group) + "</div>" +
      (state.group === "status" ? '<div class="sheet-sec"><h3>Show as</h3>' + opts("data-sheet-layout", [["list", "List"], ["board", "Board"]], state.layout) + "</div>" : "") +
      '<div class="sheet-sec"><h3>Order</h3>' + opts("data-sheet-o", ORDERS, state.order) + "</div>" +
      // One source is nothing to choose between ("All" plus that one).
      (sources.length > 2 ? '<div class="sheet-sec"><h3>Source</h3>' + opts("data-sheet-s", sources, state.source) + "</div>" : "") +
      '<div class="sheet-sec"><label class="s-13313b1"><span>Assigned to me</span><input type="checkbox" role="switch" data-sheet-mine' + (state.mine ? " checked" : "") + '></label></div>' +
      '<div class="sheet-sec"><label class="s-13313b1"><span>Show done</span><input type="checkbox" role="switch" data-sheet-done' + (state.showDone ? " checked" : "") + '></label></div>' +
      '<div class="sheet-sec"><button type="button" class="btn s-0466783" id="sheet-save-view">Save as view</button></div>';
  }
  /* Desktop: Filter and Display each open a menu under their button; their switches and segments are
     static markup, so only the chips are drawn here. */
  var POPS = { "open-filter": "filter-pop", "open-display": "display-pop" };
  function renderPops() {
    var sources = sourceOptions();
    document.getElementById("filter-src").innerHTML = sources.length > 2 ? '<div class="sheet-sec"><h3>Source</h3>' + opts("data-sheet-s", sources, state.source) + "</div>" : "";
    document.getElementById("order-opts").innerHTML = opts("data-sheet-o", ORDERS, state.order);
  }
  function openPop(btnId) {
    closePops();
    renderPops();
    syncGroupSeg();
    document.getElementById(POPS[btnId]).hidden = false;
    document.getElementById(btnId).setAttribute("aria-expanded", "true");
  }
  function openPopButton() {
    var open = Object.keys(POPS).filter(function (btnId) { return !document.getElementById(POPS[btnId]).hidden; })[0];
    return open ? document.getElementById(open) : null;
  }
  /* Closes the open menu and returns its button, or null when none was open. */
  function closePops() {
    var opener = openPopButton();
    if (!opener) return null;
    document.getElementById(POPS[opener.id]).hidden = true;
    opener.setAttribute("aria-expanded", "false");
    return opener;
  }
  /* The Filter button counts the filters that narrow the list, so a hidden one is never forgotten. */
  function syncFilterCount() {
    var n = (state.mine ? 1 : 0) + (state.showDone ? 1 : 0) + (state.source !== "all" ? 1 : 0);
    document.getElementById("filter-n").textContent = n ? String(n) : "";
    document.getElementById("open-filter").setAttribute("aria-label", n ? "Filter, " + n + " on" : "Filter");
  }
  function syncGroupSeg() {
    var offered = groups().map(function (g) { return g[0]; });
    document.querySelectorAll("#group button").forEach(function (b) {
      b.hidden = offered.indexOf(b.getAttribute("data-g")) === -1;
      b.setAttribute("aria-pressed", b.getAttribute("data-g") === state.group ? "true" : "false");
    });
  }

  // The x beside a saved view is for the mouse; keyboard and screen reader users press Delete on the view's tab.
  function deleteView(id) {
    var gone = state.views.filter(function (v) { return v.id === id; })[0], inUse = state.activeView === id;
    NM.server.savedViews.remove(id).then(function () {
      if (inUse) state.activeView = null;
      // Undo saves the same name and settings again, and selects the view again if it was in use.
      NM.toast("Removed view: " + (gone ? gone.name : "view"), gone ? function () {
        NM.server.savedViews.save("tasks", gone.name, gone.state).then(function (v) {
          if (inUse && !state.activeView) state.activeView = v.id;
          return loadViews();
        }).catch(function (err) { NM.toast(err.message); });
      } : null);
      return loadViews();
    }).catch(function (err) { NM.toast(err.message); });
  }

  document.addEventListener("keydown", function (e) {
    var tab = (e.key === "Delete" || e.key === "F2") && e.target.closest ? e.target.closest("[data-view]") : null;
    if (!tab) return;
    e.preventDefault();
    if (e.key === "F2") openViewDialog(tab.getAttribute("data-view"));
    else deleteView(tab.getAttribute("data-view"));
  });
  document.addEventListener("dblclick", function (e) {
    var tab = e.target.closest ? e.target.closest("[data-view]") : null;
    if (tab) openViewDialog(tab.getAttribute("data-view"));
  });

  function openTotal() { return state.data.tab_counts ? state.data.tab_counts.all : state.data.items.filter(function (t) { return !t.done; }).length; }
  /* A list older than this is refreshed in the background when a tab is picked, so a switch never shows old rows. */
  var STALE_MS = 30000;
  function renderTabs() {
    var host = document.getElementById("tabs");
    host.innerHTML = TABS.filter(function (t) { return !t[3] || state.tab === t[0]; }).map(function (t) {
      // Tabs count open tasks, also with Show done on; a paged or server-narrowed list uses the server's counts.
      var n = (state.data.next_cursor || state.data.tab !== "all") && state.data.tab_counts ? state.data.tab_counts[t[0]] : state.data.items.filter(function (r) { return !r.done && t[2](r); }).length;
      if (n === undefined) n = state.data.total;
      return '<button type="button" role="tab" class="tab" data-tab="' + t[0] + '" aria-selected="' + (!state.activeView && state.tab === t[0]) + '">' + t[1] + '<span class="count">' + n + "</span></button>";
    }).join("");
    host.innerHTML += state.views.map(function (v) {
      return '<span class="tab-wrap s-f1fab47"><button type="button" role="tab" class="tab" data-view="' + NM.esc(v.id) + '" aria-selected="' + (state.activeView === v.id) + '" aria-keyshortcuts="F2 Delete" title="Saved view (double-click or F2 to rename, Delete to remove)">' + NM.esc(v.name) + '</button><button type="button" class="btn quiet s-ca0e247" data-view-del="' + NM.esc(v.id) + '" aria-hidden="true" tabindex="-1">×</button></span>';
    }).join("");
    var on = host.querySelector('[aria-selected="true"]');
    if (on && on.scrollIntoView && host.scrollWidth > host.clientWidth) on.scrollIntoView({ block: "nearest", inline: "nearest" });
    NM.ink.sync(host);
    document.getElementById("sub").textContent = openTotal() + " open" + (state.data.next_cursor ? " · " + state.data.items.length + " of " + state.data.total + " loaded" : "");
  }

  var NO_PROJECT = "No project";
  /* The heading a task is listed under. Projects are told apart by their path, since names repeat. */
  function groupKey(t) {
    if (state.group === "project") return t.project_path || NO_PROJECT;
    if (state.group === "status") return { overdue: "Overdue", waiting: "Waiting", open: "Open", done: "Done" }[t.status];
    if (state.group === "source") return NM.srcName(t.source);
    if (state.group === "due") {
      if (!t.due_at) return "No due date";
      var d = NM.day(t.due_at);
      return t.status === "overdue" ? "Overdue" : d === "Today" ? "Today" : d === "Tomorrow" ? "Tomorrow" : "Later";
    }
    return "";
  }

  function groupCount(n) { return n + (state.data.next_cursor ? " loaded" : ""); }

  function dueCell(t) {
    if (t.status === "overdue") return '<span class="due-over">' + NM.overdueLabel(t.days_overdue) + "</span>";
    return t.due_at ? NM.esc(NM.day(t.due_at)) : "";
  }
  /* The ID, then priority and links, then at most two tags; the board adds the due text, which a row has at its end. */
  function facts(t) {
    var bits = [NM.refTag(t.ref), NM.srcTag(t.source, t.external_url)];
    if (state.group !== "project" && t.project_path) bits.push(NM.esc(t.project_path));
    if (t.priority) bits.push(NM.priorityChip(t.priority));
    if (t.waiting_on && !t.done) bits.push('<span class="due-wait">waits on ' + t.waiting_on + "</span>");
    if (t.holds_up) bits.push("holds up " + t.holds_up);
    if (t.assignee) bits.push('<span class="assignee">@' + NM.esc(t.assignee) + "</span>");
    bits.push(NM.tagLine(t.tag_names, 2));
    return bits.filter(Boolean).join(" · ");
  }
  function subline(t) {
    return [t.status === "overdue" ? dueCell(t) : "", facts(t)].filter(Boolean).join(" · ");
  }

  /* One line: complete, title and facts, when it is due, and the menu. A phone says when it is due under the title.
     The selection box is drawn only while rows are being picked. */
  function row(t) {
    var id = NM.esc(t.id), name = NM.title(t.title), due = dueCell(t), rest = facts(t);
    return (
      '<div class="task" tabindex="0" data-id="' + id + '" aria-current="' + (state.focus === t.id) + '">' +
      '<input type="checkbox" aria-label="Select ' + name + '"' + (state.sel.has(t.id) ? " checked" : "") + ">" +
      (t.status === "done" ? NM.status(t.status) : '<button type="button" class="status-btn" data-act="done" data-id="' + id + '" aria-label="Complete: ' + name + '">' + NM.completeGlyph(t.waiting_on ? "waiting" : "open") + "</button>") +
      // The row is the tab stop (Enter opens it), so its title link is not a second one.
      '<div class="t-main"><a class="t-title" href="/item/' + encodeURIComponent(t.id) + '" tabindex="-1" draggable="false">' + NM.title(t.title, "(untitled)") + '</a><div class="meta">' + (due ? '<span class="phone-only">' + due + (rest ? " · " : "") + "</span>" : "") + rest + "</div></div>" +
      '<div class="t-due phone-hide">' + due + "</div>" +
      '<button type="button" class="btn quiet row-more" data-menu aria-haspopup="menu" aria-label="Actions for ' + name + '">' + NM.MORE_ICON + "</button></div>"
    );
  }

  /* --- the board: shown for Group by Status when "Board" is picked ------------------------------- */
  var board = null;
  function onBoard() { return state.group === "status" && state.layout === "board"; }
  function syncLayout() {
    var seg = document.getElementById("layout");
    document.getElementById("layout-sec").hidden = state.group !== "status";
    seg.querySelectorAll("button").forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-layout") === state.layout)); });
  }
  function showBoard(on) {
    document.getElementById("task-board").hidden = !on;
    document.getElementById("task-cols").hidden = on;
  }
  function renderBoard() {
    if (!board) {
      board = NM.taskBoard(document.getElementById("task-board"), {
        rows: visible,
        doneTotal: function () { return state.data.done_total; },
        showDone: function () { return state.showDone; },
        onShowDone: function () { state.showDone = true; document.getElementById("show-done").checked = true; narrow(); },
        reload: function () { load(); },
        subline: subline
      });
    }
    showBoard(true);
    board.paint();
  }
  function setLayout(layout) {
    state.layout = layout;
    syncLayout();
    renderSheet();
    writeAddress();
    renderList();
  }

  function renderList() {
    var rows = visible();
    syncLayout();
    // A list with no task at all keeps its one empty state; the board would be three empty columns.
    if (onBoard() && (rows.length || state.data.done_total)) { renderBoard(); return; }
    showBoard(false);
    var host = document.getElementById("list");
    if (!rows.length) {
      var total = state.data.items.length, filters = [];
      if (state.q) filters.push("“" + state.q + "”");
      if (state.tab !== "all") filters.push((TABS.filter(function (t) { return t[0] === state.tab; })[0] || TABS[0])[1]);
      if (state.mine) filters.push("Assigned to me");
      if (state.cell) filters.push(state.cell.label);
      if (state.source !== "all") filters.push(state.source);
      // A server-side search or an Insights cell that finds nothing is "Nothing matches", not an empty workspace.
      host.innerHTML = (!total && !state.data.next_cursor && !searched && state.data.tab === "all" && !state.mine && !state.cell)
        ? '<div class="empty"><b class="empty-title">No tasks yet</b><p class="u-my-8-12">Connect a source or write a task in any note.</p><a class="btn primary" href="/settings/connect">Connect a source</a> <button type="button" class="btn" data-new-item="task">New task</button></div>'
        : '<div class="empty"><b class="empty-title">Nothing matches</b><p class="meta u-my-8-12">' + (filters.length ? "Filters: " + NM.esc(filters.join(" · ")) : "You are clear.") + '</p>' + (filters.length ? '<button type="button" class="btn" id="clear-filters">Clear filters</button>' : "") + "</div>" + nextPage(localFilters());
      place.settle();
      return;
    }
    var total = rows.length;
    // A header counts its whole group, not only the first rows shown; "loaded" while the server has more.
    var inGroup = {};
    rows.forEach(function (t) { var k = groupKey(t); inGroup[k] = (inGroup[k] || 0) + 1; });
    var signature = [state.tab, state.group, state.order, state.source, state.mine, state.q, state.activeView, state.showDone].join("|");
    if (signature !== state.signature) { state.signature = signature; state.shown = 100; }
    // Every loaded row in the order shown, so the item page can step through them; the groups on this
    // page reorder the server's rows, so a next page is read here rather than from the item page.
    var all = grouped(rows);
    NM.listContext.remember([].concat.apply([], all.order.map(function (k) { return all.groups[k]; })).map(function (t) { return t.id; }));
    rows = rows.slice(0, state.shown);
    var shown = grouped(rows), order = shown.order, groups = shown.groups;
    NM.reconcile(host, order.map(function (k) {
      var list = groups[k];
      var head = "";
      if (k) head = '<div class="group-head" data-key="head:' + NM.esc(k) + '"><span>' + NM.esc(k) + '</span><span class="meta">' + groupCount(inGroup[k]) + "</span></div>";
      return head + list.map(row).join("");
    }).join("") + (total > rows.length
      ? '<div class="load-more"><button type="button" class="btn" id="show-more">Show ' + Math.min(100, total - rows.length) + " more</button><span class=\"meta\"> " + rows.length + " of " + total + " shown</span></div>"
      : nextPage(localFilters())));
    place.settle();
  }

  /* Rows by their group heading, the headings in the order they are shown. */
  var GROUP_RANK = { Overdue: 1, Today: 2, Tomorrow: 3, Later: 4, "No due date": 5 };
  function grouped(rows) {
    var order = [], groups = {};
    rows.forEach(function (t) {
      var k = groupKey(t);
      if (!(k in groups)) { groups[k] = []; order.push(k); }
      groups[k].push(t);
    });
    if (state.group === "due") order.sort(function (a, b) { return (GROUP_RANK[a] || 9) - (GROUP_RANK[b] || 9); });
    if (state.group === "project") order.sort(function (a, b) { return (a === NO_PROJECT) - (b === NO_PROJECT) || a.localeCompare(b); });
    return { order: order, groups: groups };
  }

  /* A filter applied only to the loaded rows: a tab while every task is loaded. */
  function localFilters() { return state.tab !== "all" && state.data.tab === "all"; }
  /* The server sends at most one page of tasks; past the loaded rows, a row offers the next page and
     says honestly that filters only look at what is loaded. */
  function nextPage(filtered) {
    var d = state.data;
    if (!d.next_cursor) return "";
    var left = Math.max(0, (d.total || 0) - d.items.length);
    return '<div class="load-more" data-key="next-page"><button type="button" class="btn" id="load-next">Load more (' + left + " left)</button>" +
      '<span class="meta"> ' + (filtered ? "Filters cover the " + d.items.length + " loaded tasks of " + d.total + "." : d.items.length + " of " + d.total + " loaded") + "</span></div>";
  }
  // The cursor is bound to the filters, so every page of one list sends the same ones.
  function pageQuery(cursor, tab) {
    var query = { cursor: cursor, include_done: state.showDone ? "true" : null, q: state.q.trim(), assignee: state.mine ? "me" : null, tab: tab && tab !== "all" ? tab : null, source: state.source !== "all" ? state.source : null };
    if (state.cell) CELL_KEYS.forEach(function (k) { if (state.cell[k] && !(k === "assignee" && state.mine)) query[k] = state.cell[k]; });
    return query;
  }
  function loadNext(btn) {
    if (btn) btn.disabled = true;
    return NM.server.tasks.view(pageQuery(state.data.next_cursor, state.data.tab)).then(function (d) {
      var have = {};
      state.data.items.forEach(function (t) { have[t.id] = true; });
      state.data.items = state.data.items.concat(d.items.filter(function (t) { return !have[t.id]; }));
      state.data.next_cursor = d.next_cursor; state.data.total = d.total;
      paint();
    }).catch(function (e) { if (btn) btn.disabled = false; NM.reportError(e, function () { loadNext(btn); }); });
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("#load-next");
    if (b && state.data) loadNext(b);
  });

  function renderBulk() {
    var bar = document.getElementById("bulk"), panel = document.querySelector(".task-list");
    NM.showBulkbar(bar, state.sel.size > 0);
    if (panel) panel.classList.toggle("selecting", state.sel.size > 0);
    // Picked rows another tab or filter hides still count; the bar says so, so an action never surprises.
    var hidden = Array.from(state.sel).filter(function (id) { return !document.querySelector('.task[data-id="' + CSS.escape(id) + '"]'); }).length;
    document.getElementById("bulk-n").textContent = state.sel.size + " selected" + (hidden ? ", " + hidden + " not shown" : "");
  }

  /* The peek: one task in short, over the list, which keeps its width. Below 1200 px it is a sheet instead of a card.
     It opens on a click or Space, follows J and K while open, and Space, Escape or Close put it away. */
  var NARROW = NM.below("wide");
  function peekSheet() { return document.getElementById("peek-sheet"); }
  function closePeek() {
    var s = peekSheet();
    if (s && s.open) s.close();
    state.peeking = false;
    document.getElementById("peek").hidden = true;
  }
  function openPeek(id) { state.peeking = true; focusRow(id); }
  // Escape and a tap outside close the sheet too.
  peekSheet().addEventListener("close", function () { if (NARROW.matches) state.peeking = false; });
  // Crossing 1200 px swaps the card for the sheet, and back, with the same task in it.
  NARROW.addEventListener("change", function () {
    if (!state.peeking) return;
    var id = state.focus;
    closePeek();
    openPeek(id);
    var row = rowOf(id);
    if (row && !NARROW.matches) row.focus();
  });
  function rowOf(id) { return id ? document.querySelector('.task[data-id="' + CSS.escape(id) + '"]') : null; }
  /* The cursor moves by its two rows' marks, never a rebuild: J held down repeats about 30 times a second. */
  function focusRow(id) {
    var was = rowOf(state.focus), row = rowOf(id);
    if (was) was.setAttribute("aria-current", "false");
    state.focus = id;
    if (row) row.setAttribute("aria-current", "true");
    if (state.peeking) peek(id);
    return row;
  }
  function peek(id) {
    var narrow = NARROW.matches, t = taskOf(id), sheet = peekSheet();
    if (!t) { closePeek(); return; }
    var host = document.getElementById(narrow ? "peek-sheet-body" : "peek");
    document.getElementById(narrow ? "peek" : "peek-sheet-body").innerHTML = "";
    var pair = function (name, value) { return value ? "<dt>" + name + "</dt><dd>" + value + "</dd>" : ""; };
    host.innerHTML =
      '<div class="peek-head"><span class="meta">' + [NM.refTag(t.ref), NM.srcTag(t.source, t.external_url)].filter(Boolean).join(" · ") + '</span><a class="btn quiet" href="/item/' + encodeURIComponent(t.id) + '">Open</a><button type="button" class="btn quiet" data-close-peek>Close</button></div>' +
      '<h2 class="h2">' + NM.title(t.title, "(untitled)") + "</h2>" +
      "<dl>" + pair("Status", t.status === "done" ? "Done" : "") + pair("Due", t.due_at ? dueCell(t) + (t.status === "overdue" ? " (" + NM.esc(NM.day(t.due_at)) + ")" : "") : "") +
      pair("Priority", t.priority ? NM.priorityChip(t.priority) : "") + pair("Project", NM.esc(t.project_path || "")) + pair("Assignee", t.assignee ? "@" + NM.esc(t.assignee) : "") + pair("Tags", NM.tagLine(t.tag_names, 20)) + '</dl><div id="peek-rel"></div>' +
      (t.done ? "" : '<div class="peek-acts"><button type="button" class="btn primary" data-act="done" data-id="' + NM.esc(t.id) + '">Complete</button><button type="button" class="btn" data-act="snooze" data-id="' + NM.esc(t.id) + '">Snooze…</button><button type="button" class="btn" data-act="date" data-id="' + NM.esc(t.id) + '">Set date…</button></div>');
    if (narrow) { if (!sheet.open) sheet.showModal(); } else document.getElementById("peek").hidden = false;
    // Holding J or K moves through many rows a second: fetch only for the row the cursor stops on.
    clearTimeout(peekTimer);
    if (t.waiting_on || t.holds_up) peekTimer = setTimeout(function () { if (state.focus === id && state.peeking) peekRelationships(id); }, PEEK_FETCH_DELAY_MS);
  }
  var peekTimer = null, PEEK_FETCH_DELAY_MS = 150;
  function peekRelationships(id) {
    NM.server.items.relationships(id).then(function (r) {
      var el = document.getElementById("peek-rel");
      if (!el || state.focus !== id) return;
      function list(title, nodes) {
        if (!nodes.length) return "";
        return "<dl><dt>" + title + "</dt><dd>" + nodes.map(function (n) {
          return '<a class="link" href="/item/' + encodeURIComponent(n.id) + '">' + NM.title(n.title, "(untitled)") + "</a>";
        }).join("<br>") + "</dd></dl>";
      }
      el.innerHTML = list("Waits on", r.waits_on) + list("Holds up", r.holds_up);
    }).catch(function () {
      var el = document.getElementById("peek-rel");
      if (el) el.textContent = "";
    });
  }

  // The address first: the list remembers it as the way back from an item.
  function paint() { writeAddress(); renderTabs(); renderList(); renderBulk(); syncMineControl(); syncFilterCount(); }
  document.addEventListener("click", function (e) {
    if (!e.target.closest("#show-more")) return;
    state.shown += 100;
    renderList();
  });

  function currentState() {
    var st = { tab: state.tab, group: state.group, order: state.order, mine: state.mine, showDone: state.showDone, q: state.q, source: state.source };
    if (onBoard()) st.layout = "board";
    return st;
  }
  var searchTimer = null, searched = "";
  var SEARCH_PAUSE_MS = 150, searchSeq = 0;
  // The list keeps its place and only dims while the server answers, so nothing moves under the pointer.
  function markSearching(on) {
    var host = document.getElementById("list");
    if (!host) return;
    host.classList.toggle("is-searching", on);
    host.setAttribute("aria-busy", on ? "true" : "false");
  }
  /* Ask the server for the list under the new tab or filter; the old list dims in place meanwhile. */
  function narrow() {
    markSearching(true);
    var done = function () { markSearching(false); };
    return load(true).then(done, done);
  }
  function applyState(st) {
    var keep = state.showDone, keepSource = state.source;
    state.tab = st.tab || "all"; state.group = st.group || "project"; state.order = st.order || "default";
    state.mine = !!st.mine; state.showDone = !!st.showDone; state.q = st.q || ""; state.source = st.source || "all";
    state.layout = st.layout === "board" ? "board" : "list";
    syncFields();
    if (keep === state.showDone && keepSource === state.source && state.q === searched && state.complete && !state.mine) { paint(); return Promise.resolve(); }
    searched = state.q;
    return load(true);
  }
  function loadViews() {
    return NM.server.savedViews.list("tasks").then(function (d) { state.views = d.items; if (state.data) renderTabs(); }).catch(function () {});
  }
  /* ``fresh``: a new search or filter starts from its first page; a refresh keeps the pages loaded.
     NM.page makes sure only the newest request paints, so a slow answer to an old search never wins. */
  function fetchTasks(fresh) {
    var tab = state.complete ? "all" : state.tab;
    var want = state.data && fresh !== true && state.data.tab === tab ? state.data.items.length : 0;
    return NM.server.tasks.view(pageQuery(null, tab)).then(function (first) { return NM.readPages(want, first, function (cursor) { return NM.server.tasks.view(pageQuery(cursor, tab)); }); }).then(function (d) { d.tab = tab; return d; });
  }
  function paintTasks(d) {
    if (d.tab === "all") {
      state.complete = !d.next_cursor;
      // The whole list no longer fits one page: the tab on screen asks the server for its own rows.
      if (!state.complete && state.tab !== "all") { load(true); return; }
    }
    state.data = d;
    state.loadedAt = Date.now();
    state.sel.forEach(function (id) { if (!d.items.some(function (t) { return t.id === id; })) state.sel.delete(id); });
    paint();
    if (state.peeking) peek(state.focus);
  }
  var refresh = NM.page({ host: function () { return document.getElementById("list"); }, what: "tasks", load: fetchTasks, render: paintTasks });
  var load = refresh.load;

  /* The title of the one task an action is for, so its toast can name it ("" for several). */
  function taskOf(id) { return state.data ? state.data.items.filter(function (t) { return t.id === id; })[0] || null : null; }
  function titleFor(ids) {
    var hit = ids.length === 1 && taskOf(ids[0]);
    return hit ? hit.title : "";
  }
  /* When rows leave, the next one takes the cursor and the keyboard's place. */
  var place = NM.keepPlace(document.getElementById("task-cols"), function () { return Array.from(document.querySelectorAll("#list .task[data-id]")); });
  function markPlace(ids) { var row = ids.length === 1 && rowOf(ids[0]); if (row) place.mark(row); }
  document.getElementById("list").addEventListener("focusin", function (e) {
    var row = e.target.closest(".task[data-id]"), id = row && row.getAttribute("data-id");
    if (id && id !== state.focus) focusRow(id);
  });

  function dateTask(id, anchor) {
    var t = taskOf(id);
    if (!t) return;
    NM.pickDate(anchor, { label: "Due date", clearable: false, min: NM.todayKey() }).then(function (c) { if (c && c.date) moveDue(id, c.date); });
  }
  function moveDue(id, key) {
    var t = taskOf(id);
    if (!t) return;
    markPlace([id]);
    NM.itemActions.moveDue(t, key, load, function () { moveDue(id, key); }).catch(function () { /* said in a toast */ });
  }

  function snoozeTasks(ids, until) {
    var title = titleFor(ids);
    markPlace(ids);
    return NM.itemActions.snooze(ids, until).then(function (res) {
      NM.itemActions.reportSnooze(res, until, load, true, function () { snoozeTasks(ids, until); }, title);
      state.sel = new Set(res.failed.map(function (f) { return f.id; }));
      return load().then(NM.refreshNav);
    });
  }

  /* ``button`` is the row's own Complete control, ticked at once; bulk and keyboard actions pass none. */
  function act(kind, ids, until, button) {
    if (kind === "snooze") return snoozeTasks(ids, until);
    var untick = button && kind === "done" ? NM.itemActions.tick(button) : function () {};
    if (!untick) return Promise.resolve();
    var title = titleFor(ids);
    markPlace(ids);
    return NM.itemActions.run(kind, ids).then(function (res) {
      if (!res.ok.length) untick();
      NM.itemActions.report(res, load, { title: title, countLabel: "task", keepSelectedNote: true, retry: function () { act(kind, ids); } });
      state.sel = new Set(res.failed.map(function (f) { return f.id; }));
      return load().then(NM.refreshNav);
    });
  }


  document.addEventListener("click", function (e) {
    if (e.target.id === "clear-filters") {
      var hadSearch = !!state.q;
      var wasNarrowed = state.mine || state.source !== "all" || state.data.tab !== "all" || !!state.cell;
      state.q = ""; state.tab = "all"; state.mine = false; state.source = "all";
      clearCell();
      document.getElementById("filter").value = ""; document.getElementById("assigned-me").checked = false;
      if (hadSearch || wasNarrowed) { searched = ""; load(true); } else paint();
      return;
    }
    var tab = e.target.closest("[data-tab]");
    if (tab) {
      var next = tab.getAttribute("data-tab");
      var step = TABS.findIndex(function (t) { return t[0] === next; }) - TABS.findIndex(function (t) { return t[0] === state.tab; });
      state.tab = next; state.activeView = null;
      if (!state.complete) {
        renderTabs();
        writeAddress();
        narrow().then(function () { if (step) NM.swapIn(document.getElementById("list"), step); });
        return;
      }
      paint();
      if (step) NM.swapIn(document.getElementById("list"), step);
      if (Date.now() - (state.loadedAt || 0) > STALE_MS) load();
      return;
    }
    var dlg = document.getElementById("sheet");
    var popBtn = e.target.closest("#open-filter, #open-display");
    if (popBtn) {
      // A phone has no room for two menus: Filter opens one sheet holding both.
      if (NM.below("rail").matches) { renderSheet(); dlg.showModal(); return; }
      if (popBtn.getAttribute("aria-expanded") === "true") closePops(); else openPop(popBtn.id);
      return;
    }
    if (!e.target.closest(".pop-panel")) closePops();
    if (e.target.closest("#sheet-done") || e.target === dlg) { dlg.close(); return; }
    if (e.target.id === "sheet-save-view") { dlg.close(); document.getElementById("save-view").click(); return; }
    var sg = e.target.closest("[data-sheet-g]"), so = e.target.closest("[data-sheet-o]"), ss = e.target.closest("[data-sheet-s]");
    if (sg || so || ss) {
      if (sg) state.group = sg.getAttribute("data-sheet-g");
      if (so) state.order = so.getAttribute("data-sheet-o");
      var sourceWas = state.source;
      if (ss) state.source = ss.getAttribute("data-sheet-s");
      syncGroupSeg(); renderSheet(); if (openPopButton()) renderPops(); syncFilterCount();
      // The source is filtered on the server, so a paged list never hides a match past the loaded rows.
      if (state.source !== sourceWas) narrow(); else paint();
      return;
    }
    var lay = e.target.closest("[data-layout], [data-sheet-layout]");
    if (lay) { setLayout(lay.getAttribute("data-layout") || lay.getAttribute("data-sheet-layout")); return; }
    var g = e.target.closest("#group button");
    if (g) {
      state.group = g.getAttribute("data-g");
      document.querySelectorAll("#group button").forEach(function (b) { b.setAttribute("aria-pressed", b === g ? "true" : "false"); });
      writeAddress(); renderList(); return;
    }
    // Move, Due and Tag ask their question in the palette, on the selected rows.
    var pal = e.target.closest("[data-pal]");
    if (pal && NM.runPaletteAction) { NM.runPaletteAction(pal.getAttribute("data-pal")); return; }
    var b = e.target.closest("[data-bulk]");
    if (b) {
      var k = b.getAttribute("data-bulk");
      if (k === "clear") { state.sel.clear(); renderList(); renderBulk(); } else if (k === "snooze") { var ids = Array.from(state.sel); NM.pickSnooze(b).then(function (ch) { if (ch) act("snooze", ids, ch.until); }); } else act(k, Array.from(state.sel));
      return;
    }
    if (e.target.closest("[data-close-peek]") || e.target === peekSheet()) { closePeek(); var at = rowOf(state.focus); if (at) at.focus(); return; }
    var more = e.target.closest("[data-menu]");
    if (more) {
      var under = more.getBoundingClientRect(), of = more.closest(".task").getAttribute("data-id");
      rowMenu(of, under.right, under.bottom + 4, more);
      return;
    }
    var a = e.target.closest("[data-act]");
    if (a) {
      var kind2 = a.getAttribute("data-act"), one = [a.getAttribute("data-id")], fromSheet = !!a.closest("#peek-sheet");
      if (kind2 === "snooze") { NM.pickSnooze(a).then(function (ch) { if (!ch) return; if (fromSheet) closePeek(); act("snooze", one, ch.until); }); }
      else if (kind2 === "date") dateTask(one[0], a);
      else { if (fromSheet) closePeek(); act(kind2, one, undefined, a); }
      return;
    }
    var r = e.target.closest(".task[data-id]");
    var link = r && e.target.closest("a[href]");
    // A link in a row (the source chip) opens its page, never the peek.
    if (link && !link.classList.contains("t-title")) return;
    if (r) {
      var id = r.getAttribute("data-id");
      if (isLiftClick(e)) { if (link) e.preventDefault(); return; }
      // The title opens the task's page where the peek has no room, and on a modified click anywhere; a plain
      // click on a wide screen peeks as the rest of the row does, and while picking rows on a phone it picks.
      if (link) {
        var picking = state.sel.size && PHONE.matches;
        if (!picking && (NARROW.matches || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey)) return;
        e.preventDefault();
      }
      if (e.target.matches("input[type=checkbox]")) {
        if (e.target.checked) state.sel.add(id); else state.sel.delete(id);
        renderBulk();
      } else if (state.sel.size && PHONE.matches) { toggleSelected(id); } else openPeek(id);
    }
  });

  /* On a phone, as in the Android app: a long press selects a row, then a tap adds or removes rows. */
  var PHONE = NM.below("rail"), PRESS_MS = 500, PRESS_SLOP_PX = 10, LIFT_CLICK_MS = 1000;
  // From 600 px the Filter sheet is hidden (Filter and Display are menus there): close it, focus Filter.
  PHONE.addEventListener("change", function (e) {
    var sheet = document.getElementById("sheet");
    if (e.matches || !sheet || !sheet.open) return;
    sheet.close();
    var filter = document.getElementById("open-filter");
    if (filter) filter.focus();
  });
  // held: a press that selected and is still down; lifted: where it was let go, until its own click arrives.
  var press = null, held = null, lifted = null;
  function near(e, at) { return Math.abs(e.clientX - at.x) + Math.abs(e.clientY - at.y) <= PRESS_SLOP_PX; }
  /* The click a long press makes when the finger lifts is not a tap; a tap anywhere else still counts. */
  function isLiftClick(e) {
    if (held) return true;
    if (!lifted || Date.now() > lifted.until || !near(e, lifted)) return false;
    lifted = null;
    return true;
  }
  function inLongPress() { return !!held || (!!lifted && Date.now() <= lifted.until); }
  function toggleSelected(id) {
    if (state.sel.has(id)) state.sel.delete(id); else state.sel.add(id);
    renderList(); renderBulk();
  }
  function endPress() { if (press) { clearTimeout(press.timer); press = null; } }
  /* The press became a long press: select its row now, whether our timer or the browser said so first. */
  function holdPress() {
    if (!press) return;
    clearTimeout(press.timer);
    var id = press.id;
    held = { x: press.x, y: press.y };
    press = null;
    if (navigator.vibrate) navigator.vibrate(10);
    if (!state.sel.has(id)) toggleSelected(id);
  }
  document.addEventListener("pointerdown", function (e) {
    var r = e.pointerType === "touch" && e.target.closest(".task[data-id]");
    // The title link is the row itself under a finger: holding it selects, like the rest of the row.
    if (!r || e.target.closest("a:not(.t-title), button, input")) return;
    endPress();
    press = { x: e.clientX, y: e.clientY, id: r.getAttribute("data-id"), timer: setTimeout(holdPress, PRESS_MS) };
  });
  document.addEventListener("pointermove", function (e) {
    if (press && !near(e, press)) endPress();
  });
  ["pointerup", "pointercancel"].forEach(function (type) {
    document.addEventListener(type, function () {
      endPress();
      if (held) { lifted = { x: held.x, y: held.y, until: Date.now() + LIFT_CLICK_MS }; held = null; }
    });
  });
  document.addEventListener("input", function (e) {
    if (e.target.hasAttribute && e.target.hasAttribute("data-sheet-mine")) { state.mine = e.target.checked; document.getElementById("assigned-me").checked = state.mine; narrow(); return; }
    if (e.target.hasAttribute && e.target.hasAttribute("data-sheet-done")) { state.showDone = e.target.checked; document.getElementById("show-done").checked = state.showDone; load(); return; }
    if (e.target.id === "assigned-me") { state.mine = e.target.checked; narrow(); return; }
    if (e.target.id === "show-done") { state.showDone = e.target.checked; load(); return; }
    if (e.target.id === "filter") {
      state.q = e.target.value;
      clearTimeout(searchTimer);
      markSearching(true);
      var mine = ++searchSeq;
      var done = function () { if (mine === searchSeq) markSearching(false); };
      searchTimer = setTimeout(function () { searched = state.q; load(true).then(done, done); }, SEARCH_PAUSE_MS);
    }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { var opener = closePops(); if (opener) { e.preventDefault(); opener.focus(); return; } }
    // Escape lets go of a selection once nothing else (a menu, a dialog, a field) is taking it.
    if (e.key === "Escape" && state.sel.size && !NM.isTyping(e) && !document.querySelector("dialog[open]")) { e.preventDefault(); state.sel.clear(); renderList(); renderBulk(); return; }
    if (e.key === "Escape" && state.peeking && !document.querySelector("dialog[open], .menu:not([hidden])")) { e.preventDefault(); closePeek(); return; }
    var t = e.target, onRow = !!(t && t.classList && t.classList.contains("task"));
    if (NM.isTyping(e)) return;
    // On the board the arrow keys walk the cards; the list's row keys would act on rows out of sight.
    if (!state.data || e.metaKey || e.ctrlKey || e.altKey || onBoard()) return;
    var rows = Array.from(document.querySelectorAll(".task[data-id]"));
    var i = rows.findIndex(function (x) { return x.getAttribute("data-id") === state.focus; });
    if (e.key === "j" || e.key === "k") {
      var n = rows[Math.max(0, Math.min(rows.length - 1, i + (e.key === "j" ? 1 : -1)))];
      var f = n && focusRow(n.getAttribute("data-id"));
      if (f) { f.focus({ preventScroll: true }); f.scrollIntoView({ block: "nearest" }); }
    } else if ((e.key === "x" || e.key === "X") && state.focus && e.shiftKey) {
      // Shift X picks the row for bulk actions; plain X completes it, as on Today, Inbox and a project.
      if (state.sel.has(state.focus)) state.sel.delete(state.focus); else state.sel.add(state.focus);
      renderList(); renderBulk();
    } else if ((e.key === "x" || e.key === "X") && state.focus) {
      // A task that is already done has no Complete control, so X leaves it alone, as the other lists do.
      var tick = document.querySelector('.task[data-id="' + CSS.escape(state.focus) + '"] [data-act="done"]');
      if (tick) act("done", [state.focus], null, tick);
    } else if (e.key === " " && onRow) {
      e.preventDefault();
      if (state.peeking) closePeek(); else openPeek(t.getAttribute("data-id"));
    } else if (e.key === "e" && state.focus) { act("archive", [state.focus]); }
    else if (e.key === "Enter" && onRow) { location.href = "/item/" + state.focus; }
  });

  /* ---------------- row menu: right-click a task (or press H to snooze) ---------------- */
  var ROW_ACTIONS = [
    ["open", "Open", "↵"],
    ["done", "Complete", "X"],
    ["tomorrow", "Tomorrow", ""],
    ["date", "Pick a date…", ""],
    ["snooze", "Snooze…", "H"],
    ["select", "Select", "Shift X"],
    ["link", "Copy link", ""],
    ["archive", "Archive", "E"],
  ];
  function closeRowMenu() { var m = document.getElementById("row-menu"); if (m) m.remove(); }
  function rowMenu(id, x, y, anchor) {
    closeRowMenu();
    var m = document.createElement("div");
    m.id = "row-menu"; m.className = "menu"; m.setAttribute("role", "menu"); m.setAttribute("aria-label", "Task actions");
    m.innerHTML = ROW_ACTIONS.map(function (a) {
      return '<button type="button" role="menuitem" class="menu-item" data-row-act="' + a[0] + '"><span>' + a[1] + '</span>' + (a[2] ? "<kbd>" + a[2] + "</kbd>" : "") + "</button>";
    }).join("");
    var stop = NM.popover(m, { anchor: anchor, at: function (el) { return { left: anchor.matches("[data-menu]") ? x - el.offsetWidth : x, top: y }; } });
    m.addEventListener("click", function (e) {
      var b = e.target.closest("[data-row-act]");
      if (!b) return;
      var kind = b.getAttribute("data-row-act");
      stop(false);
      if (kind === "open") location.href = "/item/" + id;
      else if (kind === "select") toggleSelected(id);
      else if (kind === "tomorrow") moveDue(id, NM.addDays(NM.todayKey(), 1));
      else if (kind === "date") dateTask(id, anchor);
      else if (kind === "snooze") NM.pickSnooze(anchor || document.body).then(function (c) { if (c) act("snooze", [id], c.until); });
      else if (kind === "link") {
        NM.copyText(location.origin + "/item/" + id, "Link copied");
      } else act(kind, [id]);
    });
  }
  document.addEventListener("contextmenu", function (e) {
    var row = e.target.closest && e.target.closest(".task[data-id]");
    if (!row) return;
    e.preventDefault();
    // Chrome on Android sends this at its own long-press time, often before ours: it is the long press.
    if (press) { holdPress(); return; }
    // The browser's own long-press menu is not a second action.
    if (inLongPress()) return;
    rowMenu(row.getAttribute("data-id"), e.clientX, e.clientY, row);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key.toLowerCase() !== "h" || e.metaKey || e.ctrlKey || e.altKey || !state.focus || onBoard()) return;
    if (NM.isTyping(e)) return;
    var row = document.querySelector('.task[data-id="' + state.focus + '"]');
    if (!row) return;
    e.preventDefault();
    NM.pickSnooze(row).then(function (c) { if (c) act("snooze", [state.focus], c.until); });
  });

  var vdlg = document.getElementById("view-dialog");
  // One dialog saves the current choices as a new view, or (given a view id) renames that view.
  var renaming = null;
  function openViewDialog(id) {
    var view = id ? state.views.filter(function (v) { return v.id === id; })[0] : null;
    if (id && !view) return;
    renaming = view ? view.id : null;
    document.getElementById("vd-h").textContent = view ? "Rename view" : "Save this view";
    document.getElementById("vd-save").textContent = view ? "Rename" : "Save view";
    document.getElementById("vd-hint").hidden = !!view;
    document.getElementById("vd-err").textContent = "";
    var field = document.getElementById("vd-name");
    field.value = view ? view.name : "";
    vdlg.showModal();
    field.focus();
    if (view) field.select();
  }
  document.addEventListener("click", function (e) {
    if (e.target.id === "save-view") { openViewDialog(null); return; }
    if (e.target.id === "vd-cancel") { vdlg.close(); return; }
    var pick = e.target.closest("[data-view]");
    if (pick) {
      var v = state.views.filter(function (x) { return x.id === pick.getAttribute("data-view"); })[0];
      if (v) { state.activeView = v.id; applyState(v.state); }
      return;
    }
    var del = e.target.closest("[data-view-del]");
    if (del) {
      deleteView(del.getAttribute("data-view-del"));
      return;
    }
  });
  document.addEventListener("submit", function (e) {
    if (e.target.id !== "view-form") return;
    e.preventDefault();
    var name = document.getElementById("vd-name").value.trim();
    if (!name) { document.getElementById("vd-err").textContent = "Give the view a name."; return; }
    document.getElementById("vd-save").disabled = true;
    var done = renaming
      ? NM.server.savedViews.rename(renaming, name).then(function (v) { vdlg.close(); NM.toast("Renamed view: " + v.name); return loadViews(); })
      : NM.server.savedViews.save("tasks", name, currentState()).then(function (v) { vdlg.close(); state.activeView = v.id; NM.toast("Saved view: " + v.name); return loadViews(); });
    done.catch(function (err) { document.getElementById("vd-err").textContent = err.message; }).then(function () { document.getElementById("vd-save").disabled = false; });
  });
  function clearCell() {
    if (!state.cell) return;
    state.cell = null;
    var url = new URLSearchParams(location.search);
    CELL_KEYS.concat("label").forEach(function (k) { url.delete(k); });
    history.replaceState(history.state, "", location.pathname + (url.toString() ? "?" + url : ""));
    writeAddress();
    paintCell();
  }
  document.addEventListener("click", function (e) {
    if (!e.target.closest("[data-cell-clear]")) return;
    if (state.tab === "open") state.tab = "all";
    clearCell();
    document.getElementById("filter").focus();
    narrow();
  });
  paintCell();
  syncFields();
  searched = state.q;
  loadViews();
  load();
  /* Ctrl+K acts on the selected rows, or the row you are on. */
  NM.paletteSelection = function () { return state.sel.size ? Array.from(state.sel) : state.focus ? [state.focus] : []; };
})();
