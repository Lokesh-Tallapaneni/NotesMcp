/* Tasks page: one fetch to /api/v1/tasks/view, then everything (tabs, grouping, filter, selection,
   bulk actions, peek) happens in the browser; actions call the item APIs and re-fetch. */
(function () {
  "use strict";
  var NM = window.NM;
  var state = { views: [], activeView: null, data: null, tab: "all", group: "project", order: "default", source: "all", showDone: false, mine: false, q: "", sel: new Set(), focus: null, shown: 100 };

  var TABS = [
    ["all", "All open", function () { return true; }],
    ["overdue", "Overdue", function (t) { return t.status === "overdue"; }],
    ["today", "Due today", function (t) { return !t.done && t.due_at && NM.day(t.due_at) === "Today"; }],
    ["waiting", "Waiting", function (t) { return t.status === "waiting"; }],
    ["nodue", "No due date", function (t) { return !t.done && !t.due_at; }],
  ];

  function visible() {
    var tab = TABS.filter(function (t) { return t[0] === state.tab; })[0] || TABS[0];
    // The text search runs on the server (tasks/view?q=) over every task; these filters are local.
    var rows = state.data.tasks.filter(function (t) {
      if (!tab[2](t)) return false;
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
  var myName = "";
  function isMine(t) {
    return t.assigned_to_me || (!!myName && !!t.assignee && t.assignee.trim().toLowerCase() === myName.toLowerCase());
  }
  function syncMineControl() {
    var box = document.getElementById("assigned-me"), label = box && box.closest("label");
    if (!box) return;
    var anyRemote = state.data && state.data.tasks.some(function (t) { return t.assigned_to_me; });
    box.disabled = !myName && !anyRemote;
    if (label) label.title = box.disabled ? "Set your name in Settings, Appearance, to filter your own tasks" : "";
  }
  NM.api("/api/v1/settings/me").then(function (r) { myName = (r.name || "").trim(); syncMineControl(); if (state.data) renderList(); }).catch(function () { /* the filter stays source-only */ });

  var RANK = { urgent: 0, high: 1, medium: 2, low: 3, none: 4 };
  var ORDERS = [["default", "Default"], ["due", "Due date"], ["priority", "Priority"], ["title", "Title"]];
  var GROUPS = [["project", "Project"], ["status", "Status"], ["due", "Due"], ["none", "None"]];
  function opts(attr, list, cur) {
    return '<div class="sheet-opts">' + list.map(function (o) { return '<button type="button" class="chip" ' + attr + '="' + NM.esc(o[0]) + '" aria-pressed="' + (cur === o[0]) + '">' + NM.esc(o[1]) + "</button>"; }).join("") + "</div>";
  }
  function renderSheet() {
    var sources = [["all", "All"]].concat(Array.from(new Set(state.data.tasks.map(function (t) { return t.source; }))).sort().map(function (s) { return [s, s]; }));
    document.getElementById("sheet-body").innerHTML =
      '<div class="sheet-sec"><h3>Group by</h3>' + opts("data-sheet-g", GROUPS, state.group) + "</div>" +
      '<div class="sheet-sec"><h3>Order</h3>' + opts("data-sheet-o", ORDERS, state.order) + "</div>" +
      '<div class="sheet-sec"><h3>Source</h3>' + opts("data-sheet-s", sources, state.source) + "</div>" +
      '<div class="sheet-sec"><label style="display:flex;justify-content:space-between;align-items:center"><span>Assigned to me</span><input type="checkbox" role="switch" data-sheet-mine' + (state.mine ? " checked" : "") + '></label></div>' +
      '<div class="sheet-sec"><label style="display:flex;justify-content:space-between;align-items:center"><span>Show done</span><input type="checkbox" role="switch" data-sheet-done' + (state.showDone ? " checked" : "") + '></label></div>' +
      '<div class="sheet-sec"><button type="button" class="btn" id="sheet-save-view" style="width:100%">Save as view</button></div>';
  }
  function renderDisplay() {
    var sources = [["all", "All"]].concat(Array.from(new Set(state.data.tasks.map(function (t) { return t.source; }))).sort().map(function (s) { return [s, s]; }));
    document.getElementById("display-pop").innerHTML =
      '<div class="sheet-sec" style="border-top:0;padding-top:0"><h3>Order</h3>' + opts("data-sheet-o", ORDERS, state.order) + "</div>" +
      '<div class="sheet-sec"><h3>Source</h3>' + opts("data-sheet-s", sources, state.source) + "</div>";
  }
  function closeDisplay() {
    var pop = document.getElementById("display-pop"), btn = document.getElementById("open-display");
    if (pop.hidden) return false;
    pop.hidden = true; btn.setAttribute("aria-expanded", "false");
    return true;
  }
  function syncGroupSeg() {
    document.querySelectorAll("#group button").forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-g") === state.group ? "true" : "false"); });
  }

  // The x beside a saved view is for the mouse; keyboard and screen reader users press Delete on the view's tab.
  function deleteView(id) {
    NM.api("/api/v1/saved-views/" + id, { method: "DELETE" }).then(function () { if (state.activeView === id) state.activeView = null; NM.toast("View removed"); return loadViews(); }).catch(function (err) { NM.toast(err.message); });
  }

  document.addEventListener("keydown", function (e) {
    var tab = e.key === "Delete" && e.target.closest ? e.target.closest("[data-view]") : null;
    if (tab) { e.preventDefault(); deleteView(tab.getAttribute("data-view")); }
  });

  function openTotal() { return state.data.tab_counts ? state.data.tab_counts.all : state.data.tasks.filter(function (t) { return !t.done; }).length; }
  /* A list older than this is refreshed in the background when a tab is picked, so a switch never shows old rows. */
  var STALE_MS = 30000;
  function renderTabs() {
    var host = document.getElementById("tabs");
    host.innerHTML = TABS.map(function (t) {
      // Past the row cap the loaded rows undercount, so the server's counts (every open task) are used.
      var n = state.data.truncated && state.data.tab_counts ? state.data.tab_counts[t[0]] : state.data.tasks.filter(t[2]).length;
      return '<button type="button" role="tab" class="tab" data-tab="' + t[0] + '" aria-selected="' + (!state.activeView && state.tab === t[0]) + '">' + t[1] + '<span class="count">' + n + "</span></button>";
    }).join("");
    host.innerHTML += state.views.map(function (v) {
      return '<span class="tab-wrap" style="display:inline-flex;align-items:center"><button type="button" role="tab" class="tab" data-view="' + v.id + '" aria-selected="' + (state.activeView === v.id) + '" aria-keyshortcuts="Delete" title="Saved view (press Delete to remove it)">' + NM.esc(v.name) + '</button><button type="button" class="btn quiet" data-view-del="' + v.id + '" aria-hidden="true" tabindex="-1" style="min-width:28px;padding:0 6px">×</button></span>';
    }).join("");
    var on = host.querySelector('[aria-selected="true"]');
    if (on && on.scrollIntoView && host.scrollWidth > host.clientWidth) on.scrollIntoView({ block: "nearest", inline: "nearest" });
    NM.ink.sync(host);
    document.getElementById("sub").textContent =
      openTotal() + " open · " + state.data.done_total + " done" + (state.data.next_offset != null ? " · " + state.data.tasks.length + " of " + state.data.total + " loaded" : "");
  }

  function groupKey(t) {
    if (state.group === "project") return t.project || "No project";
    if (state.group === "status") return { overdue: "Overdue", waiting: "Waiting", open: "Open", done: "Done" }[t.status];
    if (state.group === "due") {
      if (!t.due_at) return "No due date";
      var d = NM.day(t.due_at);
      return t.status === "overdue" ? "Overdue" : d === "Today" ? "Today" : d === "Tomorrow" ? "Tomorrow" : "Later";
    }
    return "";
  }

  function dueCell(t) {
    if (!t.due_at) return '<span class="muted">—</span>';
    var cls = t.status === "overdue" ? "due-over" : "";
    return '<span class="' + cls + '">' + NM.esc(NM.day(t.due_at)) + "</span>";
  }
  /* Due or overdue text first, then priority and links, then at most two tags. */
  function subline(t) {
    var bits = [];
    if (t.status === "overdue") bits.push('<span class="due-over">' + NM.overdueLabel(t.days_overdue) + "</span>");
    if (t.priority) bits.push(NM.priorityChip(t.priority));
    if (t.status === "waiting") bits.push('<span class="due-wait">Waits on ' + t.waiting_on + "</span>");
    if (t.holds_up) bits.push("holds up " + t.holds_up);
    if (t.assignee) bits.push('<span class="assignee">@' + NM.esc(t.assignee) + "</span>");
    bits.push(NM.tagLine(t.tags, 2));
    return bits.filter(Boolean).join(" · ");
  }

  function row(t) {
    return (
      '<div class="task" tabindex="0" data-id="' + t.id + '" aria-current="' + (state.focus === t.id) + '">' +
      '<input type="checkbox" aria-label="Select ' + NM.title(t.title) + '"' + (state.sel.has(t.id) ? " checked" : "") + ">" +
      NM.status(t.status) +
      '<div style="min-width:0"><div class="t-title">' + NM.title(t.title, "(untitled)") + '</div><div class="meta">' + subline(t) + "</div></div>" +
      '<div class="t-proj muted">' + NM.esc(t.project || "") + "</div>" +
      '<div class="t-due">' + dueCell(t) + "</div>" +
      '<div class="t-src">' + NM.srcTag(t.source, t.ref) + "</div></div>"
    );
  }

  function renderList() {
    var rows = visible();
    var host = document.getElementById("list");
    // Drop a column that would be blank on every row: Project when grouped by it or unused, Source with one source.
    var panel = host.closest ? host.closest(".task-list") : null;
    if (panel) {
      panel.classList.toggle("no-proj", state.group === "project" || !rows.some(function (t) { return t.project; }));
      panel.classList.toggle("no-due", !rows.some(function (t) { return t.due_at; }));
      panel.classList.toggle("no-src", !NM.sourceNames || NM.sourceNames.length < 2);
    }
    if (!rows.length) {
      var total = state.data.tasks.length, filters = [];
      if (state.q) filters.push("“" + state.q + "”");
      if (state.tab !== "all") filters.push((TABS.filter(function (t) { return t[0] === state.tab; })[0] || TABS[0])[1]);
      if (state.mine) filters.push("Assigned to me");
      if (state.source !== "all") filters.push(state.source);
      // A server-side search that finds nothing is "Nothing matches", not an empty workspace.
      host.innerHTML = (!total && state.data.next_offset == null && !searched)
        ? '<div class="empty"><b style="display:block;font-size:16px;color:var(--ink)">No tasks yet</b><p style="margin:8px 0 12px">Connect a source or write a task in any note.</p><a class="btn primary" href="/settings/connect">Connect a source</a> <button type="button" class="btn" data-new-item>New task</button></div>'
        : '<div class="empty"><b style="display:block;font-size:16px;color:var(--ink)">Nothing matches</b><p class="meta" style="margin:8px 0 12px">' + (filters.length ? "Filters: " + NM.esc(filters.join(" · ")) : "You are clear.") + '</p>' + (filters.length ? '<button type="button" class="btn" id="clear-filters">Clear filters</button>' : "") + "</div>" + nextPage(filters.length);
      return;
    }
    var total = rows.length;
    var signature = [state.tab, state.group, state.order, state.source, state.mine, state.q, state.activeView, state.showDone].join("|");
    if (signature !== state.signature) { state.signature = signature; state.shown = 100; }
    rows = rows.slice(0, state.shown);
    var order = [];
    var groups = {};
    rows.forEach(function (t) {
      var k = groupKey(t);
      if (!(k in groups)) { groups[k] = []; order.push(k); }
      groups[k].push(t);
    });
    var rank = { Overdue: 0, Today: 1, Tomorrow: 2, Later: 3, "No due date": 4 };
    if (state.group === "due") order.sort(function (a, b) { return (rank[a] || 9) - (rank[b] || 9); });
    NM.reconcile(host, order.map(function (k) {
      var list = groups[k];
      var head = "";
      if (k) head = '<div class="group-head" data-key="head:' + NM.esc(k) + '"><span>' + NM.esc(k) + '</span><span class="muted">' + list.length + " open</span></div>";
      return head + list.map(row).join("");
    }).join("") + (total > rows.length
      ? '<div class="load-more"><button type="button" class="btn" id="show-more">Show ' + Math.min(100, total - rows.length) + " more</button><span class=\"meta\"> " + rows.length + " of " + total + " shown</span></div>"
      : nextPage(state.tab !== "all" || state.mine || state.source !== "all")));
  }

  /* The server sends at most one page of tasks; past the loaded rows, a row offers the next page and
     says honestly that filters only look at what is loaded. */
  function nextPage(filtered) {
    var d = state.data;
    if (d.next_offset == null) return "";
    var left = Math.max(0, (d.total || 0) - d.tasks.length);
    return '<div class="load-more" data-key="next-page"><button type="button" class="btn" id="load-next">Load more (' + left + " left)</button>" +
      '<span class="meta"> ' + (filtered ? "Filters cover the " + d.tasks.length + " loaded tasks of " + d.total + "." : d.tasks.length + " of " + d.total + " loaded") + "</span></div>";
  }
  function pageUrl(offset) {
    var q = state.q.trim();
    return "/api/v1/tasks/view?offset=" + offset + (state.showDone ? "&include_done=true" : "") + (q ? "&q=" + encodeURIComponent(q) : "");
  }
  function loadNext(btn) {
    if (btn) btn.disabled = true;
    return NM.api(pageUrl(state.data.next_offset)).then(function (d) {
      var have = {};
      state.data.tasks.forEach(function (t) { have[t.id] = true; });
      state.data.tasks = state.data.tasks.concat(d.tasks.filter(function (t) { return !have[t.id]; }));
      state.data.next_offset = d.next_offset; state.data.total = d.total; state.data.truncated = d.truncated;
      paint();
    }).catch(function (e) { if (btn) btn.disabled = false; NM.reportError(e, function () { loadNext(btn); }); });
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("#load-next");
    if (b && state.data) loadNext(b);
  });

  function renderBulk() {
    var bar = document.getElementById("bulk"), panel = document.querySelector(".task-list");
    bar.hidden = state.sel.size === 0;
    if (panel) panel.classList.toggle("selecting", state.sel.size > 0);
    document.getElementById("bulk-n").textContent = state.sel.size + " selected";
  }

  function peek(id) {
    state.focus = id;
    document.getElementById("task-cols").classList.toggle("no-peek", !id);
    var t = state.data.tasks.filter(function (x) { return x.id === id; })[0];
    var host = document.getElementById("peek");
    if (!t) { host.innerHTML = '<p class="muted">Select a task to peek.</p>'; return; }
    host.innerHTML =
      '<div style="display:flex;justify-content:space-between"><span class="muted">Peek</span><a class="link" href="/item/' + encodeURIComponent(t.id) + '">Open full page</a></div>' +
      '<h2 class="h2" style="display:flex;gap:8px;align-items:center;margin-top:10px">' + NM.status(t.status) + NM.title(t.title, "(untitled)") + "</h2>" +
      "<dl><dt>Status</dt><dd>" + ({ overdue: t.days_overdue + " days overdue", waiting: "Waiting on " + t.waiting_on, open: "Open", done: "Done" }[t.status]) + "</dd>" +
      "<dt>Due</dt><dd>" + (t.due_at ? NM.esc(NM.day(t.due_at)) : "—") + "</dd>" +
      "<dt>Project</dt><dd>" + NM.esc(t.project || "—") + "</dd>" +
      (NM.srcTag(t.source, t.ref) ? "<dt>Source</dt><dd>" + NM.srcTag(t.source, t.ref) + "</dd>" : "") + '</dl><div id="peek-rel" class="meta">Loading relationships…</div>' +
      '<div style="display:flex;gap:8px;margin-top:12px"><button class="btn" data-act="done" data-id="' + t.id + '">Complete</button><button class="btn" data-act="snooze" data-id="' + t.id + '">Snooze</button></div>';
    // Holding J or K moves through many rows a second: fetch only for the row the cursor stops on.
    clearTimeout(peekTimer);
    peekTimer = setTimeout(function () { if (state.focus === id) peekRelationships(id); }, PEEK_FETCH_DELAY_MS);
  }
  var peekTimer = null, PEEK_FETCH_DELAY_MS = 150;
  function peekRelationships(id) {
    NM.api("/api/v1/items/" + id + "/relationships").then(function (r) {
      var el = document.getElementById("peek-rel");
      if (!el || state.focus !== id) return;
      function list(title, nodes) {
        if (!nodes.length) return "";
        return "<h3 style='margin:12px 0 4px;font-size:13px;color:var(--ink)'>" + title + "</h3>" + nodes.map(function (n) {
          return '<div style="display:flex;gap:8px;align-items:center;padding:4px 0">' + NM.status(n.done ? "done" : "waiting") + '<a class="link" href="/item/' + encodeURIComponent(n.id) + '">' + NM.title(n.title, "(untitled)") + "</a></div>";
        }).join("");
      }
      el.innerHTML = list("Waits on", r.waits_on) + list("Holds up", r.holds_up) || "No dependencies.";
    }).catch(function () {
      var el = document.getElementById("peek-rel");
      if (el) el.textContent = "";
    });
  }

  function paint() { renderTabs(); renderList(); renderBulk(); syncMineControl(); }
  document.addEventListener("click", function (e) {
    if (!e.target.closest("#show-more")) return;
    state.shown += 100;
    renderList();
  });

  function currentState() {
    return { tab: state.tab, group: state.group, order: state.order, mine: state.mine, showDone: state.showDone, q: state.q, source: state.source };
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
  function applyState(st) {
    var keep = state.showDone;
    state.tab = st.tab || "all"; state.group = st.group || "project"; state.order = st.order || "default";
    state.mine = !!st.mine; state.showDone = !!st.showDone; state.q = st.q || ""; state.source = st.source || "all";
    document.getElementById("filter").value = state.q;
    document.getElementById("assigned-me").checked = state.mine;
    document.getElementById("show-done").checked = state.showDone;
    document.querySelectorAll("#group button").forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-g") === state.group)); });
    if (keep === state.showDone && state.q === searched) { paint(); return Promise.resolve(); }
    searched = state.q;
    return load(true);
  }
  function loadViews() {
    return NM.api("/api/v1/saved-views").then(function (d) { state.views = d.views; if (state.data) renderTabs(); }).catch(function () {});
  }
  /* A refresh reads as many pages as were loaded, so rows the person already paged in stay. */
  function readPages(want, d) {
    if (!d.next_offset || d.tasks.length >= want) return Promise.resolve(d);
    return NM.api(pageUrl(d.next_offset)).then(function (more) {
      d.tasks = d.tasks.concat(more.tasks); d.next_offset = more.next_offset; d.total = more.total; d.truncated = more.truncated;
      return readPages(want, d);
    });
  }
  /* ``fresh``: a new search or filter starts from its first page; a refresh keeps the pages loaded.
     Only the newest request may paint, so a slow answer to an old search never wins. */
  var loadSeq = 0;
  function load(fresh) {
    var want = state.data && fresh !== true ? state.data.tasks.length : 0, mine = ++loadSeq;
    return NM.api(pageUrl(0)).then(function (first) { return readPages(want, first); }).then(function (d) {
      if (mine !== loadSeq) return;
      state.data = d;
      state.loadedAt = Date.now();
      state.sel.forEach(function (id) { if (!d.tasks.some(function (t) { return t.id === id; })) state.sel.delete(id); });
      paint();
      if (state.focus) peek(state.focus);
    }).catch(function (e) {
      document.getElementById("list").innerHTML = '<div class="empty due-over" role="alert">Could not load tasks: ' + NM.esc(e.message) + ' <button class="btn" id="retry">Retry</button></div>';
      var r = document.getElementById("retry");
      if (r) r.addEventListener("click", load);
    });
  }

  /* The title of the one task an action is for, so its toast can name it ("" for several). */
  function titleFor(ids) {
    if (ids.length !== 1 || !state.data) return "";
    var hit = state.data.tasks.filter(function (t) { return t.id === ids[0]; })[0];
    return hit ? hit.title : "";
  }

  function snoozeTasks(ids, until) {
    var title = titleFor(ids);
    return NM.itemActions.snooze(ids, until).then(function (res) {
      NM.itemActions.reportSnooze(res, until, load, true, function () { snoozeTasks(ids, until); }, title);
      state.sel = new Set(res.failed.map(function (f) { return f.id; }));
      return load().then(NM.refreshNav);
    });
  }

  function act(kind, ids, until) {
    if (kind === "snooze") return snoozeTasks(ids, until);
    var title = titleFor(ids);
    return NM.itemActions.run(kind, ids).then(function (res) {
      NM.itemActions.report(res, load, { title: title, countLabel: true, keepSelectedNote: true, retry: function () { act(kind, ids); } });
      state.sel = new Set(res.failed.map(function (f) { return f.id; }));
      return load().then(NM.refreshNav);
    });
  }


  document.addEventListener("click", function (e) {
    if (e.target.id === "clear-filters") {
      var hadSearch = !!state.q;
      state.q = ""; state.tab = "all"; state.mine = false; state.source = "all";
      document.getElementById("filter").value = ""; document.getElementById("assigned-me").checked = false;
      if (hadSearch) { searched = ""; load(true); } else paint();
      return;
    }
    var tab = e.target.closest("[data-tab]");
    if (tab) {
      var next = tab.getAttribute("data-tab");
      var step = TABS.findIndex(function (t) { return t[0] === next; }) - TABS.findIndex(function (t) { return t[0] === state.tab; });
      state.tab = next; state.activeView = null; paint();
      if (step) NM.swapIn(document.getElementById("list"), step);
      if (Date.now() - (state.loadedAt || 0) > STALE_MS) load();
      return;
    }
    var dlg = document.getElementById("sheet");
    if (e.target.closest("#open-display")) {
      var pop = document.getElementById("display-pop");
      if (pop.hidden) { renderDisplay(); pop.hidden = false; e.target.closest("#open-display").setAttribute("aria-expanded", "true"); } else closeDisplay();
      return;
    }
    if (!e.target.closest("#display-pop")) closeDisplay();
    if (e.target.closest("#open-sheet")) { renderSheet(); dlg.showModal(); return; }
    if (e.target.closest("#sheet-done") || e.target === dlg) { dlg.close(); return; }
    if (e.target.id === "sheet-save-view") { dlg.close(); document.getElementById("save-view").click(); return; }
    var sg = e.target.closest("[data-sheet-g]"), so = e.target.closest("[data-sheet-o]"), ss = e.target.closest("[data-sheet-s]");
    if (sg || so || ss) {
      if (sg) state.group = sg.getAttribute("data-sheet-g");
      if (so) state.order = so.getAttribute("data-sheet-o");
      if (ss) state.source = ss.getAttribute("data-sheet-s");
      syncGroupSeg(); renderSheet(); if (!document.getElementById("display-pop").hidden) renderDisplay(); paint(); return;
    }
    var g = e.target.closest("#group button");
    if (g) {
      state.group = g.getAttribute("data-g");
      document.querySelectorAll("#group button").forEach(function (b) { b.setAttribute("aria-pressed", b === g ? "true" : "false"); });
      renderList(); return;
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
    var a = e.target.closest("[data-act]");
    if (a) { var kind2 = a.getAttribute("data-act"), one = [a.getAttribute("data-id")]; if (kind2 === "snooze") { NM.pickSnooze(a).then(function (ch) { if (ch) act("snooze", one, ch.until); }); } else act(kind2, one); return; }
    var r = e.target.closest(".task[data-id]");
    if (r) {
      var id = r.getAttribute("data-id");
      if (e.target.matches("input[type=checkbox]")) {
        if (e.target.checked) state.sel.add(id); else state.sel.delete(id);
        renderBulk();
      } else { peek(id); renderList(); }
    }
  });
  document.addEventListener("input", function (e) {
    if (e.target.hasAttribute && e.target.hasAttribute("data-sheet-mine")) { state.mine = e.target.checked; document.getElementById("assigned-me").checked = state.mine; paint(); return; }
    if (e.target.hasAttribute && e.target.hasAttribute("data-sheet-done")) { state.showDone = e.target.checked; document.getElementById("show-done").checked = state.showDone; load(); return; }
    if (e.target.id === "assigned-me") { state.mine = e.target.checked; renderList(); return; }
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
    if (e.key === "Escape" && closeDisplay()) { document.getElementById("open-display").focus(); return; }
    var t = e.target;
    if (t && (t.tagName === "INPUT" && t.type !== "checkbox" || t.tagName === "TEXTAREA")) return;
    if (!state.data || e.metaKey || e.ctrlKey || e.altKey) return;
    var rows = Array.from(document.querySelectorAll(".task[data-id]"));
    var i = rows.findIndex(function (x) { return x.getAttribute("data-id") === state.focus; });
    if (e.key === "j" || e.key === "k") {
      var n = rows[Math.max(0, Math.min(rows.length - 1, i + (e.key === "j" ? 1 : -1)))];
      if (n) { peek(n.getAttribute("data-id")); renderList(); var f = document.querySelector('.task[data-id="' + state.focus + '"]'); if (f) f.scrollIntoView({ block: "nearest" }); }
    } else if (e.key === "x" && state.focus) {
      if (state.sel.has(state.focus)) state.sel.delete(state.focus); else state.sel.add(state.focus);
      renderList(); renderBulk();
    } else if (e.key === " " && t && t.classList && t.classList.contains("task")) {
      e.preventDefault(); peek(t.getAttribute("data-id")); renderList();
    } else if (e.key === "e" && state.focus) { act("archive", [state.focus]); }
    else if (e.key === "Enter" && state.focus && rows.length) { location.href = "/item/" + state.focus; }
  });

  /* ---------------- row menu: right-click a task (or press H to snooze) ---------------- */
  var ROW_ACTIONS = [
    ["open", "Open", "↵"],
    ["done", "Mark done", "X"],
    ["snooze", "Snooze…", "H"],
    ["link", "Copy link", "Ctrl C"],
    ["archive", "Archive", "E"],
  ];
  function closeRowMenu() { var m = document.getElementById("row-menu"); if (m) m.remove(); }
  function rowMenu(id, x, y, anchor) {
    closeRowMenu();
    var m = document.createElement("div");
    m.id = "row-menu"; m.className = "menu"; m.setAttribute("role", "menu"); m.setAttribute("aria-label", "Task actions");
    m.innerHTML = ROW_ACTIONS.map(function (a) {
      return '<button type="button" role="menuitem" class="menu-item" data-row-act="' + a[0] + '"><span>' + a[1] + '</span><kbd>' + a[2] + "</kbd></button>";
    }).join("");
    document.body.appendChild(m);
    m.style.left = Math.max(8, Math.min(window.innerWidth - m.offsetWidth - 8, x)) + "px";
    m.style.top = Math.max(8, Math.min(window.innerHeight - m.offsetHeight - 8, y)) + "px";
    var items = Array.prototype.slice.call(m.querySelectorAll("button"));
    items[0].focus();
    function away(e) { if (!m.contains(e.target)) stop(); }
    function keys(e) {
      var k = items.indexOf(document.activeElement);
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); stop(); if (anchor && anchor.focus) anchor.focus(); }
      else if (e.key === "ArrowDown") { e.preventDefault(); items[(k + 1) % items.length].focus(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); items[(k - 1 + items.length) % items.length].focus(); }
    }
    function stop() { document.removeEventListener("mousedown", away, true); document.removeEventListener("keydown", keys, true); m.remove(); }
    document.addEventListener("mousedown", away, true);
    document.addEventListener("keydown", keys, true);
    m.addEventListener("click", function (e) {
      var b = e.target.closest("[data-row-act]");
      if (!b) return;
      var kind = b.getAttribute("data-row-act");
      stop();
      if (kind === "open") location.href = "/item/" + id;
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
    rowMenu(row.getAttribute("data-id"), e.clientX, e.clientY, row);
  });
  document.addEventListener("keydown", function (e) {
    var t = e.target;
    if (e.key.toLowerCase() !== "h" || e.metaKey || e.ctrlKey || e.altKey || !state.focus) return;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT")) return;
    var row = document.querySelector('.task[data-id="' + state.focus + '"]');
    if (!row) return;
    e.preventDefault();
    NM.pickSnooze(row).then(function (c) { if (c) act("snooze", [state.focus], c.until); });
  });

  var vdlg = document.getElementById("view-dialog");
  document.addEventListener("click", function (e) {
    if (e.target.id === "save-view") { document.getElementById("vd-err").textContent = ""; document.getElementById("vd-name").value = ""; vdlg.showModal(); document.getElementById("vd-name").focus(); return; }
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
    NM.api("/api/v1/saved-views", { body: { name: name, state: currentState() } }).then(function (v) { vdlg.close(); state.activeView = v.id; NM.toast("Saved view " + v.name); return loadViews(); }).catch(function (err) { document.getElementById("vd-err").textContent = err.message; }).then(function () { document.getElementById("vd-save").disabled = false; });
  });
  loadViews();
  load();
  /* Ctrl+K acts on the selected rows, or the row you are on. */
  NM.paletteSelection = function () { return state.sel.size ? Array.from(state.sel) : state.focus ? [state.focus] : []; };
  var refresh = NM.live(load, 60000);
  document.addEventListener("nm:changed", refresh);
})();
