/* Lists: J and K on a list page; from the item and record pages what each list remembers as it paints,
   with the "Back to list  < 4 of 37 >" control and its keys; NM.reconcile, which updates a list by
   row id; and NM.dimWhile / NM.debounce, how a list waits for the server. Loaded after ds.js and api.js. */
(function () {
  "use strict";

  var NM = (window.NM = window.NM || {});

  /* The old list dims in place while the server answers (UI rule: a search or filter never moves the
     page), and a screen reader is told the region is busy. The newest call on a host owns the dimming,
     so an older answer arriving late never undims a newer search. Returns ``promise``. */
  NM.dimWhile = function (host, promise) {
    if (!host) return promise;
    var mine = {};
    host._dimmedBy = mine;
    host.classList.add("is-searching");
    host.setAttribute("aria-busy", "true");
    var settle = function () { if (host._dimmedBy === mine) NM.undim(host); };
    promise.then(settle, settle);
    return promise;
  };
  /* Stop dimming now (the list was put back without asking the server); answers still on their way
     no longer undim it. */
  NM.undim = function (host) {
    if (!host) return;
    host._dimmedBy = null;
    host.classList.remove("is-searching");
    host.removeAttribute("aria-busy");
  };
  /* ``fn`` once typing (or any burst of calls) pauses for ``ms``; ``cancel()`` drops a pending call. */
  NM.debounce = function (fn, ms) {
    var timer = null;
    var run = function () {
      var self = this, args = arguments;
      clearTimeout(timer);
      timer = setTimeout(function () { timer = null; fn.apply(self, args); }, ms);
    };
    run.cancel = function () { clearTimeout(timer); timer = null; };
    return run;
  };
  // How long typing pauses before a list asks the server again.
  NM.TYPING_PAUSE_MS = 150;

  /* The list a detail page was opened from. Each list saves the ids it shows (in this tab) when it
     paints, so the item and record pages can step to the previous and next one. A page reached
     another way (a link elsewhere, the palette, a typed address) finds no list and draws no arrows. */
  var LIST_KEY = "nm-list", LIST_CAP = 2000;
  function readList() {
    try { var v = sessionStorage.getItem(LIST_KEY); return v ? JSON.parse(v) : null; } catch (_) { return null; }
  }
  function saveList(list) { try { sessionStorage.setItem(LIST_KEY, JSON.stringify(list)); } catch (_) { /* no storage: no arrows */ } }
  function pathOf(url) { var m = /^[a-z]+:\/\/[^/]+(\/[^?#]*)/i.exec(url || ""); return m ? m[1] : ""; }
  NM.listContext = {
    /* ``more`` reads the next page: {call: "tasks.view", arg: {...}, cursor} names NM.server.tasks.view. */
    remember: function (ids, total, more) {
      var loc = window.location;
      saveList({
        path: loc.pathname, url: loc.pathname + loc.search, ids: ids.slice(0, LIST_CAP),
        total: Math.max(total || 0, ids.length), more: ids.length < LIST_CAP && more && more.cursor ? more : null,
      });
    },
    /* Where ``id`` sits in the list this page came from, or null when it did not come from one. */
    around: function (id) {
      var list = readList(), i = list ? list.ids.indexOf(id) : -1;
      if (i < 0) return null;
      var from = pathOf(document.referrer), step = /^\/(?:item|record)\/([^/]+)$/.exec(from);
      if (from !== list.path && !(step && list.ids.indexOf(decodeURIComponent(step[1])) >= 0)) return null;
      var last = i === list.ids.length - 1;
      return {
        prev: i > 0 ? list.ids[i - 1] : null, next: last ? null : list.ids[i + 1], more: last && !!list.more,
        index: i + 1, total: list.total, listUrl: list.url,
      };
    },
    /* Reads the list's next page into the saved ids; answers whether any were added. */
    loadMore: function () {
      var list = readList(), more = list && list.more, call = more ? more.call.split(".") : [];
      var read = more && NM.server && NM.server[call[0]] && NM.server[call[0]][call[1]];
      if (!read) return Promise.resolve(false);
      return read(Object.assign({}, more.arg, { cursor: more.cursor })).then(function (page) {
        var had = list.ids.length, seen = {};
        list.ids.forEach(function (x) { seen[x] = true; });
        page.items.forEach(function (row) { if (!seen[row.id] && list.ids.length < LIST_CAP) { seen[row.id] = true; list.ids.push(row.id); } });
        list.more = page.next_cursor && list.ids.length < LIST_CAP ? Object.assign({}, more, { cursor: page.next_cursor }) : null;
        list.total = Math.max(page.total || 0, list.total, list.ids.length);
        saveList(list);
        return list.ids.length > had;
      });
    },
  };

  /* "Back to list ‹ 4 of 37 ›" on a detail page, with [ ] (or K J) to step; hidden without a list. */
  NM.listPager = function (host, id, urlOf) {
    var at = NM.listContext.around(id);
    host.hidden = !at;
    if (!at) { host.innerHTML = ""; return; }
    var forward = !!(at.next || at.more);
    host.innerHTML = '<a class="link" href="' + NM.esc(at.listUrl) + '">Back to list</a>' +
      '<button type="button" class="btn quiet" data-list-step="-1" aria-label="Previous"' + (at.prev ? "" : " disabled") + ">‹</button>" +
      '<span class="meta" aria-live="polite">' + at.index + " of " + at.total + "</span>" +
      '<button type="button" class="btn quiet" data-list-step="1" aria-label="Next"' + (forward ? "" : " disabled") + ">›</button>";
    function go(step) {
      if (step < 0) { if (at.prev) window.location.assign(urlOf(at.prev)); return; }
      if (at.next) { window.location.assign(urlOf(at.next)); return; }
      if (!at.more) return;
      var button = host.querySelector('[data-list-step="1"]');
      NM.withBusy(button, NM.listContext.loadMore()).then(function () {
        at = NM.listContext.around(id) || at;
        if (at.next) window.location.assign(urlOf(at.next));
        else NM.listPager(host, id, urlOf);
      }, function (e) { NM.reportError(e); });
    }
    host.onclick = function (e) {
      var b = e.target.closest && e.target.closest("[data-list-step]");
      if (b && !b.disabled) go(+b.getAttribute("data-list-step"));
    };
    if (host.getAttribute("data-keys")) return;
    host.setAttribute("data-keys", "1");
    document.addEventListener("keydown", function (e) {
      if (host.hidden || e.ctrlKey || e.metaKey || e.altKey || NM.isTyping(e)) return;
      var step = { "[": -1, k: -1, "]": 1, j: 1 }[e.key];
      if (!step) return;
      e.preventDefault();
      go(step);
    });
  };

  /* J and K move focus between the rows of a list page (to the row's link, so Enter opens it) and mark that row
     with the cursor bar (.kb-cursor, a class: aria-current already means "the open one" on some lists); X completes the row.
     ``rows()`` returns the current row elements. Pages with their own cursor (Tasks, Inbox, Review) do not use this. */
  NM.listKeys = function (rows) {
    document.addEventListener("keydown", function (e) {
      if ((e.key !== "j" && e.key !== "k") || e.metaKey || e.ctrlKey || e.altKey || NM.isTyping(e)) return;
      var list = rows();
      if (!list.length) return;
      var at = list.findIndex(function (r) { return r === document.activeElement || r.contains(document.activeElement); });
      var next = list[Math.max(0, Math.min(list.length - 1, at === -1 ? 0 : at + (e.key === "j" ? 1 : -1)))];
      // The row's link first, so Enter opens it on every list; a row's Complete is X, never Enter.
      var target = next.matches("a,button,input,[tabindex]") ? next : next.querySelector("a[href]") || next.querySelector("a,button,input");
      if (!target) return;
      e.preventDefault();
      list.forEach(function (r) { r.classList.toggle("kb-cursor", r === next); });
      target.focus();
      if (next.scrollIntoView) next.scrollIntoView({ block: "nearest" });
    });
    // The bar follows focus: once focus leaves the row (a click elsewhere, Tab), the bar goes too.
    document.addEventListener("focusin", function (e) {
      document.querySelectorAll(".kb-cursor").forEach(function (r) { if (!r.contains(e.target)) r.classList.remove("kb-cursor"); });
    });
    document.addEventListener("keydown", function (e) {
      if (e.key !== "x" || e.metaKey || e.ctrlKey || e.altKey || NM.isTyping(e)) return;
      var row = rows().filter(function (r) { return r.contains(document.activeElement); })[0];
      var done = row && row.querySelector('[data-act="done"], [data-done]');
      if (!done) return;
      e.preventDefault();
      done.click();
    });
  };

  /* The lines a text edit took out and put in, for a person deciding whether to keep it: lines both
     versions hold and blank lines are left off, and each side is cut to ``max`` lines with a count of the rest. */
  NM.changedLines = function (before, after, max) {
    var cap = max || 3;
    var linesOf = function (text) { return String(text || "").split("\n").map(function (l) { return l.trim(); }).filter(Boolean); };
    var b = linesOf(before), a = linesOf(after);
    var side = function (lines, other) {
      var held = new Map();
      other.forEach(function (l) { held.set(l, (held.get(l) || 0) + 1); });
      var said = lines.filter(function (l) { var n = held.get(l) || 0; if (n) held.set(l, n - 1); return !n; });
      return { lines: said.slice(0, cap).map(function (l) { return NM.clip(l, 200); }), more: Math.max(0, said.length - cap) };
    };
    return { removed: side(b, a), added: side(a, b) };
  };

  /* Keeps a person's place in a list whose rows leave as they are dealt with. ``mark(row)`` when an action on a row
     starts; ``settle()`` after each paint: once that row has gone and focus went with it, the row that took its
     place (else the last one) gets it. A click elsewhere on the page gives the place up. */
  NM.keepPlace = function (host, rows) {
    var row = null, key = null, at = -1;
    document.addEventListener("pointerdown", function (e) {
      if (row && !row.contains(e.target) && !(e.target.closest && e.target.closest(".menu, dialog, .toast-stack"))) row = null;
    }, true);
    return {
      mark: function (el) { row = el; key = rowKey(el); at = rows().indexOf(el); },
      settle: function () {
        var list = rows(), active = document.activeElement;
        if (!row || list.indexOf(row) !== -1) return;
        // The same row drawn again (its text changed) is still here: take that one, not its neighbour.
        var same = key && list.filter(function (r) { return rowKey(r) === key; })[0];
        row = null;
        if (active && active !== document.body && !host.contains(active)) return;
        if (active && host.contains(active) && list.some(function (r) { return r.contains(active); })) return;
        var next = same || list[Math.min(Math.max(at, 0), list.length - 1)];
        if (!next) return;
        if (next.hasAttribute("tabindex")) { next.focus(); return; }
        // Rows that are not focused themselves (NM.listKeys): their link, with the cursor's mark.
        var link = next.querySelector("a[href]") || next.querySelector("a,button,input");
        if (link) { next.classList.add("kb-cursor"); link.focus(); }
      },
    };
  };

  /* --- lists that update by id ----------------------------------------------------------------- */
  /* Replace a list's content with ``html`` without redrawing what did not change: rows are matched by their
     key (data-key, data-id, or the id on their first action button), identical rows are left alone (focus and
     scroll stay), new rows fade in, rows that are gone fade out, the rest are moved into place. The first
     paint of a list, and lists without keys, are plain replacements. */
  NM.ROW_EXIT_MS = 120;
  NM.ROW_ANIM_MAX = 8;
  function rowKey(node) {
    var own = node.getAttribute("data-key") || node.getAttribute("data-id");
    if (own) return own;
    var inner = node.querySelector("[data-key],[data-id],[data-accept],[data-done],[data-restore]");
    return inner ? (inner.getAttribute("data-key") || inner.getAttribute("data-id") || inner.getAttribute("data-accept") || inner.getAttribute("data-done") || inner.getAttribute("data-restore")) : null;
  }
  NM.reconcile = function (host, html) {
    // A newer answer replaces a list still fading to its empty state at once.
    if (host.__emptyTimer) {
      clearTimeout(host.__emptyTimer);
      host.__emptyTimer = null;
      Array.prototype.slice.call(host.children).forEach(function (n) { if (n.classList.contains("row-out")) host.removeChild(n); });
    }
    var tpl = document.createElement("template");
    tpl.innerHTML = html;
    var fresh = Array.prototype.slice.call(tpl.content.children);
    var current = Array.prototype.slice.call(host.children).filter(function (n) { return !n.classList.contains("row-out"); });
    var byKey = {};
    current.forEach(function (n) { var k = rowKey(n); if (k) byKey[k] = n; });
    var animate = Object.keys(byKey).length > 0 && fresh.some(function (n) { return rowKey(n); });
    // A change that replaces a screenful (a new search, filter or grouping) swaps in one pass: fading the
    // old rows out while the new ones are inserted would leave both in the page and make it jump.
    var freshKeys = {};
    fresh.forEach(function (n) { var k = rowKey(n); if (k) freshKeys[k] = true; });
    var leaving = Object.keys(byKey).filter(function (k) { return !freshKeys[k]; }).length;
    // The last rows leaving (Complete on the only task left) fade out like any other before the empty state comes in.
    var keyed = Object.keys(byKey).length;
    if (!animate && keyed && keyed <= NM.ROW_ANIM_MAX && !fresh.some(function (n) { return rowKey(n); }) && !NM.reduceMotion()) {
      current.forEach(function (n) {
        if (!rowKey(n)) return;
        n.removeAttribute("data-id");
        n.removeAttribute("data-key");
        n.setAttribute("aria-hidden", "true");
        n.classList.add("row-out");
      });
      host.__emptyTimer = setTimeout(function () { host.__emptyTimer = null; host.innerHTML = html; }, NM.ROW_EXIT_MS);
      return;
    }
    if (!animate || leaving > NM.ROW_ANIM_MAX) { host.innerHTML = html; return; }
    var kept = {}, cursor = null;
    var leavingRow = function (n) { var k = rowKey(n); return !!k && !freshKeys[k] && current.indexOf(n) !== -1; };
    // An unchanged heading or footer is reused, not replaced: replacing it would move every row after it,
    // and a moved row loses keyboard focus.
    var spare = current.filter(function (n) { return !rowKey(n); }), reused = [];
    fresh.forEach(function (next) {
      var k = rowKey(next), existing = k ? byKey[k] : null, node = next;
      if (!k) {
        var at = spare.findIndex(function (n) { return n.isEqualNode(next); });
        if (at !== -1) { node = spare.splice(at, 1)[0]; reused.push(node); }
      }
      if (existing) {
        kept[k] = true;
        if (existing.isEqualNode(next)) node = existing;
        else existing.parentNode.replaceChild(next, existing);
      } else if (k) {
        next.classList.add("row-in");
      }
      var ref = cursor ? cursor.nextSibling : host.firstChild;
      // Step over rows about to leave: moving the next row in front of one would blur it if it has focus.
      while (ref && ref !== node && leavingRow(ref)) ref = ref.nextSibling;
      if (node !== ref) host.insertBefore(node, ref);
      cursor = node;
    });
    var gone = [];
    current.forEach(function (n) {
      var k = rowKey(n);
      if (k && kept[k]) return;
      if (!k && reused.indexOf(n) !== -1) return;
      if (!k || !n.parentNode) { if (n.parentNode) n.parentNode.removeChild(n); return; }
      // A leaving row is no longer a row of the list: it keeps only its look for the fade.
      n.removeAttribute("data-id");
      n.removeAttribute("data-key");
      n.setAttribute("aria-hidden", "true");
      n.classList.add("row-out");
      gone.push(n);
    });
    if (gone.length) setTimeout(function () { closeGaps(host, gone); }, NM.ROW_EXIT_MS);
  };
  /* Remove faded rows; the rows below slide up into the gap (FLIP: measured, moved back, then let go) instead
     of jumping, as Android's rows do. Nodes never move in the DOM, so focus stays where it was. */
  function closeGaps(host, gone) {
    var stay = Array.prototype.filter.call(host.children, function (n) { return gone.indexOf(n) === -1; });
    var slide = !NM.reduceMotion() && stay.length <= 200;
    var before = slide ? stay.map(function (n) { return n.offsetTop; }) : [];
    gone.forEach(function (n) { if (n.parentNode) n.parentNode.removeChild(n); });
    if (!slide) return;
    var moved = [];
    stay.forEach(function (n, i) {
      var dy = before[i] - n.offsetTop;
      if (!dy) return;
      n.style.transition = "none";
      n.style.transform = "translateY(" + dy + "px)";
      moved.push(n);
    });
    if (!moved.length) return;
    void host.offsetHeight;
    moved.forEach(function (n) {
      n.style.transition = "transform var(--t-base) var(--ease)";
      n.style.transform = "";
      n.addEventListener("transitionend", function done(e) {
        if (e.target !== n) return;
        n.style.transition = "";
        n.removeEventListener("transitionend", done);
      });
    });
  }
})();
