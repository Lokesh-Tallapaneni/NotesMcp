/* Projects, Tags, Activity and Sources: API-driven management pages. Every action calls an /api
   route and re-renders in place; there is no page reload and no event stream. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var host = $("list");
  var kind = host.getAttribute("data-kind");
  var state = { editing: null, confirm: null, openRepeats: {} };

  var fail = NM.showError;
  function emptyMsg(m) { host.innerHTML = '<div class="empty">' + m + "</div>"; }

  /* ---------------- projects ---------------- */
  // The Active/Archived tab lives in the URL, so Archived can be linked to and survives a reload.
  state.showArchived = new URLSearchParams(window.location.search).get("show") === "archived";
  state.projGroup = "none";
  state.projFilter = "";
  function fetchProjects() {
    return Promise.all([
      NM.server.projects.all({ include_archived: true }),
      NM.server.tasks.byProject(),
      // The sidebar's list says which projects are starred (all of them, in the order starred).
      NM.navCounts({ fresh: true }),
    ]);
  }
  /* A star puts the project in the sidebar and the phone Menu; the toast's Undo takes it back. A second click
     for the same thing while the first is on its way is dropped (the button stays usable, so focus never leaves it);
     the opposite one, a click or the toast's Undo, waits its turn. */
  var starring = {};
  function setStar(id, name, on, undoable) {
    var before = starring[id];
    if (before && before.on === on) return before.run;
    var run = (before ? before.run : Promise.resolve()).then(function () { return NM.server.projects.star(id, on); }).then(function () {
      NM.forgetCounts();
      NM.toast((on ? "Starred: " : "Unstarred: ") + name, undoable ? function () { setStar(id, name, !on, false); } : null);
      return load();
    }).then(NM.refreshNav).catch(fail).then(function () { if (starring[id].run === run) delete starring[id]; });
    starring[id] = { on: on, run: run };
    return run;
  }
  function starButton(p, starred) {
    return '<button type="button" class="star-btn" data-star="' + NM.esc(p.id) + '" data-star-name="' + NM.esc(p.name) + '" aria-pressed="' + starred + '" aria-label="' + (starred ? "Unstar " : "Star ") + NM.esc(p.name) + '">' + NM.STAR_ICON + "</button>";
  }
  // Overdue text comes first and in the overdue colour, as in every other list; a future date stays plain.
  function nextDue(next) {
    var when = next.days_overdue > 0
      ? '<span class="due-over" title="' + NM.esc(NM.day(next.due_at)) + '">' + NM.overdueLabel(next.days_overdue) + "</span>"
      : '<span class="meta nums">' + NM.esc(NM.day(next.due_at)) + "</span>";
    return when + ' <span class="next-due">' + NM.title(next.title) + "</span>";
  }
  function paintProjects(r) {
    if (r !== state.projData) state.projAt = Date.now();
    state.projData = r;
    var open = r[1], all = r[0].items;
    var starred = {};
    (r[2].projects || []).forEach(function (p) { if (p.starred) starred[p.id] = true; });
    var active = all.filter(function (p) { return !p.archived; }), archived = all.filter(function (p) { return p.archived; });
    $("sub").textContent = active.length + (active.length === 1 ? " project · " : " projects · ") + open.open_tasks + (open.open_tasks === 1 ? " open task" : " open tasks");
    var seg = $("proj-seg");
    if (seg) {
      seg.innerHTML = '<button type="button" class="tab" role="tab" data-show="active" aria-selected="' + !state.showArchived + '">Active</button><button type="button" class="tab" role="tab" data-show="archived" aria-selected="' + state.showArchived + '">Archived <span class="count">' + archived.length + "</span></button>";
      NM.ink.sync(seg);
    }
    // Tree order and full paths come from every project, so a child of an archived parent still says where it sits.
    var tree = NM.projectTree(all), entryOf = {};
    tree.forEach(function (e) { entryOf[e.project.id] = e; });
    var rows = tree.map(function (e) { return e.project; }).filter(function (p) { return state.showArchived ? p.archived : !p.archived; });
    // The filter matches the whole path ("Data › API"), ignoring case; matches drop their indent and say where they sit.
    var query = state.projFilter.trim().toLowerCase(), filtering = !!query;
    if (filtering) rows = rows.filter(function (p) { return entryOf[p.id].path.toLowerCase().indexOf(query) >= 0; });
    // Per-project open-task figures come from the server, so they count every open task.
    var NONE = { open: 0, overdue: 0, waiting: 0, dated: 0, next_due: null, source: "local" };
    rows.forEach(function (p) { p.source = (open.projects[p.id] || NONE).source; });
    var grouped = state.projGroup === "source";
    if (grouped) rows = rows.slice().sort(function (a, b) { return a.source.localeCompare(b.source) || entryOf[a.id].path.localeCompare(entryOf[b.id].path); });
    var lastSource = null;
    // Grouping by source means something only with two or more connected sources.
    if ($("proj-group")) $("proj-group").hidden = !NM.sourceNames || NM.sourceNames.length < 2;
    document.querySelectorAll("#proj-group button").forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-group") === state.projGroup)); });
    if (!rows.length) return emptyMsg(filtering ? 'No projects match "' + NM.esc(state.projFilter.trim()) + '"' : state.showArchived ? '<b class="empty-title">Nothing archived</b>' : '<b class="empty-title">No projects yet</b><p class="meta"><span class="phone-hide">Create one with New project</span><span class="phone-only">Create one with +</span></p>');
    var flat = grouped || state.showArchived || filtering, body = rows.map(function (p) {
      var f = open.projects[p.id] || NONE, entry = entryOf[p.id], indent = flat ? 0 : entry.depth;
      var where = entry.parentPath && (flat || !indent) ? "in " + NM.esc(entry.parentPath) : "";
      var groupRow = "";
      if (grouped && p.source !== lastSource) { lastSource = p.source; groupRow = '<tr class="group-row"><td colspan="6"><b>' + NM.esc(NM.srcName(p.source)) + "</b></td></tr>"; }
      var late = f.overdue ? '<span class="due-over">' + f.overdue + " overdue</span>" : "", held = f.waiting ? '<span class="due-wait">' + f.waiting + " waiting</span>" : "";
      // The figure columns are hidden on a phone, so the row says them, what needs a look first.
      var figures = p.archived ? "" : [late, held, f.open ? f.open + " open" : ""].filter(Boolean).map(function (x) { return '<span class="proj-figure">' + x + "</span>"; }).join("");
      var about = [NM.srcTag(p.source), where].filter(Boolean).join(" · ");
      var name = '<div class="title u-weight-500 proj-title"><a class="link link-quiet" href="/projects/' + encodeURIComponent(p.id) + '">' + NM.esc(p.name) + "</a>" + (p.archived ? "" : starButton(p, !!starred[p.id])) + "</div>" +
        (about ? '<div class="meta">' + about + "</div>" : "") + (figures ? '<div class="meta proj-figures">' + figures + "</div>" : "");
      var first = groupRow + '<tr data-key="' + NM.esc(p.id) + '"><td style="--indent:' + indent + '">' + name + "</td>";
      if (p.archived) return first + '<td><button class="btn" data-restore-project="' + NM.esc(p.id) + '">Restore</button></td></tr>';
      // The server's health, so a posted update wins here as on the project page. On track is the default, so
      // only a project that needs a look says so, with the reason beside it.
      var health = open.health[p.id] || "on_track", h = NM.HEALTH[health], onTrack = health === "on_track";
      var why = [late, held].filter(Boolean).join(", ") || (onTrack ? "" : '<span class="meta">Said in its last update</span>');
      return first + "<td>" + (onTrack ? "" : '<span class="proj-health ' + h[1] + '">' + NM.status(h[2]) + h[0] + "</span>") + "</td><td>" + why + '</td><td class="num">' + (f.open || "") + "</td>" +
        (f.next_due ? '<td class="proj-next" title="' + NM.esc(NM.plainTitle(f.next_due.title)) + '">' + nextDue(f.next_due) + "</td>" : "<td></td>") +
        '<td><button type="button" class="btn quiet row-more" data-row-more aria-haspopup="menu" aria-label="Actions for ' + NM.esc(p.name) + '">' + NM.MORE_ICON + "</button>" +
        '<button type="button" hidden data-edit></button><button type="button" hidden data-move></button><button type="button" hidden data-archive-ask></button></td></tr>';
    }).join("");
    var put = keepControl();
    host.innerHTML = state.showArchived
      ? '<table class="grid proj-grid is-archived"><thead><tr><th>Project</th><th><span class="sr-only">Restore</span></th></tr></thead><tbody>' + body + '</tbody></table><p class="meta proj-note">Their tasks and notes are hidden until you restore them.</p>'
      : '<table class="grid proj-grid"><thead><tr><th>Project</th><th title="Worked out from overdue and blocked work">Health</th><th>Why</th><th class="num">Open</th><th>Next due</th><th><span class="sr-only">Actions</span></th></tr></thead><tbody>' + body + "</tbody></table>";
    put();
  }

  /* The table is drawn whole, so focus on one of its controls is handed to the same control of the same project,
     or of the row that took its place. */
  function keepControl() {
    var rows = function () { return Array.prototype.slice.call(host.querySelectorAll("tr[data-key]")); };
    var el = document.activeElement, row = el && host.contains(el) && el.closest("tr[data-key]");
    if (!row) return function () {};
    var key = row.getAttribute("data-key"), at = rows().indexOf(row), what = el.matches("[data-star]") ? "[data-star]" : el.matches("a") ? "a.link" : "[data-row-more], [data-restore-project]";
    return function () {
      var now = rows(), to = now.filter(function (r) { return r.getAttribute("data-key") === key; })[0] || now[Math.min(at, now.length - 1)];
      var control = to && to.querySelector(what);
      if (control) control.focus();
    };
  }

  // Active or Archived, grouping and the filter change only what is drawn: the last answer is drawn again.
  function redrawProjects(focus) {
    if (!state.projData) { load(); return; }
    paintProjects(state.projData);
    var el = focus && document.querySelector(focus);
    if (el) el.focus();
  }
  /* What the shared dialog needs from this page; closing it goes back to the row it was opened from, or to the
     one in its place when a live update already took that row away. */
  function managing(id) {
    var rows = function () { return Array.prototype.slice.call(host.querySelectorAll("tr[data-key]:not(.row-out)")); };
    var is = function (r) { return r.getAttribute("data-key") === id; }, at = rows().findIndex(is);
    return { load: load, closed: function () {
      var now = rows(), row = at < 0 ? null : now.filter(is)[0] || now[Math.min(at, now.length - 1)];
      if (row) row.querySelector("[data-row-more]").focus();
    } };
  }
  function activeProjects() { return state.projData[0].items.filter(function (p) { return !p.archived; }); }
  function projectOf(el) {
    var id = el.closest("tr").getAttribute("data-key");
    return activeProjects().filter(function (p) { return p.id === id; })[0];
  }
  function leaveTag() {
    var tag = state.editing;
    state.editing = null;
    paintTags(state.tagData);
    var more = tag && host.querySelector('[data-tag-more="' + CSS.escape(tag) + '"]');
    if (more) more.focus();
  }

  /* ---------------- tags ---------------- */
  state.tagFilter = "";
  /* A tag change is logged; Undo reverts that entry, so Delete and Merge need no confirm. */
  function runTagChange(call, said) {
    return call.then(function (r) {
      state.editing = null;
      if (r && r.change_id != null) NM.toast(said(r), function () { return NM.server.changes.revert(r.change_id).then(function () { return load(); }).then(NM.refreshNav).catch(fail); });
      else if (r) NM.toast(said(r));
      return load();
    }).then(NM.refreshNav).catch(fail);
  }
  function itemsLine(n) { return n === 1 ? "1 item" : n + " items"; }
  function deleteTag(name) {
    var n = (tagPager.items.filter(function (x) { return x.name === name; })[0] || {}).item_count || 0;
    runTagChange(NM.server.tags.remove(tagId(name)), function () { return "Deleted tag: #" + name + (n ? " from " + itemsLine(n) : ""); });
  }
  function mergeTag(from, into) {
    runTagChange(NM.server.tags.merge(tagId(from), into.name), function () { return "Merged #" + from + " into #" + into.name; });
  }
  function pickMergeTarget(from) {
    NM.paletteChoose({
      placeholder: "Merge #" + from + " into which tag?",
      choices: function (typed) {
        return NM.server.tags.list({ q: typed.trim().replace(/^#/, ""), limit: 30 }).then(function (r) {
          return r.items.filter(function (t) { return t.name !== from; }).map(function (t) { return { label: "#" + t.name, sub: itemsLine(t.item_count), value: t }; });
        });
      },
      apply: function (into) { mergeTag(from, into); },
    });
  }
  function similar(a, b) {
    var n = function (x) { return x.toLowerCase().replace(/s$/, ""); };
    return a !== b && n(a) === n(b);
  }
  function tagId(name) {
    var found = tagPager.items.filter(function (x) { return x.name === name; })[0];
    return found ? found.id : null;
  }
  var tagPager = NM.pager(function (cursor) {
    return NM.server.tags.list({ cursor: cursor, q: state.tagFilter.trim() }).then(function (d) { return { items: d.items, next: d.next_cursor, total: d.total }; });
  });
  if (kind === "tags") NM.wireLoadMore(tagPager, function () { return loadTags(true); }, fail);
  // ``how``: true for the next page, "filter" for a new filter, else a full read. The per-tag counts do not depend
  // on the filter or the page, so only a full read (the first load, a live refresh, a change) asks for them again.
  function fetchTags(how) {
    var reuse = (how === true || how === "filter") && state.tagSums;
    var sums = reuse ? Promise.resolve(state.tagSums) : Promise.all([
      NM.server.queries.summarize({ group_by: ["tag", "status"], is_task: true }),
      NM.server.queries.summarize({ group_by: ["tag"], is_task: false }),
      NM.server.queries.summarize({ group_by: ["tag", "source"] }),
    ]).then(function (got) { state.tagSums = got; return got; });
    return Promise.all([how === true ? Promise.resolve(tagPager) : tagPager.load(), sums]).then(function (r) { return [r[0]].concat(r[1]); });
  }
  function paintTags(r) {
    state.tagData = r;
    var by = {};
    r[1].rows.forEach(function (x) {
      var t = by[x.group[0]] = by[x.group[0]] || { open: 0, overdue: 0, done: 0 };
      if (x.group[1] === "done") t.done += x.count; else t.open += x.count;
      if (x.group[1] === "overdue") t.overdue += x.count;
    });
    var notes = {}; r[2].rows.forEach(function (x) { notes[x.group[0]] = x.count; });
    var src = {}; r[3].rows.forEach(function (x) { (src[x.group[0]] = src[x.group[0]] || []).push(x.group[1]); });
    // The server filters by name (q), so every page is searched, not just the loaded one.
    var all = r[0].items, rows = all, q = state.tagFilter.trim();
    var total = r[0].total == null ? all.length : r[0].total;
    $("sub").textContent = q ? total + (total === 1 ? " tag matches “" : " tags match “") + q + "”" : total + (total === 1 ? " tag" : " tags");
    // A source chip says something only with two or more connected sources (NM.srcTag decides); otherwise the column goes.
    var fromOf = {};
    rows.forEach(function (t) { fromOf[t.name] = (src[t.name] || []).map(function (x) { return NM.srcTag(x); }).join(" "); });
    var showFrom = rows.some(function (t) { return fromOf[t.name]; });
    // A Done column of zeros says nothing, so it is drawn only when some tag has done tasks.
    var showDone = rows.some(function (t) { return (by[t.name] || {}).done; });
    var table = rows.length ? '<table class="grid stack-grid tag-grid"><thead><tr><th>Tag</th><th class="num">Open</th><th class="num">Overdue</th>' + (showDone ? '<th class="num">Done</th>' : "") + '<th class="num">Notes</th>' + (showFrom ? "<th>Comes from</th>" : "") + '<th></th></tr></thead><tbody>' + rows.map(function (t) {
      var c = by[t.name] || { open: 0, overdue: 0, done: 0 };
      var noteCount = notes[t.name] || 0;
      // The figure columns are hidden on a phone, so the row's meta line says what is open and overdue.
      var figures = [[c.open, "open"], [c.overdue, "overdue"], [noteCount, noteCount === 1 ? "note" : "notes"]].filter(function (x) { return x[0]; }).map(function (x) { return x[0] + " " + x[1]; }).join(" · ");
      var name = state.editing === t.name
        ? '<form data-tagrename="' + NM.esc(t.name) + '" class="s-49cd092"><input class="field" name="new_name" value="' + NM.esc(t.name) + '" aria-label="New tag name"><button class="btn primary" type="submit">Save</button><button class="btn" type="button" data-cancel-edit>Cancel</button></form>'
        : '<a class="link link-quiet" href="/search?q=' + encodeURIComponent("#" + t.name) + '">#' + NM.esc(t.name) + "</a>" + (figures ? '<div class="meta tag-figures">' + figures + "</div>" : "") + (function () { var twin = all.filter(function (o) { return similar(o.name, t.name) && o.item_count >= t.item_count; })[0]; return twin && twin.name !== t.name ? '<div><span class="pill s-c515acc">Looks like #' + NM.esc(twin.name) + "</span></div>" : ""; })();
      var used = t.item_count + (t.item_count === 1 ? " item" : " items");
      // One menu per row; its entries click these hidden controls, as on the Inbox.
      var tn = NM.esc(t.name), actions = '<span hidden><button type="button" data-tagedit="' + tn + '"></button><button type="button" data-tagmerge="' + tn + '"></button><button type="button" data-tagdel="' + tn + '"></button></span><button type="button" class="btn quiet row-more tag-more" data-tag-more="' + tn + '" aria-haspopup="menu" aria-label="Actions for #' + tn + ', used by ' + used + '">' + NM.MORE_ICON + "</button>";
      var from = fromOf[t.name];
      return "<tr><td>" + name + '</td><td class="num">' + c.open + '</td><td class="num ' + (c.overdue ? "due-over" : "muted") + '">' + c.overdue + "</td>" + (showDone ? '<td class="num">' + c.done + "</td>" : "") + '<td class="num">' + noteCount + "</td>" + (showFrom ? "<td>" + (from ? NM.cellLabel("From") + from : "") + "</td>" : "") + '<td class="s-4ede699">' + actions + "</td></tr>";
    }).join("") + "</tbody></table>" : q ? '<div class="empty">No tags match “' + NM.esc(q) + "”</div>" : '<div class="empty"><b class="empty-title">No tags yet</b><p class="meta">Add #tags to items</p></div>';
    var tidy = [];
    all.forEach(function (a) { all.forEach(function (b) { if (a.name < b.name && similar(a.name, b.name)) { var keep = b.item_count > a.item_count ? b : a, drop = keep === a ? b : a; tidy.push('<div class="row s-4c62985"><div class="grow">#' + NM.esc(a.name) + " and #" + NM.esc(b.name) + ' look like the same tag.</div><button class="btn" data-merge="' + NM.esc(drop.name) + '|' + NM.esc(keep.name) + '" aria-label="Merge #' + NM.esc(drop.name) + " into #" + NM.esc(keep.name) + '">Merge</button></div>'); } }); });
    all.filter(function (t) { return t.item_count === 0; }).forEach(function (t) { tidy.push('<div class="row s-4c62985"><div class="grow">#' + NM.esc(t.name) + ' is not used by any item.</div><button class="btn quiet" data-tagdel="' + NM.esc(t.name) + '" aria-label="Delete #' + NM.esc(t.name) + '">Delete</button></div>'); });
    // Tidy up is drawn only when it has a suggestion; otherwise the table takes the width.
    var main = '<div class="panel u-scroll-x">' + table + tagPager.footer() + "</div>";
    host.innerHTML = tidy.length ? '<div class="cols tags-cols">' + main + '<aside class="panel u-pad-16"><h2 class="h2 u-mb-8">Tidy up</h2>' + tidy.join("") + '<p class="meta u-mt-12">Renaming or merging a synced label is done at the source; local tags change here.</p></aside></div>' : main;
  }

  /* ---------------- activity ---------------- */
  /* A tag change is not an item: say what happened to which tag, and link to the Tags page. */
  // A deleted item has nothing to open, so its title is plain text.
  function itemRef(e) {
    var title = NM.title(e.item_title, e.item_id);
    return e.item_exists ? '<a class="link link-quiet" href="/item/' + encodeURIComponent(e.item_id) + '">' + title + "</a>" : "<span>" + title + "</span>";
  }

  function tagChange(e) {
    var n = (e.diff && e.diff.name) || [], from = "#" + NM.esc(n[0] || "tag"), to = "#" + NM.esc(n[1] || "");
    var what = { rename_tag: "renamed the tag " + from + " to " + to, merge_tag: "merged the tag " + from + " into " + to, delete_tag: "deleted the tag " + from }[e.op];
    return what ? '<a class="link" href="/tags">' + what + "</a>" : null;
  }
  // Who and which kind live in the address, so a filtered log can be linked to and survives a reload.
  var asked = new URLSearchParams(window.location.search);
  function known(id, attr, value) { return $(id) && $(id).querySelector("[" + attr + '="' + CSS.escape(value || "") + '"]') ? value : "all"; }
  state.actTab = known("tabs", "data-act-tab", asked.get("who")); state.actKind = known("act-kind", "value", asked.get("kind"));
  state.feed = []; state.names = {};
  function writeActivityAddress() {
    var url = new URLSearchParams();
    if (state.actTab !== "all") url.set("who", state.actTab);
    if (state.actKind !== "all") url.set("kind", state.actKind);
    history.replaceState(history.state, "", window.location.pathname + (url.toString() ? "?" + url : ""));
  }
  function diffLine(d, op) { return NM.diffLine(d, op, state.names); }
  /* "You created 6 items": three names, then Show all n lists every item as a link, as Android's group opens. */
  function repeatRow(items, time) {
    var e = items[0], key = e.id, open = !!state.openRepeats[key];
    var names = open ? "" : items.slice(0, 3).map(itemRef).join(", ") + (items.length > 3 ? " and " + (items.length - 3) + " more " : " ");
    var toggle = '<button type="button" class="link meta" data-repeat-toggle="' + NM.esc(key) + '" aria-expanded="' + open + '">' + (open ? "Show fewer" : "Show all " + items.length) + "</button>";
    var list = open ? '<ul class="meta prose s-7a21c6a" data-repeat-list>' + items.map(function (x) { return "<li>" + itemRef(x) + "</li>"; }).join("") + "</ul>" : "";
    return '<div class="row s-c8a0128">' + NM.actorBadge(e) + '<div class="grow"><div><b>' + NM.esc(NM.actorName(e)) + "</b> " + NM.esc(NM.verb(e.op)) + " " + items.length + ' items</div><div class="meta prose s-7a21c6a">' + names + toggle + "</div>" + list + '</div><span class="meta nums">' + time + "</span></div>";
  }
  // The server's days and clock, as every other list.
  function dayKey(iso) { return NM.dayKey(new Date(iso)); }
  function renderFeed() {
    var ev = state.feed;
    // No counts on the tabs: the feed loads 50 at a time, so any number would be of the loaded part only.
    $("tabs").querySelectorAll("[data-act-tab]").forEach(function (b) { b.setAttribute("aria-selected", String(b.getAttribute("data-act-tab") === state.actTab)); });
    NM.ink.sync($("tabs"));
    // The server filtered the whole log (who, action, refused), so what is loaded is what is shown.
    var shown = ev;
    state.shownFeed = shown;
    $("act-kind").value = state.actKind;
    $("sub").textContent = "Every change, newest first";
    if (!shown.length) { host.innerHTML = emptyFeed(); return; }
    var last = null;
    // More than three of the same plain change in a row ("You created" six times) read as one line.
    var groupable = function (e) { return !e.refused && !e.revertable && !tagChange(e); };
    var keyOf = function (e) { return groupable(e) ? [dayKey(e.at), e.actor, e.is_agent, e.op].join("|") : "one:" + e.id; };
    host.innerHTML = NM.groupRepeats(shown, keyOf).map(function (g) {
      var e = g.items[0], k = dayKey(e.at), head = "";
      if (k !== last) { last = k; head = '<div class="group-head"><span>' + NM.esc(NM.day(e.at)) + "</span></div>"; }
      var time = NM.clockIn(new Date(e.at));
      if (g.items.length > 1) return head + repeatRow(g.items, time);
      if (e.refused) {
        var did = NM.TRIED[e.op.split(":")[1]] || "change";
        return head + '<div class="row s-c8a0128">' + NM.actorBadge(e) + '<div class="grow"><div><b>' + NM.esc(e.actor) + "</b> tried to " + did + ' ' + itemRef(e) + '</div><div class="meta"><b class="due-over">Refused:</b> this key does not have ' + NM.esc(e.needed || "write") + " access. Nothing changed.</div></div>" + '<span class="meta nums">' + time + "</span></div>";
      }
      // Read-only: the line above the list says how many wait and leads to Review, so no row repeats it.
      var status = e.review === "accepted" ? NM.REVIEW.kept : e.review === "reverted" ? NM.REVIEW.undone : "";
      return head + '<div class="row s-c8a0128">' + NM.actorBadge(e) + '<div class="grow"><div><b>' + NM.esc(NM.actorName(e)) + "</b> " + (tagChange(e) || NM.esc(NM.verb(e.op)) + " " + itemRef(e)) + "</div>" + (e.diff && !tagChange(e) && diffLine(e.diff, e.op) ? '<div class="meta prose s-7a21c6a">' + diffLine(e.diff, e.op) + "</div>" : "") + (status ? '<div class="meta">' + status + "</div>" : "") + '</div><span class="meta nums">' + time + "</span></div>";
    }).join("");
  }
  /* What was asked for, over how much was searched. */
  function emptyFeed() {
    var who = { all: "", people: " by people", agents: " by agents" }[state.actTab];
    var kindName = state.actKind === "all" ? "" : $("act-kind").selectedOptions[0].textContent.toLowerCase();
    return '<div class="empty">No ' + (state.actKind === "refused" ? "refused writes" : "changes") + who + (kindName && state.actKind !== "refused" ? " of the kind “" + kindName + "”" : "") + " in the last 30 days.</div>";
  }
  function activityFilters() {
    return { who: state.actTab === "all" ? null : state.actTab, kind: state.actKind === "all" ? null : state.actKind };
  }
  function paintWaiting(n) {
    $("act-wait").hidden = !n;
    $("act-wait").innerHTML = n ? '<div class="grow"><b>' + n + (n === 1 ? " agent change" : " agent changes") + "</b> " + (n === 1 ? "waits" : "wait") + ' for you to keep or revert.</div><a class="btn" href="/review">Open Review</a>' : "";
  }
  function fetchActivity(more) {
    var next = more === true ? state.feedNext : null;
    return Promise.all([NM.server.changes.activity(50, next, activityFilters()), NM.navCounts()]).then(function (r) {
      return Object.assign(r[0], { appended: !!next, waiting: r[1].review });
    });
  }
  function paintActivity(d) {
    // Reset when the answer arrives, so a filter change keeps the old list (dimmed) until then.
    state.feed = (d.appended ? state.feed : []).concat(d.items);
    state.feedNext = d.next_cursor;
    state.names = Object.assign(state.names || {}, d.names || {});
    $("more-wrap").hidden = !d.next_cursor;
    paintWaiting(d.waiting);
    renderFeed();
  }

  /* ---------------- sources ---------------- */
  function fetchSources() {
    return Promise.all([NM.server.sources.list(), NM.server.sources.syncRules()]);
  }
  /* A connected source's ⋯ menu: Edit sign-in and Disconnect, through the row's own hidden controls. */
  function sourceMenu(s, form) {
    return '<a hidden data-edit-signin href="' + form + '"></a><button type="button" hidden data-disconnect-ask="' + NM.esc(s.name) + '" data-items="' + s.items_total + '"></button>' +
      '<button type="button" class="btn quiet" data-src-more aria-haspopup="menu" aria-label="Actions for ' + NM.esc(NM.srcName(s.name)) + '">' + NM.MORE_ICON + "</button>";
  }
  /* How a connected source stands, as a sentence; a source here only says where it is kept. */
  function sourceLine(s) {
    if (!s.is_remote) return "Kept on this server";
    var words = NM.sourceState(s), good = s.last_sync_age_secs == null ? "" : NM.agoSecs(s.last_sync_age_secs);
    if (s.state === "ok") return NM.status(words.shape) + "Synced " + (good || "just now");
    return '<span class="src-state ' + (words.shape === "overdue" ? "due-over" : "due-wait") + '">' + NM.status(words.shape) + NM.esc(words.label) + "</span>" +
      (s.error ? '<span class="src-why">' + NM.esc(s.error) + "</span>" : "") + (good ? "<span>Last good sync " + good + "</span>" : "");
  }
  function sourceRow(s) {
    var form = NM.sourceSignInUrl(s.name), count = s.items_total + (s.items_total === 1 ? " item" : " items");
    // A source that never synced has no count to report.
    var about = [NM.esc(s.identity || ""), s.state === "never_synced" ? "" : count].filter(Boolean).join(" · ");
    // The wizard only connects; a source that has a sign-in changes it in its one form in Settings.
    var act = !s.is_remote ? "" : (s.state === "failing" ? '<a class="btn primary" href="' + form + '">Reconnect</a>' : '<button class="btn" data-sync="' + NM.esc(s.name) + '">Sync now</button>') + sourceMenu(s, form);
    return '<div class="source-row" role="listitem" data-menu-row data-key="' + NM.esc(s.name) + '"><div class="source-name"><b>' + NM.esc(NM.srcName(s.name)) + "</b>" + (about ? '<span class="meta">' + about + "</span>" : "") + '</div><div class="meta source-line">' + sourceLine(s) + '</div><div class="source-acts">' + act + "</div></div>";
  }
  function sourceOffer(s) {
    var kept = s.items_total ? '<span class="meta">' + s.items_total + (s.items_total === 1 ? " item" : " items") + " kept here</span>" : "";
    return '<div class="source-offer" role="listitem"><span><b>' + NM.esc(NM.srcName(s.name)) + "</b>" + kept + '</span><a class="btn" href="/settings/connect?source=' + encodeURIComponent(s.name) + '" aria-label="Connect ' + NM.esc(NM.srcName(s.name)) + '">Connect</a></div>';
  }
  function paintSources(r) {
    var rules = r[1], offered = r[0].items.filter(function (s) { return s.state === "not_configured"; });
    var here = r[0].items.filter(function (s) { return s.state !== "not_configured"; }), synced = here.filter(function (s) { return s.is_remote; });
    var need = synced.filter(function (s) { return s.state !== "ok"; });
    $("sub").textContent = "Where your work comes from";
    $("sync-all").hidden = !synced.length;
    var banner = need.length ? '<div class="agent-note s-701bf0f" role="status">' + NM.status("waiting") + "<div><b>" + need.length + " source" + (need.length === 1 ? " needs" : "s need") + " you.</b> " + NM.esc(NM.sourcesAttention(need)) + "</div></div>" : "";
    var every = rules.interval_secs % 60 === 0 ? rules.interval_secs / 60 + " minute" + (rules.interval_secs === 60 ? "" : "s") : rules.interval_secs + " seconds";
    // How often they sync matters once one does.
    var said = !synced.length ? "" : '<p class="meta source-rules">' + (rules.background_sync ? "They sync every " + NM.esc(every) + " in the background." : "Background sync is off, so they sync when you open a list or press Sync now.") + ' Set with <span class="mono">' + NM.esc(rules.env_var) + "</span>; restart to apply.</p>";
    host.innerHTML = banner + '<div class="panel" role="list" aria-label="Your sources">' + here.map(sourceRow).join("") + "</div>" + said +
      (offered.length ? '<h2 class="h2 source-more">Connect a source</h2><div class="source-offers" role="list" aria-label="Sources you can connect">' + offered.map(sourceOffer).join("") + "</div>" : "");
  }

  var FETCH = { projects: fetchProjects, tags: fetchTags, activity: fetchActivity, sources: fetchSources };
  var PAINT = { projects: paintProjects, tags: paintTags, activity: paintActivity, sources: paintSources };
  var refresh = NM.page({
    host: function () { return host; },
    load: function (arg) { return FETCH[kind](arg); },
    render: PAINT[kind],
    what: kind,
    when: function () { return !state.editing && !state.confirm; },
  });
  var load = refresh.load;
  // The page's own reloads go through the wrapper too, so an older answer can never draw over a newer one.
  function loadTags(paged) { return load(paged); }
  // Like the Tasks search: wait for a pause in typing, then ask the server; the old list dims in place.
  var TAG_FILTER_PAUSE_MS = 150, tagTimer = null;
  function filterTags() {
    host.classList.add("is-searching");
    host.setAttribute("aria-busy", "true");
    var done = function () { host.classList.remove("is-searching"); host.setAttribute("aria-busy", "false"); };
    return loadTags("filter").then(done, function (err) { done(); fail(err); });
  }
  function loadActivity(more) { return load(more); }
  // A tab or filter asks the server again; the old list dims in place until the answer replaces it.
  function filterActivity() {
    writeActivityAddress();
    renderTabsOnly();
    host.classList.add("is-searching");
    host.setAttribute("aria-busy", "true");
    var done = function () { host.classList.remove("is-searching"); host.setAttribute("aria-busy", "false"); };
    return load("filter").then(done, function (err) { done(); fail(err); });
  }
  function renderTabsOnly() {
    $("tabs").querySelectorAll("[data-act-tab]").forEach(function (b) { b.setAttribute("aria-selected", String(b.getAttribute("data-act-tab") === state.actTab)); });
    NM.ink.sync($("tabs"));
  }

  function run(call, ok) {
    return call.then(function () { state.editing = null; state.confirm = null; if (ok) NM.toast(ok); return load(); }).then(NM.refreshNav).catch(fail);
  }

  document.addEventListener("click", function (e) {
    if (e.target.id === "act-export") {
      NM.downloadCsv([["time", "actor", "action", "item", "review"]].concat((state.shownFeed || []).map(function (x) { return [x.at, x.actor, x.op, x.item_title || x.item_id, x.refused ? "refused" : x.review || ""]; })), "activity.csv");
      return;
    }
    var t = e.target;
    var a;
    if ((a = t.closest("[data-act-tab]"))) { state.actTab = a.getAttribute("data-act-tab"); filterActivity(); return; }
    if ((a = t.closest("[data-repeat-toggle]"))) {
      var rk = a.getAttribute("data-repeat-toggle");
      state.openRepeats[rk] = !state.openRepeats[rk];
      renderFeed();
      var again = document.querySelector('[data-repeat-toggle="' + CSS.escape(rk) + '"]');
      if (again) again.focus();
      return;
    }
    if ((a = t.closest("[data-merge]"))) {
      var pair = a.getAttribute("data-merge").split("|");
      a.disabled = true;
      mergeTag(pair[0], { id: tagId(pair[1]), name: pair[1] });
      return;
    }
    if ((a = t.closest("[data-tag-more]"))) { NM.rowMenu(a, "Actions for #" + a.getAttribute("data-tag-more"), [["tagedit", "Rename"], ["tagmerge", "Merge into…"], ["tagdel", "Delete"]]); return; }
    if ((a = t.closest("[data-tagmerge]"))) { pickMergeTarget(a.getAttribute("data-tagmerge")); return; }
    if ((a = t.closest("[data-group]"))) { state.projGroup = a.getAttribute("data-group"); redrawProjects(); return; }
    if ((a = t.closest("[data-star]"))) {
      setStar(a.getAttribute("data-star"), a.getAttribute("data-star-name"), a.getAttribute("aria-pressed") !== "true", true);
      return;
    }
    if ((a = t.closest("[data-show]"))) {
      state.showArchived = a.getAttribute("data-show") === "archived";
      history.replaceState(history.state, "", window.location.pathname + (state.showArchived ? "?show=archived" : ""));
      redrawProjects('[data-show="' + (state.showArchived ? "archived" : "active") + '"]');
      // A list older than 30 seconds is read again behind the one just drawn, as on Tasks.
      if (Date.now() - (state.projAt || 0) > 30000) load();
      return;
    }
    if ((a = t.closest("[data-src-more]"))) { NM.rowMenu(a, "Source actions", [["edit-signin", "Edit sign-in"], ["disconnect-ask", "Disconnect…"]]); return; }
    if ((a = t.closest("[data-disconnect-ask]"))) {
      NM.disconnectSource({ name: a.getAttribute("data-disconnect-ask"), items: Number(a.getAttribute("data-items")) }).then(function (done) { if (done) load(); });
      return;
    }
    if ((a = t.closest("[data-row-more]"))) {
      // The star is folded into the menu where the row has no room for it (phones).
      var star = a.closest("tr").querySelector("[data-star]");
      var folded = star && !star.offsetParent;
      NM.rowMenu(a, "Project actions", (folded ? [["star", star.getAttribute("aria-pressed") === "true" ? "Unstar" : "Star"]] : []).concat([["edit", "Rename…"], ["move", "Move…"], ["archive-ask", "Archive…"]]));
      return;
    }
    if ((a = t.closest("[data-edit]"))) { var named = projectOf(a); NM.projectActions.rename(named, managing(named.id)); return; }
    if ((a = t.closest("[data-move]"))) { var moved = projectOf(a); NM.projectActions.move(moved, activeProjects(), managing(moved.id)); return; }
    if ((a = t.closest("[data-archive-ask]"))) { var gone = projectOf(a); NM.projectActions.archive(gone, (state.projData[1].projects[gone.id] || { open: 0 }).open, managing(gone.id)); return; }
    if (t.closest("[data-cancel-edit]")) { leaveTag(); return; }
    if ((a = t.closest("[data-restore-project]"))) {
      var rid = a.getAttribute("data-restore-project"), rname = projectName(a);
      a.disabled = true;
      // Restoring is undoable (archive it again); a taken name comes back as the server's sentence.
      NM.server.projects.restore(rid).then(function (r) {
        NM.toast("Restored: " + rname + (r.moved_to_root ? " (at the top level, its parent is archived)" : ""), function () {
          NM.server.projects.archive(rid).then(load).then(NM.refreshNav).catch(fail);
        });
        return load();
      }).then(NM.refreshNav).catch(function (err) { a.disabled = false; fail(err); });
      return;
    }
    if ((a = t.closest("[data-tagedit]"))) {
      state.editing = a.getAttribute("data-tagedit"); state.confirm = null;
      paintTags(state.tagData);
      var field = host.querySelector("form[data-tagrename] input");
      if (field) { field.focus(); field.select(); }
      return;
    }
    // The second click of a double click must not delete the row that moved under it.
    if ((a = t.closest("[data-tagdel]")) && e.detail > 1) return;
    if ((a = t.closest("[data-tagdel]"))) { a.disabled = true; deleteTag(a.getAttribute("data-tagdel")); return; }
    if ((a = t.closest("[data-sync]"))) {
      var name = a.getAttribute("data-sync");
      a.disabled = true;
      NM.server.sources.sync(name).then(function (all) {
        NM.toast(NM.syncSummary(all.results, name));
        return load();
      }).catch(fail).then(function () { a.disabled = false; NM.refreshNav(); });
      return;
    }
    if (t.closest("[data-new-project]")) {
      if (state.projData) NM.projectActions.create(activeProjects(), managing(null));
      return;
    }
    if (t.id === "sync-all") {
      t.disabled = true;
      NM.server.sources.sync().then(function (r) {
        NM.toast(NM.syncSummary(r.results));
        return load();
      }).catch(fail).then(function () { t.disabled = false; NM.refreshNav(); });
      return;
    }
    if (t.id === "more") loadActivity(true).catch(fail);
  });

  document.addEventListener("change", function (e) {
    if (e.target.id === "act-kind") { state.actKind = e.target.value; filterActivity(); }
  });

  document.addEventListener("input", function (e) {
    // Every project is already here, so the filter redraws at once without asking the server.
    if (e.target.id === "proj-filter") {
      state.projFilter = e.target.value;
      if (state.projData) paintProjects(state.projData);
      return;
    }
    if (e.target.id === "tag-filter") {
      state.tagFilter = e.target.value;
      clearTimeout(tagTimer);
      tagTimer = setTimeout(filterTags, TAG_FILTER_PAUSE_MS);
    }
  });

  document.addEventListener("submit", function (e) {
    if (e.target.id !== "new-tag") return;
    e.preventDefault();
    var input = e.target.elements.name, name = input.value.trim();
    if (!name) { fail(new Error("Type a tag name first.")); return; }
    NM.server.tags.create(name).then(function (a) { input.value = ""; NM.toast(a.status === 200 ? "#" + a.data.name + " already exists" : "Created #" + a.data.name); return loadTags(); }).catch(fail);
  });
  document.addEventListener("submit", function (e) {
    var f = e.target;
    // Other forms (Sign out in the shell) must still submit.
    if (f.hasAttribute("data-tagrename")) {
      e.preventDefault();
      var from = f.getAttribute("data-tagrename");
      var fromId = tagId(from);
      runTagChange(NM.server.tags.rename(fromId, f.elements.new_name.value.trim()), function (r) {
        if (r.change_id == null) return "Tag names are stored in lowercase, so #" + from + " stays as it is.";
        // A name another tag already had merges into that tag.
        return r.id !== fromId ? "Merged #" + from + " into #" + r.name : "Renamed #" + from + " to #" + r.name;
      });
    }
  });

  load();
  function projectName(button) { var row = button.closest("tr"), link = row && row.querySelector("a.link"); return link ? link.textContent : "project"; }
})();
