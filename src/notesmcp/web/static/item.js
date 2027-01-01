/* Item page: the item view route plus PATCH/POST item APIs. Edits save in place and re-fetch the view. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var id = $("page").getAttribute("data-item");
  var v = null;
  NM.listPager($("list-pager"), id, function (next) { return "/item/" + encodeURIComponent(next); });

  var OPS = { add_item: "created this", update_item: "edited this", set_body: "rewrote the notes", mark_done: "completed this", mark_undone: "reopened this", archive_item: "archived this", snooze: "snoozed this", set_due: "changed the due date", set_project: "moved this", add_tags: "added tags", remove_tags: "removed tags", add_dependency: "added a dependency", set_parent: "changed the parent", restore_item: "restored this", unsnooze: "unsnoozed this", remove_dependency: "removed a dependency", add_comment: "commented", add_attachment: "attached a file", sync: "changed this", sync_create: "created this", sync_update: "changed this", sync_complete: "completed this", sync_reopen: "reopened this", sync_delete: "deleted this" };
  /* "refused:mark_done:write" reads "tried to complete this (refused: needs write access)". */
  function opText(op) {
    var p = op.split(":");
    if (p[0] !== "refused") return OPS[op] || op.replace(/_/g, " ");
    return "tried to " + (NM.TRIED[p[1]] || "change") + " this (refused: needs " + (p[2] || "write") + " access)";
  }
  function who(c) { return NM.actorBadge(c); }
  /* A side-list row's text: the title clamped to two lines with the whole of it on hover, then an optional line under it. */
  function relBody(id, title, sub, fallback) {
    return '<div class="rel-body"><a class="link rel-title" title="' + NM.esc(NM.plainTitle(title) || fallback || "") + '" href="/item/' + encodeURIComponent(id) + '"><span>' + NM.title(title, fallback) + "</span></a>" + (sub ? '<div class="meta">' + sub + "</div>" : "") + "</div>";
  }
  function rel(n, sub) {
    return '<div class="rel" data-key="' + NM.esc(n.id) + '">' + NM.status(n.status || (n.done ? "done" : "open")) + relBody(n.id, n.title, sub) + "</div>";
  }
  /* A link to an item that is gone has no kind, so it draws no mark. Most links are plain references, so
     only another kind ("duplicates", "implements") is named, as quiet text under the title. */
  function linkRel(l) {
    var mark = l.item_is_task == null ? "" : NM.itemIcon({ is_task: l.item_is_task, done: l.item_done });
    var kind = l.link_type && l.link_type !== "references" ? NM.esc(l.link_type.replace(/_/g, " ")) : "";
    return '<div class="rel" data-key="' + NM.esc(l.item_id + ":" + (l.link_type || "")) + '">' + mark + relBody(l.item_id, l.item_title, kind, l.item_id) + "</div>";
  }
  function group(idBase, nodes) { $("sg-" + idBase).hidden = !nodes.length; }
  /* A side list shows its first eight rows; the rest wait behind "Show all n" so the rail stays short. */
  var RAIL_MAX = 8, railOpen = {}, railRows = {};
  function capped(hostId, rows) {
    var host = $(hostId);
    railRows[hostId] = rows;
    // Rows are matched by key, so an added or removed link fades instead of the rail redrawing.
    if (rows.length <= RAIL_MAX || railOpen[hostId]) { NM.reconcile(host, rows.join("")); return; }
    NM.reconcile(host, rows.slice(0, RAIL_MAX).join("") + '<button type="button" class="link meta" data-rail-more="' + hostId + '">Show all ' + rows.length + "</button>");
  }

  function noAccess(view) {
    var box = $("no-access"), on = !!view.placeholder;
    box.hidden = !on;
    document.querySelectorAll("#meta, #body-view, .titlebar .title-in, #tag-form").forEach(function (el) { el.hidden = on; });
    if (!on) return;
    var name = NM.srcName(view.source);
    var rels = view.relationships || {}, linked = (rels.children || []).length + (rels.waits_on || []).length + (rels.holds_up || []).length;
    box.innerHTML = '<h2 class="h2" id="na-h">' + NM.title(view.item.title) + ' <span class="meta">not synced</span></h2><p class="u-my-8-12">This item belongs to something you do not sync from ' + NM.esc(name) + ', or you do not have access to it. ' + (linked ? "You can see the " + linked + " linked item" + (linked === 1 ? "" : "s") + " below." : "Nothing linked to it is visible here.") + "</p>" +
      '<div class="s-58703f1">' + (NM.safeUrl(view.external_url) ? '<a class="btn" href="' + NM.esc(NM.safeUrl(view.external_url)) + '" target="_blank" rel="noopener noreferrer">Open in ' + NM.esc(name) + '</a>' : "") + '<button type="button" class="btn quiet" data-copy-request>Copy access request</button></div>';
    box.setAttribute("data-request", "Please give me access to " + view.item.title + " (" + name + (view.external_id ? " " + view.external_id : "") + ").");
  }
  function remoteFiles(view) {
    var box = $("remote-att"), files = view.remote_attachments || [];
    box.hidden = !files.length;
    if (NM.showAttachments) NM.showAttachments();
    if (!files.length) { box.innerHTML = ""; return; }
    box.innerHTML = '<h3 class="meta s-cafd282">From ' + NM.esc(NM.srcName(view.source)) + " · " + files.length + (files.length === 1 ? " file" : " files") + "</h3>" + files.map(function (f) {
      return '<div class="row s-d8c0226"><div class="grow"><a class="title" href="' + NM.href(f.href) + '" target="_blank" rel="noopener noreferrer">' + NM.esc(f.name) + '</a><div class="meta">' + NM.esc(NM.bytes(f.size)) + (f.size == null ? "" : " · ") + "from " + NM.esc(NM.srcName(f.from)) + "</div></div></div>";
    }).join("") + '<p class="meta">Files open through NotesMCP so your ' + NM.esc(NM.srcName(view.source)) + " sign-in never reaches the browser.</p>";
  }
  var sourceState = null;
  /* An item from a source that is not connected cannot be changed: say so on the control instead of failing on click. */
  function applySourceState() {
    var off = sourceState === "not_configured";
    var why = "Connect " + NM.srcName(v && v.source) + " to change this.";
    document.querySelectorAll("#actions [data-do], #cm-send").forEach(function (el) {
      if (off) { if (!el.disabled) { el.disabled = true; el.setAttribute("data-source-off", ""); el.title = why; } }
      else if (el.hasAttribute("data-source-off")) { el.disabled = false; el.removeAttribute("data-source-off"); el.removeAttribute("title"); }
    });
  }
  function syncNote(view) {
    var box = $("sync-note");
    NM.navCounts().then(function (d) {
      var s = d.sources.filter(function (x) { return x.name === view.source; })[0];
      sourceState = s ? s.state : null;
      applySourceState();
      var words = s ? NM.sourceState(s) : null;
      if (!words || !words.why) { box.hidden = true; return; }
      var name = NM.srcName(s.name);
      var age = s.last_sync_age_secs == null ? "never synced" : "last synced " + NM.ago(new Date(Date.now() - s.last_sync_age_secs * 1000).toISOString());
      box.hidden = false;
      box.innerHTML = "<span><b>" + NM.esc(name) + " " + words.why + ".</b> You are seeing data that was " + NM.esc(age) + ". Changes to synced items are made at " + NM.esc(name) + ".</span>" + '<a class="btn" href="/settings/connect">' + (s.state === "not_configured" ? "Connect " : "Reconnect ") + NM.esc(name) + "</a>";
    }).catch(function () { box.hidden = true; });
  }

  function shown() {
    var wait = $("page-loading");
    $("page").hidden = false;
    if (!wait) return;
    wait.remove();
    // The page fades in over its skeleton, and History's strip is placed now: while hidden it had no size to slide from.
    NM.fillIn($("page"));
    NM.ink.sync($("page"), true);
  }
  /* The properties card: a property shows once it has a value (or was just added from the menu), so a plain
     task is not a wall of "Set date", "None" and "Nobody"; the rest wait under one Add property menu. */
  var revealed = {};
  // The project is a link back to its page, like the ancestors after it.
  function projectLink() {
    var it = v.item;
    if (!v.project_name) return "";
    return it.project_id ? '<a class="link" href="/projects/' + encodeURIComponent(it.project_id) + '">' + NM.esc(v.project_name) + "</a>" : NM.esc(v.project_name);
  }
  function renderMeta(project) {
    var it = v.item, r = v.relationships, can = v.can, open = !it.archived;
    var rows = [], missing = [];
    function prop(key, label, isSet, canSet, html) {
      if (isSet || (revealed[key] && canSet)) rows.push(html);
      else if (canSet) missing.push([key, label]);
    }
    if (it.ref) rows.push('<div><dt>ID</dt><dd>' + NM.refTag(it.ref) + ' <button type="button" class="btn quiet" data-copy-ref="' + NM.esc(it.ref) + '" aria-label="Copy ' + NM.esc(it.ref) + '">Copy</button></dd></div>');
    var statusText = { overdue: NM.overdueLabel(v.days_overdue), waiting: "Waiting on " + r.waits_on.length, done: "Done", open: "Open" }[v.status];
    if (it.is_task) rows.push("<div><dt>Status</dt><dd>" + NM.status(v.status) + " " + NM.esc(statusText) + "</dd></div>");
    if (it.is_task) prop("due", "Due date", !!it.due_at, can.due && open, "<div><dt>Due</dt><dd>" + (can.due ? '<button type="button" class="btn" id="due-btn" aria-haspopup="dialog">' + (it.due_at ? NM.esc(NM.day(it.due_at)) : "Set date") + "</button>" : NM.esc(NM.day(it.due_at))) + "</dd></div>");
    rows.push("<div><dt>Type</dt><dd>" + (it.is_task ? "Task" : "Note" + (can.title && open ? ' <button type="button" class="btn s-3a8bc58" data-do="mktask">Make it a task</button>' : "")) + "</dd></div>");
    if (it.is_task && !it.done) prop("plan", "Plan for", planChoice() !== "none", open, '<div><dt><label for="plan-sel">Plan for</label></dt><dd>' + (open ? '<select class="field s-30e741d" id="plan-sel">' + NM.PLANS.map(function (p) { return '<option value="' + p[0] + '"' + (planChoice() === p[0] ? " selected" : "") + ">" + p[1] + "</option>"; }).join("") + (planChoice() === "later" ? '<option value="later" selected>' + NM.esc(NM.day(v.plan.day)) + "</option>" : "") + "</select>" : NM.esc(v.plan ? NM.day(v.plan.day) : "")) + "</dd></div>");
    if (it.is_task && can.repeat) prop("repeat", "Repeat", !!v.repeat, open, '<div><dt><label for="repeat-sel">Repeat</label></dt><dd>' + (open ? '<select class="field s-30e741d" id="repeat-sel"><option value="none">Does not repeat</option>' + NM.REPEATS.map(function (x) { return '<option value="' + x[0] + '"' + (v.repeat && v.repeat.rule === x[0] ? " selected" : "") + ">" + x[1] + "</option>"; }).join("") + (v.repeat && !NM.REPEATS.some(function (x) { return x[0] === v.repeat.rule; }) ? '<option value="' + NM.esc(v.repeat.rule || "__keep") + '" selected>' + NM.esc(v.repeat.label) + "</option>" : "") + "</select>" + (v.repeat && v.repeat.managed_by ? ' <span class="meta">(' + NM.esc(NM.srcName(v.repeat.managed_by)) + " repeats it)</span>" : "") : NM.esc(v.repeat ? v.repeat.label : "")) + "</dd></div>");
    if (it.is_task) prop("priority", "Priority", !!v.priority, open, '<div><dt><label for="prio-sel">Priority</label></dt><dd>' + (open ? '<select class="field s-30e741d" id="prio-sel"><option value="none">None</option>' + NM.PRIORITIES.map(function (p) { return '<option value="' + p[0] + '"' + (v.priority === p[0] ? " selected" : "") + ">" + p[1] + "</option>"; }).join("") + "</select>" : NM.esc(v.priority || "")) + "</dd></div>");
    // The assignee is picked from the project's people; peopleReady() turns it into text when nobody can be.
    if (it.is_task) prop("assignee", "Assignee", !!it.assignee, can.assignee && open, can.assignee && open ? '<div><dt id="assignee-h">Assignee</dt><dd id="assignee-dd"><button type="button" class="btn" id="assignee-btn" aria-haspopup="listbox" aria-labelledby="assignee-h assignee-btn">' + NM.esc(it.assignee || "Nobody") + "</button></dd></div>" : "<div><dt>Assignee</dt><dd>" + NM.esc(it.assignee) + "</dd></div>");
    // Project is set here, in the open; Source only shows when there is more than one.
    prop("project", "Project", !!v.project_name, can.move && open, "<div><dt>Project</dt><dd>" + (project || '<span class="meta">None</span>') + (can.move && open ? ' <button type="button" class="btn quiet s-3a8bc58" data-pal="move">' + (v.project_name ? "Change" : "Set") + "</button>" : "") + "</dd></div>");
    if (NM.srcTag(v.source)) rows.push("<div><dt>Source</dt><dd>" + NM.srcTag(v.source, v.external_url) + "</dd></div>");
    if (open) missing.push(["file", "File"]);
    addable = missing;
    $("meta").innerHTML = rows.join("") + (missing.length ? '<div class="meta-add"><dt class="sr-only">More properties</dt><dd><button type="button" class="btn quiet" id="add-prop" aria-haspopup="menu">Add property</button></dd></div>' : "");
    peopleReady();
  }
  var addable = [];
  /* Each choice shows its row and opens its control; File opens the file picker (dropping or pasting still adds one). */
  var OPENS = { due: "#due-btn", plan: "#plan-sel", repeat: "#repeat-sel", priority: "#prio-sel", assignee: "#assignee-btn", project: '[data-pal="move"]' };
  function addProperty(key) {
    if (key === "file") { $("att-file").click(); return; }
    revealed[key] = true;
    renderMeta(projectLink());
    var control = document.querySelector("#meta " + OPENS[key]);
    if (!control) return;
    control.focus();
    if (control.tagName === "BUTTON") control.click();
  }
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("#add-prop");
    if (!btn) return;
    NM.menu(btn, { id: "add-prop-menu", label: "Add property", items: addable, restoreFocus: false, onPick: addProperty });
  });
  // A [[Title#Heading]] link lands on its heading; the body arrives after the browser looked for it.
  var headingShown = false;
  function showLinkedHeading() {
    if (headingShown) return;
    headingShown = true;
    var name = "";
    try { name = decodeURIComponent(location.hash.slice(1)); } catch (e) { return; }
    var heading = name.indexOf("h-") === 0 && document.getElementById(name);
    if (heading) heading.scrollIntoView();
  }
  function render() {
    var it = v.item, r = v.relationships, can = v.can;
    document.title = NM.plainTitle(it.title) + " · NotesMCP";
    NM.recentItems(window.localStorage).add(it);
    $("title").value = it.title; $("title").disabled = !can.title; fitTitle();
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
    var project = projectLink();
    // With no project and no parent the trail would only repeat the title below it, so it is left empty.
    $("crumbs").innerHTML = !project && !r.ancestors.length ? "" : (project ? project + " › " : "") + r.ancestors.map(function (a) { return '<a class="link" href="/item/' + encodeURIComponent(a.id) + '">' + NM.title(a.title) + "</a> › "; }).join("") + "<b>" + NM.title(it.title) + "</b>";
    renderMeta(project);
    $("saved").textContent = v.last_changed ? "Last changed by " + ({ person: "you", system: "NotesMCP" }[v.last_changed.actor_kind] || v.last_changed.actor) + " " + NM.ago(v.last_changed.at) : "";
    // The body is edited where it reads: a click on its text (not a link) or Enter on it opens the editor in place.
    var writable = bodyEditable();
    $("body-view").innerHTML = v.rendered_body || '<p class="muted">' + (writable ? "Add notes…" : "No notes yet.") + "</p>";
    $("body-view").classList.toggle("editable", writable);
    showLinkedHeading();
    if (writable) $("body-view").setAttribute("tabindex", "0"); else $("body-view").removeAttribute("tabindex");
    $("body-hint").textContent = writable ? "Click the notes or press Enter to edit them. They save as you type." : "";
    NM.codeCopy($("body-view"));

    var acts = "";
    var ext = NM.safeUrl(v.external_url);
    var completes = it.is_task && !it.done && can.done, reopens = it.done && can.undone;
    if (ext) acts += '<a class="btn quiet" href="' + NM.esc(ext) + '" target="_blank" rel="noopener noreferrer">Open in ' + NM.esc(NM.srcName(v.source)) + " ↗</a>";
    if (completes) acts += '<button class="btn" data-do="done">Complete</button>';
    if (reopens) acts += '<button class="btn" data-do="undone">Reopen</button>';
    if (it.is_task && can.snooze) acts += '<button class="btn quiet" data-do="snooze">Snooze</button>';
    if (can.archive) acts += it.archived ? '<button class="btn quiet" data-do="restore">Restore</button>' : '<button class="btn quiet" data-do="archive">Archive</button>';
    $("actions").innerHTML = acts;
    // A phone gives the actions a fixed bar only for Complete or Reopen; quiet ones stay in the top bar.
    $("actions").classList.toggle("action-bar", !!(completes || reopens));
    document.body.classList.toggle("has-action-bar", !!(completes || reopens));
    applySourceState();

    // A tag opens the tasks that carry it (as on the phone); its × is a separate button that removes it.
    NM.reconcile($("tags"), v.tag_names.map(function (t) {
      var open = '<a class="tag-link" href="/tasks?tag=' + encodeURIComponent(t) + "&amp;label=" + encodeURIComponent("#" + t) + '" title="Tasks tagged #' + NM.esc(t) + '">#' + NM.esc(t) + "</a>";
      return '<span class="pill" data-key="' + NM.esc(t) + '">' + open + (can.tags ? '<button type="button" data-rmtag="' + NM.esc(t) + '" aria-label="Remove tag #' + NM.esc(t) + '">×</button>' : "") + "</span>";
    }).join("") || '<span class="meta">No tags</span>');
    $("tag-form").hidden = !can.tags;

    group("parent", r.ancestors); NM.reconcile($("parent"), r.ancestors.length ? rel(r.ancestors[r.ancestors.length - 1]) : "");
    group("children", r.children); $("child-prog").textContent = r.progress_done + " of " + r.progress_total + " done";
    capped("children", r.children.map(function (n) { return rel(n); }));
    group("waits", r.waits_on);
    var overdue = r.root_blockers.filter(function (n) { return n.status === "overdue"; }).length;
    $("waits-od").innerHTML = overdue ? '<span class="due-over">' + overdue + " overdue</span>" : "";
    // The heading already says how each row relates, so a row names only what needs you: a late blocker.
    NM.reconcile($("waits"), r.waits_on.map(function (n) { return rel(n, n.status === "overdue" ? '<span class="due-over">overdue</span>' : ""); }).join("") +
      (r.waits_on.length ? '<a class="link meta" href="/map">Show on map</a>' : ""));
    group("holds", r.holds_up); capped("holds", r.holds_up.map(function (n) { return rel(n); }));
    $("sg-place").hidden = !can.move || it.archived;
    $("place-blocker").hidden = !it.is_task;
    $("place-parent").textContent = r.ancestors.length ? "Change parent" : "Put under another item";
    var out = v.links.outgoing || [], inc = v.links.incoming || [];
    group("in", inc); group("out", out);
    $("sg-ment").hidden = !(v.mentioned_in && v.mentioned_in.length);
    capped("mentioned", (v.mentioned_in || []).map(function (m) {
      return '<div class="rel" data-key="' + NM.esc(m.id) + '">' + NM.itemIcon(m) + relBody(m.id, m.title) + '<button type="button" class="btn quiet" data-link-mention="' + NM.esc(m.id) + '">Link</button></div>';
    }));
    $("author-chip").innerHTML = NM.authorChip(v.created_by);
    capped("linked-in", inc.map(linkRel));
    capped("linked-out", out.map(linkRel));

  }

  var thread = NM.comments.mount({
    title: function () { return NM.plainTitle(v.item.title); },
    // A thread this server keeps posts here; a synced one posts to its provider under your name there.
    list: function () {
      return NM.server.items.comments(id).then(function (c) {
        $("cm-note").textContent = c.kept ? "" : "Posts to " + NM.srcName(v.source) + " as you";
        $("cm-src").textContent = c.kept ? "" : "synced with " + NM.srcName(v.source);
        return c;
      });
    },
    add: function (text) { return NM.server.items.addComment(id, text); },
    edit: function (cid, text) { return NM.server.items.editComment(id, cid, text); },
    remove: function (cid) { return NM.server.items.deleteComment(id, cid); },
    restore: function (cid) { return NM.server.items.restoreComment(id, cid); },
    failed: function (e) {
      var unconnected = e.code === "source_not_configured";
      $("cm-form").hidden = unconnected || !v.can.add_comment;
      return unconnected ? NM.esc(e.message) + ' <a class="link" href="/settings/connect">Connect</a>' : null;
    }
  });
  function loadComments() {
    if (!v.can.comments) { $("comments").hidden = true; return; }
    $("comments").hidden = false;
    $("cm-form").hidden = !v.can.add_comment;
    thread.load();
  }

  var refresh = NM.page({
    host: function () { return $("err"); },
    // History starts with the view, not after it; the view request reports a failure.
    load: function () {
      var history = NM.server.items.history(id, 20);
      history.catch(function () {});
      return NM.server.items.view(id).then(function (d) { return { view: d, history: history }; });
    },
    render: function (r) {
      v = r.view; $("err").textContent = ""; shown(); render(); restoreDraft(); loadComments();
      r.history.then(function (h) { changes = h.items; paintHistory(); }).catch(function () {});
    },
    failed: function (e) {
      if (e.status !== 404) { shown(); $("err").textContent = "Could not load: " + e.message; return; }
      var wait = $("page-loading");
      if (wait) wait.remove();
      $("page").hidden = true;
      if (!$("gone")) $("page").insertAdjacentHTML("afterend", goneHtml());
    },
    when: function () { return $("body-edit").hidden && document.activeElement !== $("title"); },
  });
  var load = refresh.load;
  // Same as the server's gone page: a search, and one way back to the page that linked here.
  function goneHtml() {
    var ref = document.referrer, origin = location.origin + "/";
    var back = ref.indexOf(origin) === 0 && ref.split("#")[0] !== location.href.split("#")[0] ? ref.slice(location.origin.length) : "";
    return '<div class="empty" id="gone" role="alert"><b class="empty-title">This item no longer exists</b><p class="u-my-8-12">It may have been deleted for good, or removed at its source. If it moved, a search may find it.</p>' +
      '<form class="hstack wrap u-mb-12" action="/search" method="get" role="search"><input class="field" name="q" type="search" placeholder="Search notes and tasks" aria-label="Search notes and tasks" autocomplete="off"><button class="btn" type="submit">Search</button></form>' +
      '<a class="btn primary" id="go-back" href="' + NM.esc(back || "/today") + '">' + (back ? "Go back" : "Go to Today") + "</a></div>";
  }

  var changes = [], histFilter = "all";
  /* What the change did, from its diff ("Renamed to “Pay rent today”"); names cover this item's project. */
  function said(c) {
    var names = {};
    if (v && v.item.project_id) names[v.item.project_id] = v.project_name;
    var line = c.diff ? NM.diffLine(c.diff, c.op, names) : "";
    return line ? "<div>" + line + "</div>" : "";
  }
  function paintHistory(direction) {
    // Filed by the key's kind (is_agent), not by its label: a person key such as a phone is "people".
    var kindOf = function (c) { return NM.actorName(c) === "NotesMCP" ? "syncs" : c.is_agent ? "agents" : "people"; };
    var shown = changes.filter(function (c) { return histFilter === "all" || kindOf(c) === histFilter; });
    if (direction) NM.swapIn($("hist"), direction);
    $("hist").innerHTML = shown.length ? shown.map(function (c) { return '<div class="hist">' + who(c) + "<div><b>" + NM.esc(NM.actorName(c)) + "</b> " + NM.esc(opText(c.op)) + said(c) + '<div class="meta">' + NM.esc(NM.ago(c.at)) + "</div></div></div>"; }).join("") : '<p class="muted">' + (changes.length ? "Nothing from " + histFilter + "." : "No changes recorded.") + "</p>";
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
    var tabs = Array.prototype.slice.call(document.querySelectorAll("[data-hist]"));
    var from = tabs.map(function (b) { return b.getAttribute("data-hist"); }).indexOf(histFilter), to = tabs.indexOf(t);
    histFilter = t.getAttribute("data-hist");
    tabs.forEach(function (b) { b.setAttribute("aria-selected", String(b === t)); });
    paintHistory(to === from ? 0 : to > from ? 1 : -1);
  });

  function save(body, ok, base) {
    $("err").textContent = "";
    body.expected_updated_at = base || v.item.updated_at;
    return NM.server.items.edit(id, body).then(function () { return load(); }).then(function () { if (ok) NM.savedNote($("saved"), ok); }).then(NM.refreshNav).catch(function (e) {
      if (e.status === 409 && body.body !== undefined) return conflict();
      $("err").textContent = e.status === 409 ? "Someone changed this item while you were editing. Reload to see their version." : e.message;
    });
  }

  /* The title wraps instead of clipping: the box grows with its text. */
  function fitTitle() { NM.fitText($("title"), 0, 2); }
  $("title").addEventListener("input", fitTitle);
  /* The body editor grows with its text, as the reading view it replaces does. */
  function fitBody() { NM.fitText($("body-text"), 0, 2); }
  $("title").addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); e.target.blur(); } });
  window.addEventListener("resize", fitTitle);
  $("title").addEventListener("change", function () {
    var t = this.value.trim();
    if (!t) { $("err").textContent = "Title cannot be empty."; this.value = v.item.title; return; }
    if (t !== v.item.title) save({ title: t }, "Title saved");
  });
  /* The body editor keeps a draft in this tab (shared with the Notes page) until it is saved. ``sessionStart`` is the
   * saved text when this editing began: Undo after finishing puts it back. */
  var bodyBase = null, sessionStart = null;
  function bodyEditable() { return !!v && !!v.can.body && !v.item.archived && !v.placeholder; }
  function editBody(draft) {
    if (!$("body-edit").hidden) return;
    sessionStart = v.item.body || "";
    bodyBase = draft ? draft.base : v.item.updated_at;
    $("body-text").value = draft ? draft.body : v.item.body;
    $("body-view").hidden = true; $("body-edit").hidden = false;
    fitBody();
    if (draft) $("saved").textContent = "Restored your unsaved draft from this tab.";
    if (draft && draft.base !== v.item.updated_at && draft.body !== v.item.body) showConflict();
    $("body-text").focus();
  }
  /* A conflict never costs the typed text. It stays in the box, the saved version is shown to compare or
   * copy from, and nothing is saved on its own until Save is pressed: that Save replaces the saved version. */
  var conflicted = false, theirBody = "";
  function showConflict() {
    conflicted = true;
    bodyBase = v.item.updated_at;
    theirBody = v.item.body || "";
    $("conflict-theirs").textContent = theirBody;
    $("conflict").hidden = false;
    $("saved").textContent = "";
    $("err").textContent = "Someone changed this note while you were editing. Your text is still in the box, and their saved version is below. Keep both adds yours under theirs; Keep mine replaces theirs with your text; Keep theirs drops yours.";
  }
  function conflict() { return load().then(showConflict); }
  var draftChecked = false;
  function restoreDraft() {
    if (draftChecked) return;
    draftChecked = true;
    var draft = NM.draft.get(id);
    if (draft && v.can.body && !v.item.archived) editBody(draft);
  }
  function closeBody() { conflicted = false; $("conflict").hidden = true; $("body-edit").hidden = true; $("body-view").hidden = false; }
  NM.unsaved = function () { return !!v && !$("body-edit").hidden && $("body-text").value !== v.item.body; };
  // The same insert toolbar and [[ picker as the Notes page.
  $("body-tools").innerHTML = NM.bodyEditor.toolsHtml("body-text");
  NM.bodyEditor.attach($("body-text"), { onCreated: function () { NM.refreshNav(); }, people: people });
  NM.bodyEditor.attach($("cm-text"), { people: people });
  /* Autosave runs on the shared engine (NM.bodyEditor.autosave), as on the Notes page. */
  var saver = NM.bodyEditor.autosave({
    // Whenever the editor is open: text put back while a save waits must still be saved; skip
    // (run in the queue, after that save) drops it when it matches what is stored by then.
    read: function () { return $("body-edit").hidden ? null : { id: id, body: $("body-text").value }; },
    skip: function (text) { return conflicted || text.body === v.item.body; },
    fields: function (text) { return { body: text.body }; },
    base: function () { return bodyBase; },
    saving: function () { $("saved").textContent = "Saving…"; },
    saved: function (text, fresh) {
      v.item.body = text.body; v.item.updated_at = fresh; bodyBase = fresh;
      if ($("body-text").value === text.body) NM.draft.clear(id);
      $("err").textContent = "";
      NM.savedNote($("saved"), "Saved");
    },
    conflict: function () { $("saved").textContent = ""; return conflict(); },
    failed: function (text, e) { $("saved").textContent = ""; $("err").textContent = e.message; },
  });
  $("body-text").addEventListener("input", function () {
    fitBody();
    if (NM.unsaved()) NM.draft.set(id, { title: v.item.title, body: this.value, base: bodyBase });
    else NM.draft.clear(id);
    saver.soon();
  });
  $("body-text").addEventListener("blur", function () { if (NM.unsaved()) saver.save(); });
  /* Finish editing: flush the autosave, then show the reading view fresh from the server. It stays open while a
   * conflict waits for Keep mine or Keep theirs, or while a failed save still holds unsaved text. A session that
   * changed the text ends with a toast whose Undo puts the text from before it back. */
  function finishBody(refocus) {
    if ($("body-edit").hidden) return Promise.resolve();
    saver.cancel();
    return saver.idle().then(function () { return saver.save(); }).then(function () {
      if (conflicted || NM.unsaved() || $("body-edit").hidden) return null;
      var before = sessionStart, after = v.item.body || "", title = v.item.title;
      closeBody();
      if (refocus) $("body-view").focus();
      return load().then(function () {
        NM.bodyEditor.finished(title, before !== null && before !== after, function () {
          return NM.server.items.edit(id, { body: before, expected_updated_at: v.item.updated_at }).then(load, function (e) {
            return load().then(function () { throw e; });
          });
        });
      });
    });
  }
  $("body-view").addEventListener("click", function (e) {
    if (!bodyEditable() || e.target.closest("a, button, input, summary, label")) return;
    // Selecting text to copy it is reading, not editing.
    var picked = window.getSelection ? String(window.getSelection()) : "";
    if (picked) return;
    editBody(null);
  });
  $("body-view").addEventListener("keydown", function (e) {
    if (e.key === "Enter" && e.target === this && bodyEditable()) { e.preventDefault(); editBody(null); }
  });
  // Esc or leaving the editor finishes it; Ctrl+S saves at once (the Notes page shares these keys).
  NM.bodyEditor.session({
    root: function () { return $("body-edit"); },
    open: function () { return !$("body-edit").hidden; },
    finish: finishBody,
    saveNow: function () { saver.save(); },
  });
  // The same three choices as the Notes page.
  $("conflict-choices").innerHTML = NM.bodyEditor.conflictChoices();
  $("conflict-choices").addEventListener("click", function (e) {
    var b = e.target.closest("[data-keep]");
    if (!b) return;
    var kind = b.getAttribute("data-keep");
    saver.cancel();
    if (kind === "theirs") {
      NM.draft.clear(id);
      $("err").textContent = "";
      closeBody();
      load().then(function () { $("body-view").focus(); });
      return;
    }
    save({ body: NM.bodyEditor.kept(theirBody, $("body-text").value, kind) }, null, bodyBase).then(function () {
      if ($("err").textContent) return;
      NM.draft.clear(id);
      closeBody();
      NM.toast(NM.bodyEditor.keptText(kind, v.item.title));
      $("body-view").focus();
    });
  });
  /* A local item keeps its tags here; a provider item's tags are its labels at the provider. */
  function tagEdit(add, name) {
    var field = v.can.title ? (add ? "add_tags" : "remove_tags") : add ? "add_labels" : "remove_labels";
    var body = {};
    body[field] = [name];
    return body;
  }
  $("tag-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var t = this.elements.tag.value.trim().replace(/^#/, "");
    if (!t) return;
    this.reset();
    save(tagEdit(true, t));
  });
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-copy-request]")) {
      var text = $("no-access").getAttribute("data-request");
      NM.copyText(text, "Access request copied");
      return;
    }
    var btn = e.target.closest("#due-btn");
    if (!btn) return;
    NM.pickDate(btn, { value: v.item.due_at ? NM.dayKey(new Date(v.item.due_at)) : "", writesTo: v.can.title ? "" : NM.srcName(v.source) }).then(function (c) {
      if (!c) return;
      // That day on the server's clock, at the time it was due, else midnight.
      save({ due: c.clear ? null : NM.dueOnDay(c.date, v.item.due_at) }, c.clear ? "Due date cleared" : "Due date saved");
    });
  });
  function planChoice() {
    if (!v.plan) return "none";
    var iso = NM.todayKey();
    if (v.plan.day <= iso) return v.plan.evening && v.plan.day === iso ? "evening" : "today";
    var tomorrow = NM.addDays(iso, 1);
    return v.plan.day === tomorrow ? "tomorrow" : "later";
  }
  document.addEventListener("change", function (e) {
    if (e.target.id !== "plan-sel") return;
    var choice = e.target.value, selectEl = e.target, previous = planChoice();
    function put(next, undoable) {
      var evening = next === "evening";
      return NM.server.items.plan(v.item.id, evening ? "today" : next === "none" ? null : next, evening).then(function () { return NM.server.items.view(v.item.id); }).then(function (r) {
        v.plan = r.plan;
        selectEl.value = planChoice();
        NM.toast((r.plan ? "Planned for " + (next === "evening" ? "this evening" : next === "later" ? NM.day(r.plan.day) : next) : "Plan removed") + ": " + NM.plainTitle(v.item.title), undoable ? function () { put(previous === "later" ? "none" : previous, false).catch(function (err) { NM.toast(err.message); }); } : null);
      });
    }
    put(choice, true).catch(function (err) { NM.reportError(err, function () { put(choice, true); }); selectEl.value = planChoice(); });
  });
  document.addEventListener("change", function (e) {
    if (e.target.id !== "repeat-sel") return;
    var rule = e.target.value, selectEl = e.target, previous = v.repeat ? v.repeat.rule || "__keep" : "none";
    if (rule === "__keep") return;
    function put(next, undoable) {
      return NM.server.items.repeat(v.item.id, next === "none" ? null : next).then(function () { return NM.server.items.view(v.item.id); }).then(function (r) {
        v.repeat = r.repeat;
        selectEl.value = r.repeat ? r.repeat.rule : "none";
        NM.toast(r.repeat ? r.repeat.label + (r.repeat.managed_by ? ": " + NM.srcName(r.repeat.managed_by) + " moves the date when you finish it" : ": finishing it creates the next one") : "Stopped repeating", undoable && previous !== "__keep" ? function () { put(previous, false).catch(function (err) { NM.toast(err.message); }); } : null);
      });
    }
    put(rule, true).catch(function (err) { NM.reportError(err, function () { put(rule, true); }); selectEl.value = v.repeat ? v.repeat.rule : "none"; });
  });
  /* People of the item's project, fetched once per page view: the assignee picker and the @ picker read them. */
  var peopleFor = null, peopleList = null;
  function people() {
    var key = v.item.project_id || "";
    if (peopleList && peopleFor === key) return peopleList;
    peopleFor = key;
    peopleList = key ? NM.server.projects.people(key) : Promise.resolve({ items: [], can_assign: true, can_add: true, note: null });
    return peopleList;
  }
  var pick = { box: null, opts: [], at: 0 };
  function closePick(focus) {
    if (!pick.box) return;
    var stop = pick.stop;
    pick.box = null; pick.stop = null;
    stop(!!focus && !!$("assignee-btn"));
  }
  function pickOptions(r, typed) {
    var q = typed.trim().toLowerCase();
    var opts = [{ label: "Nobody", value: null }].concat(r.items.filter(function (p) {
      return !q || p.name.toLowerCase().indexOf(q) !== -1 || (p.detail || "").toLowerCase().indexOf(q) !== -1;
    }).map(function (p) { return { label: p.name, detail: p.detail, value: p.id }; }));
    // A local item can take a new name; it joins the project's People when assigned.
    var exact = r.items.some(function (p) { return p.name.toLowerCase() === q; });
    if (r.can_add && q && !exact) opts.push({ label: "Add " + typed.trim(), detail: "New", value: typed.trim() });
    return opts;
  }
  function paintPick(r) {
    var filter = $("assignee-filter"), typed = filter ? filter.value : "";
    pick.opts = pickOptions(r, typed); pick.at = Math.min(pick.at, pick.opts.length - 1);
    $("assignee-opts").innerHTML = pick.opts.map(function (o, i) {
      return '<button type="button" role="option" id="assignee-opt-' + i + '" class="menu-item' + (i === pick.at ? " s-120fda6" : "") + '" data-assign-i="' + i + '" aria-selected="' + (i === pick.at) + '"><span>' + NM.esc(o.label) + '</span><span class="meta">' + NM.esc(o.detail || "") + "</span></button>";
    }).join("");
    filter.setAttribute("aria-activedescendant", "assignee-opt-" + pick.at);
  }
  function openPick(btn) {
    people().then(function (r) {
      closePick(false);
      pick.box = document.createElement("div");
      pick.box.className = "menu";
      pick.box.innerHTML = '<input class="field" id="assignee-filter" role="combobox" aria-expanded="true" aria-controls="assignee-opts" aria-label="Find a person" autocomplete="off" placeholder="Find a person"><div id="assignee-opts" role="listbox" aria-label="People"></div>';
      // Placed, dismissed (outside click, Escape) and given back focus like every other popover; the box's own
      // arrow keys move through the people.
      var rect = btn.getBoundingClientRect();
      var box = pick.box;
      pick.stop = NM.popover(pick.box, {
        anchor: btn, arrows: false,
        at: function () { return { left: rect.left, top: rect.bottom + 4 }; },
        onClose: function () { if (pick.box === box) { pick.box = null; pick.stop = null; } },
      });
      pick.at = 0; paintPick(r);
      var filter = $("assignee-filter");
      filter.addEventListener("input", function () { pick.at = 0; paintPick(r); });
      filter.addEventListener("keydown", function (e) {
        if (e.key === "ArrowDown") { e.preventDefault(); pick.at = (pick.at + 1) % pick.opts.length; paintPick(r); }
        else if (e.key === "ArrowUp") { e.preventDefault(); pick.at = (pick.at - 1 + pick.opts.length) % pick.opts.length; paintPick(r); }
        else if (e.key === "Enter") { e.preventDefault(); assign(pick.opts[pick.at]); }
      });
      filter.focus();
    }).catch(function (err) { NM.toast(err.message); });
  }
  function assign(o) {
    closePick(true);
    if (!o) return;
    var previous = v.item.assignee_id || v.item.assignee || null;
    function put(next, undoable) {
      return NM.server.items.assignee(v.item.id, next).then(function (r) {
        v.item.assignee = r.assignee; v.item.assignee_id = r.assignee_id;
        if ($("assignee-btn")) $("assignee-btn").textContent = r.assignee || "Nobody";
        peopleList = null;
        NM.toast(r.assignee ? "Assigned to " + r.assignee + ": " + NM.plainTitle(v.item.title) : "Unassigned: " + NM.plainTitle(v.item.title), undoable ? function () { put(previous, false).catch(function (err) { NM.toast(err.message); }); } : null);
      });
    }
    put(o.value, true).catch(function (err) { NM.reportError(err, function () { put(o.value, true); }); });
  }
  /* When the source cannot assign anyone here, the field is text with the reason. */
  /* When nobody can be assigned here, Add property stops offering Assignee and a set one reads as text. */
  function peopleReady() {
    if (!v.item.is_task || !v.can.assignee || v.item.archived) return;
    var asked = v.item.project_id || "";
    people().then(function (r) {
      // An answer for the project the task has since left would take Assignee away from the new one.
      if (r.can_assign || asked !== (v.item.project_id || "")) return;
      addable = addable.filter(function (a) { return a[0] !== "assignee"; });
      if (!$("assignee-dd")) return;
      $("assignee-dd").innerHTML = NM.esc(v.item.assignee || "Nobody") + (r.note ? ' <span class="meta">' + NM.esc(r.note) + "</span>" : "");
    }).catch(function () { /* the button still works and reports its own error */ });
  }
  document.addEventListener("click", function (e) {
    if (e.target.closest("#assignee-btn")) { openPick(e.target.closest("#assignee-btn")); return; }
    var o = e.target.closest("[data-assign-i]");
    if (o) { assign(pick.opts[parseInt(o.getAttribute("data-assign-i"), 10)]); return; }
  });
  document.addEventListener("change", function (e) {
    if (e.target.id !== "prio-sel") return;
    var level = e.target.value, selectEl = e.target, previous = v.priority || "none";
    function put(next, undoable) {
      return NM.server.items.priority(v.item.id, next === "none" ? null : next).then(function () { return NM.server.items.view(v.item.id); }).then(function (r) {
        v.priority = r.priority;
        selectEl.value = r.priority || "none";
        NM.toast((r.priority ? "Priority " + r.priority : "Priority cleared") + ": " + NM.plainTitle(v.item.title), undoable ? function () { put(previous, false).catch(function (err) { NM.toast(err.message); }); } : null);
      });
    }
    put(level, true).catch(function (err) { NM.reportError(err, function () { put(level, true); }); selectEl.value = v.priority || "none"; });
  });
  document.addEventListener("click", function (e) {
    var rm = e.target.closest("[data-rmtag]");
    if (rm) {
      // Undo puts back a tag this item had: its pill was shown, so adding it again is the exact opposite.
      var tag = rm.getAttribute("data-rmtag"), title = v.item.title;
      save(tagEdit(false, tag)).then(function () {
        if ($("err").textContent) return;
        NM.toast("Untagged #" + tag + ": " + NM.plainTitle(title), function () { save(tagEdit(true, tag)); });
      });
      return;
    }
    var copyRef = e.target.closest("[data-copy-ref]");
    if (copyRef) { NM.copyText(copyRef.getAttribute("data-copy-ref"), "Copied " + copyRef.getAttribute("data-copy-ref")); return; }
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
      var srcId = lm.getAttribute("data-link-mention"), name = v.item.title, src, linked;
      NM.server.items.get(srcId).then(function (got) {
        src = got.item;
        var at = src.body.toLowerCase().indexOf(name.toLowerCase());
        if (at < 0) throw new Error("That note no longer mentions this title.");
        linked = src.body.slice(0, at) + "[[" + src.body.slice(at, at + name.length) + "]]" + src.body.slice(at + name.length);
        return NM.server.items.edit(srcId, { body: linked, expected_updated_at: src.updated_at });
      }).then(function () {
        // Undo puts the other note's text back, unless it was edited again since.
        NM.toast("Linked in: " + NM.plainTitle(src.title), function () {
          NM.server.items.get(srcId).then(function (now) {
            if (now.item.body !== linked) throw new Error(NM.plainTitle(src.title) + " changed since; open it to undo by hand.");
            return NM.server.items.edit(srcId, { body: src.body, expected_updated_at: now.item.updated_at });
          }).then(load).catch(function (err) { NM.reportError(err); });
        });
        return load();
      }).catch(function (err) { lm.disabled = false; NM.reportError(err, function () { lm.click(); }); });
      return;
    }
    var mk = e.target.closest("[data-create-title]");
    if (mk) {
      e.preventDefault();
      NM.server.items.create({ title: mk.getAttribute("data-create-title"), is_task: false }).then(function (n) { location.href = "/item/" + n.id; }).catch(function (err) { $("err").textContent = err.message; });
      return;
    }
    var cb = e.target.closest(".body input[type=checkbox]");
    var tick = cb && NM.itemActions.tickLine(id, cb, v.item.updated_at);
    if (tick) {
      // The page shows the server's answer, not the box's own flip.
      e.preventDefault();
      tick.then(load).catch(function (err) {
        if (err.status !== 409) { $("err").textContent = err.message; return; }
        load().then(function () { $("err").textContent = NM.itemActions.STALE_TICK; });
      });
    }
  });
  load();
})();
