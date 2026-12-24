/* The body editor shared by the Notes page and the item page: an insert toolbar ([[ link, checkbox, #, @), the
 * [[ picker that suggests items and offers to create a note (unless opts.links.create is false), and the @ picker for the project's people (when
 * attach() is given opts.people, a function answering the people list; opts.onMention(person) hears each pick). toolsHtml() draws the toolbar for the
 * textarea with the given id. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});
  var $ = function (id) { return document.getElementById(id); };
  // Typing stops this long before what was typed saves itself.
  var AUTOSAVE_MS = 1000;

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
    var area = b && document.getElementById(b.closest("[data-for]").getAttribute("data-for"));
    if (area) { e.preventDefault(); insertAtCursor(area, b.getAttribute("data-insert")); }
  });

  /* A stored mention is @[Name](person:id) (core/mentions.py); these write and read it. */
  NM.canMention = function (p) { return !/[\]\n]/.test(p.name) && !/[)\n]/.test(p.id) && !!p.name && !!p.id; };
  NM.mentionToken = function (p) { return "@[" + p.name + "](person:" + p.id + ")"; };
  NM.mentionNames = function (text) { return String(text == null ? "" : text).replace(/@\[([^\]\n]+)\]\(person:[^)\n]+\)/g, "@$1"); };

  /* ---------------- pickers: [[ suggests items (or a new note); @ suggests the project's people ---------------- */
  var picker = { box: null, opts: [], at: 0, start: -1, timer: null, seq: 0, area: null, links: null };
  var HEADS = { link: "Link to an item or note", mention: "Mention someone" };
  function closePicker() { if (picker.box) { picker.box.remove(); picker.box = null; } picker.opts = []; picker.start = -1; picker.area = null; }
  function openTrigger(area) {
    var upto = area.value.slice(0, area.selectionStart);
    var link = upto.lastIndexOf("[["), at = upto.search(/(^|[\s(])@[^@\n]*$/);
    if (at !== -1 && upto.charAt(at) !== "@") at += 1;
    if (at > link) {
      var who = upto.slice(at + 1);
      // "@[" is an inserted mention; a long run is ordinary text that happens to follow an @.
      return /^\[|[\])\n]/.test(who) || who.length > 40 ? null : { kind: "mention", start: at, query: who };
    }
    if (link === -1) return null;
    var typed = upto.slice(link + 2);
    return /[\]\n]/.test(typed) ? null : { kind: "link", start: link, query: typed };
  }
  function paintPicker(area, kind) {
    if (!picker.box) { picker.box = document.createElement("div"); picker.box.className = "menu"; picker.box.setAttribute("role", "listbox"); document.body.appendChild(picker.box); }
    var head = kind === "link" && picker.links && picker.links.head || HEADS[kind];
    picker.box.setAttribute("aria-label", head);
    picker.area = area;
    var r = area.getBoundingClientRect();
    picker.box.style.left = r.left + 12 + "px"; picker.box.style.top = Math.min(window.innerHeight - 260, r.bottom - 6) + "px";
    picker.box.innerHTML = '<div class="menu-head">' + NM.esc(head) + "</div>" + picker.opts.map(function (o, i) {
      return '<button type="button" role="option" class="menu-item' + (i === picker.at ? " s-120fda6" : "") + '" data-pick-i="' + i + '" aria-selected="' + (i === picker.at) + '"><span>' + NM.esc(o.label) + '</span><span class="meta">' + NM.esc(o.detail || "") + "</span></button>";
    }).join("");
  }
  function show(area, kind, opts) {
    picker.opts = opts; picker.at = 0;
    if (!opts.length) { closePicker(); return; }
    paintPicker(area, kind);
  }
  /* A [[link]] cannot carry | [ ] or a line break: "[[Plan|Q3]]" names "Plan" shown as "Q3", so such titles are not offered. */
  function linkable(title) { return !/[\[\]|\n]/.test(title); }
  /* links: { head, create } — a page where a new note makes no sense (a chat) turns Create off. */
  function suggest(area, query, links) {
    var mine = ++picker.seq;
    picker.links = links || null;
    var make = function (items) {
      if (mine !== picker.seq) return;
      // The link carries the title as it reads ("Roadmap" for "**Roadmap**"); the server matches either.
      var opts = items.filter(function (i) { return linkable(NM.plainTitle(i.title)); }).slice(0, 6).map(function (i) { var shown = NM.plainTitle(i.title); return { label: shown, detail: i.is_task ? "Task" : "Note", insert: "[[" + shown + "]]" }; });
      var exact = items.some(function (i) { return NM.plainTitle(i.title).toLowerCase() === query.trim().toLowerCase(); });
      if (query.trim() && linkable(query) && !exact && !(links && links.create === false)) opts.push({ label: "Create note “" + query.trim() + "”", detail: "New", insert: "[[" + query.trim() + "]]", create: query.trim() });
      show(area, "link", opts);
    };
    if (!query.trim()) { make([]); return; }
    NM.server.queries.search(query, 8, "off").then(function (d) { make(d.items); }).catch(function () { closePicker(); });
  }
  function suggestPeople(area, query, people, mentionText) {
    var mine = ++picker.seq, q = query.trim().toLowerCase();
    people().then(function (r) {
      if (mine !== picker.seq) return;
      var opts = r.items.filter(function (p) {
        return NM.canMention(p) && (!q || p.name.toLowerCase().indexOf(q) !== -1 || (p.detail || "").toLowerCase().indexOf(q) !== -1);
      }).slice(0, 8).map(function (p) { return { label: p.name, detail: p.detail, person: p, insert: mentionText ? mentionText(p) : NM.mentionToken(p) + " " }; });
      show(area, "mention", opts);
    }).catch(function () { closePicker(); });
  }
  function choose(area, i, opts) {
    var o = picker.opts[i], trig = openTrigger(area);
    if (!o || !trig) { closePicker(); return Promise.resolve(); }
    var after = area.value.slice(area.selectionStart);
    var done = function () {
      area.value = area.value.slice(0, trig.start) + o.insert + after;
      area.selectionStart = area.selectionEnd = trig.start + o.insert.length;
      if (o.person && opts && opts.onMention) opts.onMention(o.person);
      closePicker(); area.focus();
      area.dispatchEvent(new Event("input", { bubbles: true }));
    };
    if (!o.create) { done(); return Promise.resolve(); }
    return NM.server.items.create({ title: o.create, is_task: false }).then(function () { NM.toast(NM.addedText({ title: o.create, is_task: false })); done(); if (opts && opts.onCreated) opts.onCreated(); }).catch(function (e) { closePicker(); NM.reportError(e); });
  }
  // Each editor's options, by its textarea; a textarea that is thrown away (a closed note, a saved comment) goes too.
  var attached = new WeakMap();
  // One handler for the whole page: a pick in the open picker goes to the textarea the picker belongs to.
  document.addEventListener("mousedown", function (e) {
    var b = e.target.closest && e.target.closest("[data-pick-i]");
    if (b && picker.box && picker.area && attached.has(picker.area)) { e.preventDefault(); choose(picker.area, parseInt(b.getAttribute("data-pick-i"), 10), attached.get(picker.area)); }
  });
  function attachPicker(area, opts) {
    if (attached.has(area)) return;
    attached.set(area, opts);
    var people = opts && opts.people;
    area.addEventListener("input", function () {
      var t = openTrigger(area);
      if (!t || (t.kind === "mention" && !people)) { if (picker.area === area || !picker.area) closePicker(); return; }
      clearTimeout(picker.timer);
      picker.timer = setTimeout(function () { if (t.kind === "link") suggest(area, t.query, opts && opts.links); else suggestPeople(area, t.query, people, opts.mentionText); }, 120);
    });
    area.addEventListener("keydown", function (e) {
      if (!picker.box || picker.area !== area) return;
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closePicker(); }
      else if (e.key === "ArrowDown") { e.preventDefault(); picker.at = (picker.at + 1) % picker.opts.length; paintPicker(area, openTrigger(area).kind); }
      else if (e.key === "ArrowUp") { e.preventDefault(); picker.at = (picker.at - 1 + picker.opts.length) % picker.opts.length; paintPicker(area, openTrigger(area).kind); }
      else if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); choose(area, picker.at, opts); }
    });
    area.addEventListener("blur", function () { setTimeout(function () { if (document.activeElement !== area && picker.area === area) closePicker(); }, 150); });
  }

  NM.bodyEditor = {
    toolsHtml: function (textareaId) {
      return '<div class="note-tools" role="toolbar" aria-label="Insert" data-for="' + NM.esc(textareaId) + '">' +
        '<button type="button" class="btn" data-insert="[[" aria-label="Link to an item or note">[[</button>' +
        '<button type="button" class="btn" data-insert="- [ ] " aria-label="Add a checkbox">&#9745;</button>' +
        '<button type="button" class="btn" data-insert="#" aria-label="Add a tag">#</button>' +
        '<button type="button" class="btn" data-insert="@" aria-label="Mention">@</button></div>';
    },
    attach: function (area, opts) { attachPicker(area, opts); },
    /* An edit-in-place session (the item page's body, a note on the Notes page): Esc finishes it, Ctrl or Cmd+S
       saves at once, and a pointer or focus anywhere outside ``root()`` finishes it too. The editor's own menus
       (the [[ and @ pickers), dialogs and toasts are not "outside". An Esc a picker already took is left to it.
       opts: {root: () => Element, open: () => bool, finish: (refocus) => void, saveNow: () => void}. */
    session: function (opts) {
      function outside(el) { var root = opts.root(); return !(root && root.contains(el)) && !el.closest(".menu, [role=listbox], dialog, .toast"); }
      document.addEventListener("keydown", function (e) {
        if (!opts.open() || !opts.root().contains(e.target)) return;
        if (e.key === "Escape" && !e.defaultPrevented) { e.preventDefault(); opts.finish(true); }
        else if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "s") { e.preventDefault(); opts.saveNow(); }
      });
      document.addEventListener("pointerdown", function (e) { if (opts.open() && outside(e.target)) opts.finish(false); });
      document.addEventListener("focusin", function (e) { if (opts.open() && outside(e.target)) opts.finish(false); });
    },
    /* The save engine of every body editor (the Notes page, the item page). What is typed saves itself a second
       after typing stops (soon), and at once on blur, Ctrl+S and finishing (save). Saves run one after another, and
       each is sent with the version it was typed on, so one that finds a newer version is a conflict, never an
       overwrite. The text is read when the save is asked for: opening another note right after typing never
       loses it. opts: read() the text to save now or null; skip(text) nothing to send (the page may say why);
       fields(text) and base(text) what is sent; saving(text), saved(text, updated_at), conflict(text, error),
       failed(text, error) what the page shows. */
    autosave: function (opts) {
      var timer = null, inflight = Promise.resolve();
      function save(text) {
        clearTimeout(timer);
        text = text || opts.read();
        inflight = inflight.then(function () {
          if (!text || opts.skip(text)) return null;
          opts.saving(text);
          var body = opts.fields(text);
          body.expected_updated_at = opts.base(text);
          return NM.server.items.edit(text.id, body).then(function (r) {
            opts.saved(text, (r.item && r.item.updated_at) || r.updated_at);
          }).catch(function (e) { return e.status === 409 ? opts.conflict(text, e) : opts.failed(text, e); });
        });
        return inflight;
      }
      return {
        save: save,
        soon: function () { clearTimeout(timer); timer = setTimeout(function () { save(); }, AUTOSAVE_MS); },
        cancel: function () { clearTimeout(timer); },
        // The saves asked for so far, settled (finishing waits for them before its own).
        idle: function () { return inflight; },
      };
    },
    /* A session that changed the text ends with one toast naming the item; Undo runs restore(), which puts the text
       from before the session back. */
    finished: function (title, changed, restore) {
      if (!changed) return;
      NM.toast("Saved: " + NM.plainTitle(title), function () {
        Promise.resolve().then(restore).catch(function (e) { NM.reportError(e); });
      });
    },
    /* The choices after a save found a newer version, the same on every editor (Keep both is the safe one, so it is
       first): Keep both puts their text, a rule, then yours; Keep mine replaces theirs; Keep theirs drops yours. */
    conflictChoices: function () {
      return '<button type="button" class="btn primary" data-keep="both">Keep both</button>' +
        '<button type="button" class="btn" data-keep="mine">Keep mine</button>' +
        '<button type="button" class="btn quiet" data-keep="theirs">Keep theirs</button>';
    },
    kept: function (theirs, mine, kind) { return kind === "both" ? String(theirs || "").trimEnd() + "\n\n---\n\n" + mine : mine; },
    keptText: function (kind, title) { return (kind === "both" ? "Kept both versions: " : "Kept yours: ") + NM.plainTitle(title); },
  };
})();
