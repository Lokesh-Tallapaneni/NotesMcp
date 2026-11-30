/* Projects, Tags, Activity and Sources: API-driven management pages. Every action calls an /api
   route and re-renders in place; there is no page reload and no event stream. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var host = $("list");
  var kind = host.getAttribute("data-kind");
  var state = { editing: null, confirm: null, offset: 0, events: [] };

  function fail(e) { $("err").textContent = e.message || String(e); }
  function clear() { $("err").textContent = ""; }
  function emptyMsg(m) { host.innerHTML = '<div class="empty">' + m + "</div>"; }

  /* ---------------- projects ---------------- */
  state.showArchived = false;
  state.projGroup = "none";
  function loadProjects() {
    return Promise.all([
      NM.api("/api/v1/projects/list", { body: { include_archived: true, limit: 500 } }),
      NM.api("/api/v1/queries/stats"),
      NM.api("/api/v1/tasks/by-project"),
    ]).then(function (r) {
      var counts = r[1].by_project, open = r[2], all = r[0].projects;
      var active = all.filter(function (p) { return !p.archived; }), archived = all.filter(function (p) { return p.archived; });
      $("sub").textContent = active.length + (active.length === 1 ? " project · " : " projects · ") + open.open_tasks + " open tasks";
      var seg = $("proj-seg");
      if (seg) {
        seg.innerHTML = '<button type="button" class="tab" role="tab" data-show="active" aria-selected="' + !state.showArchived + '">Active</button><button type="button" class="tab" role="tab" data-show="archived" aria-selected="' + state.showArchived + '">Archived <span class="count">' + archived.length + "</span></button>";
      }
      // Tree order and full paths come from every project, so a child of an archived parent still says where it sits.
      var tree = NM.projectTree(all), entryOf = {};
      tree.forEach(function (e) { entryOf[e.project.id] = e; });
      var rows = tree.map(function (e) { return e.project; }).filter(function (p) { return state.showArchived ? p.archived : !p.archived; });
      var pick = $("create") && $("create").elements.parent;
      if (pick && document.activeElement !== pick) { var keep = pick.value; pick.innerHTML = '<option value="">Top level</option>' + NM.projectOptions(active, keep); }
      // Per-project open-task figures come from the server, so they count every open task.
      var NONE = { open: 0, overdue: 0, waiting: 0, dated: 0, next_due: null, source: "local" };
      rows.forEach(function (p) { p.source = (open.projects[p.id] || NONE).source; });
      var grouped = state.projGroup === "source";
      if (grouped) rows = rows.slice().sort(function (a, b) { return a.source.localeCompare(b.source) || entryOf[a.id].path.localeCompare(entryOf[b.id].path); });
      var lastSource = null;
      document.querySelectorAll("#proj-group button").forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-group") === state.projGroup)); });
      if (!rows.length) return emptyMsg(state.showArchived ? "Nothing archived." : "No projects yet. Create one above.");
      host.innerHTML = '<table class="grid"><thead><tr><th>Project</th><th>Health</th><th>Progress</th><th class="num">Open</th><th class="num">Overdue</th><th class="num">Waiting</th><th>Next due</th><th></th></tr></thead><tbody>' +
        rows.map(function (p) {
          var c = counts[p.id] || { open_all: 0, done: 0, total: 0 };
          var f = open.projects[p.id] || NONE, overdue = f.overdue, waiting = f.waiting, next = f.next_due;
          var health = overdue ? ["overdue", "Off track", "due-over"] : waiting ? ["waiting", "Blocked work", "due-wait"] : f.open && !f.dated ? ["open", "No dates", "muted"] : ["done", "On track", ""];
          var total = c.done + f.open, pct = total ? Math.round(c.done / total * 100) : 0;
          // The figure columns are hidden on a phone, so the row says what is open, overdue and waiting.
          var figures = [[f.open, "open"], [overdue, "overdue"], [waiting, "waiting"]].filter(function (x) { return x[0]; }).map(function (x) { return x[0] + " " + x[1]; }).join(" · ");
          var entry = entryOf[p.id], indent = grouped || state.showArchived ? 0 : entry.depth;
          var where = entry.parentPath && (grouped || state.showArchived || !indent) ? "in " + NM.esc(entry.parentPath) + " · " : "";
          var name = state.editing === p.id
            ? '<form data-rename="' + NM.esc(p.id) + '" style="display:flex;gap:6px"><input class="field" name="name" value="' + NM.esc(p.name) + '" aria-label="Project name" maxlength="200"><button class="btn primary" type="submit">Save</button><button class="btn" type="button" data-cancel-edit>Cancel</button></form>'
            : state.moving === p.id ? moveForm(p, active)
            : '<div class="title" style="font-weight:500"><a class="link" href="/projects/' + p.id + '">' + NM.esc(p.name) + "</a></div>" + '<div class="meta">' + (NM.srcTag(p.source, "") ? NM.srcTag(p.source, "") + " · " : "") + where + c.total + (c.total === 1 ? " item" : " items") + (p.archived ? " · archived" : "") + (figures ? '<span class="proj-figures"> · ' + figures + "</span>" : "") + "</div>";
          // Archiving asks once, naming the project and its open work; archived rows offer Restore.
          var actions = p.archived ? '<button class="btn" data-restore-project="' + NM.esc(p.id) + '">Restore</button>' : state.confirm === "archive:" + p.id
            ? '<span class="meta" style="margin-right:6px">Archive ' + NM.esc(p.name) + (f.open ? " with " + f.open + (f.open === 1 ? " open task" : " open tasks") : "") + '?</span><button class="btn danger" data-archive="' + NM.esc(p.id) + '">Archive</button><button class="btn quiet" data-cancel-edit>Keep</button>'
            : '<button class="btn quiet" data-edit="' + NM.esc(p.id) + '">Rename</button><button class="btn quiet" data-move="' + NM.esc(p.id) + '">Move</button><button class="btn quiet" data-archive-ask="' + NM.esc(p.id) + '">Archive</button>';
          var groupRow = "";
          if (state.projGroup === "source" && p.source !== lastSource) { lastSource = p.source; groupRow = '<tr class="group-row"><td colspan="8"><b>' + NM.esc(p.source) + "</b></td></tr>"; }
          return groupRow + '<tr><td style="padding-left:' + (12 + indent * 20) + 'px">' + name + '</td><td><span class="' + health[2] + '" style="display:inline-flex;gap:6px;align-items:center;font-weight:500;white-space:nowrap">' + NM.status(health[0]) + health[1] + '</span></td><td style="min-width:150px"><div style="display:flex;gap:8px;align-items:center"><div class="bar" role="img" style="flex:1" aria-label="' + pct + '% done"><i class="pos" style="width:' + pct + '%"></i></div><span class="meta nums">' + c.done + " / " + total + '</span></div></td><td class="num">' + f.open + '</td><td class="num ' + (overdue ? "due-over" : "muted") + '">' + overdue + '</td><td class="num ' + (waiting ? "due-wait" : "muted") + '">' + waiting + "</td><td>" + (next ? NM.title(next.title) + ' <span class="meta">· ' + NM.esc(NM.day(next.due_at)) + "</span>" : '<span class="muted">—</span>') + '</td><td style="text-align:right;white-space:nowrap">' + actions + "</td></tr>";
        }).join("") + "</tbody></table>";
    });
  }

  /* Move: any project that is not this one or inside it can be the new parent. */
  function moveForm(p, active) {
    var inside = function (q) { for (var at = q; at; at = active.filter(function (x) { return x.id === at.parent_id; })[0]) { if (at.id === p.id) return true; } return false; };
    var targets = active.filter(function (q) { return !inside(q); });
    return '<form data-move-form="' + NM.esc(p.id) + '" style="display:flex;gap:6px;flex-wrap:wrap"><label class="sr-only" for="mv-' + p.id + '">Move ' + NM.esc(p.name) + ' into</label><select class="field" id="mv-' + p.id + '" name="parent" style="max-width:320px"><option value="">Top level</option>' + NM.projectOptions(targets, p.parent_id || "") + '</select><button class="btn primary" type="submit">Move</button><button class="btn" type="button" data-cancel-edit>Cancel</button></form>';
  }

  /* ---------------- tags ---------------- */
  state.tagFilter = "";
  function confirmMerge(pair) {
    var from = pair[0], into = pair[1], n = (state.tagCounts || {})[from] || 0, md = document.getElementById("merge-dialog");
    md.innerHTML = '<h2 class="h2" style="font-size:18px">Merge #' + NM.esc(from) + " into #" + NM.esc(into) + '?</h2><p class="meta" style="margin:8px 0 16px">' + n + (n === 1 ? " item moves" : " items move") + " to #" + NM.esc(into) + ". #" + NM.esc(from) + ' is removed. This cannot be undone.</p><div style="display:flex;justify-content:flex-end;gap:8px"><button type="button" class="btn quiet" data-merge-cancel>Cancel</button><button type="button" class="btn primary" data-merge-go data-from="' + NM.esc(from) + '" data-into="' + NM.esc(into) + '">Merge</button></div>';
    md.showModal();
  }
  function similar(a, b) {
    var n = function (x) { return x.toLowerCase().replace(/s$/, ""); };
    return a !== b && n(a) === n(b);
  }
  var tagPager = NM.pager(function (offset) {
    return NM.api("/api/v1/tags/list", { body: { offset: offset || 0 } }).then(function (d) { return { items: d.tags, next: d.truncated ? d.next_offset : null, total: d.total }; });
  });
  if (kind === "tags") NM.wireLoadMore(tagPager, function () { return loadTags(true); }, fail);
  function loadTags(paged) {
    return Promise.all([
      paged ? Promise.resolve(tagPager) : tagPager.load(),
      NM.api("/api/v1/queries/summarize", { body: { group_by: ["tag", "status"], is_task: true } }),
      NM.api("/api/v1/queries/summarize", { body: { group_by: ["tag"], is_task: false } }),
      NM.api("/api/v1/queries/summarize", { body: { group_by: ["tag", "source"] } }),
    ]).then(function (r) {
      var by = {};
      r[1].rows.forEach(function (x) {
        var t = by[x.group[0]] = by[x.group[0]] || { open: 0, overdue: 0, done: 0 };
        if (x.group[1] === "done") t.done += x.count; else t.open += x.count;
        if (x.group[1] === "overdue") t.overdue += x.count;
      });
      var notes = {}; r[2].rows.forEach(function (x) { notes[x.group[0]] = x.count; });
      var src = {}; r[3].rows.forEach(function (x) { (src[x.group[0]] = src[x.group[0]] || []).push(x.group[1]); });
      var all = r[0].items;
      $("sub").textContent = (r[0].total == null ? all.length : r[0].total) + " tags. Labels from synced sources show up here too. Counts use each item's tags, so one task can count under two tags.";
      var q = state.tagFilter.toLowerCase();
      var rows = all.filter(function (t) { return !q || t.name.toLowerCase().indexOf(q) !== -1; });
      var max = Math.max.apply(null, all.map(function (t) { return t.item_count; })) || 1;
      var table = rows.length ? '<table class="grid"><thead><tr><th>Tag</th><th class="num">Open</th><th class="num">Overdue</th><th class="num">Done</th><th class="num">Notes</th><th style="width:22%">Use</th><th>Comes from</th><th></th></tr></thead><tbody>' + rows.map(function (t) {
        var c = by[t.name] || { open: 0, overdue: 0, done: 0 };
        var name = state.editing === t.name
          ? '<form data-tagrename="' + NM.esc(t.name) + '" style="display:flex;gap:6px"><input class="field" name="new_name" value="' + NM.esc(t.name) + '" aria-label="New tag name"><button class="btn primary" type="submit">Save</button><button class="btn" type="button" data-cancel-edit>Cancel</button></form>'
          : "#" + NM.esc(t.name) + (function () { var twin = all.filter(function (o) { return similar(o.name, t.name) && o.item_count >= t.item_count; })[0]; return twin && twin.name !== t.name ? '<div><span class="pill" style="background:var(--selected);font-size:12px">Looks like #' + NM.esc(twin.name) + "</span></div>" : ""; })();
        var del = state.confirm === t.name ? '<button class="btn primary" data-tagdel="' + NM.esc(t.name) + '">Confirm delete</button>' : '<button class="btn quiet" data-tagconfirm="' + NM.esc(t.name) + '">Delete</button>';
        var from = (src[t.name] || []).map(function (x) { return '<span class="src-tag">' + NM.srcCode(x) + "</span>"; }).join(" ");
        return "<tr><td>" + name + '</td><td class="num">' + c.open + '</td><td class="num ' + (c.overdue ? "due-over" : "muted") + '">' + c.overdue + '</td><td class="num">' + c.done + '</td><td class="num">' + (notes[t.name] || 0) + '</td><td><div class="bar" aria-hidden="true"><i class="pos" style="width:' + Math.round(t.item_count / max * 100) + '%"></i></div></td><td>' + from + '</td><td style="text-align:right;white-space:nowrap"><button class="btn quiet" data-tagedit="' + NM.esc(t.name) + '">Rename</button>' + del + "</td></tr>";
      }).join("") + "</tbody></table>" : '<div class="empty">' + (q ? "No tags match." : "No tags yet. Add #tags to items.") + "</div>";
      var tidy = [];
      all.forEach(function (a) { all.forEach(function (b) { if (a.name < b.name && similar(a.name, b.name)) { var keep = b.item_count > a.item_count ? b : a, drop = keep === a ? b : a; state.tagCounts = state.tagCounts || {}; state.tagCounts[drop.name] = drop.item_count; tidy.push('<div class="row" style="padding:10px 0"><div class="grow">#' + NM.esc(a.name) + " and #" + NM.esc(b.name) + ' look like the same tag.</div><button class="btn" data-merge="' + NM.esc(drop.name) + '|' + NM.esc(keep.name) + '">Merge</button></div>'); } }); });
      all.filter(function (t) { return t.item_count === 0; }).forEach(function (t) { tidy.push('<div class="row" style="padding:10px 0"><div class="grow">#' + NM.esc(t.name) + ' is not used by any item.</div><button class="btn quiet" data-tagdel="' + NM.esc(t.name) + '">Delete</button></div>'); });
      host.innerHTML = '<div class="cols" style="grid-template-columns:minmax(0,1fr) 280px;gap:20px;padding:0;align-items:start"><div class="panel" style="overflow-x:auto">' + table + tagPager.footer() + '</div><aside class="panel" style="padding:16px"><h2 class="h2" style="margin-bottom:8px">Tidy up</h2>' + (tidy.join("") || '<p class="muted">Nothing to tidy.</p>') + '<p class="meta" style="margin-top:12px">Renaming or merging a synced label is done at the source; local tags change here.</p></aside></div>';
    });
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
  // The verb already says what these did ("completed", "created"), so a sentence would repeat it.
  var SAID_BY_VERB = { add_item: 1, mark_done: 1, mark_undone: 1, archive_item: 1, restore_item: 1 };
  function diffLine(d, op) {
    return SAID_BY_VERB[op] ? "" : NM.diff(d, state.names).map(NM.esc).join(" · ");
  }
  function repeatRow(items, time) {
    var e = items[0], names = items.slice(0, 3).map(function (x) { return NM.title(x.item_title, x.item_id); }).join(", ");
    return '<div class="row" style="padding:12px 14px;align-items:flex-start">' + NM.actorBadge(e) + '<div class="grow"><div><b>' + NM.esc(NM.actorName(e)) + "</b> " + NM.esc(NM.verb(e.op)) + " " + items.length + ' items</div><div class="meta" style="margin-top:2px">' + names + (items.length > 3 ? " and " + (items.length - 3) + " more" : "") + '</div></div><span class="meta nums">' + time + "</span></div>";
  }
  function dayKey(iso) { var d = new Date(iso); d.setHours(0, 0, 0, 0); return d.getTime(); }
  function renderFeed() {
    var ev = state.feed;
    var counts = { all: ev.length, people: ev.filter(function (e) { return !e.is_agent; }).length, agents: ev.filter(function (e) { return e.is_agent; }).length };
    $("tabs").innerHTML = [["all", "Everyone"], ["people", "People"], ["agents", "Agents"]].map(function (t) { return '<button type="button" role="tab" class="tab" data-act-tab="' + t[0] + '" aria-selected="' + (state.actTab === t[0]) + '">' + t[1] + '<span class="count">' + counts[t[0]] + "</span></button>"; }).join("");
    NM.ink.sync($("tabs"));
    var KINDS = { all: function () { return true; }, review: function (e) { return !e.refused && e.revertable; }, refused: function (e) { return !!e.refused; } };
    var shown = ev.filter(function (e) { return (state.actTab === "all" || (state.actTab === "agents") === e.is_agent) && KINDS[state.actKind](e) && (state.actOp === "all" || e.op === state.actOp); });
    state.shownFeed = shown;
    var ops = Object.keys(ev.reduce(function (m, e) { m[e.op] = 1; return m; }, {})).sort();
    $("act-filters").innerHTML = '<select class="field" id="act-op" aria-label="Action"><option value="all">Any action</option>' + ops.map(function (o) { return '<option value="' + NM.esc(o) + '"' + (state.actOp === o ? " selected" : "") + ">" + NM.esc(o.indexOf("refused:") === 0 ? "refused write" : NM.verb(o)) + "</option>"; }).join("") + '</select><button type="button" class="btn" id="act-export" style="height:32px">Export CSV</button><select class="field" id="act-kind" aria-label="Kind of change">' + [["all", "All changes"], ["review", "Waiting for review"], ["refused", "Refused writes"]].map(function (k) { return '<option value="' + k[0] + '"' + (state.actKind === k[0] ? " selected" : "") + ">" + k[1] + "</option>"; }).join("") + "</select>";
    $("sub").textContent = "Every change, who made it and where it came from. A change made through a key can be undone from here until you review it.";
    if (!shown.length) { host.innerHTML = '<div class="empty">No activity in this range.</div>'; return; }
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
        return head + '<div class="row" style="padding:12px 14px;align-items:flex-start"><span class="who agent" aria-hidden="true">AI</span><div class="grow"><div><b>' + NM.esc(e.actor) + "</b> tried to " + did + ' ' + itemRef(e) + '</div><div class="meta">Refused: this key does not have ' + NM.esc(e.needed || "write") + " access. Nothing changed.</div></div>" + '<span class="meta nums">' + time + "</span></div>";
      }
      var status = e.review === "accepted" ? NM.REVIEW.kept : e.review === "reverted" ? NM.REVIEW.undone : e.revertable ? NM.REVIEW.state : "";
      return head + '<div class="row" style="padding:12px 14px;align-items:flex-start">' + NM.actorBadge(e) + '<div class="grow"><div><b>' + NM.esc(NM.actorName(e)) + "</b> " + (tagChange(e) || NM.esc(NM.verb(e.op)) + " " + itemRef(e)) + "</div>" + (e.diff && !tagChange(e) && diffLine(e.diff, e.op) ? '<div class="meta" style="margin-top:2px">' + diffLine(e.diff, e.op) + "</div>" : "") + (status ? '<div class="meta">' + status + "</div>" : "") + '</div><span class="meta nums">' + time + "</span>" + (e.revertable ? '<button class="btn" data-act-revert="' + NM.esc(e.id) + '">' + NM.REVIEW.undo + '</button>' : "") + "</div>";
    }).join("");
  }
  function loadActivity(more) {
    if (!more) state.feed = [];
    return NM.api("/api/v1/activity/feed?limit=50&offset=" + state.feed.length).then(function (d) {
      state.feed = state.feed.concat(d.events);
      state.names = Object.assign(state.names || {}, d.names || {});
      $("more-wrap").hidden = !d.has_more;
      renderFeed();
    });
  }

  /* ---------------- sources ---------------- */
  function loadSources() {
    return Promise.all([NM.api("/api/v1/sources"), NM.api("/api/v1/sources/sync-rules")]).then(function (r) {
      var d = r[0], rules = r[1], rows = d.sources;
      var need = rows.filter(function (s) { return s.is_remote && (s.unconfigured || s.health !== "green"); });
      $("sub").textContent = "Where your work comes from. A source only counts as synced after a successful sync, not just an attempt.";
      var banner = need.length ? '<div class="agent-note" style="background:color-mix(in srgb,var(--wait) 14%,var(--surface));margin-bottom:16px" role="status">' + NM.status("waiting") + "<div><b>" + need.length + " source" + (need.length === 1 ? " needs" : "s need") + " you.</b> " + need.map(function (s) { return NM.esc(NM.srcName(s.name)) + (s.unconfigured ? " was added but never set up." : s.health === "red" ? " stopped syncing." : " data is old."); }).join(" ") + "</div></div>" : "";
      var table = '<table class="grid"><thead><tr><th>Source</th><th>State</th><th>Last good sync</th><th>Last attempt</th><th></th></tr></thead><tbody>' + rows.map(function (s) {
        var shape = s.unconfigured ? "placeholder" : s.health === "red" ? "overdue" : s.health === "amber" ? "waiting" : s.is_remote ? "done" : "open";
        var state = s.unconfigured ? "Needs setup" : s.health === "red" ? "Sync failing" : s.health === "amber" ? "Stale" : s.is_remote ? "Healthy" : "Local";
        var color = shape === "overdue" ? "due-over" : shape === "waiting" || shape === "placeholder" ? "due-wait" : "";
        var good = s.unconfigured ? "Never" : s.last_sync_age_secs != null ? Math.max(1, Math.round(s.last_sync_age_secs / 60)) + " min ago" : s.is_remote ? "Never" : "Live";
        var attempt = s.unconfigured ? "Never" : s.error ? NM.esc(s.error) : s.is_remote ? "ok" : "Live, no sync needed";
        var act = !s.is_remote ? "" : s.unconfigured ? '<a class="btn" href="/settings/connect">Finish setup</a>' : s.health === "red" ? '<a class="btn primary" href="/settings/connect">Reconnect</a>' : '<button class="btn" data-sync="' + NM.esc(s.name) + '">Sync now</button>';
        return "<tr><td><div style='display:flex;gap:12px;align-items:center'><span class='src-tag' style='min-width:36px;padding:8px 6px;font-size:12px;border-style:" + (s.unconfigured ? "dashed" : "solid") + "'>" + NM.srcCode(s.name) + "</span><div><div style='font-weight:500'>" + NM.esc(NM.srcName(s.name)) + '</div><div class="meta" id="note-' + NM.esc(s.name) + '">' + NM.esc(s.identity ? s.identity + " · " : "") + s.items_total + (s.items_total === 1 ? " item" : " items") + (s.is_remote ? " (from last sync)" : "") + "</div></div></div></td><td><span class='" + color + "' style='display:inline-flex;gap:6px;align-items:center;font-weight:500'>" + NM.status(shape) + state + "</span></td><td>" + good + "</td><td>" + attempt + '</td><td style="text-align:right">' + act + "</td></tr>";
      }).join("") + "</tbody></table>";
      var every = rules.interval_secs % 60 === 0 ? rules.interval_secs / 60 + " minute" + (rules.interval_secs === 60 ? "" : "s") : rules.interval_secs + " seconds";
      var card = '<section class="panel" style="padding:16px 20px;margin-top:20px;max-width:520px" aria-labelledby="h-rules"><h2 class="h2" id="h-rules">Sync rules</h2><dl style="margin:12px 0 0"><dt class="meta">Sync every</dt><dd style="margin:0 0 12px"><b>' + NM.esc(every) + '</b></dd><dt class="meta">Background sync</dt><dd style="margin:0"><b>' + (rules.background_sync ? "On" : "Off") + '</b></dd></dl><p class="meta" style="margin-top:12px">Set with <span class="mono">' + NM.esc(rules.env_var) + "</span>; restart to apply.</p></section>";
      host.innerHTML = banner + '<div class="panel" style="overflow-x:auto">' + table + "</div>" + card;
    });
  }

  var LOADERS = { projects: loadProjects, tags: loadTags, activity: loadActivity, sources: loadSources };
  function load() { return LOADERS[kind]().catch(fail); }

  function run(call, ok) {
    clear();
    return call.then(function () { state.editing = null; state.confirm = null; if (ok) NM.toast(ok); return load(); }).then(NM.refreshNav).catch(fail);
  }

  document.addEventListener("click", function (e) {
    if (e.target.id === "act-export") {
      NM.downloadCsv([["time", "actor", "action", "item", "review"]].concat((state.shownFeed || []).map(function (x) { return [x.at, x.actor, x.op, x.item_title || x.item_id, x.refused ? "refused" : x.review || ""]; })), "activity.csv");
      return;
    }
    var t = e.target;
    var a;
    if ((a = t.closest("[data-act-tab]"))) { state.actTab = a.getAttribute("data-act-tab"); renderFeed(); return; }
    if ((a = t.closest("[data-act-revert]"))) { a.disabled = true; NM.api("/api/v1/inbox/changes/" + a.getAttribute("data-act-revert") + "/revert", { body: {} }).then(function () { NM.toast(NM.REVIEW.undone); return loadActivity(false); }).then(NM.refreshNav).catch(function (err) { a.disabled = false; fail(err); }); return; }
    if ((a = t.closest("[data-merge]"))) { confirmMerge(a.getAttribute("data-merge").split("|")); return; }
    var md = document.getElementById("merge-dialog");
    if (md && (t.closest("[data-merge-cancel]") || t === md)) { md.close(); return; }
    if ((a = t.closest("[data-merge-go]"))) {
      var from = a.getAttribute("data-from"), into = a.getAttribute("data-into");
      a.disabled = true; md.close();
      run(NM.api("/api/v1/tags/manage", { body: { action: "merge", name: from, new_name: into } }), "Merged #" + from + " into #" + into);
      return;
    }
    if ((a = t.closest("[data-group]"))) { state.projGroup = a.getAttribute("data-group"); load(); return; }
    if ((a = t.closest("[data-show]"))) { state.showArchived = a.getAttribute("data-show") === "archived"; load(); return; }
    if ((a = t.closest("[data-edit]"))) { state.editing = a.getAttribute("data-edit"); state.moving = null; state.confirm = null; load(); return; }
    if ((a = t.closest("[data-move]"))) { state.moving = a.getAttribute("data-move"); state.editing = null; state.confirm = null; load(); return; }
    if ((a = t.closest("[data-archive-ask]"))) { state.confirm = "archive:" + a.getAttribute("data-archive-ask"); state.editing = null; state.moving = null; load(); return; }
    if (t.closest("[data-cancel-edit]")) { state.editing = null; state.moving = null; state.confirm = null; load(); return; }
    if ((a = t.closest("[data-restore-project]"))) {
      var rid = a.getAttribute("data-restore-project"), rname = projectName(a);
      a.disabled = true;
      clear();
      // Restoring is undoable (archive it again); a taken name comes back as the server's sentence.
      NM.api("/api/v1/projects/unarchive", { body: { project_id: rid } }).then(function (r) {
        NM.toast("Restored: " + rname + (r.moved_to_root ? " (at the top level, its parent is archived)" : ""), function () {
          NM.api("/api/v1/projects/archive", { body: { project_id: rid } }).then(load).then(NM.refreshNav).catch(fail);
        });
        return load();
      }).then(NM.refreshNav).catch(function (err) { a.disabled = false; fail(err); });
      return;
    }
    if ((a = t.closest("[data-archive]"))) { run(NM.api("/api/v1/projects/archive", { body: { project_id: a.getAttribute("data-archive") } }), "Archived: " + projectName(a)); return; }
    if ((a = t.closest("[data-tagedit]"))) { state.editing = a.getAttribute("data-tagedit"); state.confirm = null; load(); return; }
    if ((a = t.closest("[data-tagconfirm]"))) { state.confirm = a.getAttribute("data-tagconfirm"); load(); return; }
    if ((a = t.closest("[data-tagdel]"))) { run(NM.api("/api/v1/tags/manage", { body: { action: "delete", name: a.getAttribute("data-tagdel") } }), "Tag deleted"); return; }
    if ((a = t.closest("[data-sync]"))) {
      var name = a.getAttribute("data-sync");
      a.disabled = true;
      NM.api("/api/v1/sources/sync-source", { body: { name: name } }).then(function (r) {
        var msg = { ok: "Synced " + r.items_upserted + (r.items_upserted === 1 ? " item" : " items"), running: "Sync running in the background", not_configured: "Needs setup: connect it first", partial: "Partly synced; run again to continue", failed: "Sync failed: " + (r.error || "see logs") }[r.outcome] || r.outcome;
        NM.toast(msg);
        return load();
      }).catch(fail).then(function () { a.disabled = false; NM.refreshNav(); });
      return;
    }
    if (t.id === "sync-all") {
      t.disabled = true;
      NM.api("/api/v1/sources/sync-all/wait", { body: {} }).then(function (r) {
        var res = r.results, names = Object.keys(res), ok = names.filter(function (n) { return res[n].outcome === "ok"; }).length;
        var setup = names.filter(function (n) { return res[n].outcome === "not_configured"; }).length;
        NM.toast(names.length ? ok + " synced" + (setup ? ", " + setup + " need setup" : "") : "Nothing to sync");
        return load();
      }).catch(fail).then(function () { t.disabled = false; NM.refreshNav(); });
      return;
    }
    if (t.id === "more") loadActivity(true).catch(fail);
  });

  document.addEventListener("change", function (e) {
    if (e.target.id === "act-op") { state.actOp = e.target.value; renderFeed(); return; }
    if (e.target.id === "act-kind") { state.actKind = e.target.value; renderFeed(); }
  });

  document.addEventListener("input", function (e) {
    if (e.target.id === "tag-filter") { state.tagFilter = e.target.value; loadTags(true).catch(fail); }
  });

  document.addEventListener("submit", function (e) {
    if (e.target.id !== "new-tag") return;
    e.preventDefault();
    var input = e.target.elements.name, name = input.value.trim();
    if (!name) { fail(new Error("Type a tag name first.")); return; }
    NM.api("/api/v1/tags/create", { body: { name: name } }).then(function (r) { input.value = ""; NM.toast(r.created ? "Created #" + r.name : "#" + r.name + " already exists"); return loadTags(); }).catch(fail);
  });
  document.addEventListener("submit", function (e) {
    var f = e.target;
    e.preventDefault();
    if (f.id === "create") {
      var name = f.elements.name.value.trim();
      if (!name) return fail(new Error("Give the project a name."));
      var parent = f.elements.parent && f.elements.parent.value;
      run(NM.api("/api/v1/projects/create", { body: { name: name, parent_id: parent || null } }).then(function () { f.elements.name.value = ""; }), "Created project: " + name);
    } else if (f.hasAttribute("data-rename")) {
      var renamed = f.elements.name.value.trim();
      if (!renamed) return fail(new Error("Give the project a name."));
      run(NM.api("/api/v1/projects/rename", { body: { project_id: f.getAttribute("data-rename"), name: renamed } }), "Renamed to " + renamed);
    } else if (f.hasAttribute("data-move-form")) {
      var to = f.elements.parent.options[f.elements.parent.selectedIndex];
      run(NM.api("/api/v1/projects/move", { body: { project_id: f.getAttribute("data-move-form"), parent_id: to.value || null } }).then(function () { state.moving = null; }), to.value ? "Moved into " + to.textContent : "Moved to the top level");
    } else if (f.hasAttribute("data-tagrename")) {
      var from = f.getAttribute("data-tagrename");
      run(NM.api("/api/v1/tags/manage", { body: { action: "rename", name: from, new_name: f.elements.new_name.value.trim() } }).then(function (r) {
        NM.toast(r.changed === false ? "Tag names are stored in lowercase, so #" + from + " stays as it is." : "Renamed #" + from + " to #" + r.new_name);
      }));
    }
  });

  load();
  function projectName(button) { var row = button.closest("tr"), link = row && row.querySelector("a.link"); return link ? link.textContent : "project"; }
  var refresh = NM.live(function () { if (!state.editing && !state.confirm && !state.moving) load(); }, 60000);
  document.addEventListener("nm:changed", refresh);
})();
