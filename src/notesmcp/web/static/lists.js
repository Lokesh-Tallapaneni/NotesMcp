/* Archive: the archived items, a filter searched on the server, rendered in place. */
(function () {
  "use strict";
  var NM = window.NM;
  var host = document.getElementById("list");
  var kind = host.getAttribute("data-kind");
  var state = { items: [], q: "", picked: {} };

  var QUERY = {
    archive: "archived_only=true&compact=true&order_by=updated",
  };
  // The whole archive names the count when it is emptied; pager is the list shown, which a filter
  // swaps for a server search over every archived item, not just the rows already loaded.
  var archive = NM.findItemsPager(QUERY[kind], 200), pager = archive;
  NM.wireLoadMore({ more: function () { return pager.more(); } }, function () { state.items = pager.items; render(); });
  var EMPTY = {
    archive: "Nothing archived.",
  };

  function row(i) {
    var right = "";
    if (kind === "archive") right = '<button class="btn" data-restore="' + NM.esc(i.id) + '">Restore</button>';
    else right = '<span class="meta">' + NM.esc(NM.ago(i.updated_at)) + "</span>";
    var lead = NM.status(i.done ? "done" : "open");
    return '<div class="row s-3877ff1">' + lead + '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(i.id) + '">' + NM.title(i.title, "(untitled)") + "</a>" + '<div class="meta">' + [NM.refTag(i.ref), NM.srcTag(i.source)].filter(Boolean).join(" · ") + "</div></div>" + right + "</div>";
  }

  function render() {
    var emptyButton = document.getElementById("empty-archive");
    if (emptyButton) {
      var nothing = !archive.items.some(function (i) { return i.archived; });
      // An empty archive shows only its empty state: no search box and no Empty archive button.
      emptyButton.hidden = nothing;
      document.getElementById("filter").parentElement.hidden = nothing && !state.q.trim();
    }
    var list = state.items.filter(function (i) { return kind !== "archive" || i.archived; });
    var q = pager !== archive ? state.q.trim() : "", n = String(list.length) + (pager.next ? "+" : "");
    document.getElementById("sub").textContent = q ? n + (n === "1" ? " archived item matches “" : " archived items match “") + q + "”" : n + " archived";
    if (!list.length) { host.innerHTML = '<div class="empty">' + (q ? "No archived items match “" + NM.esc(q) + "”." : EMPTY[kind]) + "</div>" + pager.footer(); renderBar(); return; }
    if (kind === "archive") { renderArchive(list); return; }
    host.innerHTML = list.map(row).join("") + pager.footer();
  }

  function pickedIds() { return Object.keys(state.picked).filter(function (k) { return state.picked[k]; }); }
  function renderBar() {
    var bar = document.getElementById("bulk"), n = pickedIds().length;
    if (!bar) return;
    // The bar lies over the top of the page like the Tasks one, so selecting never moves the list.
    bar.hidden = !n;
    var all = document.getElementById("pick-all"), shown = state.items.length;
    if (all) { all.checked = shown > 0 && n >= shown && state.items.every(function (i) { return state.picked[i.id]; }); all.indeterminate = n > 0 && !all.checked; }
    bar.innerHTML = n ? "<b>" + n + ' selected</b><button class="btn" data-restore-picked>Restore</button><button class="btn" data-delete-picked>Delete for good…</button><button class="btn s-6d00061" data-clear-picked>Clear</button>' : "";
  }
  function renderArchive(list) {
    // The table is built once and its rows are reconciled, so a refresh does not take focus from a row.
    if (!host.querySelector('table.grid tbody')) {
      host.innerHTML = '<table class="grid stack-grid"><thead><tr><th class="s-3872989 pick"><input type="checkbox" id="pick-all" aria-label="Select all shown"></th><th>Item</th><th>Archived by</th><th>When</th><th>Source</th><th>Removed in</th><th></th></tr></thead><tbody></tbody></table><div id="archive-foot"></div>';
    }
    NM.reconcile(host.querySelector('table.grid tbody'), list.map(function (i) {
      return '<tr data-key="' + NM.esc(i.id) + '"><td class="pick"><input type="checkbox" data-pick="' + NM.esc(i.id) + '" aria-label="Select ' + NM.title(i.title, "item") + '"' + (state.picked[i.id] ? " checked" : "") + '></td><td>' + NM.status(i.done ? "done" : "open") + ' <a class="title" href="/item/' + encodeURIComponent(i.id) + '">' + NM.title(i.title, "(untitled)") + '</a></td><td>' + (archivedBy[i.id] ? NM.cellLabel("By") : "") + who(i.id) + '</td><td class="meta">' + NM.cellLabel("Archived") + NM.esc(NM.ago(archivedOn(i))) + '</td><td>' + NM.srcTag(i.source) + '</td><td>' + NM.cellLabel("Removed in") + removedIn(i) + '</td><td class="s-54c2afb"><button class="btn quiet" data-restore="' + NM.esc(i.id) + '">Restore</button></td></tr>';
    }).join(""));
    document.getElementById('archive-foot').innerHTML = pager.footer();
    renderBar();
  }

  var archivedBy = {}, retentionDays = 0;
  // The countdown runs from the archiving; an edit to an archived item does not restart it.
  function archivedOn(i) { return i.archived_at || i.updated_at; }
  function removedIn(i) {
    if (!retentionDays || !NM.can(i, "archive")) return '<span class="meta">—</span>';
    var left = Math.ceil((new Date(archivedOn(i)).getTime() + retentionDays * 864e5 - Date.now()) / 864e5);
    return '<span class="' + (left <= 7 ? "due-over" : "meta") + '">' + Math.max(left, 0) + (left === 1 ? " day" : " days") + "</span>";
  }
  var purge = { ids: null };
  // Emptying deletes every archived local item, loaded or not: the server counts them.
  function localArchivedCount() {
    return NM.server.queries.findItems("archived_only=true&source=local&compact=true&with_total=true&limit=1").then(function (d) { return d.total; });
  }
  function askPurge(ids, emptyAll) {
    if (emptyAll) { localArchivedCount().then(function (n) { openPurge(ids, true, n); }).catch(NM.reportError); return; }
    openPurge(ids, false, ids.length);
  }
  /* Every permanent delete confirms the same way: type the number of items it removes. */
  function openPurge(ids, emptyAll, count) {
    purge = { ids: ids, emptyAll: emptyAll, count: count };
    var d = document.getElementById("purge-dialog"), items = count === 1 ? " item" : " items";
    document.getElementById("pg-h").textContent = (emptyAll ? "Empty the archive: delete " : "Delete ") + count + items + " for good?";
    document.getElementById("pg-body").textContent = emptyAll ? "Every archived local item is deleted with its attachments. Archived items synced from a source are kept; remove those at the source. This cannot be undone." : "They are deleted with their attachments and cannot be restored. Synced items are skipped; remove those at the source.";
    document.getElementById("pg-label").textContent = "Type " + count + " to confirm";
    document.getElementById("pg-confirm").value = "";
    document.getElementById("pg-err").textContent = "";
    d.showModal();
    document.getElementById("pg-confirm").focus();
  }
  function who(id) {
    var a = archivedBy[id];
    if (!a) return '<span class="meta">—</span>';
    return '<span class="s-870125b">' + NM.actorBadge(a) + NM.esc(NM.actorName(a)) + "</span>";
  }

  function fetchList() {
    var rules = kind === "archive" ? NM.server.sources.syncRules().catch(function () { return { archive_retention_days: 0 }; }) : Promise.resolve({ archive_retention_days: 0 });
    var feed = kind === "archive" ? NM.server.changes.activity(200).catch(function () { return { items: [] }; }) : Promise.resolve({ items: [] });
    return Promise.all([archive.load(), feed, rules, pager !== archive ? pager.load() : null]);
  }
  function paint(r) {
    archivedBy = {};
    retentionDays = r[2].archive_retention_days;
    r[1].items.slice().reverse().forEach(function (e) { if (e.op === "archive_item") archivedBy[e.item_id] = e; });
    state.items = pager.items; render();
  }
  var refresh = NM.page({ host: function () { return host; }, load: fetchList, render: paint, what: kind });
  var load = refresh.load;

  // Like the Tasks and Tags searches: wait for a pause in typing, then ask; the old list dims in place.
  var FILTER_PAUSE_MS = 150, filterTimer = null;
  function filterList() {
    var q = state.q.trim();
    pager = q ? NM.findItemsPager("compact=true&remote=off&q=" + encodeURIComponent("is:archived " + q), 200, null, NM.server.queries.searchItems) : archive;
    if (pager === archive) { state.items = archive.items; render(); return; }
    var mine = pager;
    host.classList.add("is-searching");
    host.setAttribute("aria-busy", "true");
    mine.load().then(function () {
      if (mine !== pager) return;
      host.classList.remove("is-searching");
      host.setAttribute("aria-busy", "false");
      state.items = mine.items; render();
    }, function (err) {
      if (mine !== pager) return;
      host.classList.remove("is-searching");
      host.setAttribute("aria-busy", "false");
      NM.reportError(err, filterList);
    });
  }
  document.addEventListener("input", function (e) {
    if (e.target.id !== "filter") return;
    state.q = e.target.value;
    clearTimeout(filterTimer);
    filterTimer = setTimeout(filterList, FILTER_PAUSE_MS);
  });
  document.addEventListener("change", function (e) {
    if (e.target.id === "pick-all") {
      var on = e.target.checked;
      state.items.forEach(function (i) { state.picked[i.id] = on; });
      host.querySelectorAll("[data-pick]").forEach(function (box) { box.checked = on; });
      renderBar();
      return;
    }
    var id = e.target.getAttribute && e.target.getAttribute("data-pick");
    if (id) { state.picked[id] = e.target.checked; renderBar(); }
  });
  document.addEventListener("submit", function (e) {
    if (e.target.id !== "purge-form") return;
    e.preventDefault();
    if (document.getElementById("pg-confirm").value.trim() !== String(purge.count)) { document.getElementById("pg-err").textContent = "Type " + purge.count + " to delete " + (purge.count === 1 ? "this item" : "these " + purge.count + " items") + " for good."; return; }
    // The server keeps its own phrase for emptying, so an API caller cannot empty by accident.
    var call = purge.emptyAll ? NM.server.archive.empty("EMPTY ARCHIVE") : NM.server.archive.remove(purge.ids);
    document.getElementById("pg-go").disabled = true;
    call.then(function (r) {
      document.getElementById("purge-dialog").close();
      state.picked = {};
      NM.toast("Deleted " + r.deleted.length + (r.deleted.length === 1 ? " item" : " items") + (r.skipped.length ? ", skipped " + r.skipped.length : ""));
      load(); NM.refreshNav();
    }).catch(function (err) { document.getElementById("pg-err").textContent = err.message; }).then(function () { document.getElementById("pg-go").disabled = false; });
  });
  document.addEventListener("click", function (e) {
    if (e.target.id === "pg-cancel") { document.getElementById("purge-dialog").close(); return; }
    if (e.target.id === "empty-archive") { askPurge([], true); return; }
    if (e.target.closest("[data-delete-picked]")) { askPurge(pickedIds(), false); return; }
    // Reconciling rows keeps a box's ticked state, so Clear unticks the boxes itself.
    if (e.target.closest("[data-clear-picked]")) { state.picked = {}; host.querySelectorAll("[data-pick]").forEach(function (box) { box.checked = false; }); render(); return; }
    if (e.target.closest("[data-restore-picked]")) {
      var ids = pickedIds();
      NM.itemActions.run("restore", ids).then(function (res) {
        state.picked = {};
        res.failed.forEach(function (f) { state.picked[f.id] = true; });
        NM.itemActions.report(res, load, { countLabel: true, keepSelectedNote: true });
        load(); NM.refreshNav();
      });
      return;
    }
    var b = e.target.closest("[data-restore]");
    if (!b) return;
    b.disabled = true;
    var rid = b.getAttribute("data-restore"), was = state.items.filter(function (i) { return i.id === rid; })[0];
    NM.itemActions.run("restore", [rid]).then(function (res) {
      if (!res.ok.length) b.disabled = false;
      NM.itemActions.report(res, load, { title: was ? was.title : "" });
      load(); NM.refreshNav();
    });
  });
  load();
  NM.listKeys(function () { return Array.prototype.slice.call(document.querySelectorAll("#main tbody tr, #main .row")); });
})();
