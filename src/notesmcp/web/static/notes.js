/* Notes: a list on the left, the selected note read in place on the right; no page reloads. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var state = { items: [], q: "", sel: new URLSearchParams(location.search).get("note"), editing: false, view: null, pinned: [], authors: {} };

  function startOfDay(d) { var x = new Date(d); x.setHours(0, 0, 0, 0); return x; }
  function bucket(iso) {
    var age = (startOfDay(new Date()) - startOfDay(iso)) / 86400000;
    return age < 7 ? "This week" : "Older";
  }
  function snippet(b) { return NM.plainPreview(b, 110); }

  function renderList() {
    var q = state.q.toLowerCase();
    var list = state.items.filter(function (i) { return !q || (i.title + " " + i.body).toLowerCase().indexOf(q) !== -1; });
    $("sub").textContent = state.items.length + (pager.next ? "+" : "") + (state.items.length === 1 ? " Markdown note" : " Markdown notes") + " stored on this server";
    if (!list.length) { $("note-list").innerHTML = '<div class="empty">' + (q ? "No matches." : "No notes yet. Press C to write one.") + "</div>" + pager.footer(); return; }
    var rank = function (i) { var k = state.pinned.indexOf(i.id); return k === -1 ? Infinity : k; };
    var pinned = list.filter(function (i) { return rank(i) !== Infinity; }).sort(function (a, b) { return rank(a) - rank(b); });
    list = pinned.concat(list.filter(function (i) { return rank(i) === Infinity; }));
    var last = null;
    $("note-list").innerHTML = list.map(function (i) {
      var b = rank(i) !== Infinity ? "Pinned" : bucket(i.updated_at), head = "";
      if (b !== last) { last = b; head = '<div class="group-head"><span>' + b + "</span></div>"; }
      return head + '<button type="button" class="note-row" data-note="' + i.id + '" aria-current="' + (i.id === state.sel) + '"><b>' + NM.esc(i.title || "(untitled)") + "</b>" + NM.authorChip(state.authors[i.id]) + '<span class="meta clamp">' + NM.esc(snippet(i.body)) + '</span><span class="meta">' + NM.esc(NM.ago(i.updated_at)) + "</span></button>";
    }).join("") + pager.footer();
  }

  function links(label, arr) {
    return arr.length ? '<h3 class="meta" style="margin:16px 0 6px">' + label + " · " + arr.length + "</h3>" + arr.map(function (l) { return '<a class="pill" style="margin:0 6px 6px 0" href="/item/' + encodeURIComponent(l.item_id) + '">' + NM.esc(l.item_title || l.item_id) + "</a>"; }).join("") : "";
  }

  function bar(v, id) {
    var i = v.item, tags = v.tag_names.map(function (t) { return "#" + NM.esc(t); }).join(" ");
    var local = v.source === "local";
    return '<div class="note-bar"><button type="button" class="btn quiet note-back" data-note-back aria-label="Back to notes">‹ Notes</button><span class="meta">' + NM.srcTag(v.source, "") + " · Markdown · edited " + NM.esc(NM.ago(i.updated_at)) + '</span><span class="meta">' + tags + '</span><span style="display:flex;gap:8px">' +
      '<button type="button" class="btn quiet" data-note-pin="' + id + '" aria-pressed="' + (state.pinned.indexOf(id) !== -1) + '">' + (state.pinned.indexOf(id) !== -1 ? "Unpin" : "Pin") + "</button>" +
      (local ? '<button type="button" class="btn" data-note-edit>Edit</button>' : '<span class="meta" title="Synced notes are edited at the source">Edited at the source</span>') +
      '<a class="btn quiet" href="/item/' + encodeURIComponent(id) + '">Open page</a></span></div>';
  }
  /* Open the editor; a draft kept in this tab (from before a reload or a sign-in) comes back with the
     version it was based on, so saving it still notices someone else's later change. */
  function editor(v) {
    var i = v.item, draft = NM.draft.get(i.id);
    state.base = draft ? draft.base : i.updated_at;
    $("note-pane").innerHTML = bar(v, i.id).replace('<button type="button" class="btn" data-note-edit>Edit</button>', "") +

      (draft ? '<p class="meta" role="status" style="margin:8px 0 0">Restored your unsaved draft from this tab.</p>' : "") +
      '<form class="doc" id="note-form"><label class="sr-only" for="note-title">Title</label><input class="field note-title-in" id="note-title" dir="auto" value="' + NM.esc(draft ? draft.title : i.title) + '" autocomplete="off"><label class="sr-only" for="note-body">Note (Markdown)</label><textarea class="field note-body-in" id="note-body" dir="auto" spellcheck="true">' + NM.esc(draft ? draft.body : i.body || "") + '</textarea><div class="note-tools" role="toolbar" aria-label="Insert"><button type="button" class="btn" data-insert="[[" aria-label="Link to an item or note">[[</button><button type="button" class="btn" data-insert="- [ ] " aria-label="Add a checkbox">&#9745;</button><button type="button" class="btn" data-insert="#" aria-label="Add a tag">#</button><button type="button" class="btn" data-insert="@" aria-label="Mention">@</button></div><div id="note-err" class="due-over" role="alert"></div><div style="display:flex;gap:8px;margin-top:8px"><button class="btn primary" type="submit">Save</button><button class="btn" type="button" data-note-cancel>Cancel</button></div></form>';
    $("note-body").focus();
    wirePicker($("note-body"));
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
    }
  });

  function insertAtCursor(area, text) {
    var start = area.selectionStart, end = area.selectionEnd, value = area.value;
    var line = text === "- [ ] " && start > 0 && value.charAt(start - 1) !== "\n" ? "\n" : "";
    area.value = value.slice(0, start) + line + text + value.slice(end);
    area.selectionStart = area.selectionEnd = start + line.length + text.length;
    area.focus();
    area.dispatchEvent(new Event("input", { bubbles: true }));
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-insert]");
    if (b && $("note-body")) { e.preventDefault(); insertAtCursor($("note-body"), b.getAttribute("data-insert")); }
  });

  /* ---------------- link picker: typing [[ suggests items and offers to create a note ---------------- */
  var picker = { box: null, opts: [], at: 0, start: -1, timer: null, seq: 0 };
  function closePicker() { if (picker.box) { picker.box.remove(); picker.box = null; } picker.opts = []; picker.start = -1; }
  function openTrigger(area) {
    var upto = area.value.slice(0, area.selectionStart), start = upto.lastIndexOf("[[");
    if (start === -1) return null;
    var typed = upto.slice(start + 2);
    return /[\]\n]/.test(typed) ? null : { start: start, query: typed };
  }
  function paintPicker(area) {
    if (!picker.box) { picker.box = document.createElement("div"); picker.box.className = "menu"; picker.box.setAttribute("role", "listbox"); picker.box.setAttribute("aria-label", "Link to an item or note"); document.body.appendChild(picker.box); }
    var r = area.getBoundingClientRect();
    picker.box.style.left = r.left + 12 + "px"; picker.box.style.top = Math.min(window.innerHeight - 260, r.bottom - 6) + "px";
    picker.box.innerHTML = '<div class="menu-head">Link to an item or note</div>' + picker.opts.map(function (o, i) {
      return '<button type="button" role="option" class="menu-item" data-pick-i="' + i + '" aria-selected="' + (i === picker.at) + '"' + (i === picker.at ? ' style="background:var(--selected)"' : "") + "><span>" + NM.esc(o.label) + '</span><span class="meta">' + NM.esc(o.detail || "") + "</span></button>";
    }).join("");
  }
  function suggest(area, query) {
    var mine = ++picker.seq;
    var make = function (items) {
      if (mine !== picker.seq) return;
      var opts = items.slice(0, 6).map(function (i) { return { label: i.title, detail: i.is_task ? "Task" : "Note", insert: i.title }; });
      var exact = items.some(function (i) { return i.title.toLowerCase() === query.toLowerCase(); });
      if (query.trim() && !exact) opts.push({ label: "Create note “" + query.trim() + "”", detail: "New", insert: query.trim(), create: true });
      picker.opts = opts; picker.at = 0;
      if (!opts.length) { closePicker(); return; }
      paintPicker(area);
    };
    if (!query.trim()) { make([]); return; }
    NM.api("/api/v1/queries/search?text=" + encodeURIComponent(query) + "&limit=8&remote=off", { method: "POST", body: {} }).then(function (d) { make(d.items); }).catch(function () { closePicker(); });
  }
  function choose(area, i) {
    var o = picker.opts[i], trig = openTrigger(area);
    if (!o || !trig) { closePicker(); return Promise.resolve(); }
    var after = area.value.slice(area.selectionStart);
    var done = function () {
      var text = "[[" + o.insert + "]]";
      area.value = area.value.slice(0, trig.start) + text + after;
      area.selectionStart = area.selectionEnd = trig.start + text.length;
      closePicker(); area.focus();
    };
    if (!o.create) { done(); return Promise.resolve(); }
    return NM.api("/api/v1/items", { body: { title: o.insert, is_task: false } }).then(function () { NM.toast("Created note “" + o.insert + "”"); done(); load(); }).catch(function (e) { $("note-err").textContent = e.message; closePicker(); });
  }
  function wirePicker(area) {
    area.addEventListener("input", function () {
      var t = openTrigger(area);
      if (!t) { closePicker(); return; }
      clearTimeout(picker.timer);
      picker.timer = setTimeout(function () { suggest(area, t.query); }, 120);
    });
    area.addEventListener("keydown", function (e) {
      if (!picker.box) return;
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closePicker(); }
      else if (e.key === "ArrowDown") { e.preventDefault(); picker.at = (picker.at + 1) % picker.opts.length; paintPicker(area); }
      else if (e.key === "ArrowUp") { e.preventDefault(); picker.at = (picker.at - 1 + picker.opts.length) % picker.opts.length; paintPicker(area); }
      else if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); choose(area, picker.at); }
    });
    area.addEventListener("blur", function () { setTimeout(function () { if (document.activeElement !== area) closePicker(); }, 150); });
    document.addEventListener("mousedown", function (e) {
      var b = e.target.closest && e.target.closest("[data-pick-i]");
      if (b && picker.box) { e.preventDefault(); choose(area, parseInt(b.getAttribute("data-pick-i"), 10)); }
    });
  }
  function saveNote(form) {
    var v = state.view, title = $("note-title").value.trim();
    $("note-err").textContent = "";
    if (!title) { $("note-err").textContent = "Title cannot be empty."; return Promise.resolve(); }
    var btn = form.querySelector("[type=submit]");
    btn.disabled = true;
    return NM.api("/api/v1/items/" + v.item.id, { method: "PATCH", body: { title: title, body: $("note-body").value, expected_updated_at: state.base } }).then(function () {
      state.editing = false;
      NM.draft.clear(v.item.id);
      NM.toast("Saved");
      return load().then(function () { return open(v.item.id); });
    }).catch(function (e) {
      btn.disabled = false;
      if (e.status === 409) return conflict(v, title, $("note-body").value);
      $("note-err").textContent = e.message;
    });
  }

  /* Someone else saved first: show both versions and let the person decide. */
  function conflict(v, mineTitle, mineBody) {
    return NM.api("/api/v1/items/" + v.item.id + "/view").then(function (theirs) {
      var t = theirs.item;
      $("note-pane").innerHTML = '<div class="doc" id="conflict"><h2 class="h2" style="font-size:18px">' + NM.esc(t.title) + " changed while you were editing.</h2>" +
        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin:12px 0"><div class="panel" style="padding:12px;border-color:var(--ink)"><div class="meta">Yours · unsaved</div><pre class="conf-text">' + NM.esc(mineBody) + '</pre></div><div class="panel" style="padding:12px"><div class="meta">Theirs · saved ' + NM.esc(NM.ago(t.updated_at)) + '</div><pre class="conf-text">' + NM.esc(t.body || "") + "</pre></div></div>" +
        '<div id="note-err" class="due-over" role="alert"></div><div style="display:flex;gap:8px;flex-wrap:wrap"><button type="button" class="btn primary" data-keep="both">Keep both</button><button type="button" class="btn" data-keep="mine">Keep mine</button><button type="button" class="btn quiet" data-keep="theirs">Keep theirs</button></div></div>';
      state.conflict = { id: t.id, updated_at: t.updated_at, theirBody: t.body || "", mineTitle: mineTitle, mineBody: mineBody };
    }).catch(function (e) { $("note-err").textContent = e.message; });
  }
  function resolve(kind) {
    var c = state.conflict;
    if (kind === "theirs") { state.conflict = null; NM.draft.clear(c.id); return open(c.id); }
    var body = kind === "mine" ? c.mineBody : c.theirBody.trimEnd() + "\n\n---\n\n" + c.mineBody;
    return NM.api("/api/v1/items/" + c.id, { method: "PATCH", body: { title: c.mineTitle, body: body, expected_updated_at: c.updated_at } }).then(function () {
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
    renderList();
    $("note-pane").innerHTML = '<div class="skeleton" style="width:50%;margin:24px"></div>';
    return NM.api("/api/v1/items/" + id + "/view").then(function (v) {
      var i = v.item;
      state.view = v;
      if (v.source === "local" && NM.draft.get(id)) { state.editing = true; editor(v); return; }
      $("note-pane").innerHTML = bar(v, id) + (v.created_by && v.created_by.is_agent ? '<p style="margin:8px 0 0">' + NM.authorChip(v.created_by) + "</p>" : "") + '<article class="doc"><h2 class="note-title">'  + NM.esc(i.title) + '</h2><div class="body">' + (v.rendered_body || '<p class="muted">Empty note.</p>') + "</div>" + links("Linked from", v.links.incoming || []) + links("Links to", v.links.outgoing || []) + "</article>";
      $("note-pane").scrollTop = 0;
    }).catch(function (e) {
      $("note-pane").innerHTML = '<div class="empty due-over" role="alert">Could not open this note: ' + NM.esc(e.message) + "</div>";
    });
  }

  var pager = NM.findItemsPager("is_task=false&order_by=updated", 200);
  NM.wireLoadMore(pager, function () { state.items = pager.items; renderList(); });
  /* Who made each note, so an AI-written one is marked in the list. One request per page of notes. */
  function fetchAuthors(items) {
    var missing = items.map(function (i) { return i.id; }).filter(function (id) { return !(id in state.authors); }).slice(0, 200);
    if (!missing.length) return;
    NM.api("/api/v1/items/authors", { body: { ids: missing } }).then(function (r) {
      missing.forEach(function (id) { state.authors[id] = r.authors[id] || null; });
      renderList();
    }).catch(function () { /* the chip is a hint; the list still works without it */ });
  }
  function load() {
    return Promise.all([pager.load(), NM.api("/api/v1/pins")]).then(function (r) {
      var d = r[0];
      state.pinned = r[1].ids;
      state.items = d.items;
      // A note past the loaded pages (opened from a link) stays open; a deleted one is let go.
      if (state.sel && !d.next && !d.items.some(function (i) { return i.id === state.sel; })) state.sel = null;
      renderList();
      fetchAuthors(d.items);
      if (state.sel && !state.view) return open(state.sel);
      if (!state.sel && d.items.length && window.innerWidth > 900) return open(d.items[0].id);
      if (!state.sel) $("note-pane").innerHTML = '<div class="empty">Select a note to read it.</div>';
    }).catch(function (e) {
      $("note-list").innerHTML = '<div class="empty due-over" role="alert">Could not load: ' + NM.esc(e.message) + ' <button class="btn" id="retry">Retry</button></div>';
      var r = $("retry"); if (r) r.addEventListener("click", load);
    });
  }

  document.addEventListener("input", function (e) { if (e.target.id === "filter") { state.q = e.target.value; renderList(); } });
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-note-back]")) {
      state.sel = null; state.view = null; state.editing = false;
      history.replaceState(null, "", "/notes");
      document.querySelector(".notes-wrap").classList.remove("reading");
      renderList();
      return;
    }
    var pin = e.target.closest("[data-note-pin]");
    if (pin) {
      var pid = pin.getAttribute("data-note-pin"), was = state.pinned.indexOf(pid) !== -1;
      NM.api("/api/v1/items/" + pid + (was ? "/unpin" : "/pin"), { body: {} }).then(function () {
        NM.toast(was ? "Unpinned" : "Pinned to the top");
        return NM.api("/api/v1/pins");
      }).then(function (d) { state.pinned = d.ids; renderList(); if (state.view && state.view.item.id === pid && !state.editing) open(pid); }).catch(function (err) { NM.toast(err.message); });
      return;
    }
    var keep = e.target.closest("[data-keep]");
    if (keep && state.conflict) { resolve(keep.getAttribute("data-keep")); return; }
    if (e.target.closest("[data-note-edit]") && state.view) { state.editing = true; editor(state.view); return; }
    if (e.target.closest("[data-note-cancel]") && state.view) { NM.draft.clear(state.view.item.id); open(state.view.item.id); return; }
    var n = e.target.closest("[data-note]");
    if (n) open(n.getAttribute("data-note"));
  });
  document.addEventListener("submit", function (e) {
    if (e.target.id === "note-form") { e.preventDefault(); saveNote(e.target); }
  });
  document.addEventListener("click", function (e) {
    if (e.target.id !== "todays-note") return;
    var today = new Date(), title = today.getFullYear() + "-" + String(today.getMonth() + 1).padStart(2, "0") + "-" + String(today.getDate()).padStart(2, "0");
    var have = state.items.filter(function (i) { return i.title === title; })[0];
    var go = function (id) { state.sel = id; state.view = null; history.replaceState(null, "", "/notes?note=" + id); return load(); };
    if (have) { go(have.id); return; }
    NM.api("/api/v1/items", { body: { title: title, is_task: false, body: "Daily note.\n" } }).then(function (n) { NM.toast("Created today's note"); return go(n.id); }).catch(function (err) { NM.toast(err.message); });
  });
  load();
  var refresh = NM.live(function () { return load().then(function () { if (state.sel && !state.editing) return open(state.sel); }); }, 60000);
  document.addEventListener("nm:changed", refresh);
})();
