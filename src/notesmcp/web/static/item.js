/* Item page: /api/items/{id}/view plus PATCH/POST item APIs. Edits save in place and re-fetch the view. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var id = $("page").getAttribute("data-item");
  var v = null;

  function node(n, extra) {
    return '<div style="display:flex;gap:8px;align-items:center;padding:4px 0">' + NM.status(n.done ? "done" : "waiting") + '<a class="link" href="/item/' + n.id + '">' + NM.esc(n.title) + "</a>" + (extra || "") + "</div>";
  }
  function section(title, nodes) { return nodes.length ? "<h3 style='margin:14px 0 4px;font-size:13px'>" + title + "</h3>" + nodes.join("") : ""; }

  function render() {
    var it = v.item, r = v.relationships;
    document.title = it.title + " · NotesMCP";
    $("title").value = it.title; $("title").disabled = v.source !== "local";
    $("title-h").textContent = it.title;
    $("crumbs").innerHTML = r.ancestors.map(function (a) { return '<a class="link" href="/item/' + a.id + '">' + NM.esc(a.title) + "</a>"; }).join(" / ");
    var bits = [NM.status(v.status) + " " + ({ overdue: v.days_overdue + " days overdue", waiting: "Waiting", done: "Done", open: "Open" }[v.status]), NM.srcTag(v.source, v.external_id)];
    if (it.due_at) bits.push("Due " + NM.esc(NM.day(it.due_at)));
    if (v.project_name) bits.push(NM.esc(v.project_name));
    if (v.last_changed) bits.push("last changed by " + NM.esc(v.last_changed.actor) + " " + NM.esc(NM.ago(v.last_changed.at)));
    $("metaline").innerHTML = bits.join(" · ");
    $("body-view").innerHTML = v.rendered_body || '<p class="muted">No notes yet.</p>';
    $("edit-body").hidden = v.source !== "local";

    var acts = "";
    if (it.is_task && !it.done) acts += '<button class="btn primary" data-do="done">Complete</button>';
    if (it.done) acts += '<button class="btn" data-do="undone">Reopen</button>';
    acts += '<button class="btn" data-do="snooze">Snooze</button>';
    acts += it.archived ? '<button class="btn" data-do="restore">Restore</button>' : '<button class="btn" data-do="archive">Archive</button>';
    if (v.external_url) acts += '<a class="btn" href="' + NM.esc(v.external_url) + '" target="_blank" rel="noopener noreferrer">Open source</a>';
    $("actions").innerHTML = acts;

    $("facts").innerHTML = "<dt>Due</dt><dd>" + (v.source === "local" ? '<input type="date" class="field" id="due" value="' + (it.due_at ? it.due_at.slice(0, 10) : "") + '" aria-label="Due date">' : NM.esc(it.due_at ? NM.day(it.due_at) : "—")) + "</dd><dt>Type</dt><dd>" + (it.is_task ? "Task" : "Note") + "</dd>" +
      (r.children.length ? "<dt>Children</dt><dd>" + r.progress_done + " of " + r.progress_total + " done</dd>" : "");
    $("tags").innerHTML = v.tag_names.map(function (t) { return '<span class="pill">#' + NM.esc(t) + (v.source === "local" ? '<button data-rmtag="' + NM.esc(t) + '" aria-label="Remove ' + NM.esc(t) + '">×</button>' : "") + "</span>"; }).join("");
    $("tag-form").hidden = v.source !== "local";

    $("rels").innerHTML =
      section("Why this is waiting", r.waits_on.map(function (n) { return node(n); })) +
      section("Holds up", r.holds_up.map(function (n) { return node(n); })) +
      section("Children", r.children.map(function (n) { return node(n); }));
    var out = v.links.outgoing || [], inc = v.links.incoming || [];
    $("links").innerHTML = section("Links out", out.map(function (l) { return '<div style="padding:4px 0"><a class="link" href="/item/' + l.item_id + '">' + NM.esc(l.item_title || l.item_id) + '</a> <span class="meta">' + NM.esc(l.link_type || "") + "</span></div>"; })) +
      section("Mentioned in", inc.map(function (l) { return '<div style="padding:4px 0"><a class="link" href="/item/' + l.item_id + '">' + NM.esc(l.item_title || l.item_id) + "</a></div>"; }));
  }

  function loadComments() {
    if (v.source === "local") { $("comments").hidden = true; return; }
    NM.api("/api/items/" + id + "/comments").then(function (c) {
      $("comments").hidden = false;
      $("cm-list").innerHTML = c.comments.length ? c.comments.map(function (m) {
        return '<div class="row" style="align-items:flex-start;padding:10px 0"><span class="who" aria-hidden="true">' + NM.esc(m.author.slice(0, 2).toUpperCase()) + '</span><div class="grow"><div class="meta"><b>' + NM.esc(m.author) + "</b> · " + NM.esc(NM.ago(m.created_at)) + '</div><div style="white-space:pre-wrap">' + NM.esc(m.body) + "</div></div></div>";
      }).join("") : '<p class="muted">No comments yet.</p>';
    }).catch(function (e) { $("comments").hidden = false; $("cm-list").innerHTML = '<p class="muted">Could not load comments: ' + NM.esc(e.message) + "</p>"; });
  }

  function load() {
    return NM.api("/api/items/" + id + "/view").then(function (d) { v = d; $("err").textContent = ""; render(); loadComments(); NM.api("/api/items/" + id + "/history?limit=5").then(function (h) {
      $("hist").innerHTML = h.changes.length ? "<h3 style='margin:14px 0 4px;font-size:13px;color:var(--ink)'>History</h3>" + h.changes.map(function (c) { return "<div>" + NM.esc(c.actor) + " · " + NM.esc(c.op) + " · " + NM.esc(NM.ago(c.at)) + "</div>"; }).join("") : "";
    }).catch(function () {}); }).catch(function (e) { $("err").textContent = "Could not load: " + e.message; });
  }

  function save(body, ok) {
    $("err").textContent = "";
    body.expected_updated_at = v.item.updated_at;
    return NM.api("/api/items/" + id, { method: "PATCH", body: body }).then(function () { if (ok) NM.toast(ok); return load(); }).then(NM.refreshNav).catch(function (e) {
      $("err").textContent = e.status === 409 ? "Someone changed this item while you were editing. Reload to see their version." : e.message;
    });
  }

  $("title").addEventListener("change", function () {
    var t = this.value.trim();
    if (!t) { $("err").textContent = "Title cannot be empty."; this.value = v.item.title; return; }
    if (t !== v.item.title) save({ title: t }, "Title saved");
  });
  $("edit-body").addEventListener("click", function () { $("body-text").value = v.item.body; $("body-view").hidden = true; $("body-edit").hidden = false; this.hidden = true; $("body-text").focus(); });
  $("cancel-body").addEventListener("click", function () { $("body-edit").hidden = true; $("body-view").hidden = false; $("edit-body").hidden = false; });
  $("save-body").addEventListener("click", function () {
    save({ body: $("body-text").value }, "Saved").then(function () { $("body-edit").hidden = true; $("body-view").hidden = false; $("edit-body").hidden = false; });
  });
  $("tag-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var t = this.elements.tag.value.trim().replace(/^#/, "");
    if (!t) return;
    this.reset();
    save({ add_tags: [t] });
  });
  document.addEventListener("change", function (e) {
    if (e.target.id === "due") save(e.target.value ? { due: new Date(e.target.value + "T12:00:00Z").toISOString() } : { clear_due: true }, "Due date saved");
  });
  document.addEventListener("click", function (e) {
    var rm = e.target.closest("[data-rmtag]");
    if (rm) { save({ remove_tags: [rm.getAttribute("data-rmtag")] }); return; }
    var a = e.target.closest("[data-do]");
    if (a) {
      var kind = a.getAttribute("data-do");
      var until = new Date(); until.setDate(until.getDate() + 1); until.setHours(9, 0, 0, 0);
      var call = kind === "snooze" ? NM.api("/api/items/" + id + "/snooze", { body: { until: until.toISOString() } }) : NM.api("/api/items/" + id + "/" + kind, { body: {} });
      call.then(function () {
        var undo = kind === "done" ? function () { NM.api("/api/items/" + id + "/undone", { body: {} }).then(load); } : kind === "archive" ? function () { NM.api("/api/items/" + id + "/restore", { body: {} }).then(load); } : null;
        NM.toast({ done: "Completed", undone: "Reopened", snooze: "Snoozed to tomorrow 9:00", archive: "Archived", restore: "Restored" }[kind], undo);
        load(); NM.refreshNav();
      }).catch(function (err) { $("err").textContent = err.message; });
      return;
    }
    var mk = e.target.closest("[data-create-title]");
    if (mk) {
      e.preventDefault();
      NM.api("/api/items", { body: { title: mk.getAttribute("data-create-title"), is_task: false } }).then(function (n) { location.href = "/item/" + n.id; }).catch(function (err) { $("err").textContent = err.message; });
      return;
    }
    var cb = e.target.closest(".body input[type=checkbox]");
    if (cb) {
      var line = parseInt(cb.getAttribute("data-task-line"), 10);
      if (isNaN(line)) line = -1;
      if (line >= 0) { e.preventDefault(); NM.api("/api/items/" + id + "/body/task", { body: { line: line, checked: !cb.checked } }).then(load).catch(function (err) { $("err").textContent = err.message; }); }
    }
  });
  load();
  var refresh = NM.live(function () { if ($("body-edit").hidden && document.activeElement !== $("title")) load(); }, 60000);
  document.addEventListener("nm:changed", refresh);
})();
