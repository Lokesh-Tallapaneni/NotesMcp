/* Inbox and Review pages: tasks that need a place, and the changes agents made. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var host = $("list");
  var kind = host.getAttribute("data-kind");
  var fail = NM.showError;

  var names = {};
  /* A created item shows as a small card; any other change as sentences (NM.diff), never field names. */
  function previewCard(p) {
    var bits = [p.is_task ? "Task" : "Note"];
    if (p.project_name) bits.push("in " + p.project_name);
    if (p.due_at) bits.push("due " + NM.day(p.due_at));
    return '<div class="panel preview-card s-540e226"><b>' + NM.title(p.title, "(untitled)") + '</b><div class="meta">' + NM.esc(bits.join(" · ")) + "</div>" + (p.excerpt ? '<div class="meta s-c7c8679">' + NM.esc(p.excerpt) + "</div>" : "") + "</div>";
  }
  function diffHtml(diff, preview) {
    if (diff.__created__ && preview) return previewCard(preview);
    var lines = NM.diff(diff, names);
    return lines.length ? '<ul class="diff-lines s-2e5c366">' + lines.map(function (l) { return "<li>" + NM.esc(l) + "</li>"; }).join("") + "</ul>" : "";
  }

  var pendingChanges = [];

  /* The key legend describes rows, so an empty list has neither it nor its ? button. */
  function showKeyStrip(on) {
    $("inbox-keys").hidden = !on;
    $("keys-toggle").hidden = !on;
  }
  // ? (the button or the key) keeps the strip shown; it otherwise shows only while the list has the pointer or focus.
  function pinKeyStrip() {
    var strip = $("inbox-keys"), on = !strip.hasAttribute("data-pinned");
    strip.toggleAttribute("data-pinned", on);
    $("keys-toggle").setAttribute("aria-expanded", String(on));
  }
  $("keys-toggle").addEventListener("click", pinKeyStrip);
  document.addEventListener("keydown", function (e) {
    if (e.key === "?" && !NM.isTyping(e) && !e.metaKey && !e.ctrlKey && !e.altKey) pinKeyStrip();
  });

  function changeRow(c) {
    var undoLabel = NM.REVIEW.undo + ": " + NM.plainTitle(c.item_title || "");
    // Review by exception: a change stays unless you revert it, so each row has one quiet Revert and
    // Keep all is the only primary button. A keeps the focused row (data-change) from the keyboard.
    return '<div class="row s-c8a0128" tabindex="-1" data-change="' + NM.esc(c.id) + '"><span class="who agent" aria-hidden="true">AI</span><div class="grow"><div><b>' + NM.esc(c.actor) + "</b> " + NM.esc(NM.verb(c.op)) + ' <a class="link" href="/item/' + encodeURIComponent(c.item_id) + '">' + NM.title(c.item_title, c.item_id) + '</a></div>' + diffHtml(c.diff, c.preview) + '<div class="meta s-fe7b497">' + NM.esc(NM.REVIEW.state) + " · " + NM.esc(NM.ago(c.at)) + (NM.srcTag(c.source || "local") ? " · " + NM.srcTag(c.source || "local") : "") + '</div></div><div class="inbox-actions hstack"><button class="btn quiet" data-revert="' + NM.esc(c.id) + '" aria-label="' + NM.esc(undoLabel) + '">' + NM.REVIEW.undo + '</button></div></div>';
  }

  /* Review: the agents' changes that are already applied and wait for Keep or Revert. */
  // Both lists page past their first 100 rows; a reload re-reads as many as were shown.
  var reviewPager = NM.pager(function (cursor) {
    return NM.server.changes.pending(cursor).then(function (d) {
      names = cursor ? Object.assign(names, d.names || {}) : d.names || {};
      return { items: d.items, next: d.next_cursor, total: d.total };
    });
  });
  function fetchReview() {
    return reviewPager.load().then(function (p) { return { changes: p.items, total: p.total }; });
  }
  function paintReview(r) {
    var rows = NM.groupRuns(r.changes).map(function (run) {
      if (run.changes.length < 2) return changeRow(run.changes[0]);
      var ids = run.changes.map(function (c) { return c.id; }).join(","), n = run.changes.length;
      return '<div class="group-head s-5718c38" data-key="run:' + run.changes[0].id + '"><span><b>' + NM.esc(run.actor) + "</b> · " + n + " changes · " + NM.esc(NM.ago(run.newest)) + '</span><span class="hstack"><button type="button" class="btn" data-keep-group="' + ids + '">Keep ' + n + '</button><button type="button" class="btn" data-undo-group="' + ids + '">' + NM.REVIEW.undo + ' ' + n + "</button></span></div>" + run.changes.map(changeRow).join("");
    });
    var waiting = r.total != null ? r.total : r.changes.length;
    $("sub").textContent = waiting ? waiting + (waiting === 1 ? " change is" : " changes are") + " applied and waiting for your Keep or Revert · newest first" : "";
    $("list-foot").innerHTML = reviewPager.footer();
    // The key legend describes rows; an empty list shows only its empty state.
    showKeyStrip(rows.length > 0);
    NM.reconcile(host, rows.join("") || '<div class="empty">Nothing to review. When an agent changes something, it shows up here.</div>');
    pendingChanges = r.changes.map(function (x) { return x.id; });
    paintAlsoWaiting();
    var all = $("mark-all-read");
    if (all) {
      // The count is every change waiting (the server's total), not only the loaded pages, as on the phone.
      all.hidden = !pendingChanges.length;
      all.textContent = "Keep " + waiting + (waiting === 1 ? " change" : " changes");
    }
  }

  /* What else waits for you, on its own page and outside Review's count: the same lines as the phone, below the
     list so a count changing never moves the rows. Reads the counts the sidebar already asked for. */
  function paintAlsoWaiting() {
    var box = $("also-waiting");
    if (!box) return;
    NM.navCounts().then(function (d) {
      var lines = [];
      if (d.agents) lines.push('<li><a class="link" href="/agents">' + d.agents + (d.agents === 1 ? " agent message or question" : " agent messages or questions") + " in Agents</a></li>");
      if (d.sources_attention) lines.push('<li><a class="link" href="/sources">' + d.sources_attention + (d.sources_attention === 1 ? " source needs" : " sources need") + " attention in Sources</a></li>");
      $("also-list").innerHTML = lines.join("");
      box.hidden = !lines.length;
    }, function () { box.hidden = true; });
  }

  /* Undo of an Undo: the changes are applied again and wait in Review once more. A change whose
     item was edited since is refused by the server and named in the error, never overwritten. */
  function putBack(ids) {
    // One at a time, oldest first (the list is newest first), so stacked changes to one item reapply in order.
    return NM.eachLimited(ids.slice().reverse(), function (id) { return NM.server.changes.restore(id); }, 1).then(function (res) {
      if (res.failed.length) fail(res.failed[0].error);
      return loadReview();
    }).then(NM.refreshNav).catch(fail);
  }
  /* Keep one change from the keyboard (A): the row has no Keep button, a change stays unless reverted. */
  function keepRow(row) {
    var cid = row.getAttribute("data-change"), changed = rowTitle(row.querySelector("[data-revert]"));
    NM.server.changes.accept(cid).then(function () {
      NM.toast(NM.REVIEW.named(NM.REVIEW.kept, changed));
      return loadReview();
    }).then(NM.refreshNav).catch(fail);
  }

  /* The title shown in the row a control sits in, for a toast that names the item. */
  function rowTitle(el) {
    var row = el.closest(".row"), link = row && row.querySelector("a.title, a.link[href^='/item/']");
    return link ? link.textContent : "";
  }

  /* Inbox: tasks with no project and no date, until each one is given a place. */
  /* The circle completes; Move, Date, Today and Snooze 3 months show on hover or focus (always on touch), as on Today. */
  var inboxFocus = null;
  function unsortedRow(t) {
    var title = NM.title(t.title, "(untitled)"), id = NM.esc(t.id);
    return '<div class="row inbox-row" tabindex="-1" data-key="' + id + '"><button type="button" class="status-btn" data-done="' + id + '" aria-label="Complete: ' + NM.title(t.title) + '">' + NM.completeGlyph(t.status) + "</button>" +
      '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(t.id) + '">' + title + '</a><div class="meta">' + [NM.refTag(t.ref), "captured " + NM.esc(NM.ago(t.created_at)), NM.srcTag(t.source)].filter(Boolean).join(" · ") + "</div></div>" +
      '<div class="row-actions"><button type="button" class="btn quiet" data-move-open="' + id + '">Move…</button><button type="button" class="btn quiet" data-date="' + id + '">Date</button><button type="button" class="btn quiet" data-due-today="' + id + '">Today</button><button type="button" class="btn quiet" data-snooze-long="' + id + '" title="Snooze for 3 months">3 months</button></div>' +
      '<button type="button" class="btn quiet row-more" data-row-more="' + id + '" aria-haspopup="menu" aria-label="Actions for ' + NM.title(t.title) + '">' + NM.MORE_ICON + '</button></div>';
  }
  /* A due date takes a task out of the Inbox. A plain date is that day in the server's zone, as on the task page. */
  function setDue(control, date) {
    var id = control.getAttribute("data-date") || control.getAttribute("data-due-today"), title = rowTitle(control);
    control.disabled = true;
    NM.server.items.edit(id, { due: date }).then(function () {
      var when = date === NM.todayKey() ? "today" : NM.day(NM.atInZone(date, 12, 0).toISOString());
      NM.toast("Due " + when + (title ? ": " + NM.plainTitle(title) : ""), function () {
        NM.server.items.edit(id, { due: null }).then(function () { loadInbox(); NM.refreshNav(); }, fail);
      });
      loadInbox(); NM.refreshNav();
    }).catch(function (err) { control.disabled = false; NM.reportError(err, function () { setDue(control, date); }); });
  }
  /* Not now and no date: a snooze of about three months, said as one, so every surface reads it the same. */
  var LONG_SNOOZE_DAYS = 91;
  function snoozeLong(control) {
    var id = control.getAttribute("data-snooze-long"), title = rowTitle(control);
    var until = NM.atInZone(NM.addDays(NM.todayKey(), LONG_SNOOZE_DAYS), 8, 30);
    control.disabled = true;
    NM.itemActions.snooze([id], until).then(function (res) {
      if (!res.ok.length) { control.disabled = false; NM.reportError(res.failed[0].error, function () { snoozeLong(control); }); return; }
      NM.toast("Snoozed until " + NM.day(until.toISOString()) + ": " + NM.plainTitle(title), function () {
        res.undo().then(function () { loadInbox(); NM.refreshNav(); }, fail);
      });
      loadInbox(); NM.refreshNav();
    }).catch(function (err) { control.disabled = false; fail(err); });
  }
  /* Phones get one "…" button per row; it opens the same actions the desktop row shows on hover. */
  function rowMore(anchor) {
    NM.rowMenu(anchor, "Inbox row actions", [["move-open", "Move to project…"], ["date", "Date…"], ["due-today", "Today"], ["snooze-long", "Snooze 3 months"], ["done", "Complete"]]);
  }
  var inboxPager = NM.findItemsPager("is_task=true&done=false&no_project=true&has_due=false&order_by=created&order=desc&compact=true&with_total=true", 100);
  function fetchInbox() {
    return inboxPager.load().then(function (p) { return { items: p.items, total: p.total }; });
  }
  function paintInbox(r) {
    var items = r.items, n = r.total != null ? r.total : items.length;
    // An empty Inbox says so once, in its empty state.
    $("sub").textContent = n ? n + (n === 1 ? " task needs" : " tasks need") + " a place · no project, no date" : "";
    $("list-foot").innerHTML = inboxPager.footer();
    NM.listContext.remember(items.map(function (t) { return t.id; }), n);
    showKeyStrip(items.length > 0);
    NM.reconcile(host, items.map(unsortedRow).join("") || '<div class="empty"><b class="empty-title">Inbox zero</b><p class="meta s-c94d43e">Tasks you capture without a project or a date wait here until you place them.</p></div>');
  }
  if (kind === "inbox") {
    NM.paletteSelection = function () { return inboxFocus ? [inboxFocus] : []; };
    host.addEventListener("focusin", function (e) {
      var row = e.target.closest && e.target.closest(".row[data-key]");
      if (row) inboxFocus = row.getAttribute("data-key");
    });
  }

  document.addEventListener("click", function (e) {
    if (e.target.id === "mark-all-read") {
      var markBtn = e.target;
      markBtn.disabled = true;
      // One request; the list is newest first, so its first change is the newest one the person saw.
      NM.server.changes.acceptAll(pendingChanges[0]).then(function (res) { NM.toast(NM.REVIEW.kept + " " + res.accepted + (res.accepted === 1 ? " change" : " changes")); return loadReview(); }).then(NM.refreshNav).catch(fail).then(function () { markBtn.disabled = false; });
      return;
    }
    var grp = e.target.closest("[data-keep-group],[data-undo-group]");
    if (grp) {
      var keepIt = grp.hasAttribute("data-keep-group");
      var ids2 = grp.getAttribute(keepIt ? "data-keep-group" : "data-undo-group").split(",");
      grp.disabled = true;
      NM.eachLimited(ids2, function (id) { return (keepIt ? NM.server.changes.accept : NM.server.changes.revert)(id); }).then(function (res) {
        var undone = keepIt ? [] : res.ok.slice();
        NM.toast((keepIt ? NM.REVIEW.kept : NM.REVIEW.undone) + " " + res.ok.length + (res.ok.length === 1 ? " change" : " changes") + (res.failed.length ? "; " + res.failed.length + " failed (" + res.failed[0].error.message + ")" : ""), undone.length ? function () { putBack(undone); } : null);
        return loadReview();
      }).then(NM.refreshNav).catch(function (err) { grp.disabled = false; fail(err); });
      return;
    }
    var rv = e.target.closest("[data-revert]");
    if (rv) {
      var cid = rv.getAttribute("data-revert");
      rv.disabled = true;
      var changed = rowTitle(rv);
      NM.server.changes.revert(cid).then(function () {
        NM.toast(NM.REVIEW.named(NM.REVIEW.undone, changed), function () { putBack([cid]); });
        return loadReview();
      }).then(NM.refreshNav).catch(function (err) { rv.disabled = false; fail(err); });
      return;
    }
    var more = e.target.closest("[data-row-more]");
    if (more) { rowMore(more); return; }
    var mvOpen = e.target.closest("[data-move-open]");
    if (mvOpen) {
      inboxFocus = mvOpen.getAttribute("data-move-open");
      NM.runPaletteAction("move");
      return;
    }
    var dateBtn = e.target.closest("[data-date]");
    if (dateBtn) {
      var anchor = dateBtn.offsetParent ? dateBtn : dateBtn.closest(".row").querySelector(".row-more") || dateBtn;
      NM.pickDate(anchor, { value: "" }).then(function (c) {
        if (c && c.date) setDue(dateBtn, c.date);
      });
      return;
    }
    var todayBtn = e.target.closest("[data-due-today]");
    if (todayBtn) { setDue(todayBtn, NM.todayKey()); return; }
    var longBtn = e.target.closest("[data-snooze-long]");
    if (longBtn) { snoozeLong(longBtn); return; }
    var b = e.target.closest("[data-done]");
    if (!b) return;
    b.disabled = true;
    var doneTitle = rowTitle(b);
    NM.itemActions.run("done", [b.getAttribute("data-done")], b).then(function (res) {
      if (!res.ok.length) { b.disabled = false; fail(res.failed[0].error); return; }
      NM.itemActions.report(res, loadInbox, { title: doneTitle });
      loadInbox(); NM.refreshNav();
    });
  });
  var INBOX_KEYS = { m: "[data-move-open]", d: "[data-date]", t: "[data-due-today]", s: "[data-snooze-long]", x: "[data-done]" };
  document.addEventListener("keydown", function (e) {
    if ((kind !== "review" && kind !== "inbox") || e.metaKey || e.ctrlKey || e.altKey) return;
    if (NM.isTyping(e)) return;
    var rows = Array.prototype.slice.call(host.querySelectorAll(".row"));
    var at = rows.indexOf(document.activeElement.closest ? document.activeElement.closest(".row") : null);
    var k = e.key.toLowerCase();
    if (k === "j" || k === "k") {
      if (!rows.length) return;
      e.preventDefault();
      var next = rows[Math.max(0, Math.min(rows.length - 1, at === -1 ? 0 : at + (k === "j" ? 1 : -1)))];
      next.focus();
      next.scrollIntoView({ block: "nearest" });
    } else if (kind === "inbox" && at !== -1 && INBOX_KEYS[k]) {
      var control = rows[at].querySelector(INBOX_KEYS[k]);
      if (control && !control.disabled) { e.preventDefault(); control.click(); }
    } else if (kind === "review" && k === "a" && at !== -1 && rows[at].hasAttribute("data-change")) {
      e.preventDefault();
      keepRow(rows[at]);
    } else if (kind === "review" && k === "r" && at !== -1) {
      var btn = rows[at].querySelector("[data-revert]");
      if (btn && !btn.disabled) { e.preventDefault(); btn.click(); }
    } else if (k === "enter" && at !== -1 && e.target === rows[at]) {
      var link = rows[at].querySelector("a[href]");
      if (link) location.href = link.getAttribute("href");
    }
  });

  var review = kind === "review";
  var refresh = NM.page({
    host: function () { return host; },
    load: review ? fetchReview : fetchInbox,
    render: review ? paintReview : paintInbox,
    what: review ? "changes to review" : "your inbox",
  });
  var load = refresh.load;
  NM.wireLoadMore(review ? reviewPager : inboxPager, function () {
    if (review) paintReview({ changes: reviewPager.items, total: reviewPager.total });
    else paintInbox({ items: inboxPager.items, total: inboxPager.total });
  }, fail);
  // Actions on a row reload the page through the wrapper, so an older answer can never draw over a newer one.
  function loadReview() { return load(); }
  function loadInbox() { return load(); }
  load();
})();
