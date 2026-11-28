/* The body editor shared by the Notes page and the item page: an insert toolbar ([[ link, checkbox, #, @) and the
 * [[ picker that suggests items and offers to create a note. attach() wires one textarea; toolsHtml() draws the
 * toolbar that acts on the textarea with the given id. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});
  var $ = function (id) { return document.getElementById(id); };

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
  function choose(area, i, opts) {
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
    return NM.api("/api/v1/items", { body: { title: o.insert, is_task: false } }).then(function () { NM.toast(NM.addedText({ title: o.insert, is_task: false })); done(); if (opts && opts.onCreated) opts.onCreated(); }).catch(function (e) { $("note-err").textContent = e.message; closePicker(); });
  }
  function attachPicker(area, opts) {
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
      else if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); choose(area, picker.at, opts); }
    });
    area.addEventListener("blur", function () { setTimeout(function () { if (document.activeElement !== area) closePicker(); }, 150); });
    document.addEventListener("mousedown", function (e) {
      var b = e.target.closest && e.target.closest("[data-pick-i]");
      if (b && picker.box) { e.preventDefault(); choose(area, parseInt(b.getAttribute("data-pick-i"), 10), opts); }
    });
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
  };
})();
