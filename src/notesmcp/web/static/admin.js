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
      NM.server.queries.stats(),
      NM.server.tasks.byProject(),
      // The sidebar's list says which projects are starred (all of them, in the order starred).
      NM.navCounts({ fresh: true }),
    ]);
  }
  /* A star puts the project in the sidebar and the phone Menu; the toast's Undo takes it back. */
  // ``button`` (if any) is disabled while the write runs and comes back if it fails, so it can be retried.
  function setStar(id, name, on, undoable, button) {
    return NM.server.projects.star(id, on).then(function () {
      NM.toast((on ? "Starred: " : "Unstarred: ") + name, undoable ? function () { setStar(id, name, !on, false); } : null);
      return load();
    }).then(NM.refreshNav).catch(function (err) {
      if (button) button.disabled = false;
      fail(err);
    });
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
    var counts = r[1].by_project, open = r[2], all = r[0].items;
    var starred = {};
    (r[3].projects || []).forEach(function (p) { if (p.starred) starred[p.id] = true; });
    var active = all.filter(function (p) { return !p.archived; }), archived = all.filter(function (p) { return p.archived; });
    $("sub").textContent = active.length + (active.length === 1 ? " project · " : " projects · ") + open.open_tasks + " open tasks";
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
    // The header form (wide screens) and the + sheet (phones) offer the same parents.
    ["create", "create-sheet"].forEach(function (id) {
      var pick = $(id) && $(id).elements.parent;
      if (pick && document.activeElement !== pick) { var keep = pick.value; pick.innerHTML = '<option value="">Top level</option>' + NM.projectOptions(active, keep); }
    });
    // Per-project open-task figures come from the server, so they count every open task.
    var NONE = { open: 0, overdue: 0, waiting: 0, dated: 0, next_due: null, source: "local" };
    rows.forEach(function (p) { p.source = (open.projects[p.id] || NONE).source; });
    var grouped = state.projGroup === "source";
    if (grouped) rows = rows.slice().sort(function (a, b) { return a.source.localeCompare(b.source) || entryOf[a.id].path.localeCompare(entryOf[b.id].path); });
    var lastSource = null;
    // Grouping by source means something only with two or more connected sources.
    if ($("proj-group")) $("proj-group").hidden = !NM.sourceNames || NM.sourceNames.length < 2;
    document.querySelectorAll("#proj-group button").forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-group") === state.projGroup)); });
    if (!rows.length) return emptyMsg(filtering ? 'No projects match "' + NM.esc(state.projFilter.trim()) + '"' : state.showArchived ? '<b class="empty-title">Nothing archived</b>' : '<b class="empty-title">No projects yet</b><p class="meta"><span class="phone-hide">Create one above</span><span class="phone-only">Create one with +</span></p>');
    host.innerHTML = '<table class="grid"><thead><tr><th>Project</th><th title="Worked out from overdue and blocked work">Health</th><th>Progress</th><th class="num">Open</th><th class="num">Overdue</th><th class="num">Waiting</th><th>Next due</th><th></th></tr></thead><tbody>' +
      rows.map(function (p) {
        var c = counts[p.id] || { open_all: 0, done: 0, total: 0 };
        var f = open.projects[p.id] || NONE, overdue = f.overdue, waiting = f.waiting, next = f.next_due;
        // The server's health, so a posted update wins here as on the project page.
        var h = NM.HEALTH[open.health[p.id] || "on_track"], health = [h[2], h[0], h[1]];
        var total = c.done + f.open, pct = total ? Math.round(c.done / total * 100) : 0;
        // The figure columns are hidden on a phone, so the row says what is open, overdue and waiting.
        var figures = [[f.open, "open"], [overdue, "overdue"], [waiting, "waiting"]].filter(function (x) { return x[0]; }).map(function (x) { return x[0] + " " + x[1]; }).join(" · ");
        var entry = entryOf[p.id], flat = grouped || state.showArchived || filtering, indent = flat ? 0 : entry.depth;
        var where = entry.parentPath && (flat || !indent) ? "in " + NM.esc(entry.parentPath) + " · " : "";
        var name = state.editing === p.id
          ? '<form data-rename="' + NM.esc(p.id) + '" class="s-49cd092"><input class="field" name="name" value="' + NM.esc(p.name) + '" aria-label="Project name" maxlength="200"><button class="btn primary" type="submit">Save</button><button class="btn" type="button" data-cancel-edit>Cancel</button></form>'
          : state.moving === p.id ? moveForm(p, active)
          : '<div class="title u-weight-500 proj-title">' + (p.archived ? "" : starButton(p, !!starred[p.id])) + '<a class="link link-quiet" href="/projects/' + encodeURIComponent(p.id) + '">' + NM.esc(p.name) + "</a></div>" + '<div class="meta">' + (NM.srcTag(p.source) ? NM.srcTag(p.source) + " · " : "") + where + (p.archived ? "archived · its tasks and notes are hidden until you restore it" : c.total + (c.total === 1 ? " item" : " items") + (figures ? '<span class="proj-figures"> · ' + figures + "</span>" : "")) + "</div>";
        // Archiving asks once, naming the project and its open work; archived rows offer Restore.
        var actions = p.archived ? '<button class="btn" data-restore-project="' + NM.esc(p.id) + '">Restore</button>' : state.confirm === "archive:" + p.id
          ? '<span class="meta s-db2f629">Archive ' + NM.esc(p.name) + (f.open ? " with " + f.open + (f.open === 1 ? " open task" : " open tasks") : "") + '?</span><button class="btn danger" data-archive="' + NM.esc(p.id) + '">Archive</button><button class="btn quiet" data-cancel-edit>Keep</button>'
          : '<span class="row-actions"><button class="btn quiet" data-edit="' + NM.esc(p.id) + '">Rename</button><button class="btn quiet" data-move="' + NM.esc(p.id) + '">Move</button><button class="btn quiet" data-archive-ask="' + NM.esc(p.id) + '">Archive</button></span>' +
            '<button type="button" class="btn quiet row-more" data-row-more aria-haspopup="menu" aria-label="Actions for ' + NM.esc(p.name) + '">' + NM.MORE_ICON + "</button>";
        var groupRow = "";
        if (state.projGroup === "source" && p.source !== lastSource) { lastSource = p.source; groupRow = '<tr class="group-row"><td colspan="8"><b>' + NM.esc(NM.srcName(p.source)) + "</b></td></tr>"; }
        // Its items are hidden while archived, so it shows no health, progress or figures. On track is the
        // default and an empty bar says nothing, so only a project that needs a look shows health, and a bar
        // is drawn once something is done.
        var onTrack = (open.health[p.id] || "on_track") === "on_track";
        var bar = pct > 0 ? '<div class="bar s-97445a8" role="img" aria-label="' + pct + '% done"><i class="pos" style="width:' + pct + '%"></i></div>' : "";
        var cells = p.archived ? '<td></td><td></td><td class="num"></td><td class="num"></td><td class="num"></td><td>' : "<td>" + (onTrack ? "" : '<span class="' + health[2] + ' s-fef0188">' + NM.status(health[0]) + health[1] + "</span>") + '</td><td class="s-c6cca58"><div class="hstack center">' + bar + '<span class="meta nums">' + c.done + " / " + total + '</span></div></td><td class="num">' + f.open + '</td><td class="num ' + (overdue ? "due-over" : "muted") + '">' + overdue + '</td><td class="num ' + (waiting ? "due-wait" : "muted") + '">' + waiting + "</td><td>" + (next ? nextDue(next) : '<span class="muted">—</span>') + '';
        return groupRow + '<tr><td style="padding-left:' + (12 + indent * 20) + 'px">' + name + '</td>' + cells + '</td><td class="s-4ede699">' + actions + "</td></tr>";
      }).join("") + "</tbody></table>";
  }

  /* Opening Rename, Move or the Archive question, cancelling, grouping and Active or Archived change only what is
     drawn: redraw the last answer instead of asking the server again, and put focus where the person works next. */
  function redrawProjects(focus) {
    if (!state.projData) { load(); return; }
    paintProjects(state.projData);
    var el = focus && document.querySelector(focus);
    if (el) { el.focus(); if (el.select) el.select(); }
  }
  // Back on the row: its ⋯ button where the row actions are folded away (phone), else Rename.
  function rowButton(id) {
    var rename = host.querySelector('[data-edit="' + CSS.escape(id) + '"]'), more = rename && rename.closest("tr").querySelector("[data-row-more]");
    var target = more && more.offsetParent ? more : rename;
    if (target) target.focus();
  }
  function leaveRow() {
    if (kind === "tags") {
      var tag = state.editing;
      state.editing = null;
      paintTags(state.tagData);
      var more = tag && host.querySelector('[data-tag-more="' + CSS.escape(tag) + '"]');
      if (more) more.focus();
      return;
    }
    var id = state.editing || state.moving || (state.confirm || "").replace(/^archive:/, "");
    state.editing = null; state.moving = null; state.confirm = null;
    redrawProjects();
    if (id) rowButton(id);
  }

  /* Move: any project that is not this one or inside it can be the new parent. */
  function moveForm(p, active) {
    var inside = function (q) { for (var at = q; at; at = active.filter(function (x) { return x.id === at.parent_id; })[0]) { if (at.id === p.id) return true; } return false; };
    var targets = active.filter(function (q) { return !inside(q); });
    return '<form data-move-form="' + NM.esc(p.id) + '" class="s-6157e89"><label class="sr-only" for="mv-' + NM.esc(p.id) + '">Move ' + NM.esc(p.name) + ' into</label><select class="field s-3521b3d" id="mv-' + NM.esc(p.id) + '" name="parent"><option value="">Top level</option>' + NM.projectOptions(targets, p.parent_id || "") + '</select><button class="btn primary" type="submit">Move</button><button class="btn" type="button" data-cancel-edit>Cancel</button></form>';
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
    return e.item_exists ? '<a class="link" href="/item/' + encodeURIComponent(e.item_id) + '">' + title + "</a>" : "<span>" + title + "</span>";
  }

  function tagChange(e) {
    var n = (e.diff && e.diff.name) || [], from = "#" + NM.esc(n[0] || "tag"), to = "#" + NM.esc(n[1] || "");
    var what = { rename_tag: "renamed the tag " + from + " to " + to, merge_tag: "merged the tag " + from + " into " + to, delete_tag: "deleted the tag " + from }[e.op];
    return what ? '<a class="link" href="/tags">' + what + "</a>" : null;
  }
  state.actTab = "all"; state.actKind = "all"; state.actOp = "all"; state.feed = []; state.names = {};
  function diffLine(d, op) { return NM.diffLine(d, op, state.names); }
  /* "You created 6 items": three names, then Show all n lists every item as a link, as Android's group opens. */
  function repeatRow(items, time) {
    var e = items[0], key = e.id, open = !!state.openRepeats[key];
    var names = items.slice(0, 3).map(function (x) { return NM.title(x.item_title, x.item_id); }).join(", ");
    var toggle = '<button type="button" class="link meta" data-repeat-toggle="' + NM.esc(key) + '" aria-expanded="' + open + '">' + (open ? "Show fewer" : "Show all " + items.length) + "</button>";
    var list = open ? '<ul class="meta prose s-7a21c6a" data-repeat-list>' + items.map(function (x) { return "<li>" + itemRef(x) + "</li>"; }).join("") + "</ul>" : "";
    return '<div class="row s-c8a0128">' + NM.actorBadge(e) + '<div class="grow"><div><b>' + NM.esc(NM.actorName(e)) + "</b> " + NM.esc(NM.verb(e.op)) + " " + items.length + ' items</div><div class="meta prose s-7a21c6a">' + names + (items.length > 3 ? " and " + (items.length - 3) + " more" : "") + " " + toggle + "</div>" + list + '</div><span class="meta nums">' + time + "</span></div>";
  }
  function dayKey(iso) { var d = new Date(iso); d.setHours(0, 0, 0, 0); return d.getTime(); }
  function renderFeed() {
    var ev = state.feed;
    // No counts on the tabs: the feed loads 50 at a time, so any number would be of the loaded part only.
    $("tabs").querySelectorAll("[data-act-tab]").forEach(function (b) { b.setAttribute("aria-selected", String(b.getAttribute("data-act-tab") === state.actTab)); });
    NM.ink.sync($("tabs"));
    // The server filtered the whole log (who, action, refused), so what is loaded is what is shown.
    var shown = ev;
    state.shownFeed = shown;
    // Every action there is, not only those on the loaded page, ordered by its words.
    var ops = Object.keys(NM.VERBS).sort(function (a, b) { return opWord(a).localeCompare(opWord(b)); });
    if (state.actOp !== "all" && ops.indexOf(state.actOp) < 0) ops.push(state.actOp);
    // The template draws the row (both filters and Export); only the action list depends on the data.
    $("act-op").innerHTML = '<option value="all">Any action</option>' + ops.map(function (o) { return '<option value="' + NM.esc(o) + '"' + (state.actOp === o ? " selected" : "") + ">" + NM.esc(opWord(o)) + "</option>"; }).join("");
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
      var time = new Date(e.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      if (g.items.length > 1) return head + repeatRow(g.items, time);
      if (e.refused) {
        var did = NM.TRIED[e.op.split(":")[1]] || "change";
        return head + '<div class="row s-c8a0128">' + NM.actorBadge(e) + '<div class="grow"><div><b>' + NM.esc(e.actor) + "</b> tried to " + did + ' ' + itemRef(e) + '</div><div class="meta">Refused: this key does not have ' + NM.esc(e.needed || "write") + " access. Nothing changed.</div></div>" + '<span class="meta nums">' + time + "</span></div>";
      }
      // Read-only: a change still waiting points to Review, where Keep and Undo are.
      var status = e.review === "accepted" ? NM.REVIEW.kept : e.review === "reverted" ? NM.REVIEW.undone : e.revertable && !tagChange(e) ? '<a class="link" href="/review">Waiting for review</a>' : "";
      return head + '<div class="row s-c8a0128">' + NM.actorBadge(e) + '<div class="grow"><div><b>' + NM.esc(NM.actorName(e)) + "</b> " + (tagChange(e) || NM.esc(NM.verb(e.op)) + " " + itemRef(e)) + "</div>" + (e.diff && !tagChange(e) && diffLine(e.diff, e.op) ? '<div class="meta prose s-7a21c6a">' + diffLine(e.diff, e.op) + "</div>" : "") + (status ? '<div class="meta">' + status + "</div>" : "") + '</div><span class="meta nums">' + time + "</span></div>";
    }).join("");
  }
  function opWord(op) { return op.indexOf("refused:") === 0 ? "refused write" : NM.verb(op); }
  /* What the filters asked for, over how much was searched, and how to look further back. */
  function emptyFeed() {
    var who = { all: "", people: " by people", agents: " by agents" }[state.actTab];
    var what = state.actKind === "refused" ? "refused writes" : "changes";
    var op = state.actOp === "all" ? "" : " with the action “" + NM.esc(opWord(state.actOp)) + "”";
    return '<div class="empty">No ' + what + who + op + " in the last 30 days.</div>";
  }
  function activityFilters() {
    // Refused writes are their own kind of row; they carry no ordinary action, so that filter wins.
    var op = state.actKind === "refused" ? "refused" : state.actOp === "all" ? null : state.actOp;
    return { who: state.actTab === "all" ? null : state.actTab, op: op };
  }
  function fetchActivity(more) {
    var next = more === true ? state.feedNext : null;
    return NM.server.changes.activity(50, next, activityFilters()).then(function (d) { d.appended = !!next; return d; });
  }
  function paintActivity(d) {
    // Reset when the answer arrives, so a filter change keeps the old list (dimmed) until then.
    state.feed = (d.appended ? state.feed : []).concat(d.items);
    state.feedNext = d.next_cursor;
    state.names = Object.assign(state.names || {}, d.names || {});
    $("more-wrap").hidden = !d.next_cursor;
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
  function paintSources(r) {
    var d = r[0], rules = r[1], rows = d.items;
    var need = rows.filter(function (s) { return s.is_remote && s.state !== "ok"; });
    $("sub").textContent = "Where your work comes from";
    // A short code only tells connected sources apart, so it shows only with two or more of them.
    var codes = rows.filter(function (s) { return s.state !== "not_configured"; }).length > 1;
    var banner = need.length ? '<div class="agent-note s-701bf0f" role="status">' + NM.status("waiting") + "<div><b>" + need.length + " source" + (need.length === 1 ? " needs" : "s need") + " you.</b> " + NM.esc(NM.sourcesAttention(need)) + "</div></div>" : "";
    var table = '<table class="grid stack-grid"><thead><tr><th>Source</th><th>State</th><th>Last good sync</th><th>Last attempt</th><th></th></tr></thead><tbody>' + rows.map(function (s) {
      var words = NM.sourceState(s), shape = words.shape, state = NM.esc(words.label);
      var color = shape === "overdue" ? "due-over" : shape === "waiting" || shape === "placeholder" ? "due-wait" : "";
      var good = s.state === "not_configured" ? "Never" : s.last_sync_age_secs != null ? NM.agoSecs(s.last_sync_age_secs) : s.is_remote ? "Never" : "Live";
      var attempt = s.state === "not_configured" || s.state === "never_synced" ? "Never" : s.error ? NM.esc(s.error) : s.is_remote ? "ok" : "—";
      // A source that never synced has no count to report; "0 items (from last sync)" beside "Never" contradicts itself.
      var unsynced = s.is_remote && (s.state === "not_configured" || s.state === "never_synced");
      // The wizard only connects; a source that has a sign-in changes it in its one form in Settings.
      var wizard = "/settings/connect?source=" + encodeURIComponent(s.name), form = NM.sourceSignInUrl(s.name);
      var act = !s.is_remote ? "" : s.state === "not_configured" ? '<a class="btn" href="' + wizard + '">Finish setup</a>' : (s.state === "failing" ? '<a class="btn primary" href="' + form + '">Reconnect</a>' : '<button class="btn" data-sync="' + NM.esc(s.name) + '">Sync now</button>') + sourceMenu(s, form);
      var mark = !s.is_remote ? '<span class="nav-glyph" aria-hidden="true">' + NM.navIcon("notes") + "</span>" : codes ? '<span class="src-code" aria-hidden="true">' + NM.esc(NM.srcCode(s.name)) + "</span>" : "";
      return "<tr><td><div class='src-cell'>" + mark + "<div><div class='u-weight-500'>" + NM.esc(NM.srcName(s.name)) + '</div><div class="meta" id="note-' + NM.esc(s.name) + '">' + NM.esc(s.identity ? s.identity + " · " : "") + (unsynced ? "Not synced yet" : s.items_total + (s.items_total === 1 ? " item" : " items") + (s.is_remote ? " (from last sync)" : "")) + "</div></div></div></td><td>" + NM.cellLabel("State") + "<span class='src-state " + color + "'>" + NM.status(shape) + state + "</span></td><td>" + NM.cellLabel("Last good sync") + good + "</td><td>" + NM.cellLabel("Last attempt") + attempt + '</td><td class="s-54c2afb">' + act + "</td></tr>";
    }).join("") + "</tbody></table>";
    var every = rules.interval_secs % 60 === 0 ? rules.interval_secs / 60 + " minute" + (rules.interval_secs === 60 ? "" : "s") : rules.interval_secs + " seconds";
    var card = '<section class="panel s-da1bad3" aria-labelledby="h-rules"><h2 class="h2" id="h-rules">Sync rules</h2><dl class="s-d870e82"><dt class="meta">Sync every</dt><dd class="u-mb-12"><b>' + NM.esc(every) + '</b></dd><dt class="meta">Background sync</dt><dd class="s-1169661"><b>' + (rules.background_sync ? "On" : "Off") + '</b></dd></dl><p class="meta u-mt-12">Set with <span class="mono">' + NM.esc(rules.env_var) + "</span>; restart to apply.</p></section>";
    host.innerHTML = banner + '<div class="panel u-scroll-x">' + table + "</div>" + card;
  }

  var FETCH = { projects: fetchProjects, tags: fetchTags, activity: fetchActivity, sources: fetchSources };
  var PAINT = { projects: paintProjects, tags: paintTags, activity: paintActivity, sources: paintSources };
  var refresh = NM.page({
    host: function () { return host; },
    load: function (arg) { return FETCH[kind](arg); },
    render: PAINT[kind],
    what: kind,
    when: function () { return !state.editing && !state.confirm && !state.moving; },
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
      a.disabled = true;
      setStar(a.getAttribute("data-star"), a.getAttribute("data-star-name"), a.getAttribute("aria-pressed") !== "true", true, a);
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
      NM.rowMenu(a, "Project actions", (folded ? [["star", star.getAttribute("aria-pressed") === "true" ? "Unstar" : "Star"]] : []).concat([["edit", "Rename"], ["move", "Move"], ["archive-ask", "Archive…"]]));
      return;
    }
    if ((a = t.closest("[data-edit]"))) { state.editing = a.getAttribute("data-edit"); state.moving = null; state.confirm = null; redrawProjects("form[data-rename] input"); return; }
    if ((a = t.closest("[data-move]"))) { state.moving = a.getAttribute("data-move"); state.editing = null; state.confirm = null; redrawProjects("form[data-move-form] select"); return; }
    // The question focuses Keep, the choice that changes nothing.
    if ((a = t.closest("[data-archive-ask]"))) { state.confirm = "archive:" + a.getAttribute("data-archive-ask"); state.editing = null; state.moving = null; redrawProjects("[data-archive] + [data-cancel-edit]"); return; }
    if (t.closest("[data-cancel-edit]")) { leaveRow(); return; }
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
    if ((a = t.closest("[data-archive]"))) { run(NM.server.projects.archive(a.getAttribute("data-archive")), "Archived: " + projectName(a)); return; }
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
    if ((a = t.closest("[data-new-project]"))) {
      var dlg = $("new-project-dialog");
      dlg.showModal();
      dlg.querySelector("input[name=name]").focus();
      return;
    }
    if (t.closest("[data-sheet-cancel]")) { t.closest("dialog").close(); return; }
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
    if (e.target.id === "act-op") { state.actOp = e.target.value; filterActivity(); return; }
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
    if (!(f.id === "create" || f.id === "create-sheet" || f.hasAttribute("data-rename") || f.hasAttribute("data-move-form") || f.hasAttribute("data-tagrename"))) return;
    e.preventDefault();
    if (f.id === "create" || f.id === "create-sheet") {
      var name = f.elements.name.value.trim();
      if (!name) return fail(new Error("Give the project a name."));
      var parent = f.elements.parent && f.elements.parent.value;
      var sheet = f.closest("dialog");
      run(NM.server.projects.create(name, parent || null).then(function () { f.elements.name.value = ""; if (sheet) sheet.close(); }), "Created project: " + name);
    } else if (f.hasAttribute("data-rename")) {
      var renamed = f.elements.name.value.trim();
      if (!renamed) return fail(new Error("Give the project a name."));
      run(NM.server.projects.update(f.getAttribute("data-rename"), { name: renamed }), "Renamed to " + renamed);
    } else if (f.hasAttribute("data-move-form")) {
      var to = f.elements.parent.options[f.elements.parent.selectedIndex];
      run(NM.server.projects.update(f.getAttribute("data-move-form"), { parent_id: to.value || null }).then(function () { state.moving = null; }), to.value ? "Moved into " + to.textContent : "Moved to the top level");
    } else if (f.hasAttribute("data-tagrename")) {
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
