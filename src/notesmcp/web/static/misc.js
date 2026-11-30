/* Search, Inbox and Agents pages, all fetched from /api/v1/* and rendered in place. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var host = $("list");
  var kind = host.getAttribute("data-kind");
  function fail(e) { $("err").textContent = e.message || String(e); }

  /* ---------------- search ---------------- */
  var found = null, searchIn = "all";
  // A snippet is cut from the raw markdown: drop link targets "(https://...)", table rules and pipes, bold marks.
  function unlinked(s) {
    return String(s || "").replace(/\((?:https?|mailto):[^)\s]*\)/g, "").replace(/(\|\s*:?-{3,}:?\s*)+\|?/g, " ").replace(/\|/g, " ").replace(/\*\*|__|`/g, "").replace(/\s+/g, " ");
  }
  function snippet(s) {
    return NM.esc(unlinked(s)).replace(/\[([^\]]+)\]/g, "<mark>$1</mark>");
  }
  function marked(raw, snip) {
    var title = NM.plainTitle(raw);
    var m = /\[([^\]]+)\]/.exec(snip || "");
    if (!m || title.toLowerCase().indexOf(m[1].toLowerCase()) === -1) return NM.esc(title);
    var at = title.toLowerCase().indexOf(m[1].toLowerCase());
    return NM.esc(title.slice(0, at)) + "<mark>" + NM.esc(title.slice(at, at + m[1].length)) + "</mark>" + NM.esc(title.slice(at + m[1].length));
  }
  function bodySnippet(i) {
    var plain = unlinked(i.snippet).replace(/[\[\]]/g, "").replace(/…/g, "").replace(/\s+/g, " ").trim();
    // A snippet that is only the start of the title repeats the line above it.
    return plain && NM.plainTitle(i.title).indexOf(plain) === -1 ? '<div class="meta" style="white-space:normal;margin-top:2px">' + snippet(i.snippet) + "</div>" : "";
  }
  function freshness(list) {
    return list.map(function (x) {
      var tone = x.state === "ok" ? "var(--positive)" : x.state === "stale" ? "var(--wait)" : "var(--signal)";
      var age = x.last_sync_age_secs == null ? "" : x.state === "ok" ? " · synced " + NM.ago(new Date(Date.now() - x.last_sync_age_secs * 1000).toISOString()) : " · data from " + NM.ago(new Date(Date.now() - x.last_sync_age_secs * 1000).toISOString());
      return '<span class="meta" style="display:inline-flex;gap:6px;align-items:center"><span aria-hidden="true" style="width:8px;height:8px;border-radius:999px;background:' + tone + '"></span>' + NM.esc(NM.srcName(x.name)) + (x.state === "ok" ? "" : " · " + NM.esc(x.state)) + age + "</span>";
    }).join("");
  }
  function hitInfo(i) { return (found && found.statuses && found.statuses[i.id]) || null; }
  function hitRow(i) {
    var info = hitInfo(i), late = info && info.status === "overdue";
    var right = i.due_at ? '<span class="nums meta' + (late ? " due-over" : "") + '">' + NM.esc(NM.day(i.due_at)) + "</span>" : i.is_task ? '<span class="nums meta">No date</span>' : "";
    return '<div class="row" style="padding:12px 4px;align-items:flex-start;border-bottom:1px solid var(--line)">' + NM.itemIcon(i, info) + '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(i.id) + '">' + marked(i.title || "(untitled)", i.snippet) + "</a>" + bodySnippet(i) + '<div class="meta" style="margin-top:2px">' + NM.srcTag(i.source, "") + "</div></div>" + right + "</div>";
  }
  function section(label, list) {
    return list.length ? '<h2 class="h2" style="margin:24px 0 4px">' + label + ' <span class="meta">' + list.length + "</span></h2>" + list.map(hitRow).join("") : "";
  }
  var searchSort = "best";
  function renderSearch() {
    var d = found, tasks = d.items.filter(function (i) { return i.is_task; }), notes = d.items.filter(function (i) { return !i.is_task; });
    var chips = [["all", "Everything", d.items.length], ["tasks", "Tasks", tasks.length], ["notes", "Notes", notes.length]];
    if (d.remote_hits.length) chips.push(["remote", "Not synced", d.remote_hits.length]);
    var note = d.searched_sources.filter(function (x) { return x.state !== "ok"; });
    $("sub").textContent = d.items.length + (d.truncated ? "+" : "") + " result" + (d.items.length === 1 ? "" : "s") + (note.length ? " · " + note.map(function (x) { return NM.srcName(x.name) + " is " + x.state; }).join(", ") + ", so results may be incomplete" : "");
    var head = '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:10px"><div class="tabs" role="tablist" aria-label="Search in" style="margin:0">' + chips.map(function (ch) {
      return '<button type="button" class="tab" role="tab" data-search-in="' + ch[0] + '" aria-selected="' + (searchIn === ch[0]) + '">' + ch[1] + '<span class="count">' + ch[2] + "</span></button>";
    }).join("") + '</div><label class="meta" style="margin-left:auto;display:flex;gap:8px;align-items:center">Sort <select class="field" id="search-sort" aria-label="Sort"><option value="best"' + (searchSort === "best" ? " selected" : "") + '>Best match</option><option value="edited"' + (searchSort === "edited" ? " selected" : "") + '>Recently edited</option><option value="due"' + (searchSort === "due" ? " selected" : "") + '>Due date</option></select></label></div><div style="display:flex;gap:16px;flex-wrap:wrap;margin-bottom:16px">' + freshness(d.searched_sources) + "</div>";
    var shown = (searchIn === "tasks" ? tasks : searchIn === "notes" ? notes : d.items).slice();
    if (searchSort === "edited") shown.sort(function (a, b) { return String(b.updated_at || "") < String(a.updated_at || "") ? -1 : 1; });
    else if (searchSort === "due") shown.sort(function (a, b) { return String(a.due_at || "9999") < String(b.due_at || "9999") ? -1 : 1; });
    var body = "";
    if (searchIn !== "remote" && shown.length) {
      var top = shown[0], rest = shown.slice(1);
      body += '<div class="panel" style="padding:16px 20px;margin-bottom:8px"><div class="meta">Top result</div><div style="display:flex;justify-content:space-between;gap:12px;align-items:flex-start"><div><span style="display:inline-flex;vertical-align:middle;margin-right:8px">' + NM.itemIcon(top, hitInfo(top)) + '</span><a class="title" style="font-size:20px;line-height:28px;font-weight:600" href="/item/' + encodeURIComponent(top.id) + '">' + marked(top.title || "(untitled)", top.snippet) + "</a>" + bodySnippet(top) + '<div class="meta" style="margin-top:4px">' + [NM.srcTag(top.source, ""), top.due_at ? "due " + NM.esc(NM.day(top.due_at)) : ""].filter(Boolean).join(" · ") + '</div></div><a class="btn" href="/item/' + encodeURIComponent(top.id) + '">Open</a></div></div>';
      var t = rest.filter(function (i) { return i.is_task; }), n = rest.filter(function (i) { return !i.is_task; });
      body += section("Tasks", t) + section("Notes", n);
    }
    if ((searchIn === "all" || searchIn === "remote") && d.remote_hits.length) {
      body += '<div class="panel" style="padding:16px 20px;margin-top:24px;border-style:dashed"><div style="display:flex;justify-content:space-between;gap:12px"><h2 class="h2">Not synced yet</h2><span class="meta">Found by searching the source directly</span></div><p class="meta" style="margin:4px 0 8px">These match but are not in NotesMCP because they sit in something you do not sync.</p>' + d.remote_hits.map(function (h, k) {
        return '<div class="row" style="padding:10px 0;align-items:center"><div class="grow"><a class="title" href="' + NM.esc(h.url || "#") + '" target="_blank" rel="noopener noreferrer">' + NM.title(h.title, "(untitled)") + '</a><div class="meta">' + NM.esc(h.source) + " · " + NM.esc(h.external_id || "") + '</div></div><button type="button" class="btn" data-import="' + k + '">Import</button></div>';
      }).join("") + "</div>";
    }
    var none = "No matches for “" + NM.esc(found.query) + "”.";
    if (found.did_you_mean) none += ' <p style="margin-top:8px">Did you mean <a class="link" href="/search?q=' + encodeURIComponent(found.did_you_mean) + '" data-suggest="' + NM.esc(found.did_you_mean) + '">' + NM.esc(found.did_you_mean) + "</a>? " + found.did_you_mean_count + " result" + (found.did_you_mean_count === 1 ? "" : "s") + ".</p>";
    host.innerHTML = head + (body || '<div class="panel"><div class="empty" style="text-align:left">' + none + "</div></div>");
  }
  function doSearch(q) {
    $("err").textContent = "";
    $("q").removeAttribute("aria-invalid"); $("q-hint").textContent = "";
    if (!q.trim()) { found = null; host.innerHTML = '<div class="panel"><div class="empty">Type a query.</div></div>'; return Promise.resolve(); }
    host.innerHTML = '<div style="padding:16px"><div class="skeleton" style="width:45%"></div></div>';
    return NM.api("/api/v1/queries/search?text=" + encodeURIComponent(q) + "&limit=50&remote=auto&compact=true", { method: "POST", body: {} }).then(function (d) {
      d.query = q; found = d; searchIn = "all"; renderSearch();
      var ids = d.items.filter(function (i) { return i.is_task; }).map(function (i) { return i.id; });
      if (ids.length) NM.statuses(ids).then(function (infos) { if (found === d) { d.statuses = infos; renderSearch(); } });
    }).catch(function (e) {
      host.innerHTML = "";
      if (e.status === 422) { var box = $("q"); box.setAttribute("aria-invalid", "true"); $("q-hint").textContent = e.message; $("sub").textContent = ""; }
      else fail(e);
    });
  }

  /* ---------------- inbox ---------------- */
  var names = {};
  /* A created item shows as a small card; any other change as sentences (NM.diff), never field names. */
  function previewCard(p) {
    var bits = [p.is_task ? "Task" : "Note"];
    if (p.project) bits.push("in " + p.project);
    if (p.due_at) bits.push("due " + NM.day(p.due_at));
    return '<div class="panel preview-card" style="padding:8px 12px;margin-top:6px"><b>' + NM.title(p.title, "(untitled)") + '</b><div class="meta">' + NM.esc(bits.join(" · ")) + "</div>" + (p.excerpt ? '<div class="meta" style="margin-top:4px;white-space:normal">' + NM.esc(p.excerpt) + "</div>" : "") + "</div>";
  }
  function diffHtml(diff, preview) {
    if (diff.__created__ && preview) return previewCard(preview);
    var lines = NM.diff(diff, names);
    return lines.length ? '<ul class="diff-lines" style="list-style:none;margin:6px 0 0;padding:0;display:grid;gap:2px">' + lines.map(function (l) { return "<li>" + NM.esc(l) + "</li>"; }).join("") + "</ul>" : "";
  }

  var pendingChanges = [];

  function changeRow(c) {
    return '<div class="row" style="padding:12px 14px;align-items:flex-start"><span class="who agent" aria-hidden="true">AI</span><div class="grow"><div><b>' + NM.esc(c.actor) + "</b> " + NM.esc(NM.verb(c.op)) + ' <a class="link" href="/item/' + encodeURIComponent(c.item_id) + '">' + NM.title(c.item_title, c.item_id) + '</a></div>' + diffHtml(c.diff, c.preview) + '<div class="meta" style="margin-top:6px">' + NM.esc(NM.REVIEW.state) + " · " + NM.esc(NM.ago(c.at)) + (NM.srcTag(c.source || "local", "") ? " · " + NM.srcTag(c.source || "local", "") : "") + '</div></div><div class="inbox-actions" style="display:flex;gap:8px"><button class="btn primary" data-accept="' + c.id + '">' + NM.REVIEW.keep + '</button><button class="btn" data-revert="' + c.id + '">' + NM.REVIEW.undo + '</button></div></div>';
  }

  /* Review: the agents' changes that are already applied and wait for Keep or Undo. */
  function loadReview() {
    return NM.api("/api/v1/inbox/changes").then(function (r) {
      names = r.names || {};
      var rows = NM.groupRuns(r.changes).map(function (run) {
        if (run.changes.length < 2) return changeRow(run.changes[0]);
        var ids = run.changes.map(function (c) { return c.id; }).join(","), n = run.changes.length;
        return '<div class="group-head" data-key="run:' + run.changes[0].id + '" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;padding:8px 14px"><span><b>' + NM.esc(run.actor) + "</b> · " + n + " changes · " + NM.esc(NM.ago(run.newest)) + '</span><span style="display:flex;gap:8px"><button type="button" class="btn" data-keep-group="' + ids + '">Keep ' + n + '</button><button type="button" class="btn" data-undo-group="' + ids + '">Undo ' + n + "</button></span></div>" + run.changes.map(changeRow).join("");
      });
      $("sub").textContent = rows.length ? rows.length + (rows.length === 1 ? " change is" : " changes are") + " applied and waiting for your Keep or Undo · newest first" : "Nothing to review.";
      NM.reconcile(host, rows.join("") || '<div class="empty">Nothing to review. When an agent changes something, it shows up here.</div>');
      host.querySelectorAll(".row").forEach(function (row) { row.tabIndex = -1; });
      pendingChanges = r.changes.map(function (x) { return x.id; });
      var all = $("mark-all-read");
      if (all) {
        all.hidden = !pendingChanges.length;
        all.textContent = "Keep " + pendingChanges.length + (pendingChanges.length === 1 ? " change" : " changes");
      }
    }).catch(fail);
  }

  /* The title shown in the row a control sits in, for a toast that names the item. */
  function rowTitle(el) {
    var row = el.closest(".row"), link = row && row.querySelector("a.title");
    return link ? link.textContent : "";
  }

  /* Inbox: tasks with no project and no date, until each one is given a place. */
  /* The circle completes; Move and Schedule show on hover or focus (always on touch), as on Today. */
  var inboxFocus = null;
  function unsortedRow(t) {
    var title = NM.title(t.title, "(untitled)"), id = NM.esc(t.id);
    return '<div class="row inbox-row" data-key="' + id + '"><button type="button" class="status-btn" data-done="' + id + '" aria-label="Complete: ' + NM.title(t.title) + '">' + NM.status(t.status || "open") + "</button>" +
      '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(t.id) + '">' + title + '</a><div class="meta">' + ["captured " + NM.esc(NM.ago(t.created_at)), NM.srcTag(t.source, "")].filter(Boolean).join(" · ") + "</div></div>" +
      '<div class="row-actions"><button type="button" class="btn quiet" data-move-open="' + id + '">Move…</button><button type="button" class="btn quiet" data-schedule="' + id + '">Schedule</button></div>' +
      '<button type="button" class="btn quiet row-more" data-row-more="' + id + '" aria-haspopup="menu" aria-label="Actions for ' + NM.title(t.title) + '"><svg viewBox="0 0 18 18" width="18" height="18" aria-hidden="true"><circle cx="3.5" cy="9" r="1.5" fill="currentColor"/><circle cx="9" cy="9" r="1.5" fill="currentColor"/><circle cx="14.5" cy="9" r="1.5" fill="currentColor"/></svg></button></div>';
  }
  /* Phones get one "…" button per row; it opens the same three actions the desktop row shows on hover. */
  function closeRowMore() { var m = document.getElementById("row-menu"); if (m) m.remove(); }
  function rowMore(anchor, id) {
    closeRowMore();
    var menu = document.createElement("div"), row = anchor.closest(".row");
    menu.id = "row-menu"; menu.className = "menu"; menu.setAttribute("role", "menu"); menu.setAttribute("aria-label", "Inbox row actions");
    menu.innerHTML = [["move-open", "Move to project…"], ["schedule", "Schedule…"], ["done", "Mark done"]].map(function (a) {
      return '<button type="button" role="menuitem" class="menu-item" data-pick-action="' + a[0] + '"><span>' + a[1] + "</span></button>";
    }).join("");
    document.body.appendChild(menu);
    var box = anchor.getBoundingClientRect();
    menu.style.left = Math.max(8, Math.min(window.innerWidth - menu.offsetWidth - 8, box.right - menu.offsetWidth)) + "px";
    menu.style.top = Math.max(8, Math.min(window.innerHeight - menu.offsetHeight - 8, box.bottom + 4)) + "px";
    var items = Array.prototype.slice.call(menu.querySelectorAll("button"));
    items[0].focus();
    function stop() { document.removeEventListener("mousedown", away, true); document.removeEventListener("keydown", keys, true); menu.remove(); }
    function away(e) { if (!menu.contains(e.target)) stop(); }
    function keys(e) {
      var at = items.indexOf(document.activeElement);
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); stop(); anchor.focus(); }
      else if (e.key === "ArrowDown") { e.preventDefault(); items[(at + 1) % items.length].focus(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); items[(at - 1 + items.length) % items.length].focus(); }
    }
    document.addEventListener("mousedown", away, true);
    document.addEventListener("keydown", keys, true);
    menu.addEventListener("click", function (e) {
      var pick = e.target.closest("[data-pick-action]");
      if (!pick) return;
      stop();
      var control = row.querySelector("[data-" + pick.getAttribute("data-pick-action") + "]");
      if (control) control.click();
    });
  }
  function loadInbox() {
    var query = "/api/v1/queries/find-items?is_task=true&done=false&no_project=true&has_due=false&order_by=created&order=desc&limit=100&compact=true";
    return NM.api(query).then(function (r) {
      var items = r.items, more = r.has_more;
      $("sub").textContent = items.length ? items.length + (more ? "+" : "") + (items.length === 1 ? " task needs" : " tasks need") + " a place · no project, no date" : "Inbox zero. Everything has a place.";
      NM.reconcile(host, items.map(unsortedRow).join("") || '<div class="empty"><b style="display:block;font-size:16px;color:var(--ink)">Inbox zero</b><p class="meta" style="margin:8px 0 0">Tasks you capture without a project or a date wait here until you place them.</p></div>');
      host.querySelectorAll(".row").forEach(function (row) { row.tabIndex = -1; });
    }).catch(fail);
  }
  if (kind === "inbox") {
    NM.paletteSelection = function () { return inboxFocus ? [inboxFocus] : []; };
    host.addEventListener("focusin", function (e) {
      var row = e.target.closest && e.target.closest(".row[data-key]");
      if (row) inboxFocus = row.getAttribute("data-key");
    });
  }

  /* ---------------- agents ---------------- */
  var SCOPE = { read: "Read only", write: "Read and write", admin: "Admin" };
  function kpi(label, value, sub) {
    return '<div style="padding:14px 18px;border-right:1px solid var(--line)"><div class="meta">' + label + '</div><div class="n nums" style="font-size:28px;line-height:36px;font-weight:600">' + value + '</div><div class="meta">' + sub + "</div></div>";
  }
  function loadAgents() {
    return Promise.all([NM.api("/api/v1/agents/list"), NM.api("/api/v1/agents/connected-keys"), NM.api("/api/v1/agents/thread?limit=30"), NM.api("/api/v1/agents/rules")]).then(function (r) {
      var d = r[0], k = r[1], now = Date.now(), thread = r[2].messages.slice().reverse(), rules = r[3].rules;
      var live = k.live_now;
      var today = k.keys.reduce(function (n, x) { return n + x.changes_today; }, 0);
      $("sub").textContent = "AI tools that read and change your work through MCP. Each has its own key, scope and history.";
      var banner = k.pending_review ? '<div class="agent-note" style="margin:0 0 16px" role="status"><span class="who agent" aria-hidden="true">AI</span><div><b>' + NM.REVIEW.pending(k.pending_review) + '</b> <a class="link" href="/review">Open Review</a></div></div>' : "";
      var modeLine = '<p class="meta" style="margin:0 0 12px"><b>Review mode: ' + NM.esc(NM.REVIEW.mode) + '.</b> ' + NM.esc(NM.REVIEW.modeNote) + '</p>';
      var tiles = '<div class="panel" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));margin:0 0 20px;overflow:hidden">' +
        kpi("Active now", live, "keys used in the last 5 minutes") + kpi("Changes today", today, "made through keys") + kpi("Changes this week", k.changes_week, k.pending_review + " to Keep or Undo") + kpi("Tool set", NM.esc(k.toolset), "Change with NOTESMCP_MCP_TOOLSET") + "</div>";
      var table = k.keys.length ? '<table class="grid"><thead><tr><th>Key</th><th>Access</th><th>Status</th><th class="num">Changes today</th><th>Last action</th></tr></thead><tbody>' + k.keys.map(function (x) {
        return '<tr><td><div style="display:flex;gap:10px;align-items:center"><span class="who agent" aria-hidden="true">AI</span><div><div style="font-weight:500">' + NM.esc(x.label) + '</div><div class="meta mono">' + NM.esc(x.prefix) + (x.expires_at ? " · expires " + NM.esc(NM.day(x.expires_at)) : "") + '</div></div></div></td><td><span class="pill">' + NM.esc(SCOPE[x.scope] || x.scope) + "</span></td><td>" + (x.status === "active" ? '<span style="color:var(--positive)">● Active now</span>' : x.status === "idle" ? "Idle · last seen " + NM.esc(NM.ago(x.last_used_at)) : '<span class="muted">Never used</span>') + '</td><td class="num">' + x.changes_today + "</td><td>" + (x.last_change ? NM.esc(x.last_change.op) + ' <span class="meta">· ' + NM.esc(NM.ago(x.last_change.at)) + "</span>" : '<span class="muted">none</span>') + "</td></tr>";
      }).join("") + "</tbody></table>" : '<div class="empty">No keys yet. Create one in <a class="link" href="/settings?tab=keys">Settings</a>.</div>';
      var reg = d.agents.length ? '<div class="section-head" style="padding:16px 14px 8px"><h2 class="h2">Registered agents</h2><span class="meta">' + d.agents.length + " · you are " + NM.esc(d.you) + '</span></div><table class="grid"><thead><tr><th>Agent</th><th>Prefix</th><th>Last seen</th></tr></thead><tbody>' + d.agents.map(function (a) {
        var on = now - new Date(a.last_seen_at).getTime() < 5 * 60 * 1000;
        return "<tr><td>" + NM.esc(a.display_name) + (a.prefix === d.you ? ' <span class="meta">(you)</span>' : "") + '</td><td class="mono">' + NM.esc(a.prefix) + "</td><td>" + (on ? '<span style="color:var(--positive)">● live</span>' : NM.esc(NM.ago(a.last_seen_at))) + "</td></tr>";
      }).join("") + "</tbody></table>" : '<p class="meta" style="padding:12px 14px">No agent has introduced itself yet. The keys above show when each tool was last used.</p>';
      var nameOf = function (prefix) { var a = d.agents.filter(function (x) { return x.prefix === prefix; })[0]; return a ? a.display_name : prefix; };
      var talk = '<details class="coordination" style="margin-top:8px"><summary style="cursor:pointer;padding:12px 14px;font-weight:600">Agent coordination (advanced)</summary><p class="meta" style="padding:0 14px">Agents use this to tell each other what they are working on, so two of them do not edit the same item. You rarely need it: a message you send here reaches every agent.</p>' + '<div class="section-head" style="padding:16px 14px 8px"><h2 class="h2">Messages between agents</h2><span class="meta">agents coordinate here so they do not edit the same item</span></div><div id="thread" style="padding:0 14px">' + (thread.length ? thread.map(function (m) {
        var me = m.from_prefix === d.you;
        return '<div class="row" style="align-items:flex-start;padding:12px 0"><span class="who' + (me ? "" : " agent") + '" aria-hidden="true">' + (me ? "YO" : "AI") + '</span><div class="grow"><div><b>' + NM.esc(me ? "You" : nameOf(m.from_prefix)) + '</b> <span class="meta">to ' + NM.esc(nameOf(m.to_prefix)) + " · " + NM.esc(NM.ago(m.created_at)) + '</span></div><div style="white-space:pre-wrap">' + NM.esc(m.body) + "</div></div></div>";
      }).join("") : '<p class="meta" style="padding:12px 0">No messages yet.</p>') + '</div><form id="thread-form" style="display:flex;gap:8px;padding:12px 14px 16px"><input class="field" id="thread-text" style="flex:1" placeholder="Message every agent..." aria-label="Message every agent" autocomplete="off"><button class="btn primary" type="submit">Send</button></form><p id="thread-err" class="due-over" role="alert" style="padding:0 14px"></p><p class="meta" style="padding:0 14px 12px">Agents read this thread through the <span class="mono">agent_recv</span> tool.</p>';
      var rulesCard = '<section class="panel" style="padding:16px 20px;margin:0 0 16px" aria-labelledby="h-rules"><h2 class="h2" id="h-rules">Review rules</h2><div id="rules">' + rules.map(function (x) {
        return '<label class="row" style="justify-content:space-between;padding:10px 0;cursor:pointer"><span>' + NM.esc(x.label) + '</span><input type="checkbox" role="switch" data-rule="' + NM.esc(x.rule) + '"' + (x.enabled ? " checked" : "") + ' aria-label="' + NM.esc(x.label) + '"></label>';
      }).join("") + '</div><p class="meta" style="margin-top:8px">A change an agent is not allowed to make is refused and shown in Activity. You are never held.</p><p id="rules-err" class="due-over" role="alert"></p></section>';
      $("top").innerHTML = banner + modeLine + tiles + rulesCard;
      host.innerHTML = '<div class="section-head" style="padding:16px 14px 8px"><h2 class="h2">Keys and sessions</h2><span class="meta">' + k.keys.length + " active keys</span></div>" + table + reg + talk;
    }).catch(function (e) {
      if (e.status !== 403) return fail(e);
      // This page manages agents, which needs an admin key: say so instead of leaving it loading.
      $("top").innerHTML = "";
      $("sub").textContent = "Managing agents needs an admin key.";
      host.innerHTML = '<div class="empty">This page needs an admin key. Your key can read and write items but cannot manage agents. Use an admin key from <a class="link" href="/settings?tab=keys">Settings</a>.</div>';
    });
  }

  /* ---------------- welcome ---------------- */
  function loadWelcome() {
    return Promise.all([NM.api("/api/v1/nav/counts"), NM.api("/api/v1/agents/connected-keys")]).then(function (r) {
      var n = r[0], keys = r[1].keys;
      var items = n.tasks + n.notes;
      var remote = n.sources.filter(function (s) { return s.remote && s.state !== "setup"; }).length;
      var steps = [
        { done: items > 0, title: "Write your first note or task", body: "Press C anywhere, or capture on Today.", cta: '<button class="btn primary" data-new-item>New item</button>' },
        { done: remote > 0, title: "Connect a source", body: "Pull in GitHub issues, Azure DevOps work items, Notion pages or Todoist tasks.", cta: '<a class="btn" href="/settings?tab=sources">Connect a source</a>' },
        { done: keys.length > 0, title: "Give an agent a key", body: "Agents connect over MCP with an API key and show up under Agents.", cta: '<a class="btn" href="/settings?tab=keys">Create a key</a>' },
        { done: false, title: "Jump anywhere with " + NM.keyLabel("K"), body: "Search items, tags and pages from one box.", cta: '<button type="button" class="btn" data-open-palette>Try it now</button>' },
      ];
      var finished = steps.filter(function (s) { return s.done; }).length;
      $("sub").textContent = finished + " of " + steps.length + " done";
      var segments = '<div class="welcome-steps" role="img" aria-label="' + finished + " of " + steps.length + ' steps done">' + steps.map(function (s) { return '<i class="' + (s.done ? "on" : "") + '"></i>'; }).join("") + "</div>";
      var list = steps.map(function (s, i) {
        return '<div class="row" style="padding:14px 0">' + NM.status(s.done ? "done" : "open") + '<div class="grow"><div class="title">' + (i + 1) + ". " + NM.esc(s.title) + '</div><div class="meta">' + NM.esc(s.body) + "</div></div>" + (s.done ? '<span class="meta">Done</span>' : s.cta) + "</div>";
      }).join("");
      var preview = '<aside class="welcome-preview" aria-label="Preview"><div class="meta" style="font-weight:500;margin-bottom:12px">What you will see each morning</div><div class="panel" style="padding:16px 20px"><h2 class="h2" style="margin-bottom:10px">Today</h2>' +
        '<div class="row" style="min-height:32px">' + NM.status("overdue") + '<span>Things that are late, first</span></div>' +
        '<div class="row" style="min-height:32px">' + NM.status("waiting") + "<span>What is waiting and on what</span></div>" +
        '<div class="row" style="min-height:32px"><span class="who agent" aria-hidden="true">AI</span><span>What your agents changed, to review</span></div>' +
        '<div class="row" style="min-height:32px"><span class="src-tag">AZ</span><span>Which sources are fresh and which are not</span></div></div>' +
        '<p class="meta" style="margin-top:16px">One list across every tool, with links between tasks and notes. Your agents use the same data through MCP.</p></aside>';
      host.innerHTML = '<div class="welcome-grid"><div>' + segments + '<div class="panel" style="padding:4px 16px">' + list + "</div></div>" + preview + "</div>";
    }).catch(fail);
  }

  /* ---------------- connect a source (wizard) ---------------- */
  var chosen = null;
  var stage = "choose", checked = null, synced = null;
  var STEPS = ["Choose", "Sign in", "Check", "First sync"];
  function stepper() {
    var at = { choose: 0, signin: 1, check: 2, sync: 3 }[stage];
    return '<ol class="stepper" aria-label="Progress">' + STEPS.map(function (t, i) {
      var st = i < at ? "done" : i === at ? "now" : "next";
      return '<li class="' + st + '"' + (i === at ? ' aria-current="step"' : "") + '><span class="dot">' + (i < at ? "✓" : i + 1) + "</span><span class=\"step-label\">" + t + "</span></li>";
    }).join("") + "</ol>";
  }
  function loadConnect() {
    return NM.api("/api/v1/settings/sources").then(function (d) {
      var cards = d.sources.filter(function (s) { return s.fields.length; });
      var s = chosen && cards.filter(function (c) { return c.name === chosen; })[0];
      if (!s) { chosen = null; stage = "choose"; }
      $("sub").textContent = stage === "choose" ? "Pick a tool to pull work from. Credentials are stored encrypted on this server." : "";
      // Nothing to connect: say so once and where to change it, without the four-step wizard.
      if (stage === "choose" && !cards.length && !d.locked) {
        $("sub").textContent = "";
        host.innerHTML = '<p class="muted" id="nothing-to-connect" style="max-width:640px">There is nothing to connect: every enabled source works without signing in. To add GitHub, Todoist, Notion or Azure DevOps, list them in <span class="mono">NOTESMCP_SOURCES</span> and restart NotesMCP.</p>';
        return;
      }
      var head = stepper();
      if (stage === "choose") {
        host.innerHTML = head + (d.locked ? '<div class="panel" id="locked-note" role="alert" style="padding:16px"><b>Your source credentials are locked.</b><p class="muted" style="margin:6px 0">NotesMCP keeps tokens encrypted with the master key, and this run has no key to unlock them. Put the master key where NotesMCP can read it (<a class="link" href="/settings?tab=master">where it looks</a>), restart NotesMCP, and come back.</p><ol class="muted" aria-label="What comes next" style="margin:6px 0 0;padding-left:20px"><li>Choose a source</li><li>Sign in to it</li><li>Check the connection</li><li>First sync</li></ol></div>' : '<div class="panel" style="overflow:hidden">' + (cards.map(function (x) {
          var done = x.fields.filter(function (f) { return f.required; }).every(function (f) { return f.state !== "unset"; });
          return '<div class="row" style="padding:12px 14px">' + NM.status(done ? "done" : "placeholder") + '<div class="grow"><div class="title">' + NM.esc(x.title) + '</div><div class="meta">' + (done ? "Connected" : "Needs credentials") + '</div></div><button class="btn' + (done ? "" : " primary") + '" data-pick="' + NM.esc(x.name) + '">' + (done ? "Edit" : "Connect") + "</button></div>";
        }).join("") || '<div class="empty">No sources are enabled. Set NOTESMCP_SOURCES and restart.</div>') + "</div>");
        return;
      }
      if (stage === "signin") {
        host.innerHTML = head + '<h2 class="h2" style="margin:24px 0 16px;font-size:20px">Sign in to ' + NM.esc(s.title) + '</h2><form id="connect-form" style="max-width:760px">' + s.fields.map(function (f) {
          return '<label style="display:grid;gap:4px;margin-bottom:14px"><span style="font-weight:500">' + NM.esc(f.label) + (f.required ? " *" : "") + '</span><input class="field" name="' + NM.esc(f.key) + '" type="' + (f.kind === "secret" ? "password" : "text") + '" autocomplete="off"' + (f.state === "env" ? " disabled" : "") + ' placeholder="' + (f.state === "unset" ? "" : "leave blank to keep") + '"' + (f.required && f.state === "unset" ? " required" : "") + '><span class="meta">' + NM.esc(f.help || "") + (f.kind === "secret" ? " Stored encrypted on the server, never shown again." : "") + "</span></label>";
        }).join("") + '<div style="display:flex;justify-content:space-between;align-items:center;border-top:1px solid var(--line);padding-top:16px;margin-top:8px"><button class="btn quiet" type="button" data-back>Back</button><button class="btn primary" type="submit" id="connect-go">Test connection</button></div></form>' + '</details>';
        return;
      }
      if (stage === "check") {
        host.innerHTML = head + '<div class="panel" style="padding:20px;margin-top:24px;max-width:760px"><div style="display:flex;gap:10px;align-items:center">' + NM.status("done") + '<b>Connected to ' + NM.esc(s.title) + '</b><span class="meta">' + (checked ? checked.latency_ms + " ms" : "") + '</span></div><p class="meta" style="margin:8px 0 16px">The credentials work and are saved. The first sync pulls your existing items in; later syncs only fetch what changed.</p><div style="display:flex;gap:8px"><button class="btn primary" data-run-sync>Run first sync</button><a class="btn quiet" href="/sources">Skip for now</a></div></div>';
        return;
      }
      var r = synced || {};
      var running = r.outcome === "running";
      var ok = r.outcome === "ok" || r.outcome === "partial";
      var title = running ? "First sync is running" : ok ? "First sync finished" : "First sync did not finish";
      var detail = running ? "It is taking a while, so it continues in the background. Items appear as it progresses; Sources shows when it is done." : ok ? NM.esc(String(r.items_upserted || 0)) + " items pulled in" + (r.outcome === "partial" ? ". It hit its per-run limit and will continue in the background." : ".") : NM.esc(r.error || "Open Sources to see what went wrong.");
      host.innerHTML = head + '<div class="panel" style="padding:20px;margin-top:24px;max-width:760px"><div style="display:flex;gap:10px;align-items:center">' + NM.status(running ? "waiting" : ok ? "done" : "overdue") + "<b>" + title + '</b></div><p class="meta" style="margin:8px 0 16px">' + detail + '</p><a class="btn primary" href="/sources">Go to Sources</a></div>';
    }).catch(fail);
  }

  var load = { connect: loadConnect, welcome: loadWelcome, search: function () { return doSearch($("q").value); }, inbox: loadInbox, review: loadReview, agents: loadAgents }[kind];
  if (kind === "search") {
    $("search-form").addEventListener("submit", function (e) {
      e.preventDefault();
      history.replaceState(null, "", "/search?q=" + encodeURIComponent($("q").value));
      doSearch($("q").value);
    });
  }
  document.addEventListener("click", function (e) {
    var sug = e.target.closest("[data-suggest]");
    if (sug) { e.preventDefault(); $("q").value = sug.getAttribute("data-suggest"); history.replaceState(null, "", "/search?q=" + encodeURIComponent($("q").value)); doSearch($("q").value); return; }
    var sin = e.target.closest("[data-search-in]");
    if (sin && found) { searchIn = sin.getAttribute("data-search-in"); renderSearch(); return; }
    var imp = e.target.closest("[data-import]");
    if (imp && found) {
      var h = found.remote_hits[parseInt(imp.getAttribute("data-import"), 10)];
      imp.disabled = true;
      NM.api("/api/v1/queries/import-remote", { body: { source: h.source, external_id: h.external_id } }).then(function () { NM.toast("Imported: " + NM.plainTitle(h.title)); return doSearch($("q").value); }).catch(function (err) { imp.disabled = false; NM.toast(err.message); });
      return;
    }
    if (e.target.id === "mark-all-read") {
      var ids = pendingChanges.slice(), markBtn = e.target;
      markBtn.disabled = true;
      NM.eachLimited(ids, function (id) { return NM.api("/api/v1/inbox/changes/" + id + "/accept", { body: {} }); }).then(function (res) { NM.toast(NM.REVIEW.kept + " " + res.ok.length + (res.ok.length === 1 ? " change" : " changes") + (res.failed.length ? "; " + res.failed.length + " failed (" + res.failed[0].error.message + ")" : "")); return loadReview(); }).then(NM.refreshNav).catch(fail).then(function () { markBtn.disabled = false; });
      return;
    }
    var pick = e.target.closest("[data-pick]");
    if (pick) { chosen = pick.getAttribute("data-pick"); stage = "signin"; $("err").textContent = ""; loadConnect(); return; }
    if (e.target.closest("[data-back]")) { chosen = null; stage = "choose"; loadConnect(); return; }
    var go = e.target.closest("[data-run-sync]");
    if (go) {
      go.disabled = true; go.textContent = "Syncing…";
      NM.api("/api/v1/sources/sync-source", { body: { name: chosen } }).then(function (r) { synced = r; stage = "sync"; NM.refreshNav(); return loadConnect(); }).catch(function (err) { go.disabled = false; go.textContent = "Run first sync"; fail(err); });
      return;
    }
    var grp = e.target.closest("[data-keep-group],[data-undo-group]");
    if (grp) {
      var keepIt = grp.hasAttribute("data-keep-group");
      var ids2 = grp.getAttribute(keepIt ? "data-keep-group" : "data-undo-group").split(",");
      grp.disabled = true;
      NM.eachLimited(ids2, function (id) { return NM.api("/api/v1/inbox/changes/" + id + (keepIt ? "/accept" : "/revert"), { body: {} }); }).then(function (res) {
        NM.toast((keepIt ? NM.REVIEW.kept : NM.REVIEW.undone) + " " + res.ok.length + (res.ok.length === 1 ? " change" : " changes") + (res.failed.length ? "; " + res.failed.length + " failed (" + res.failed[0].error.message + ")" : ""));
        return loadReview();
      }).then(NM.refreshNav).catch(function (err) { grp.disabled = false; fail(err); });
      return;
    }
    var rv = e.target.closest("[data-accept],[data-revert]");
    if (rv) {
      var accept = rv.hasAttribute("data-accept");
      var cid = rv.getAttribute(accept ? "data-accept" : "data-revert");
      rv.disabled = true;
      NM.api("/api/v1/inbox/changes/" + cid + "/" + (accept ? "accept" : "revert"), { body: {} }).then(function () { NM.toast(accept ? NM.REVIEW.kept : NM.REVIEW.undone); return loadReview(); }).then(NM.refreshNav).catch(function (err) { rv.disabled = false; fail(err); });
      return;
    }
    var more = e.target.closest("[data-row-more]");
    if (more) { rowMore(more, more.getAttribute("data-row-more")); return; }
    var mvOpen = e.target.closest("[data-move-open]");
    if (mvOpen) {
      inboxFocus = mvOpen.getAttribute("data-move-open");
      NM.runPaletteAction("move");
      return;
    }
    var sch = e.target.closest("[data-schedule]");
    if (sch) {
      var sid = sch.getAttribute("data-schedule"), schTitle = rowTitle(sch);
      var anchor = sch.offsetParent ? sch : sch.closest(".row").querySelector(".row-more") || sch;
      NM.pickSnooze(anchor).then(function (c) {
        if (!c) return;
        NM.api("/api/v1/items/" + sid, { method: "PATCH", body: { due: c.until.toISOString() } }).then(function () {
          NM.toast("Scheduled for " + NM.snoozeLabel(c.until) + (schTitle ? ": " + schTitle : ""), function () { NM.api("/api/v1/items/" + sid, { method: "PATCH", body: { clear_due: true } }).then(function () { loadInbox(); NM.refreshNav(); }); });
          loadInbox(); NM.refreshNav();
        }).catch(function (err) { NM.reportError(err, function () { sch.click(); }); });
      });
      return;
    }
    var b = e.target.closest("[data-done]");
    if (!b) return;
    b.disabled = true;
    var doneTitle = rowTitle(b);
    NM.itemActions.run("done", [b.getAttribute("data-done")], b).then(function (res) {
      if (!res.ok.length) { b.disabled = false; fail(res.failed[0].error); return; }
      NM.itemActions.report(res, loadInbox, { title: doneTitle });
      loadInbox(); NM.refreshNav();
    });
  });
  document.addEventListener("keydown", function (e) {
    if ((kind !== "review" && kind !== "inbox") || e.metaKey || e.ctrlKey || e.altKey) return;
    var t = e.target;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
    var rows = Array.prototype.slice.call(host.querySelectorAll(".row"));
    var at = rows.indexOf(document.activeElement.closest ? document.activeElement.closest(".row") : null);
    var k = e.key.toLowerCase();
    if (k === "j" || k === "k") {
      if (!rows.length) return;
      e.preventDefault();
      var next = rows[Math.max(0, Math.min(rows.length - 1, at === -1 ? 0 : at + (k === "j" ? 1 : -1)))];
      next.focus();
      next.scrollIntoView({ block: "nearest" });
    } else if (kind === "inbox" && at !== -1 && (k === "m" || k === "h" || k === "x")) {
      var control = rows[at].querySelector(k === "m" ? "[data-move-open]" : k === "h" ? "[data-schedule]" : "[data-done]");
      if (control && !control.disabled) { e.preventDefault(); control.click(); }
    } else if (kind === "review" && (k === "a" || k === "r") && at !== -1) {
      var btn = rows[at].querySelector(k === "a" ? "[data-accept]" : "[data-revert]");
      if (btn && !btn.disabled) { e.preventDefault(); btn.click(); }
    } else if (k === "enter" && at !== -1 && t === rows[at]) {
      var link = rows[at].querySelector("a[href]");
      if (link) location.href = link.getAttribute("href");
    }
  });
  document.addEventListener("change", function (e) {
    if (e.target.id === "search-sort") { searchSort = e.target.value; renderSearch(); return; }
    var rule = e.target.getAttribute && e.target.getAttribute("data-rule");
    if (!rule) return;
    var box = e.target, want = box.checked;
    NM.api("/api/v1/agents/rules", { body: { rule: rule, enabled: want } }).then(function () { $("rules-err").textContent = ""; NM.toast(want ? "Rule on" : "Rule off"); }).catch(function (err) { box.checked = !want; $("rules-err").textContent = err.message; });
  });
  document.addEventListener("submit", function (e) {
    if (e.target.id !== "thread-form") return;
    e.preventDefault();
    var input = $("thread-text"), text = input.value.trim();
    if (!text) { $("thread-err").textContent = "Type a message first."; return; }
    $("thread-err").textContent = "";
    NM.api("/api/v1/agents/broadcast", { body: { body: text } }).then(function (r) {
      if (!r.sent_to.length) { $("thread-err").textContent = "No agent has registered yet, so nobody received it."; return; }
      input.value = "";
      return loadAgents();
    }).catch(function (err) { $("thread-err").textContent = err.message; });
  });
  document.addEventListener("submit", function (e) {
    if (e.target.id !== "connect-form") return;
    e.preventDefault();
    var values = {};
    Array.prototype.forEach.call(e.target.elements, function (el) { if (el.name && el.value) values[el.name] = el.value; });
    $("err").textContent = "";
    var goBtn = $("connect-go");
    goBtn.disabled = true; goBtn.textContent = "Testing…";
    NM.api("/api/v1/settings/sources/" + chosen, { body: { values: values } }).then(function (r) {
      checked = r; stage = "check"; NM.refreshNav(); return loadConnect();
    }).catch(function (err) { goBtn.disabled = false; goBtn.textContent = "Test connection"; fail(err); });
  });
  load();
  if (kind !== "search") {
    var refresh = NM.live(load, 60000);
    document.addEventListener("nm:changed", refresh);
  }
})();
