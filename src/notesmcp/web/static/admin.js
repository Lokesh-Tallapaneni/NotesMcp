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
  function loadProjects() {
    return Promise.all([
      NM.api("/api/list-projects", { body: { include_archived: true, limit: 500 } }),
      NM.api("/api/stats"),
      NM.api("/api/tasks-view"),
    ]).then(function (r) {
      var counts = r[1].by_project, tasks = r[2].tasks, all = r[0].projects;
      var active = all.filter(function (p) { return !p.archived; }), archived = all.filter(function (p) { return p.archived; });
      $("sub").textContent = active.length + " projects · " + tasks.length + " open tasks";
      var seg = $("proj-seg");
      if (seg) {
        seg.innerHTML = '<button type="button" data-show="active" aria-pressed="' + !state.showArchived + '">Active</button><button type="button" data-show="archived" aria-pressed="' + state.showArchived + '">Archived ' + archived.length + "</button>";
      }
      var rows = state.showArchived ? archived : active;
      if (!rows.length) return emptyMsg(state.showArchived ? "Nothing archived." : "No projects yet. Create one above.");
      host.innerHTML = '<table class="grid"><thead><tr><th>Project</th><th>Health</th><th>Progress</th><th class="num">Open</th><th class="num">Overdue</th><th class="num">Waiting</th><th>Next due</th><th></th></tr></thead><tbody>' +
        rows.map(function (p) {
          var c = counts[p.id] || { open_all: 0, done: 0, total: 0 };
          var mine = tasks.filter(function (t) { return t.project_id === p.id; });
          var overdue = mine.filter(function (t) { return t.status === "overdue"; }).length;
          var waiting = mine.filter(function (t) { return t.status === "waiting"; }).length;
          var dated = mine.filter(function (t) { return t.due_at; }).sort(function (a, b) { return a.due_at < b.due_at ? -1 : 1; });
          var health = overdue ? ["overdue", "Off track", "due-over"] : waiting ? ["waiting", "Blocked work", "due-wait"] : mine.length && !dated.length ? ["open", "No dates", "muted"] : ["done", "On track", ""];
          var total = c.done + mine.length, pct = total ? Math.round(c.done / total * 100) : 0;
          var name = state.editing === p.id
            ? '<form data-rename="' + p.id + '" style="display:flex;gap:6px"><input class="field" name="name" value="' + NM.esc(p.name) + '" aria-label="Project name"><button class="btn primary" type="submit">Save</button><button class="btn" type="button" data-cancel-edit>Cancel</button></form>'
            : '<div class="title" style="font-weight:500">' + NM.esc(p.name) + "</div>" + (p.archived ? '<div class="meta">archived</div>' : '<div class="meta">' + c.total + " items</div>");
          var actions = p.archived ? "" : '<button class="btn quiet" data-edit="' + p.id + '">Rename</button><button class="btn quiet" data-archive="' + p.id + '">Archive</button>';
          return "<tr><td>" + name + '</td><td><span class="' + health[2] + '" style="display:inline-flex;gap:6px;align-items:center;font-weight:500">' + NM.status(health[0]) + health[1] + '</span></td><td style="min-width:150px"><div style="display:flex;gap:8px;align-items:center"><div class="bar" style="flex:1" aria-label="' + pct + '% done"><i class="pos" style="width:' + pct + '%"></i></div><span class="meta nums">' + c.done + " / " + total + '</span></div></td><td class="num">' + mine.length + '</td><td class="num ' + (overdue ? "due-over" : "muted") + '">' + overdue + '</td><td class="num ' + (waiting ? "due-wait" : "muted") + '">' + waiting + "</td><td>" + (dated.length ? NM.esc(dated[0].title) + ' <span class="meta">· ' + NM.esc(NM.day(dated[0].due_at)) + "</span>" : '<span class="muted">—</span>') + '</td><td style="text-align:right;white-space:nowrap">' + actions + "</td></tr>";
        }).join("") + "</tbody></table>";
    });
  }

  /* ---------------- tags ---------------- */
  function loadTags() {
    return NM.api("/api/list-tags", { body: { offset: 0 } }).then(function (d) {
      $("sub").textContent = d.total + " tags";
      if (!d.tags.length) return emptyMsg("No tags yet. Add #tags to items.");
      var max = d.tags[0].item_count || 1;
      host.innerHTML = '<table class="grid"><thead><tr><th>Tag</th><th class="num">Items</th><th style="width:30%">Usage</th><th></th></tr></thead><tbody>' +
        d.tags.map(function (t) {
          var name = state.editing === t.name
            ? '<form data-tagrename="' + NM.esc(t.name) + '" style="display:flex;gap:6px"><input class="field" name="new_name" value="' + NM.esc(t.name) + '" aria-label="New tag name"><button class="btn primary" type="submit">Save</button><button class="btn" type="button" data-cancel-edit>Cancel</button></form>'
            : "#" + NM.esc(t.name);
          var del = state.confirm === t.name ? '<button class="btn primary" data-tagdel="' + NM.esc(t.name) + '">Confirm delete</button>' : '<button class="btn quiet" data-tagconfirm="' + NM.esc(t.name) + '">Delete</button>';
          return "<tr><td>" + name + '</td><td class="num">' + t.item_count + '</td><td><div class="bar"><i style="width:' + (t.item_count / max * 100) + '%"></i></div></td><td style="text-align:right;white-space:nowrap"><button class="btn quiet" data-tagedit="' + NM.esc(t.name) + '">Rename</button>' + del + "</td></tr>";
        }).join("") + "</tbody></table>";
    });
  }

  /* ---------------- activity ---------------- */
  var VERB = { created: "created", edited: "edited", done: "completed" };
  function loadActivity(more) {
    if (!more) { state.offset = 0; state.events = []; }
    return NM.api("/api/recent-activity?limit=50&offset=" + state.offset).then(function (d) {
      state.events = state.events.concat(d.events);
      state.offset += d.events.length;
      $("sub").textContent = state.events.length + " recent changes";
      $("more-wrap").hidden = !d.truncated;
      if (!state.events.length) return emptyMsg("No activity yet.");
      host.innerHTML = state.events.map(function (e) {
        return '<div class="row" style="padding:8px 14px"><span class="who" aria-hidden="true">' + ({ created: "+", edited: "~", done: "✓" }[e.kind] || "·") + '</span><div class="grow"><a class="title" href="/item/' + e.item_id + '">' + NM.esc(e.title) + '</a><div class="meta">' + (e.actor ? NM.esc(e.actor) + " " : "") + NM.esc(VERB[e.kind] || e.kind) + " · " + NM.esc(NM.ago(e.occurred_at)) + "</div></div></div>";
      }).join("");
    });
  }

  /* ---------------- sources ---------------- */
  var NAMES = { azure: "Azure DevOps", github: "GitHub", todoist: "Todoist", notion: "Notion", local: "Local notes" };
  function loadSources() {
    return NM.api("/api/sources").then(function (d) {
      var rows = d.sources;
      var need = rows.filter(function (s) { return s.is_remote && (s.unconfigured || s.health !== "green"); });
      $("sub").textContent = "Where your work comes from. A source only counts as synced after a successful sync, not just an attempt.";
      var banner = need.length ? '<div class="agent-note" style="background:color-mix(in srgb,var(--wait) 14%,var(--surface));margin-bottom:16px" role="status">' + NM.status("waiting") + "<div><b>" + need.length + " source" + (need.length === 1 ? " needs" : "s need") + " you.</b> " + need.map(function (s) { return NM.esc(NAMES[s.name] || s.name) + (s.unconfigured ? " was added but never set up." : s.health === "red" ? " stopped syncing." : " data is old."); }).join(" ") + "</div></div>" : "";
      var table = '<table class="grid"><thead><tr><th>Source</th><th>State</th><th>Last good sync</th><th>Last attempt</th><th></th></tr></thead><tbody>' + rows.map(function (s) {
        var shape = s.unconfigured ? "placeholder" : s.health === "red" ? "overdue" : s.health === "amber" ? "waiting" : s.is_remote ? "done" : "open";
        var state = s.unconfigured ? "Needs setup" : s.health === "red" ? "Sync failing" : s.health === "amber" ? "Stale" : s.is_remote ? "Healthy" : "Local";
        var color = shape === "overdue" ? "due-over" : shape === "waiting" || shape === "placeholder" ? "due-wait" : "";
        var good = s.unconfigured ? "Never" : s.last_sync_age_secs != null ? Math.max(1, Math.round(s.last_sync_age_secs / 60)) + " min ago" : s.is_remote ? "Never" : "Live";
        var attempt = s.unconfigured ? "Never" : s.error ? NM.esc(s.error) : s.is_remote ? "ok" : "file change";
        var act = !s.is_remote ? "" : s.unconfigured ? '<a class="btn" href="/settings/connect">Finish setup</a>' : s.health === "red" ? '<a class="btn primary" href="/settings/connect">Reconnect</a>' : '<button class="btn" data-sync="' + NM.esc(s.name) + '">Sync now</button>';
        return "<tr><td><div style='display:flex;gap:12px;align-items:center'><span class='src-tag' style='min-width:36px;padding:8px 6px;font-size:12px;border-style:" + (s.unconfigured ? "dashed" : "solid") + "'>" + NM.srcCode(s.name) + "</span><div><div style='font-weight:500'>" + NM.esc(NAMES[s.name] || s.name) + '</div><div class="meta" id="note-' + NM.esc(s.name) + '">' + NM.esc(s.identity ? s.identity + " · " : "") + s.items_total + " items</div></div></div></td><td><span class='" + color + "' style='display:inline-flex;gap:6px;align-items:center;font-weight:500'>" + NM.status(shape) + state + "</span></td><td>" + good + "</td><td>" + attempt + '</td><td style="text-align:right">' + act + "</td></tr>";
      }).join("") + "</tbody></table>";
      host.innerHTML = banner + table;
    });
  }

  var LOADERS = { projects: loadProjects, tags: loadTags, activity: loadActivity, sources: loadSources };
  function load() { return LOADERS[kind]().catch(fail); }

  function run(call, ok) {
    clear();
    return call.then(function () { state.editing = null; state.confirm = null; if (ok) NM.toast(ok); return load(); }).then(NM.refreshNav).catch(fail);
  }

  document.addEventListener("click", function (e) {
    var t = e.target;
    var a;
    if ((a = t.closest("[data-show]"))) { state.showArchived = a.getAttribute("data-show") === "archived"; load(); return; }
    if ((a = t.closest("[data-edit]"))) { state.editing = a.getAttribute("data-edit"); load(); return; }
    if (t.closest("[data-cancel-edit]")) { state.editing = null; load(); return; }
    if ((a = t.closest("[data-archive]"))) { run(NM.api("/api/archive-project", { body: { project_id: a.getAttribute("data-archive") } }), "Project archived"); return; }
    if ((a = t.closest("[data-tagedit]"))) { state.editing = a.getAttribute("data-tagedit"); state.confirm = null; load(); return; }
    if ((a = t.closest("[data-tagconfirm]"))) { state.confirm = a.getAttribute("data-tagconfirm"); load(); return; }
    if ((a = t.closest("[data-tagdel]"))) { run(NM.api("/api/manage-tag", { body: { action: "delete", name: a.getAttribute("data-tagdel") } }), "Tag deleted"); return; }
    if ((a = t.closest("[data-sync]"))) {
      var name = a.getAttribute("data-sync");
      a.disabled = true;
      NM.api("/api/sync-source", { body: { name: name } }).then(function (r) {
        var msg = { ok: "Synced " + r.items_upserted + " items", running: "Sync running in the background", not_configured: "Needs setup: connect it first", partial: "Partly synced; run again to continue", failed: "Sync failed: " + (r.error || "see logs") }[r.outcome] || r.outcome;
        NM.toast(msg);
        return load();
      }).catch(fail).then(function () { a.disabled = false; NM.refreshNav(); });
      return;
    }
    if (t.id === "sync-all") {
      t.disabled = true;
      NM.api("/api/sync-all", { body: {} }).then(function (r) {
        var res = r.results, names = Object.keys(res), ok = names.filter(function (n) { return res[n].outcome === "ok"; }).length;
        var setup = names.filter(function (n) { return res[n].outcome === "not_configured"; }).length;
        NM.toast(names.length ? ok + " synced" + (setup ? ", " + setup + " need setup" : "") : "Nothing to sync");
        return load();
      }).catch(fail).then(function () { t.disabled = false; NM.refreshNav(); });
      return;
    }
    if (t.id === "more") loadActivity(true).catch(fail);
  });

  document.addEventListener("submit", function (e) {
    var f = e.target;
    e.preventDefault();
    if (f.id === "create") {
      var name = f.elements.name.value.trim();
      if (!name) return fail(new Error("Give the project a name."));
      run(NM.api("/api/create-project", { body: { name: name } }).then(function () { f.reset(); }), "Project created");
    } else if (f.hasAttribute("data-rename")) {
      run(NM.api("/api/rename-project", { body: { project_id: f.getAttribute("data-rename"), name: f.elements.name.value.trim() } }), "Renamed");
    } else if (f.hasAttribute("data-tagrename")) {
      run(NM.api("/api/manage-tag", { body: { action: "rename", name: f.getAttribute("data-tagrename"), new_name: f.elements.new_name.value.trim() } }), "Tag renamed");
    }
  });

  load();
  var refresh = NM.live(function () { if (!state.editing && !state.confirm) load(); }, 60000);
  document.addEventListener("nm:changed", refresh);
})();
