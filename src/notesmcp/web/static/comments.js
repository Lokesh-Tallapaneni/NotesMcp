/* A comment thread, shared by the item page and a record's page. A comment this server keeps (it has an id) can be
 * edited or deleted by its author; every change says so in a toast with Undo. mount() drives the markup that
 * sectionHtml() draws (the item page template has the same ids). */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});
  var $ = function (id) { return document.getElementById(id); };

  NM.COMMENT_SAID = {
    added: function (title) { return "Comment added to: " + title; },
    edited: function (title) { return "Comment edited on: " + title; },
    deleted: function (title) { return "Comment deleted from: " + title; }
  };

  function sectionHtml() {
    return '<section class="section" id="comments" aria-labelledby="h-cm"><div class="section-head"><h2 class="h2" id="h-cm">Comments</h2><span class="meta" id="cm-src"></span></div>' +
      '<div id="cm-list"></div><form id="cm-form" class="u-mt-12"><label class="sr-only" for="cm-text">Comment</label><textarea class="field s-0466783" id="cm-text" rows="3" placeholder="Write a comment"></textarea>' +
      '<div class="s-71abb05"><button type="submit" class="btn primary" id="cm-send">Comment</button><span class="meta" id="cm-note"></span></div><p id="cm-err" class="due-over" role="alert"></p></form></section>';
  }

  /* o: { title(), list(), add(text), edit(id, text), remove(id), restore(id), people (for @), failed(err) -> html|null } */
  function mount(o) {
    var shown = [], loaded = false;
    function who(m) { return { actor_kind: m.author_kind, actor: m.author }; }
    function row(m) {
      var mine = m.id && m.editable;
      // A synced comment has no id here; its author and time tell it apart from the others.
      var key = m.id || m.author + "@" + m.created_at;
      return '<div class="row s-a5ce598" data-key="' + NM.esc(key) + '" data-cm="' + NM.esc(m.id || "") + '">' + NM.actorBadge(who(m)) + '<div class="grow"><div class="meta"><b>' + NM.esc(NM.actorName(who(m))) + "</b> · " + NM.esc(NM.ago(m.created_at)) + (m.edited ? " · edited" : "") + "</div>" +
        '<div class="s-a548ea7" data-cm-body>' + NM.linkify(NM.mentionNames(m.body)) + "</div></div>" +
        (mine ? '<div class="hstack"><button type="button" class="btn quiet" data-cm-edit>Edit</button><button type="button" class="btn quiet" data-cm-del aria-label="Delete comment">Delete</button></div>' : "") + "</div>";
    }
    // An empty thread draws nothing (the box below is the empty state); aria-busy says when the list is in.
    function load() {
      $("cm-list").setAttribute("aria-busy", "true");
      return o.list().then(function (c) {
        var host = $("cm-list"), first = loaded && !host.querySelector("[data-key]");
        shown = c.items;
        // Rows are matched by key, so a new comment fades in and a deleted one fades out instead of the thread redrawing.
        NM.reconcile(host, shown.map(row).join(""));
        // NM.reconcile draws a list's first rows plainly; the first comment on a thread already shown still fades in.
        if (first && !NM.reduceMotion()) Array.prototype.forEach.call(host.children, function (r) { r.classList.add("row-in"); });
        loaded = true;
        host.setAttribute("aria-busy", "false");
      }).catch(function (err) {
        var html = o.failed && o.failed(err);
        $("cm-list").setAttribute("aria-busy", "false");
        $("cm-list").innerHTML = '<p class="muted">' + (html || "Could not load comments: " + NM.esc(err.message)) + "</p>";
      });
    }
    function find(el) { var r = el.closest("[data-cm]"); return r && shown.filter(function (m) { return m.id === r.getAttribute("data-cm"); })[0]; }
    function change(work, said, undo) {
      return work.then(function () { load(); NM.toast(said(o.title()), undo && function () { return undo().then(load); }); });
    }
    function openEditor(r, m) {
      var cell = r.querySelector("[data-cm-body]");
      r.querySelector(".hstack").hidden = true;
      cell.innerHTML = '<label class="sr-only" for="cm-edit-text">Edit comment</label><textarea class="field s-0466783" id="cm-edit-text" rows="3"></textarea>' +
        '<div class="hstack u-mt-8"><button type="button" class="btn primary" data-cm-save>Save</button><button type="button" class="btn" data-cm-cancel>Cancel</button></div><p class="due-over" role="alert" data-cm-err></p>';
      var box = $("cm-edit-text");
      box.value = m.body;
      if (NM.bodyEditor && o.people) NM.bodyEditor.attach(box, { people: o.people });
      box.focus();
    }
    function save(r, m) {
      var text = $("cm-edit-text").value.trim(), err = r.querySelector("[data-cm-err]");
      if (!text) { err.textContent = "Write a comment first."; return; }
      if (text === m.body) { load(); return; }
      r.querySelector("[data-cm-save]").disabled = true;
      change(o.edit(m.id, text), NM.COMMENT_SAID.edited, function () { return o.edit(m.id, m.body); })
        .catch(function (e) { err.textContent = e.message; r.querySelector("[data-cm-save]").disabled = false; });
    }
    $("cm-list").addEventListener("click", function (e) {
      var m = find(e.target), r = e.target.closest("[data-cm]");
      if (!m) return;
      if (e.target.closest("[data-cm-edit]")) openEditor(r, m);
      else if (e.target.closest("[data-cm-cancel]")) load();
      else if (e.target.closest("[data-cm-save]")) save(r, m);
      else if (e.target.closest("[data-cm-del]")) change(o.remove(m.id), NM.COMMENT_SAID.deleted, function () { return o.restore(m.id); }).catch(function (err) { NM.reportError(err); });
    });
    $("cm-list").addEventListener("keydown", function (e) {
      if (e.target.id !== "cm-edit-text") return;
      if (e.key === "Escape") { e.preventDefault(); load(); }
      else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(e.target.closest("[data-cm]"), find(e.target)); }
    });
    $("cm-form").addEventListener("submit", function (e) {
      e.preventDefault();
      var box = $("cm-text"), text = box.value.trim();
      if (!text) { $("cm-err").textContent = "Write a comment first."; return; }
      $("cm-err").textContent = "";
      $("cm-send").disabled = true;
      o.add(text).then(function (made) {
        box.value = "";
        load();
        NM.toast(NM.COMMENT_SAID.added(o.title()), made.id && function () { return o.remove(made.id).then(load); });
      }).catch(function (err) { $("cm-err").textContent = err.message; }).then(function () { $("cm-send").disabled = false; });
    });
    if (NM.bodyEditor && o.people) NM.bodyEditor.attach($("cm-text"), { people: o.people });
    return { load: load };
  }

  NM.comments = { sectionHtml: sectionHtml, mount: mount };
})();
