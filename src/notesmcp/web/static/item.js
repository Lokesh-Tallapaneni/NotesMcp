/* Item page: /api/v1/items/{id}/view plus PATCH/POST item APIs. Edits save in place and re-fetch the view. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var id = $("page").getAttribute("data-item");
  var v = null;

  var OPS = { add_item: "created this", update_item: "edited this", set_body: "rewrote the notes", mark_done: "completed this", mark_undone: "reopened this", archive_item: "archived this", snooze: "snoozed this", set_due: "changed the due date", set_project: "moved this", add_tags: "added tags", remove_tags: "removed tags", add_dependency: "added a dependency", restore_item: "restored this", unsnooze: "unsnoozed this", remove_dependency: "removed a dependency", add_comment: "commented", add_attachment: "attached a file" };
  /* "refused:mark_done:write" reads "tried to complete this (refused: needs write access)". */
  function opText(op) {
    var p = op.split(":");
    if (p[0] !== "refused") return OPS[op] || op.replace(/_/g, " ");
    return "tried to " + (NM.TRIED[p[1]] || "change") + " this (refused: needs " + (p[2] || "write") + " access)";
  }
  function who(c) { return NM.actorBadge(c); }
  function rel(n, pill, sub) {
    return '<div class="rel">' + NM.status(n.status || (n.done ? "done" : "open")) + '<div class="rel-body">' + (pill ? '<span class="pill">' + pill + "</span>" : "") + '<a class="link rel-title" title="' + NM.esc(NM.plainTitle(n.title)) + '" href="/item/' + encodeURIComponent(n.id) + '">' + NM.title(n.title) + "</a>" + (sub ? '<div class="meta">' + sub + "</div>" : "") + "</div></div>";
  }
  function group(idBase, nodes) { $("sg-" + idBase).hidden = !nodes.length; }
  /* A side list shows its first eight rows; the rest wait behind "Show all n" so the rail stays short. */
  var RAIL_MAX = 8, railOpen = {}, railRows = {};
  function capped(hostId, rows) {
    var host = $(hostId);
    railRows[hostId] = rows;
    if (rows.length <= RAIL_MAX || railOpen[hostId]) { host.innerHTML = rows.join(""); return; }
    host.innerHTML = rows.slice(0, RAIL_MAX).join("") + '<button type="button" class="link meta" data-rail-more="' + hostId + '">Show all ' + rows.length + "</button>";
  }

  var SRC_TITLE = { azure: "Azure DevOps", github: "GitHub", todoist: "Todoist", notion: "Notion", dropbox: "Dropbox", s3: "Amazon S3", gdrive: "Google Drive" };
  var SRC_WHY = { failing: "sync is failing", stale: "has not synced recently", setup: "is not connected" };
  function noAccess(view) {
    var box = $("no-access"), on = !!view.placeholder;
    box.hidden = !on;
    document.querySelectorAll("#edit-body, #meta, #body-view, .titlebar .title-in, #tag-form").forEach(function (el) { el.hidden = on; });
    if (!on) return;
    var name = SRC_TITLE[view.source] || view.source;
    var rels = view.relationships || {}, linked = (rels.children || []).length + (rels.waits_on || []).length + (rels.holds_up || []).length;
    box.innerHTML = '<h2 class="h2" id="na-h">' + NM.title(view.item.title) + ' <span class="meta">not synced</span></h2><p style="margin:8px 0 12px">This item belongs to something you do not sync from ' + NM.esc(name) + ', or you do not have access to it. ' + (linked ? "You can see the " + linked + " linked item" + (linked === 1 ? "" : "s") + " below." : "Nothing linked to it is visible here.") + "</p>" +
      '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">' + (NM.safeUrl(view.external_url) ? '<a class="btn" href="' + NM.esc(NM.safeUrl(view.external_url)) + '" target="_blank" rel="noopener noreferrer">Open in ' + NM.esc(name) + '</a>' : "") + '<button type="button" class="btn quiet" data-copy-request>Copy access request</button></div>';
    box.setAttribute("data-request", "Please give me access to " + view.item.title + " (" + name + (view.external_id ? " " + view.external_id : "") + ").");
  }
  function remoteFiles(view) {
    var box = $("remote-att"), files = view.remote_attachments || [];
    box.hidden = !files.length;
    if (!files.length) { box.innerHTML = ""; return; }
    var kb = function (n) { return n == null ? "" : n < 1024 * 1024 ? Math.max(1, Math.round(n / 1024)) + " KB" : (n / 1048576).toFixed(1) + " MB"; };
    box.innerHTML = '<h3 class="meta" style="margin:16px 0 6px">From ' + NM.esc(SRC_TITLE[view.source] || view.source) + " · " + files.length + (files.length === 1 ? " file" : " files") + "</h3>" + files.map(function (f) {
      return '<div class="row" style="padding:8px 0"><div class="grow"><a class="title" href="' + NM.esc(f.href) + '" target="_blank" rel="noopener noreferrer">' + NM.esc(f.name) + '</a><div class="meta">' + NM.esc(kb(f.size)) + (f.size == null ? "" : " · ") + "from " + NM.esc(SRC_TITLE[f.from] || f.from) + "</div></div></div>";
    }).join("") + '<p class="meta">Files open through NotesMCP so your ' + NM.esc(SRC_TITLE[view.source] || view.source) + " sign-in never reaches the browser.</p>";
  }
  var sourceState = null;
  /* An item from a source that is not connected cannot be changed: say so on the control instead of failing on click. */
  function applySourceState() {
    var off = sourceState === "setup" && v && v.source !== "local";
    var why = "Connect " + (SRC_TITLE[v && v.source] || (v && v.source)) + " to change this.";
    document.querySelectorAll("#actions [data-do], #cm-send").forEach(function (el) {
      if (off) { if (!el.disabled) { el.disabled = true; el.setAttribute("data-source-off", ""); el.title = why; } }
      else if (el.hasAttribute("data-source-off")) { el.disabled = false; el.removeAttribute("data-source-off"); el.removeAttribute("title"); }
    });
  }
  function syncNote(view) {
    var box = $("sync-note");
    if (view.source === "local") { box.hidden = true; return; }
    NM.api("/api/v1/nav/counts").then(function (d) {
      var s = d.sources.filter(function (x) { return x.name === view.source; })[0];
      sourceState = s ? s.state : null;
      applySourceState();
      if (!s || !SRC_WHY[s.state]) { box.hidden = true; return; }
      var name = SRC_TITLE[s.name] || s.name;
      var age = s.age_secs == null ? "never synced" : "last synced " + NM.ago(new Date(Date.now() - s.age_secs * 1000).toISOString());
      box.hidden = false;
      box.innerHTML = "<span><b>" + NM.esc(name) + " " + SRC_WHY[s.state] + ".</b> You are seeing data that was " + NM.esc(age) + ". Changes to synced items are made at " + NM.esc(name) + ".</span>" + '<a class="btn" href="/settings/connect">' + (s.state === "setup" ? "Connect " : "Reconnect ") + NM.esc(name) + "</a>";
    }).catch(function () { box.hidden = true; });
  }

  function shown() {
    var wait = $("page-loading");
    if (wait) wait.remove();
    $("page").hidden = false;
  }
  function render() {
    var it = v.item, r = v.relationships, local = v.source === "local";
    document.title = NM.plainTitle(it.title) + " · NotesMCP";
    NM.recentItems(window.localStorage).add(it);
    $("title").value = it.title; $("title").disabled = !local; fitTitle();
    $("title-h").textContent = it.title;
    syncNote(v);
    remoteFiles(v);
    noAccess(v);
    var an = $("archived-note");
    an.hidden = !it.archived;
    an.innerHTML = it.archived ? '<span><b>Archived.</b> Hidden from views and search; this page is read only until you restore it.</span><button type="button" class="btn" data-do="restore">Restore</button>' : "";
    $("title-st").innerHTML = it.is_task ? NM.status(v.status) : "";
    // A note belongs under Notes in the sidebar, not Tasks.
    var tasksLink = document.querySelector('.nav-link[href="/tasks"]'), notesLink = document.querySelector('.nav-link[href="/notes"]');
    if (tasksLink && notesLink) {
      if (it.is_task) { notesLink.removeAttribute("aria-current"); tasksLink.setAttribute("aria-current", "page"); }
      else { tasksLink.removeAttribute("aria-current"); notesLink.setAttribute("aria-current", "page"); }
    }
    // The project is a link back to its page, like the ancestors after it.
    var project = v.project_name ? (it.project_id ? '<a class="link" href="/projects/' + encodeURIComponent(it.project_id) + '">' + NM.esc(v.project_name) + "</a>" : NM.esc(v.project_name)) : "";
    $("crumbs").innerHTML = (project ? project + " › " : "") + r.ancestors.map(function (a) { return '<a class="link" href="/item/' + encodeURIComponent(a.id) + '">' + NM.title(a.title) + "</a> › "; }).join("") + "<b>" + NM.title(it.title) + "</b>";
    var statusText = { overdue: v.days_overdue + " days overdue", waiting: "Waiting on " + r.waits_on.length, done: "Done", open: "Open" }[v.status];
    $("meta").innerHTML = (it.is_task ? "<div><dt>Status</dt><dd>" + NM.status(v.status) + " " + NM.esc(statusText) + "</dd></div>" : "") +
      (it.is_task ? "<div><dt>Due</dt><dd>" + (local ? '<button type="button" class="btn" id="due-btn" aria-haspopup="dialog">' + (it.due_at ? NM.esc(NM.day(it.due_at)) : "Set date") + "</button>" : NM.esc(it.due_at ? NM.day(it.due_at) : "—")) + "</dd></div>" : "") +
      "<div><dt>Type</dt><dd>" + (it.is_task ? "Task" : "Note" + (local && !it.archived ? ' <button type="button" class="btn" data-do="mktask" style="height:28px">Make it a task</button>' : "")) + "</dd></div>" +
      (it.is_task && !it.done ? '<div><dt><label for="plan-sel">Plan for</label></dt><dd>' + (it.archived ? "—" : '<select class="field" id="plan-sel" style="width:auto">' + NM.PLANS.map(function (p) { return '<option value="' + p[0] + '"' + (planChoice() === p[0] ? " selected" : "") + ">" + p[1] + "</option>"; }).join("") + (planChoice() === "later" ? '<option value="later" selected>' + NM.esc(NM.day(v.plan.day)) + "</option>" : "") + "</select>") + "</dd></div>" : "") +
      (it.is_task && (v.source === "local" || v.source === "todoist") ? '<div><dt><label for="repeat-sel">Repeat</label></dt><dd>' + (it.archived ? NM.esc(v.repeat ? v.repeat.label : "—") : '<select class="field" id="repeat-sel" style="width:auto"><option value="none">Does not repeat</option>' + NM.REPEATS.map(function (r) { return '<option value="' + r[0] + '"' + (v.repeat && v.repeat.rule === r[0] ? " selected" : "") + ">" + r[1] + "</option>"; }).join("") + (v.repeat && !NM.REPEATS.some(function (r) { return r[0] === v.repeat.rule; }) ? '<option value="' + NM.esc(v.repeat.rule || "__keep") + '" selected>' + NM.esc(v.repeat.label) + "</option>" : "") + "</select>" + (v.repeat && v.repeat.managed_by ? ' <span class="meta">(Todoist repeats it)</span>' : "")) + "</dd></div>" : "") +
      (it.is_task ? "<div><dt><label for=\"prio-sel\">Priority</label></dt><dd>" + (it.archived ? NM.esc(v.priority || "—") : '<select class="field" id="prio-sel" style="width:auto"><option value="none">None</option>' + NM.PRIORITIES.map(function (p) { return '<option value="' + p[0] + '"' + (v.priority === p[0] ? " selected" : "") + ">" + p[1] + "</option>"; }).join("") + "</select>") + "</dd></div>" : "") +
      // Local items take any name (suggestions are names used lately); a synced item shows its source's.
      (it.is_task && local && !it.archived ? '<div><dt><label for="assignee-in">Assignee</label></dt><dd><input class="field" id="assignee-in" list="assignee-list" maxlength="100" autocomplete="off" placeholder="Nobody" value="' + NM.esc(it.assignee || "") + '" style="width:min(220px,100%)"><datalist id="assignee-list"></datalist></dd></div>'
        : it.assignee ? "<div><dt>Assignee</dt><dd>" + NM.esc(it.assignee) + "</dd></div>" : "") +
      // Project is set here, in the open; Source only shows when there is more than one.
      (local || v.project_name ? "<div><dt>Project</dt><dd>" + (project || '<span class="meta">None</span>') + (local && !it.archived ? ' <button type="button" class="btn quiet" data-pal="move" style="height:28px">' + (v.project_name ? "Change" : "Set") + "</button>" : "") + "</dd></div>" : "") +
      (NM.srcTag(v.source, v.external_id) ? "<div><dt>Source</dt><dd>" + NM.srcTag(v.source, v.external_id) + "</dd></div>" : "");
    $("saved").textContent = v.last_changed ? "Last changed by " + ({ person: "you", system: "NotesMCP" }[v.last_changed.actor_kind] || v.last_changed.actor) + " " + NM.ago(v.last_changed.at) : "";
    $("body-view").innerHTML = v.rendered_body || '<p class="muted">No notes yet.</p>';
    $("edit-body").hidden = !local;

    var acts = "";
    var ext = NM.safeUrl(v.external_url);
    if (ext) acts += '<a class="btn quiet" href="' + NM.esc(ext) + '" target="_blank" rel="noopener noreferrer">Open in ' + NM.esc(SRC_TITLE[v.source] || v.source) + " ↗</a>";
    if (it.is_task && !it.done) acts += '<button class="btn" data-do="done">Complete</button>';
    if (it.done) acts += '<button class="btn" data-do="undone">Reopen</button>';
    if (it.is_task) acts += '<button class="btn quiet" data-do="snooze">Snooze</button>';
    acts += it.archived ? '<button class="btn quiet" data-do="restore">Restore</button>' : '<button class="btn quiet" data-do="archive">Archive</button>';
    $("actions").innerHTML = acts;
    applySourceState();

    $("tags").innerHTML = v.tag_names.map(function (t) { return '<span class="pill">#' + NM.esc(t) + (local ? '<button data-rmtag="' + NM.esc(t) + '" aria-label="Remove ' + NM.esc(t) + '">×</button>' : "") + "</span>"; }).join("") || '<span class="meta">No tags</span>';
    $("tag-form").hidden = !local;

    group("parent", r.ancestors); $("parent").innerHTML = r.ancestors.length ? rel(r.ancestors[r.ancestors.length - 1]) : "";
    group("children", r.children); $("child-prog").textContent = r.progress_done + " of " + r.progress_total + " done";
    capped("children", r.children.map(function (n) { return rel(n); }));
    group("waits", r.waits_on);
    var overdue = r.root_blockers.filter(function (n) { return n.status === "overdue"; }).length;
    $("waits-od").innerHTML = overdue ? '<span class="due-over">' + overdue + " overdue</span>" : "";
    $("waits").innerHTML = r.waits_on.map(function (n) { return rel(n, "depends on"); }).join("");
    group("holds", r.holds_up); capped("holds", r.holds_up.map(function (n) { return rel(n, "blocks"); }));
    $("sg-place").hidden = !local || it.archived;
    $("place-blocker").hidden = !it.is_task;
    $("place-parent").textContent = r.ancestors.length ? "Change parent" : "Put under another item";
    var out = v.links.outgoing || [], inc = v.links.incoming || [];
    group("in", inc); group("out", out);
    $("sg-ment").hidden = !(v.mentioned_in && v.mentioned_in.length);
    capped("mentioned", (v.mentioned_in || []).map(function (m) {
      return '<div class="rel"><div><a class="link" href="/item/' + encodeURIComponent(m.id) + '">' + NM.title(m.title) + '</a></div><button type="button" class="btn quiet" data-link-mention="' + NM.esc(m.id) + '">Link</button></div>';
    }));
    $("author-chip").innerHTML = NM.authorChip(v.created_by);
    capped("linked-in", inc.map(function (l) { return '<div class="rel"><div><a class="link" href="/item/' + encodeURIComponent(l.item_id) + '">' + NM.title(l.item_title, l.item_id) + "</a></div>" + (l.link_type ? '<span class="pill">' + NM.esc(l.link_type) + "</span>" : "") + "</div>"; }));
    capped("linked-out", out.map(function (l) { return '<div class="rel"><div><a class="link" href="/item/' + encodeURIComponent(l.item_id) + '">' + NM.title(l.item_title, l.item_id) + "</a></div>" + (l.link_type ? '<span class="pill">' + NM.esc(l.link_type) + "</span>" : "") + "</div>"; }));

    $("why").hidden = !r.waits_on.length;
    $("why-list").innerHTML = r.waits_on.map(function (n) { return rel(n, "", n.status === "overdue" ? '<span class="due-over">overdue</span>' : ""); }).join("");
  }

  function loadComments() {
    if (v.source === "local") { $("comments").hidden = true; return; }
    NM.api("/api/v1/items/" + id + "/comments").then(function (c) {
      $("comments").hidden = false;
      $("cm-note").textContent = "Posts to " + (SRC_TITLE[v.source] || v.source) + " as you";
      $("cm-src").textContent = "synced with " + v.source; $("cm-list").innerHTML = c.comments.length ? c.comments.map(function (m) {
        return '<div class="row" style="align-items:flex-start;padding:10px 0"><span class="who" aria-hidden="true">' + NM.esc(m.author.slice(0, 2).toUpperCase()) + '</span><div class="grow"><div class="meta"><b>' + NM.esc(m.author) + "</b> · " + NM.esc(NM.ago(m.created_at)) + '</div><div style="white-space:pre-wrap">' + NM.esc(m.body) + "</div></div></div>";
      }).join("") : '<p class="muted">No comments yet.</p>';
    }).catch(function (e) {
      $("comments").hidden = false;
      var unconnected = e.code === "source_not_configured";
      $("cm-form").hidden = unconnected;
      $("cm-list").innerHTML = '<p class="muted">' + (unconnected ? NM.esc(e.message) + ' <a class="link" href="/settings/connect">Connect</a>' : "Could not load comments: " + NM.esc(e.message)) + "</p>";
    });
  }

  document.addEventListener("submit", function (e) {
    if (e.target.id !== "cm-form") return;
    e.preventDefault();
    var box = $("cm-text"), text = box.value.trim();
    if (!text) { $("cm-err").textContent = "Write a comment first."; return; }
    $("cm-err").textContent = "";
    $("cm-send").disabled = true;
    NM.api("/api/v1/items/" + id + "/comments", { body: { body: text } }).then(function () { box.value = ""; loadComments(); }).catch(function (err) { $("cm-err").textContent = err.message; }).then(function () { $("cm-send").disabled = false; });
  });

  function load() {
    return NM.api("/api/v1/items/" + id + "/view").then(function (d) { v = d; $("err").textContent = ""; shown(); render(); restoreDraft(); loadComments(); NM.api("/api/v1/items/" + id + "/history?limit=20").then(function (h) { changes = h.changes; paintHistory(); }).catch(function () {}); }).catch(function (e) {
      if (e.status !== 404) { shown(); $("err").textContent = "Could not load: " + e.message; return; }
      var wait = $("page-loading");
      if (wait) wait.remove();
      $("page").hidden = true;
      if (!$("gone")) $("page").insertAdjacentHTML("afterend", '<div class="empty" id="gone" role="alert"><b style="display:block;font-size:16px;color:var(--ink)">This item no longer exists</b><p style="margin:8px 0 12px">It may have been deleted for good, or removed at its source.</p><a class="btn primary" href="/tasks">Back to Tasks</a> <a class="btn" href="/notes">Notes</a></div>');
    });
  }

  var changes = [], histFilter = "all";
  function paintHistory() {
    // Filed by the key's kind (is_agent), not by its label: a person key such as a phone is "people".
    var kindOf = function (c) { return NM.actorName(c) === "NotesMCP" ? "syncs" : c.is_agent ? "agents" : "people"; };
    var shown = changes.filter(function (c) { return histFilter === "all" || kindOf(c) === histFilter; });
    $("hist").innerHTML = shown.length ? shown.map(function (c) { return '<div class="hist">' + who(c) + "<div><b>" + NM.esc(NM.actorName(c)) + "</b> " + NM.esc(opText(c.op)) + '<div class="meta">' + NM.esc(NM.ago(c.at)) + "</div></div></div>"; }).join("") : '<p class="muted">' + (changes.length ? "Nothing from " + histFilter + "." : "No changes recorded.") + "</p>";
  }
  function snoozeItem(until) {
    NM.itemActions.snooze([{ id: id, snoozed_until: v.item.snoozed_until }], until).then(function (res) {
      NM.itemActions.reportSnooze(res, until, load, false, function () { snoozeItem(until); }, v.item.title);
      load(); NM.refreshNav();
    });
  }
  document.addEventListener("click", function (e) {
    var pal = e.target.closest("[data-pal]");
    if (pal && NM.runPaletteAction) { NM.runPaletteAction(pal.getAttribute("data-pal")); return; }
    var more = e.target.closest("[data-rail-more]");
    if (more) { var hostId = more.getAttribute("data-rail-more"); railOpen[hostId] = true; capped(hostId, railRows[hostId]); return; }
    var t = e.target.closest("[data-hist]");
    if (!t) return;
    histFilter = t.getAttribute("data-hist");
    document.querySelectorAll("[data-hist]").forEach(function (b) { b.setAttribute("aria-selected", String(b === t)); });
    paintHistory();
  });

  function save(body, ok, base) {
    $("err").textContent = "";
    body.expected_updated_at = base || v.item.updated_at;
    return NM.api("/api/v1/items/" + id, { method: "PATCH", body: body }).then(function () { return load(); }).then(function () { if (ok) NM.savedNote($("saved"), ok); }).then(NM.refreshNav).catch(function (e) {
      if (e.status === 409 && body.body !== undefined) return conflict();
      $("err").textContent = e.status === 409 ? "Someone changed this item while you were editing. Reload to see their version." : e.message;
    });
  }

  /* The title wraps instead of clipping: the box grows with its text. */
  function fitTitle() {
    var el = $("title");
    el.style.height = "auto";
    el.style.height = el.scrollHeight + 2 + "px";
  }
  $("title").addEventListener("input", fitTitle);
  $("title").addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); e.target.blur(); } });
  window.addEventListener("resize", fitTitle);
  $("title").addEventListener("change", function () {
    var t = this.value.trim();
    if (!t) { $("err").textContent = "Title cannot be empty."; this.value = v.item.title; return; }
    if (t !== v.item.title) save({ title: t }, "Title saved");
  });
  /* The body editor keeps a draft in this tab (shared with the Notes page) until it is saved or cancelled. */
  var bodyBase = null;
  function editBody(draft) {
    bodyBase = draft ? draft.base : v.item.updated_at;
    $("body-text").value = draft ? draft.body : v.item.body;
    $("body-view").hidden = true; $("body-edit").hidden = false; $("edit-body").hidden = true;
    if (draft) $("saved").textContent = "Restored your unsaved draft from this tab.";
    if (draft && draft.base !== v.item.updated_at && draft.body !== v.item.body) showConflict();
    $("body-text").focus();
  }
  /* A conflict never costs the typed text. It stays in the box, the saved version is shown to compare or
   * copy from, and nothing is saved on its own until Save is pressed: that Save replaces the saved version. */
  var conflicted = false;
  function showConflict() {
    conflicted = true;
    bodyBase = v.item.updated_at;
    $("conflict-theirs").textContent = v.item.body;
    $("conflict").hidden = false;
    $("saved").textContent = "";
    $("err").textContent = "Someone changed this note while you were editing. Your text is still in the box, and their saved version is below. Save replaces it with yours; Cancel keeps theirs.";
  }
  function conflict() { return load().then(showConflict); }
  var draftChecked = false;
  function restoreDraft() {
    if (draftChecked) return;
    draftChecked = true;
    var draft = NM.draft.get(id);
    if (draft && v.source === "local" && !v.item.archived) editBody(draft);
  }
  function closeBody() { conflicted = false; $("conflict").hidden = true; $("body-edit").hidden = true; $("body-view").hidden = false; $("edit-body").hidden = false; }
  NM.unsaved = function () { return !!v && !$("body-edit").hidden && $("body-text").value !== v.item.body; };
  // The same insert toolbar and [[ picker as the Notes page.
  $("body-tools").innerHTML = NM.bodyEditor.toolsHtml("body-text");
  NM.bodyEditor.attach($("body-text"), { onCreated: function () { NM.refreshNav(); } });
  /* Autosave: the body saves itself one second after you stop typing and when the box loses focus. */
  var AUTOSAVE_MS = 1000, autoTimer = null, autoInflight = Promise.resolve();
  function autosave() {
    clearTimeout(autoTimer);
    autoInflight = autoInflight.then(function () {
      if (!NM.unsaved() || conflicted) return null;
      var text = $("body-text").value;
      $("saved").textContent = "Saving…";
      return NM.api("/api/v1/items/" + id, { method: "PATCH", body: { body: text, expected_updated_at: bodyBase } }).then(function (r) {
        var fresh = (r.item && r.item.updated_at) || r.updated_at;
        v.item.body = text; v.item.updated_at = fresh; bodyBase = fresh;
        if ($("body-text").value === text) NM.draft.clear(id);
        $("err").textContent = "";
        NM.savedNote($("saved"), "Saved");
      }).catch(function (e) {
        $("saved").textContent = "";
        if (e.status === 409) return conflict();
        $("err").textContent = NM.errorText ? NM.errorText(e) : e.message;
      });
    });
    return autoInflight;
  }
  $("body-text").addEventListener("input", function () {
    if (NM.unsaved()) NM.draft.set(id, { title: v.item.title, body: this.value, base: bodyBase });
    else NM.draft.clear(id);
    clearTimeout(autoTimer);
    autoTimer = setTimeout(autosave, AUTOSAVE_MS);
  });
  $("body-text").addEventListener("blur", function () { if (NM.unsaved()) autosave(); });
  $("edit-body").addEventListener("click", function () { editBody(null); });
  $("cancel-body").addEventListener("click", function () { NM.draft.clear(id); closeBody(); });
  $("save-body").addEventListener("click", function () {
    clearTimeout(autoTimer);
    var alreadyShown = conflicted;
    autoInflight.then(function () {
      // The autosave this very click triggered (by blurring the box) may have just found a conflict:
      // show it first, so a click the person has not seen the result of never replaces their version.
      if (conflicted && !alreadyShown) return null;
      return save({ body: $("body-text").value }, "Saved", bodyBase).then(function () {
        if ($("err").textContent) return;
        NM.draft.clear(id);
        closeBody();
      });
    });
  });
  $("tag-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var t = this.elements.tag.value.trim().replace(/^#/, "");
    if (!t) return;
    this.reset();
    save({ add_tags: [t] });
  });
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-copy-request]")) {
      var text = $("no-access").getAttribute("data-request");
      NM.copyText(text, "Access request copied");
      return;
    }
    var btn = e.target.closest("#due-btn");
    if (!btn) return;
    NM.pickDate(btn, { value: v.item.due_at ? v.item.due_at.slice(0, 10) : "", writesTo: v.source === "local" ? "" : v.source }).then(function (c) {
      if (!c) return;
      save(c.clear ? { clear_due: true } : { due: new Date(c.date + "T12:00:00Z").toISOString() }, c.clear ? "Due date cleared" : "Due date saved");
    });
  });
  function planChoice() {
    if (!v.plan) return "none";
    var today = new Date(), iso = today.getFullYear() + "-" + String(today.getMonth() + 1).padStart(2, "0") + "-" + String(today.getDate()).padStart(2, "0");
    if (v.plan.day <= iso) return v.plan.evening && v.plan.day === iso ? "evening" : "today";
    var t = new Date(today.getTime() + 86400000), tomorrow = t.getFullYear() + "-" + String(t.getMonth() + 1).padStart(2, "0") + "-" + String(t.getDate()).padStart(2, "0");
    return v.plan.day === tomorrow ? "tomorrow" : "later";
  }
  document.addEventListener("change", function (e) {
    if (e.target.id !== "plan-sel") return;
    var choice = e.target.value, selectEl = e.target, previous = planChoice();
    function put(next, undoable) {
      var body = next === "evening" ? { day: "today", evening: true } : { day: next };
      return NM.api("/api/v1/items/" + v.item.id + "/plan", { body: body }).then(function (r) {
        v.plan = r.plan;
        selectEl.value = planChoice();
        NM.toast(r.plan ? "Planned for " + (next === "evening" ? "this evening" : next === "later" ? NM.day(r.plan.day) : next) : "Plan removed", undoable ? function () { put(previous === "later" ? "none" : previous, false).catch(function (err) { NM.toast(err.message); }); } : null);
      });
    }
    put(choice, true).catch(function (err) { NM.reportError(err, function () { put(choice, true); }); selectEl.value = planChoice(); });
  });
  document.addEventListener("change", function (e) {
    if (e.target.id !== "repeat-sel") return;
    var rule = e.target.value, selectEl = e.target, previous = v.repeat ? v.repeat.rule || "__keep" : "none";
    if (rule === "__keep") return;
    function put(next, undoable) {
      return NM.api("/api/v1/items/" + v.item.id + "/repeat", { body: { rule: next } }).then(function (r) {
        v.repeat = r.repeat;
        selectEl.value = r.repeat ? r.repeat.rule : "none";
        NM.toast(r.repeat ? r.repeat.label + (r.repeat.managed_by ? ": Todoist moves the date when you finish it" : ": finishing it creates the next one") : "Stopped repeating", undoable && previous !== "__keep" ? function () { put(previous, false).catch(function (err) { NM.toast(err.message); }); } : null);
      });
    }
    put(rule, true).catch(function (err) { NM.reportError(err, function () { put(rule, true); }); selectEl.value = v.repeat ? v.repeat.rule : "none"; });
  });
  document.addEventListener("focusin", function (e) {
    if (e.target.id !== "assignee-in" || e.target.getAttribute("data-filled")) return;
    e.target.setAttribute("data-filled", "1");
    NM.api("/api/v1/queries/assignees").then(function (r) {
      var list = document.getElementById("assignee-list");
      if (list) list.innerHTML = r.assignees.map(function (n) { return '<option value="' + NM.esc(n) + '">'; }).join("");
    }).catch(function () { /* suggestions are a convenience */ });
  });
  document.addEventListener("change", function (e) {
    if (e.target.id !== "assignee-in") return;
    var input = e.target, previous = v.item.assignee || null;
    function put(next, undoable) {
      return NM.api("/api/v1/items/" + v.item.id + "/assignee", { body: { assignee: next } }).then(function (r) {
        v.item.assignee = r.assignee;
        input.value = r.assignee || "";
        NM.toast(r.assignee ? "Assigned to " + r.assignee + ": " + NM.plainTitle(v.item.title) : "Unassigned: " + NM.plainTitle(v.item.title), undoable ? function () { put(previous, false).catch(function (err) { NM.toast(err.message); }); } : null);
      });
    }
    put(input.value.trim() || null, true).catch(function (err) { NM.reportError(err, function () { put(input.value.trim() || null, true); }); input.value = previous || ""; });
  });
  document.addEventListener("change", function (e) {
    if (e.target.id !== "prio-sel") return;
    var level = e.target.value, selectEl = e.target, previous = v.priority || "none";
    function put(next, undoable) {
      return NM.api("/api/v1/items/" + v.item.id + "/priority", { body: { level: next } }).then(function (r) {
        v.priority = r.priority;
        selectEl.value = r.priority || "none";
        NM.toast(r.priority ? "Priority " + r.priority : "Priority cleared", undoable ? function () { put(previous, false).catch(function (err) { NM.toast(err.message); }); } : null);
      });
    }
    put(level, true).catch(function (err) { NM.reportError(err, function () { put(level, true); }); selectEl.value = v.priority || "none"; });
  });
  document.addEventListener("click", function (e) {
    var rm = e.target.closest("[data-rmtag]");
    if (rm) { save({ remove_tags: [rm.getAttribute("data-rmtag")] }); return; }
    var a = e.target.closest("[data-do]");
    if (a) {
      var kind = a.getAttribute("data-do");
      if (kind === "mktask") { save({ is_task: true }, "Now a task"); return; }
      if (kind === "snooze") {
        NM.pickSnooze(a).then(function (c) {
          if (!c) return;
          snoozeItem(c.until);
        });
        return;
      }
      if (NM.itemActions.KINDS[kind]) {
        NM.itemActions.run(kind, [id], a).then(function (res) {
          NM.itemActions.report(res, load, { title: v.item.title, retry: function () { a.click(); } });
          load(); NM.refreshNav();
        });
      }
      return;
    }
    var lm = e.target.closest("[data-link-mention]");
    if (lm) {
      lm.disabled = true;
      var srcId = lm.getAttribute("data-link-mention"), name = v.item.title;
      NM.api("/api/v1/items/" + srcId).then(function (src) {
        var at = src.item.body.toLowerCase().indexOf(name.toLowerCase());
        if (at < 0) throw new Error("That note no longer mentions this title.");
        var linked = src.item.body.slice(0, at) + "[[" + src.item.body.slice(at, at + name.length) + "]]" + src.item.body.slice(at + name.length);
        return NM.api("/api/v1/items/" + srcId, { method: "PATCH", body: { body: linked, expected_updated_at: src.item.updated_at } });
      }).then(function () { NM.toast("Linked"); return load(); }).catch(function (err) { lm.disabled = false; NM.reportError(err, function () { lm.click(); }); });
      return;
    }
    var mk = e.target.closest("[data-create-title]");
    if (mk) {
      e.preventDefault();
      NM.api("/api/v1/items", { body: { title: mk.getAttribute("data-create-title"), is_task: false } }).then(function (n) { location.href = "/item/" + n.id; }).catch(function (err) { $("err").textContent = err.message; });
      return;
    }
    var cb = e.target.closest(".body input[type=checkbox]");
    if (cb) {
      var line = parseInt(cb.getAttribute("data-task-line"), 10);
      if (isNaN(line)) line = -1;
      if (line >= 0) {
        e.preventDefault();
        // The line number is only right for the version shown: a changed note refuses the tick.
        NM.api("/api/v1/items/" + id + "/body/task", { body: { line: line, checked: !cb.checked, expected_updated_at: v.item.updated_at } }).then(load).catch(function (err) {
          if (err.status !== 409) { $("err").textContent = err.message; return; }
          load().then(function () { $("err").textContent = "This note changed since you opened it, so nothing was ticked. It now shows the latest version; tick again if you still want to."; });
        });
      }
    }
  });
  load();
  var refresh = NM.live(function () { if ($("body-edit").hidden && document.activeElement !== $("title")) load(); }, 60000);
  document.addEventListener("nm:changed", refresh);
})();
