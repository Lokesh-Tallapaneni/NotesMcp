/* Notes: a list on the left, the selected note read in place on the right; no page reloads. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var state = { items: [], q: "", sel: new URLSearchParams(location.search).get("note"), editing: false, view: null };

  function age(iso) { return NM.daysBetween(NM.dayKey(new Date(iso)), NM.todayKey()); }
  function bucket(iso) {
    var days = age(iso);
    return days < 1 ? "Today" : days < 2 ? "Yesterday" : days < 7 ? "This week" : "Older";
  }
  // The heading says the day of a recent note, so its row says the time; an older row says the date.
  function when(i) { return !i.pinned && age(i.updated_at) < 2 ? NM.clockIn(new Date(i.updated_at)) : NM.day(i.updated_at); }
  // A body that opens with its own title as a heading would repeat the title in the row.
  function snippet(i) {
    var body = String(i.body || ""), first = body.match(/^\s*#{1,6}\s+(.*)\n?/);
    if (first && first[1].trim().toLowerCase() === String(i.title || "").trim().toLowerCase()) body = body.slice(first[0].length);
    return NM.plainPreview(body, 110);
  }

  /* A note's lowercased title and body, worked out once: a filter reads every note on every pass. */
  function haystack(i) {
    if (i.__hay === undefined) i.__hay = (i.title + " " + i.body).toLowerCase();
    return i.__hay;
  }
  var FILTER_PAUSE_MS = 120, filterTimer = null;

  function renderList() {
    var q = state.q.toLowerCase();
    var list = state.items.filter(function (i) { return !q || haystack(i).indexOf(q) !== -1; });
    $("sub").textContent = state.items.length + (pager.next ? "+" : "") + (state.items.length === 1 && !pager.next ? " note" : " notes");
    // A filter only reads the loaded notes; when more exist it says so and offers the full search.
    var widen = q && pager.next
      ? '<div class="more-bar" role="status"><span class="meta">Searched the ' + state.items.length + ' loaded notes.</span><a class="btn quiet" href="/search?q=' + encodeURIComponent(state.q) + '">Search all notes</a></div>'
      : "";
    if (!list.length) {
      $("note-list").innerHTML = '<div class="empty">' + (q ? "No matches." : "No notes yet. Press C to write one.") + "</div>" + widen + pager.footer();
      // The open note stays: a search that finds nothing takes nothing away.
      return;
    }
    var pinned = list.filter(function (i) { return i.pinned; }).sort(function (a, b) { return a.pinned_at < b.pinned_at ? 1 : a.pinned_at > b.pinned_at ? -1 : 0; });
    list = pinned.concat(list.filter(function (i) { return !i.pinned; }));
    NM.listContext.remember(list.map(function (i) { return i.id; }));
    var last = null;
    NM.reconcile($("note-list"), list.map(function (i) {
      var b = i.pinned ? "Pinned" : bucket(i.updated_at), head = "", words = snippet(i);
      if (b !== last) { last = b; head = '<div class="group-head"><span>' + b + "</span></div>"; }
      return head + '<button type="button" class="note-row" data-note="' + NM.esc(i.id) + '" data-key="' + NM.esc(i.id) + '" aria-current="' + (i.id === state.sel) + '"><b>' + NM.title(i.title, "(untitled)") + "</b>" + '<span class="meta">' + NM.esc(when(i)) + "</span>" + (words ? '<span class="meta clamp">' + NM.esc(words) + "</span>" : "") + NM.authorChip(madeBy(i.id)) + "</button>";
    }).join("") + widen + pager.footer());
  }

  function links(label, arr) {
    return arr.length ? '<h3 class="meta s-cafd282">' + label + " · " + arr.length + "</h3>" + arr.map(function (l) { return '<a class="pill s-45dc8a5" href="/item/' + encodeURIComponent(l.item_id) + '">' + NM.title(l.item_title, l.item_id) + "</a>"; }).join("") : "";
  }

  function bar(v, id) {
    // A phone keeps the bar to the actions plus one line, so tags stop at two then "+n" as on rows.
    var narrow = NM.below("panes").matches;
    var i = v.item, tags = NM.tagLine(v.tag_names, narrow ? 2 : v.tag_names.length);
    return '<div class="note-bar"><button type="button" class="btn quiet note-back" data-note-back aria-label="Back to notes">‹ Notes</button><span class="note-meta"><span class="meta">' + [NM.refTag(i.ref), NM.srcTag(v.source), "Edited " + NM.esc(NM.ago(i.updated_at))].filter(Boolean).join(" · ") + '</span><span class="meta">' + tags + '</span></span><span class="hstack">' +
      // Leaving the text finishes an edit, so Done needs no handler of its own.
      (!v.can.body ? "" : state.editing ? '<button type="button" class="btn">Done</button>' : '<button type="button" class="btn" data-note-edit>Edit</button>') +
      '<button type="button" class="btn quiet" data-note-pin="' + NM.esc(id) + '" aria-pressed="' + !!i.pinned + '">' + (i.pinned ? "Unpin" : "Pin") + "</button>" +
      (v.can.body ? "" : '<span class="meta" title="Synced notes are edited at the source">Edited at the source</span>') +
      '<a class="btn quiet" href="/item/' + encodeURIComponent(id) + '">Open page</a></span></div>';
  }
  /* Open the editor in place of the note; a draft kept in this tab (from before a reload or a sign-in) comes back
     with the version it was based on, so saving it still notices someone else's later change. ``state.session``
     is the saved title and body when editing began: Undo after finishing puts them back. */
  function editor(v) {
    var i = v.item, draft = NM.draft.get(i.id);
    state.editing = true;
    state.base = draft ? draft.base : i.updated_at;
    state.session = { id: i.id, title: i.title, body: i.body || "" };
    $("note-pane").innerHTML = bar(v, i.id) +

      (draft ? '<p class="meta s-c94d43e" role="status">Restored your unsaved draft from this tab.</p>' : "") +
      '<form class="doc" id="note-form"><label class="sr-only" for="note-title">Title</label><input class="field note-title-in" id="note-title" dir="auto" value="' + NM.esc(draft ? draft.title : i.title) + '" autocomplete="off"><label class="sr-only" for="note-body">Note (Markdown)</label><textarea class="field note-body-in" id="note-body" dir="auto" spellcheck="true">' + NM.esc(draft ? draft.body : i.body || "") + '</textarea>' + NM.bodyEditor.toolsHtml("note-body") + '<div id="note-err" class="due-over" role="alert"></div><span class="meta note-saved" id="note-saved" aria-live="polite"></span></form>';
    fitBody();
    $("note-body").focus();
    var people = null;
    NM.bodyEditor.attach($("note-body"), {
      onCreated: load,
      people: i.project_id ? function () { return people || (people = NM.server.projects.people(i.project_id)); } : null,
    });
  }
  function edited() {
    var v = state.view;
    return !!(state.editing && v && $("note-body") && ($("note-body").value !== (v.item.body || "") || $("note-title").value !== v.item.title));
  }
  NM.unsaved = edited;
  document.addEventListener("input", function (e) {
    if ((e.target.id === "note-body" || e.target.id === "note-title") && state.view) {
      if (edited()) NM.draft.set(state.view.item.id, { title: $("note-title").value, body: $("note-body").value, base: state.base });
      else NM.draft.clear(state.view.item.id);
      if (e.target.id === "note-body") fitBody();
      clearTimeout(autoTimer);
      autoTimer = setTimeout(autosave, AUTOSAVE_MS);
    }
  });
  document.addEventListener("focusout", function (e) {
    if ((e.target.id === "note-body" || e.target.id === "note-title") && edited()) autosave();
  });

  /* Autosave: what is typed saves itself a second after typing stops, when the box loses focus, on Ctrl+S, and
     when editing finishes. The text is read when the save is asked for, so opening another note right after
     typing never loses it. */
  var AUTOSAVE_MS = 1000, autoTimer = null, autoInflight = Promise.resolve();
  function typed() {
    return state.editing && state.view && $("note-body") ? { view: state.view, id: state.view.item.id, title: $("note-title").value.trim(), body: $("note-body").value } : null;
  }
  // A save's result shows in the editor only while that note is still the one being edited.
  function ownsEditor(v) { return v === state.view && state.editing && !!$("note-saved"); }
  function autosave(text) {
    clearTimeout(autoTimer);
    text = text || typed();
    autoInflight = autoInflight.then(function () {
      // The note it was typed into, even if another note has opened since.
      var v = text && text.view, here = v && v === state.view;
      if (!v || (here && state.conflict)) return null;
      if (text.title === v.item.title && text.body === (v.item.body || "")) return null;
      var err = here && $("note-err"), saved = here && $("note-saved");
      if (!text.title) { if (err) err.textContent = "Title cannot be empty."; return null; }
      if (saved) saved.textContent = "Saving…";
      return NM.server.items.edit(text.id, { title: text.title, body: text.body, expected_updated_at: here ? state.base : v.item.updated_at }).then(function (r) {
        var fresh = (r.item && r.item.updated_at) || r.updated_at;
        v.item.title = text.title; v.item.body = text.body; v.item.updated_at = fresh;
        if (v === state.view) state.base = fresh;
        if (v !== state.view || !edited()) NM.draft.clear(text.id);
        if (!ownsEditor(v)) return;
        $("note-err").textContent = "";
        NM.savedNote($("note-saved"), "Saved");
      }).catch(function (e) {
        if (!ownsEditor(v)) {
          NM.reportError({ message: "Could not save " + NM.plainTitle(text.title) + ": " + e.message, status: e.status }, function () { autosave(text); });
          return;
        }
        $("note-saved").textContent = "";
        if (e.status === 409) return conflict(v, text.title, text.body);
        $("note-err").textContent = e.message;
      });
    });
    return autoInflight;
  }
  /* Finish editing: save what is typed, then read the note fresh. It stays open while a save failed or a title is
     empty; a conflict has its own screen. A session that changed the note ends with a toast whose Undo puts the
     title and body from before it back. */
  function finishNote(refocus) {
    if (!state.editing) return Promise.resolve();
    // The finish belongs to the note it started on: another note opened meanwhile keeps its own editor.
    var text = typed(), before = state.session, v = state.view;
    return autosave(text).then(function () {
      var here = state.view === v;
      if (here && (state.conflict || !state.editing || edited())) return null;
      var id = v.item.id, after = { title: v.item.title, body: v.item.body || "" };
      if (here) state.editing = false;
      return load().then(function () {
        if (here && state.sel === id) return open(id).then(function () { if (refocus) focusReading(); });
      }).then(function () {
        if (!before || (before.title === after.title && before.body === after.body)) return;
        NM.toast("Saved: " + NM.plainTitle(after.title), function () {
          NM.server.items.view(id).then(function (now) {
            return NM.server.items.edit(id, { title: before.title, body: before.body, expected_updated_at: now.item.updated_at });
          }).then(function () { return load(); }).then(function () { if (state.sel === id && !state.editing) return open(id); }).catch(function (e) { NM.reportError(e); });
        });
      });
    });
  }
  function fitBody() { NM.fitText($("note-body"), 0, 2); }
  function focusReading() { var a = document.querySelector("#note-pane article.doc.editable"); if (a) a.focus(); }
  NM.bodyEditor.session({
    root: function () { return $("note-form"); },
    open: function () { return !!(state.editing && $("note-form")); },
    finish: finishNote,
    saveNow: function () { autosave(); },
  });

  /* Someone else saved first: show both versions and let the person decide. */
  function conflict(v, mineTitle, mineBody) {
    return NM.server.items.view(v.item.id).then(function (theirs) {
      var t = theirs.item, latest = typed();
      // What was typed after the failed save is the person's latest version: show and keep that one.
      if (latest && latest.id === t.id) { mineTitle = latest.title || mineTitle; mineBody = latest.body; }
      $("note-pane").innerHTML = '<div class="doc" id="conflict"><h2 class="h2 u-dialog-title">' + NM.title(t.title) + " changed while you were editing.</h2>" +
        '<div class="s-de3b1c6"><div class="panel s-cc79f7e"><div class="meta">Yours · unsaved</div><pre class="conf-text">' + NM.esc(mineBody) + '</pre></div><div class="panel s-cc781ba"><div class="meta">Theirs · saved ' + NM.esc(NM.ago(t.updated_at)) + '</div><pre class="conf-text">' + NM.esc(t.body || "") + "</pre></div></div>" +
        '<div id="note-err" class="due-over" role="alert"></div><div class="hstack wrap"><button type="button" class="btn primary" data-keep="both">Keep both</button><button type="button" class="btn" data-keep="mine">Keep mine</button><button type="button" class="btn quiet" data-keep="theirs">Keep theirs</button></div></div>';
      state.conflict = { id: t.id, updated_at: t.updated_at, theirBody: t.body || "", mineTitle: mineTitle, mineBody: mineBody };
    }).catch(function (e) { $("note-err").textContent = e.message; });
  }
  function resolve(kind) {
    var c = state.conflict;
    if (kind === "theirs") { state.conflict = null; NM.draft.clear(c.id); return open(c.id); }
    var body = kind === "mine" ? c.mineBody : c.theirBody.trimEnd() + "\n\n---\n\n" + c.mineBody;
    return NM.server.items.edit(c.id, { title: c.mineTitle, body: body, expected_updated_at: c.updated_at }).then(function () {
      state.conflict = null; state.editing = false;
      NM.draft.clear(c.id);
      NM.toast(kind === "both" ? "Kept both versions" : "Kept yours");
      return load().then(function () { return open(c.id); });
    }).catch(function (e) {
      if (e.status === 409) return conflict({ item: { id: c.id } }, c.mineTitle, c.mineBody);
      $("note-err").textContent = e.message;
    });
  }

  function open(id) {
    state.sel = id;
    state.editing = false;
    state.conflict = null;
    history.replaceState(null, "", "/notes?note=" + id);
    document.querySelector(".notes-wrap").classList.add("reading");
    document.body.classList.add("reading-note");
    renderList();
    $("note-pane").innerHTML = '<div class="skeleton s-9d3f963"></div>';
    NM.watchSkeleton($("note-pane").firstChild);
    return NM.server.items.view(id).then(function (v) {
      var i = v.item;
      state.view = v;
      if (v.can.body && NM.draft.get(id)) { state.editing = true; editor(v); return; }
      $("note-pane").innerHTML = bar(v, id) + (v.created_by && v.created_by.is_agent ? '<p class="s-c94d43e">' + NM.authorChip(v.created_by) + "</p>" : "") + '<article class="doc' + (v.can.body ? ' editable" tabindex="0" aria-describedby="note-hint"' : '"') + '><h2 class="note-title">' + NM.title(i.title) + '</h2><div class="body md">' + (v.rendered_body || '<p class="muted">Empty note.</p>') + "</div>" + links("Linked from", v.links.incoming || []) + links("Links to", v.links.outgoing || []) + "</article>" + (v.can.body ? '<span class="sr-only" id="note-hint">Click the note or press Enter to edit it. It saves as you type.</span>' : "");
      NM.codeCopy($("note-pane"));
      $("note-pane").scrollTop = 0;
    }).catch(function (e) {
      $("note-pane").innerHTML = e && e.status === 404
        ? '<div class="empty">This note does not exist.</div>'
        : '<div class="empty due-over" role="alert">Could not open this note: ' + NM.esc(e.message) + "</div>";
    });
  }

  /* The note's latest version drawn into the open pane in place, so a tick neither flashes nor scrolls it. */
  function redrawBody(id) {
    return NM.server.items.view(id).then(function (v) {
      if (!state.view || state.view.item.id !== id || state.editing) return;
      state.view = v;
      var body = document.querySelector("#note-pane .body");
      if (!body) return;
      body.innerHTML = v.rendered_body || '<p class="muted">Empty note.</p>';
      NM.codeCopy(body.parentNode);
    });
  }

  // Rows show a snippet and the filter reads title and preview; the full note loads when opened.
  // with_made_by marks an AI-written note in the list without a second request.
  var pager = NM.findItemsPager("is_task=false&compact=true&order_by=updated&with_total=true&with_made_by=true", 200);
  function madeBy(id) { var agent = (NM.madeBy || {})[id]; return agent ? { actor: agent, is_agent: true } : null; }
  NM.wireLoadMore(pager, function () { state.items = pager.items; renderList(); });
  function fetchNotes() { return pager.load(); }
  function paintNotes(r) {
    var d = r;
    state.items = d.items;
    // A note past the loaded pages (opened from a link) stays open; a deleted one is let go.
    if (state.sel && !d.next && !d.items.some(function (i) { return i.id === state.sel; })) state.sel = null;
    renderList();
    // Reopen the open note only when it changed: reopening re-renders it and puts the scroll back to the top.
    if (state.sel && !state.editing && openNoteChanged()) return open(state.sel);
    if (!state.sel && d.items.length && NM.atLeast("panes").matches) return open(d.items[0].id);
    if (!state.sel) $("note-pane").innerHTML = '<div class="empty">Select a note to read it.</div>';
  }
  function openNoteChanged() {
    var row = state.items.filter(function (i) { return i.id === state.sel; })[0];
    return !row || !state.view || row.updated_at !== state.view.item.updated_at;
  }
  var refresh = NM.page({ host: function () { return $("note-list"); }, load: fetchNotes, render: paintNotes });
  // A note made from this page opens in the reader once the list (refreshed by the same event) has it.
  document.addEventListener("nm:created", function (e) {
    var made = e.detail;
    if (!made || made.is_task || state.editing) return;
    state.sel = made.id; state.view = null;
    history.replaceState(null, "", "/notes?note=" + made.id);
  });
  var load = refresh.load;

  // Typing redraws once, a moment after the last key, not once per key.
  document.addEventListener("input", function (e) {
    if (e.target.id !== "filter") return;
    state.q = e.target.value;
    clearTimeout(filterTimer);
    filterTimer = setTimeout(renderList, FILTER_PAUSE_MS);
  });
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-note-back]")) {
      state.sel = null; state.view = null; state.editing = false;
      history.replaceState(null, "", "/notes");
      document.querySelector(".notes-wrap").classList.remove("reading");
      document.body.classList.remove("reading-note");
      renderList();
      return;
    }
    var pin = e.target.closest("[data-note-pin]");
    if (pin) {
      var pid = pin.getAttribute("data-note-pin"), row = state.items.filter(function (i) { return i.id === pid; })[0], was = !!(row ? row.pinned : state.view && state.view.item.pinned);
      (was ? NM.server.pins.unpin : NM.server.pins.pin)(pid).then(function (done) {
        var pinnedTitle = NM.plainTitle(row ? row.title : state.view ? state.view.item.title : "");
        NM.toast((was ? "Unpinned: " : "Pinned to the top: ") + pinnedTitle);
        if (row) { row.pinned = !was; row.pinned_at = was ? null : done.pinned_at; }
        renderList(); if (state.view && state.view.item.id === pid && !state.editing) open(pid); }).catch(function (err) { NM.toast(err.message); });
      return;
    }
    var box = e.target.closest("#note-pane .body input[type=checkbox]");
    var tick = box && state.view && NM.itemActions.tickLine(state.view.item.id, box, state.view.item.updated_at);
    if (tick) {
      e.preventDefault();
      var noteId = state.view.item.id;
      tick.then(function () { return redrawBody(noteId); }).catch(function (err) {
        if (err.status !== 409) { NM.reportError(err, null); return; }
        redrawBody(noteId).then(function () { NM.toast(NM.itemActions.STALE_TICK); });
      });
      return;
    }
    var keep = e.target.closest("[data-keep]");
    if (keep && state.conflict) { resolve(keep.getAttribute("data-keep")); return; }
    // The note is edited where it reads: a click on its title or text (not a link, and not while selecting to copy).
    var reading = e.target.closest("#note-pane article.doc.editable");
    if (reading && state.view && !state.editing && e.target.closest(".note-title, .body") && !e.target.closest("a, button, input, summary, label") && !String(window.getSelection ? window.getSelection() : "")) {
      editor(state.view);
      return;
    }
    if (e.target.closest("[data-note-edit]") && state.view) { editor(state.view); return; }
    var n = e.target.closest("[data-note]");
    if (n) open(n.getAttribute("data-note"));
  });
  document.addEventListener("submit", function (e) {
    // Enter in the title submits the form: save now, and carry on in the text.
    if (e.target.id === "note-form") { e.preventDefault(); autosave(); $("note-body").focus(); }
  });
  document.addEventListener("click", function (e) {
    if (e.target.id !== "todays-note") return;
    var title = NM.todayKey();
    var have = state.items.filter(function (i) { return i.title === title; })[0];
    var go = function (id) { state.sel = id; state.view = null; history.replaceState(null, "", "/notes?note=" + id); return load(); };
    if (have) { go(have.id); return; }
    NM.server.items.create({ title: title, is_task: false, body: "Daily note.\n" }).then(function (n) { NM.toast("Created today's note"); return go(n.id); }).catch(function (err) { NM.toast(err.message); });
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && e.target.matches && e.target.matches("#note-pane article.doc.editable") && state.view && !state.editing) { e.preventDefault(); editor(state.view); }
  });
  load();
  NM.listKeys(function () { return Array.prototype.slice.call(document.querySelectorAll("#note-list .note-row")); });
})();
