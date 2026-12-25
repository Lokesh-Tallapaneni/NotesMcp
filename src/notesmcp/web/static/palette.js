/* The command palette, the hover card and the keyboard map. Loaded after ds.js. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});
  var empty = NM.isEmpty;

  /* Welcome's "Jump anywhere" step: done once search has been opened in this browser, from the palette
     or the Search page (where a phone's header icon leads). */
  var SEARCH_USED = "nm-search-used";
  NM.searchUsed = function () { try { return localStorage.getItem(SEARCH_USED) === "1"; } catch (_) { return false; } };
  NM.noteSearchUsed = function () {
    if (NM.searchUsed()) return;
    try { localStorage.setItem(SEARCH_USED, "1"); } catch (_) { /* nothing to keep it in */ }
    document.dispatchEvent(new CustomEvent("nm:search-used"));
  };

  /* One sentence for a sync's results, the same on the palette and the Sources page.
     With ``name`` it describes that source; otherwise it counts every outcome. */
  NM.syncSummary = function (results, name) {
    var res = results || {};
    if (name) {
      var r = res[name] || {}, n = r.items_upserted || 0;
      return { ok: "Synced " + n + (n === 1 ? " item" : " items"), running: "Sync running in the background", not_configured: "Not connected: connect it first", partial: "Partly synced; run again to continue", failed: "Sync failed: " + (r.error || "see logs") }[r.outcome] || String(r.outcome);
    }
    // A source nobody connected had nothing to sync, so it is not an outcome to report.
    var names = Object.keys(res).filter(function (k) { return res[k] && res[k].outcome !== "not_configured"; });
    if (!names.length) return "Nothing to sync: no source is connected";
    var count = function (o) { return names.filter(function (k) { return res[k] && res[k].outcome === o; }).length; };
    if (count("running")) return "Sync running in the background";
    var parts = [count("ok") + " synced"];
    if (count("partial")) parts.push(count("partial") + " partly synced");
    if (count("failed")) parts.push(count("failed") + " failed");
    return parts.join(", ");
  };


  /* --- command palette (⌘K / Ctrl+K and the sidebar button) ----------------------------- */
  function wirePalette() {
    var dlg = document.getElementById("palette");
    if (!dlg || typeof dlg.showModal !== "function") return;
    var input = document.getElementById("palette-input");
    var list = document.getElementById("palette-list");
    var preview = document.getElementById("palette-preview");
    var hint = document.getElementById("palette-hint");
    var items = [], active = 0, timer = null, seq = 0, views = {}, infos = {};
    var ctx = { ids: [] }, ctxView = null, mode = null;
    var GROUPS = { recent: "Recent", more: "More", action: "Actions", choice: "Choose", top: "Top result", item: "Items", note: "Notes", run: "Search", scope: "Go to", project: "Projects", tag: "Tags", source: "Sources", command: "Commands", person: "People", create: "Create" };
    function ordered(list) {
      var order = ["action", "choice", "recent", "run", "top", "item", "note", "scope", "project", "tag", "source", "person", "command", "create", "more"];
      return list.slice().sort(function (a, b) { return order.indexOf(a.group || a.kind) - order.indexOf(b.group || b.kind); });
    }
    function showPreview(it) {
      // Only items and notes have an item preview; a project entry's id is not an item id.
      var has = !!(it && it.id && (it.kind === "item" || it.kind === "note"));
      dlg.classList.toggle("has-preview", has);
      preview.hidden = !has;
      if (!has) return;
      var v = views[it.id];
      if (!v) {
        preview.innerHTML = '<div class="skeleton s-69a0fd5"></div>';
        NM.watchSkeleton(preview.firstChild);
        NM.server.items.view(it.id).then(function (d) {
          views[it.id] = d;
          if (items[active] && items[active].id === it.id) showPreview(it);
        }).catch(function () { preview.innerHTML = '<p class="muted">No preview.</p>'; });
        return;
      }
      var due = v.status === "overdue" ? '<span class="pill due-over">' + NM.overdueLabel(v.days_overdue) + "</span>" : v.item.due_at ? '<span class="pill">Due ' + NM.esc(NM.day(v.item.due_at)) + "</span>" : "";
      var body = NM.plainText(v.item.body, 180);
      preview.innerHTML = '<div class="meta">Preview</div><div class="s-f1a3baf">' + (v.item.is_task ? NM.status(v.status) : "") + '<b class="s-1444c6e">' + NM.title(v.item.title) + "</b></div>" + due + (body ? '<p class="s-f4e719a">' + NM.esc(body) + "</p>" : "") +
        '<dl class="meta s-c678d60"><dt>Source</dt><dd class="s-ff86846">' + NM.esc(NM.srcName(v.source)) + "</dd>" + (v.project_name ? "<dt>Project</dt><dd class=\"s-ff86846\">" + NM.esc(v.project_name) + "</dd>" : "") + (v.tag_names.length ? "<dt>Tags</dt><dd class=\"s-ff86846\">" + v.tag_names.map(function (t) { return "#" + NM.esc(t); }).join(" ") + "</dd>" : "") + "</dl>";
    }
    function paint() {
      if (!items.length) { list.innerHTML = '<li class="empty">No matches.</li>'; showPreview(null); return; }
      var last = null;
      list.innerHTML = items.map(function (it, i) {
        var head = "";
        var grp = it.group || it.kind;
        if (grp !== last) { last = grp; head = '<li role="presentation" class="pal-group">' + (GROUPS[grp] || grp) + "</li>"; }
        var icon = it.kind === "item" ? NM.status(infos[it.id] ? infos[it.id].status : "open") : it.kind === "note" ? NM.noteIcon() : "";
        // A page row borrows the sidebar's icon for that page, so the two read as one map.
        var nav = !icon && it.href && it.href.charAt(0) === "/" ? document.querySelector('.side .nav-link[href="' + CSS.escape(it.href) + '"] svg') : null;
        if (nav) icon = nav.outerHTML;
        var sub = it.kind === "item" || it.kind === "note" ? (NM.sourceNames && NM.sourceNames.length > 1 ? NM.srcName(it.sub || "") : "") : it.sub || "";
        return head + '<li role="option" class="pal-row" id="pal-opt-' + i + '" data-i="' + i + '" aria-selected="' + (i === active) + '"><span class="pal-ico" aria-hidden="true">' + icon + '</span><span class="s-09ab059">' + (it.kind === "item" || it.kind === "note" ? NM.title(it.label) : NM.esc(it.label)) + '</span><span class="meta">' + NM.esc(sub) + "</span></li>";
      }).join("");
      var cur = list.querySelector('[aria-selected="true"]');
      if (cur && cur.scrollIntoView) cur.scrollIntoView({ block: "nearest" });
      // Tells a screen reader which option is highlighted while focus stays in the box.
      if (cur) input.setAttribute("aria-activedescendant", cur.id); else input.removeAttribute("aria-activedescendant");
      showPreview(items[active]);
    }
    /* An arrow key moves the highlight between two rows; the list itself is not rebuilt. */
    function moveActive(next) {
      var prior = list.querySelector('[aria-selected="true"]');
      active = next;
      var cur = list.querySelector('.pal-row[data-i="' + active + '"]');
      if (!cur) { paint(); return; }
      if (prior) prior.setAttribute("aria-selected", "false");
      cur.setAttribute("aria-selected", "true");
      if (cur.scrollIntoView) cur.scrollIntoView({ block: "nearest" });
      input.setAttribute("aria-activedescendant", cur.id);
      showPreview(items[active]);
    }
    function query() {
      var mine = ++seq;
      // The line on what to type helps only before typing.
      hint.hidden = !!(mode || input.value.trim());
      if (mode) {
        mode.choices(input.value).then(function (choices) {
          if (mine !== seq) return;
          items = choices.map(function (c) { return { kind: "choice", group: "choice", label: c.label, sub: c.sub, value: c.value, href: "#" }; });
          active = 0; paint();
        }).catch(function () { items = []; paint(); });
        return;
      }
      NM.server.palette.search(input.value).then(function (d) {
        if (mine !== seq) return;
        var found = d.items, firstHit = -1;
        if (input.value.trim() && !/^[>@#]/.test(input.value.trim())) {
          for (var k = 0; k < found.length; k++) { if (found[k].kind === "item" || found[k].kind === "note") { firstHit = k; break; } }
          if (firstHit !== -1) found[firstHit] = Object.assign({}, found[firstHit], { top: true });
        }
        var acts = NM.paletteActions.entries(ctx, ctxView, input.value);
        // Before anything is typed: the items opened lately, then the screens the server lists.
        if (!input.value.trim()) acts = acts.concat(NM.recentItems(window.localStorage).list().map(function (r) { return { kind: r.is_task ? "item" : "note", group: "recent", id: r.id, label: r.title, sub: "", href: "/item/" + encodeURIComponent(r.id) }; }));
        // Near the end (See all stays last), so Enter still opens the top hit; with no hits Enter creates the task.
        var typed = input.value.trim();
        var create = NM.quickAdd && NM.quickAdd.offers(typed) ? [{ kind: "create", group: "create", label: "Create task “" + typed + "”", action: "create-task", text: typed, href: "#" }] : [];
        items = ordered(acts.concat(found.map(function (x) { return x.top ? Object.assign({}, x, { kind: x.kind, group: "top" }) : x; }), create)); active = 0; paint();
        var ids = items.filter(function (x) { return x.kind === "item" && x.id; }).map(function (x) { return x.id; });
        if (ids.length) NM.statuses(ids).then(function (found2) { if (mine === seq) { infos = found2; paint(); } });
      }).catch(function () { items = []; paint(); });
    }
    function open() {
      input.value = ""; mode = null; input.placeholder = PLACEHOLDER;
      ctx = NM.paletteActions.context(); ctxView = null;
      // With one item in scope, its view decides whether to offer Complete or Reopen, Pin or Unpin.
      if (ctx.ids.length === 1) {
        var asked = ctx.ids[0];
        NM.server.items.view(asked).then(function (view) {
          if (ctx.ids[0] !== asked) return;
          ctxView = view;
          ctx.title = view.item.title;
          if (!mode) query();
        }).catch(function () { /* the actions still show, without the state-specific wording */ });
      }
      dlg.showModal(); query(); input.focus();
      NM.noteSearchUsed();
    }
    var ui = { close: function () { dlg.close(); }, mode: function (spec) { mode = spec; input.value = ""; input.placeholder = spec.placeholder; input.focus(); query(); } };
    /* Opens the palette straight into one action (the item page's "Set" buttons use it). */
    NM.runPaletteAction = function (id) { open(); NM.paletteActions.run(id, ctx, ui); };
    /* Opens the palette as a chooser: spec is {placeholder, choices(typed) -> Promise, apply(value)}. */
    NM.paletteChoose = function (spec) {
      open();
      ui.mode(Object.assign({}, spec, { apply: function (value) { dlg.close(); spec.apply(value); } }));
    };
    function runCommand(id, row) {
      dlg.close();
      // Through quick add, so date, tag, priority and project words in the text still apply.
      if (id === "create-task") NM.quickAdd.session().submit(row.text, {}).then(function (item) { if (item) NM.quickAdd.announce(item); }).catch(function (err) { NM.reportError(err); });
      else if (id === "new-item") { var b = document.querySelector("[data-new-item]"); if (b) b.click(); }
      else if (id === "shortcuts") { var km = document.getElementById("keymap"); if (km && km.showModal) km.showModal(); }
      else if (id === "create-key") location.href = "/settings?tab=keys";
      else if (id === "sync-all") NM.server.sources.sync().then(function (r) { NM.toast(NM.syncSummary(r.results)); NM.refreshNav(); }).catch(function (err) { NM.toast(err.message); });
    }
    function go(i, newTab) {
      if (!items[i]) return;
      if (items[i].kind === "choice") { if (mode) mode.apply(items[i].value); return; }
      if (items[i].paletteAction) { NM.paletteActions.run(items[i].paletteAction, ctx, ui); return; }
      if (items[i].action) { runCommand(items[i].action, items[i]); return; }
      if (newTab) window.open(items[i].href, "_blank", "noopener");
      else location.href = items[i].href;
    }
    var PLACEHOLDER = input.getAttribute("placeholder") || "";
    var btn = document.getElementById("search-jump");
    if (btn) btn.addEventListener("click", function (e) { e.preventDefault(); open(); });
    document.addEventListener("keydown", function (e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); if (dlg.open) dlg.close(); else open(); }
    });
    input.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(query, 120); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { e.preventDefault(); moveActive(Math.min(items.length - 1, active + 1)); }
      else if (e.key === "ArrowUp") { e.preventDefault(); moveActive(Math.max(0, active - 1)); }
      else if (e.key === "Enter") { e.preventDefault(); go(active, e.ctrlKey || e.metaKey); }
      else if (e.key === "Backspace" && mode && !input.value) { mode = null; input.placeholder = PLACEHOLDER; query(); }
    });
    list.addEventListener("click", function (e) { var li = e.target.closest("[data-i]"); if (li) go(parseInt(li.getAttribute("data-i"), 10)); });
    dlg.addEventListener("click", function (e) { if (e.target === dlg) dlg.close(); });
  }

  /* --- hover card: preview a linked item without leaving the page ------------------------------ */
  function wireHoverCard() {
    var cache = {}, timer = null, card = null, over = false, current = null;
    function hide() { clearTimeout(timer); if (card) { card.remove(); card = null; } current = null; }
    function linkOf(t) { return t.closest && t.closest('.body a[href^="/item/"]:not(.unresolved)'); }
    function render(a, v) {
      if (current !== a) return;
      var i = v.item, r = v.relationships || {}, bits = [];
      if (v.project_name) bits.push(NM.esc(v.project_name));
      bits.push(NM.refTag(i.ref), NM.srcTag(v.source));
      var due = v.status === "overdue" ? '<span class="due-over">' + NM.overdueLabel(v.days_overdue) + "</span>" : i.due_at ? "Due " + NM.esc(NM.day(i.due_at)) : "";
      var waits = (r.waits_on || []).length ? '<div class="s-132aa5b">Waits on ' + r.waits_on.slice(0, 3).map(function (n) { return NM.title(n.title); }).join(", ") + "</div>" : "";
      if (!card) { card = document.createElement("div"); card.className = "menu hover-card"; card.setAttribute("role", "tooltip"); card.id = "hover-card"; document.body.appendChild(card); card.addEventListener("mouseenter", function () { over = true; }); card.addEventListener("mouseleave", function () { over = false; hide(); }); }
      card.innerHTML = '<div class="hstack center">' + (i.is_task ? NM.status(v.status) : "") + "<b>" + NM.title(i.title) + '</b></div><div class="meta s-557d84c">' + bits.filter(Boolean).join(" · ") + "</div>" + waits + (due ? '<div class="meta">' + due + "</div>" : "");
      var rect = a.getBoundingClientRect();
      card.style.left = Math.max(8, Math.min(window.innerWidth - card.offsetWidth - 8, rect.left)) + "px";
      card.style.top = Math.min(window.innerHeight - card.offsetHeight - 8, rect.bottom + 6) + "px";
    }
    function show(a) {
      current = a;
      var id = a.getAttribute("href").split("/")[2];
      if (cache[id]) { render(a, cache[id]); return; }
      NM.server.items.view(id).then(function (v) { cache[id] = v; render(a, v); }).catch(function () { hide(); });
    }
    document.addEventListener("mouseover", function (e) {
      var a = linkOf(e.target);
      if (!a || a === current) return;
      hide(); current = a;
      timer = setTimeout(function () { show(a); }, 400);
    });
    document.addEventListener("mouseout", function (e) {
      var a = linkOf(e.target);
      if (!a) return;
      clearTimeout(timer);
      setTimeout(function () { if (!over) hide(); }, 120);
    });
    document.addEventListener("keydown", function (e) {
      var a = linkOf(document.activeElement);
      if (e.key === " " && a) { e.preventDefault(); show(a); }
      else if (e.key === "Escape" && card) { e.preventDefault(); hide(); }
    });
    document.addEventListener("focusout", function () { if (!over) hide(); });
  }

  /* --- keyboard map: ? lists every shortcut ---------------------------------------------- */
  function wireKeymap() {
    var dlg = document.getElementById("keymap");
    if (!dlg || typeof dlg.showModal !== "function") return;
    document.addEventListener("keydown", function (e) {
      if (e.key === "?" && !NM.isTyping(e) && !e.metaKey && !e.ctrlKey && !e.altKey) {
        e.preventDefault();
        dlg.showModal();
      }
    });
    dlg.addEventListener("click", function (e) { if (e.target === dlg || e.target.closest("[data-close-keymap]")) dlg.close(); });
    document.addEventListener("click", function (e) { if (e.target.closest && e.target.closest("[data-open-keymap]")) dlg.showModal(); });
  }
  NM.wirePalette = wirePalette;
  NM.wireHoverCard = wireHoverCard;
  NM.wireKeymap = wireKeymap;
})();
