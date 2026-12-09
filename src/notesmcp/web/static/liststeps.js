/* Stepping through a list from the item and record pages: what each list remembers as it paints, and
   the "Back to list  < 4 of 37 >" control with its keys. Loaded after ds.js and api.js. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});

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
})();
