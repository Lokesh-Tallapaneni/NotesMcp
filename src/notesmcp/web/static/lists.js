/* Archive: one fetch each from the item APIs, filtered and rendered in place. */
(function () {
  "use strict";
  var NM = window.NM;
  var host = document.getElementById("list");
  var kind = host.getAttribute("data-kind");
  var state = { items: [], q: "", picked: {} };

  var QUERY = {
    archive: "archived_only=true&compact=true&order_by=updated",
  };
  var pager = NM.findItemsPager(QUERY[kind], 200);
  NM.wireLoadMore(pager, function () { state.items = pager.items; render(); });
  var EMPTY = {
    archive: "Nothing archived.",
  };

  function matches(i) {
    var q = state.q.toLowerCase();
    return !q || (i.title + " " + i.tag_ids.join(" ")).toLowerCase().indexOf(q) !== -1;
  }

  function row(i) {
    var right = "";
    if (kind === "archive") right = '<button class="btn" data-restore="' + NM.esc(i.id) + '">Restore</button>';
    else right = '<span class="meta">' + NM.esc(NM.ago(i.updated_at)) + "</span>";
    var lead = NM.status(i.done ? "done" : "open");
    return '<div class="row" style="padding:8px 14px">' + lead + '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(i.id) + '">' + NM.title(i.title, "(untitled)") + "</a>" + '<div class="meta">' + NM.srcTag(i.source, "") + "</div></div>" + right + "</div>";
  }

  function render() {
    var emptyButton = document.getElementById("empty-archive");
    if (emptyButton) {
      var nothing = !state.items.some(function (i) { return i.archived; });
      emptyButton.disabled = nothing;
      emptyButton.title = nothing ? "The archive is empty" : "";
    }
    var list = state.items.filter(function (i) { return kind !== "archive" || i.archived; }).filter(matches);
    document.getElementById("sub").textContent = list.length + (pager.next ? "+" : "") + " archived";
    if (!list.length) { host.innerHTML = '<div class="empty">' + (state.q ? "No matches." : EMPTY[kind]) + "</div>" + pager.footer(); renderBar(); return; }
    if (kind === "archive") { renderArchive(list); return; }
    host.innerHTML = list.map(row).join("") + pager.footer();
  }

  function pickedIds() { return Object.keys(state.picked).filter(function (k) { return state.picked[k]; }); }
  function renderBar() {
    var bar = document.getElementById("bulk"), n = pickedIds().length;
    if (!bar) return;
    // The bar lies over the top of the page like the Tasks one, so selecting never moves the list.
    bar.hidden = !n;
    bar.innerHTML = n ? "<b>" + n + ' selected</b><button class="btn" data-restore-picked>Restore</button><button class="btn" data-delete-picked>Delete for good…</button><button class="btn" data-clear-picked style="margin-left:auto">Clear</button>' : "";
  }
  function renderArchive(list) {
    // The table is built once and its rows are reconciled, so a refresh does not take focus from a row.
    if (!host.querySelector('table.grid tbody')) {
      host.innerHTML = '<table class="grid"><thead><tr><th style="width:36px"></th><th>Item</th><th>Archived by</th><th>When</th><th>Source</th><th>Removed in</th><th></th></tr></thead><tbody></tbody></table><div id="archive-foot"></div>';
    }
    NM.reconcile(host.querySelector('table.grid tbody'), list.map(function (i) {
      return '<tr data-key="' + NM.esc(i.id) + '"><td><input type="checkbox" data-pick="' + NM.esc(i.id) + '" aria-label="Select ' + NM.title(i.title, "item") + '"' + (state.picked[i.id] ? " checked" : "") + '></td><td>' + NM.status(i.done ? "done" : "open") + ' <a class="title" href="/item/' + encodeURIComponent(i.id) + '">' + NM.title(i.title, "(untitled)") + '</a></td><td>' + who(i.id) + '</td><td class="meta">' + NM.esc(NM.ago(i.updated_at)) + '</td><td>' + NM.srcTag(i.source, "") + '</td><td>' + removedIn(i) + '</td><td style="text-align:right"><button class="btn quiet" data-restore="' + NM.esc(i.id) + '">Restore</button></td></tr>';
    }).join(""));
    document.getElementById('archive-foot').innerHTML = pager.footer();
    renderBar();
  }

  var archivedBy = {}, retentionDays = 0;
  function removedIn(i) {
    if (!retentionDays || i.source !== "local") return '<span class="meta">—</span>';
    var left = Math.ceil((new Date(i.updated_at).getTime() + retentionDays * 864e5 - Date.now()) / 864e5);
    return '<span class="' + (left <= 7 ? "due-over" : "meta") + '">' + Math.max(left, 0) + (left === 1 ? " day" : " days") + "</span>";
  }
  var purge = { ids: null };
  function askPurge(ids, emptyAll) {
    purge = { ids: ids, emptyAll: emptyAll };
    var d = document.getElementById("purge-dialog");
    // The question names how many go, so nobody empties an archive by accident.
    var local = state.items.filter(function (i) { return i.archived && i.source === "local"; }).length;
    var n = emptyAll ? local + (pager.next ? "+" : "") : String(ids.length);
    document.getElementById("pg-h").textContent = (emptyAll ? "Empty the archive: delete " : "Delete ") + n + (n === "1" ? " item" : " items") + " for good?";
    document.getElementById("pg-body").textContent = emptyAll ? "Every archived local item is deleted with its attachments. Archived items synced from a source are kept; remove those at the source. This cannot be undone." : "They are deleted with their attachments and cannot be restored. Synced items are skipped; remove those at the source.";
    document.getElementById("pg-label").textContent = emptyAll ? "Type EMPTY ARCHIVE to confirm" : "Type DELETE to confirm";
    document.getElementById("pg-confirm").value = "";
    document.getElementById("pg-err").textContent = "";
    d.showModal();
    document.getElementById("pg-confirm").focus();
  }
  function who(id) {
    var a = archivedBy[id];
    if (!a) return '<span class="meta">—</span>';
    return '<span style="display:inline-flex;gap:8px;align-items:center">' + NM.actorBadge(a) + NM.esc(NM.actorName(a)) + "</span>";
  }

  function load() {
    var rules = kind === "archive" ? NM.api("/api/v1/sources/sync-rules").catch(function () { return { archive_retention_days: 0 }; }) : Promise.resolve({ archive_retention_days: 0 });
    var feed = kind === "archive" ? NM.api("/api/v1/activity/feed?limit=200").catch(function () { return { events: [] }; }) : Promise.resolve({ events: [] });
    return Promise.all([pager.load(), feed, rules]).then(function (r) {
      archivedBy = {};
      retentionDays = r[2].archive_retention_days;
      r[1].events.slice().reverse().forEach(function (e) { if (e.op === "archive_item") archivedBy[e.item_id] = e; });
      state.items = r[0].items; render();
    }).catch(function (e) {
      host.innerHTML = '<div class="empty due-over" role="alert">Could not load: ' + NM.esc(e.message) + ' <button class="btn" id="retry">Retry</button></div>';
      var r = document.getElementById("retry"); if (r) r.addEventListener("click", load);
    });
  }

  document.addEventListener("input", function (e) { if (e.target.id === "filter") { state.q = e.target.value; render(); } });
  document.addEventListener("change", function (e) {
    var id = e.target.getAttribute && e.target.getAttribute("data-pick");
    if (id) { state.picked[id] = e.target.checked; renderBar(); }
  });
  document.addEventListener("submit", function (e) {
    if (e.target.id !== "purge-form") return;
    e.preventDefault();
    var want = purge.emptyAll ? "EMPTY ARCHIVE" : "DELETE";
    if (document.getElementById("pg-confirm").value !== want) { document.getElementById("pg-err").textContent = "Type " + want + " exactly to continue."; return; }
    var call = purge.emptyAll ? NM.api("/api/v1/archive/empty", { body: { confirm: want } }) : NM.api("/api/v1/archive/delete", { body: { ids: purge.ids } });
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
    if (e.target.closest("[data-clear-picked]")) { state.picked = {}; render(); return; }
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
  var refresh = NM.live(load, 60000);
  document.addEventListener("nm:changed", refresh);
})();
