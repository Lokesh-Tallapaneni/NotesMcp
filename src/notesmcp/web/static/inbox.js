/* Inbox and Review pages: tasks that need a place, and the changes agents made. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var host = $("list");
  var kind = host.getAttribute("data-kind");
  var fail = NM.showError;

  var names = {};
  // The rows of the list, without those fading out; the place in it survives a row leaving.
  function listRows() { return Array.prototype.slice.call(host.querySelectorAll(".row:not(.row-out)")); }
  var place = NM.keepPlace(host, listRows);
  function markPlace(control) { var row = control.closest(".row"); if (row) place.mark(row); }

  /* What a created item is: its kind, where it went, when it is due and its first words. */
  function createdLine(p) {
    var bits = [(p.is_task ? "Task" : "Note") + (p.project_name ? " in " + p.project_name : "")];
    if (p.due_at) bits.push("due " + NM.day(p.due_at));
    if (p.excerpt) bits.push(NM.plainPreview(p.excerpt, 160));
    return "<div>" + NM.esc(bits.join(" · ")) + "</div>";
  }
  function textLines(side, cls, label) {
    return side.lines.map(function (l) { return '<p class="' + cls + '"><span class="sr-only">' + label + " </span>" + NM.esc(l) + "</p>"; }).join("") +
      (side.more ? '<p class="more">and ' + side.more + (side.more === 1 ? " more line" : " more lines") + "</p>" : "");
  }
  /* What changed: a new title and new text as the words themselves, every other field as a sentence (NM.diff). */
  function diffHtml(diff, preview) {
    if (!diff) return "";
    if (diff.__created__) return preview ? createdLine(preview) : "";
    var rest = Object.assign({}, diff), words = "";
    if (Array.isArray(diff.title)) {
      words += textLines({ lines: [NM.plainTitle(diff.title[0]) || "(untitled)"] }, "del", "Was") + textLines({ lines: [NM.plainTitle(diff.title[1]) || "(untitled)"] }, "ins", "Now");
      delete rest.title;
    }
    if (Array.isArray(diff.body)) {
      var c = NM.changedLines(diff.body[0], diff.body[1]);
      if (c.removed.lines.length + c.added.lines.length) { words += textLines(c.removed, "del", "Removed") + textLines(c.added, "ins", "Added"); delete rest.body; }
    }
    var said = NM.diff(rest, names);
    return (words ? '<div class="review-text">' + words + "</div>" : "") + (said.length ? "<div>" + said.map(NM.esc).join(" · ") + "</div>" : "");
  }

  var pendingChanges = [];

  /* The key legend describes rows, so an empty list has none. */
  function showKeyStrip(on) { $("inbox-keys").hidden = !on; }

  function changeRow(c) {
    var title = NM.plainTitle(c.item_title || ""), id = NM.esc(c.id), verb = NM.verb(c.op), src = NM.srcTag(c.source || "local");
    return '<div class="row review-row" tabindex="-1" data-key="' + id + '" data-change="' + id + '"><div class="review-what"><span class="meta">' + NM.esc(verb.charAt(0).toUpperCase() + verb.slice(1)) + '</span> <a class="title" href="/item/' + encodeURIComponent(c.item_id) + '">' + NM.title(c.item_title, c.item_id) + "</a>" + (src ? " " + src : "") + "</div>" +
      '<div class="review-diff">' + diffHtml(c.diff, c.preview) + "</div>" +
      '<div class="review-actions"><button type="button" class="btn quiet" data-revert="' + id + '" aria-label="' + NM.esc(NM.REVIEW.undo + ": " + title) + '">' + NM.REVIEW.undo + '</button><button type="button" class="btn" data-keep="' + id + '" aria-label="' + NM.esc(NM.REVIEW.keep + ": " + title) + '">' + NM.REVIEW.keep + "</button></div></div>";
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
    // Each run of one agent's changes is a card: its name and time once, then the changes.
    var rows = NM.groupRuns(r.changes).map(function (run) {
      var ids = run.changes.map(function (c) { return c.id; }).join(","), n = run.changes.length;
      var both = n < 2 ? "" : '<button type="button" class="btn quiet" data-undo-group="' + ids + '">' + NM.REVIEW.undo + " these " + n + '</button><button type="button" class="btn" data-keep-group="' + ids + '">' + NM.REVIEW.keep + " these " + n + "</button>";
      return '<div class="group-head review-head" data-key="run:' + run.changes[0].id + '"><span class="who agent" aria-hidden="true">AI</span><b>' + NM.esc(run.actor) + '</b><span class="meta">' + (n > 1 ? n + " changes · " : "") + NM.esc(NM.ago(run.newest)) + "</span>" + both + "</div>" + run.changes.map(changeRow).join("");
    });
    var waiting = r.total != null ? r.total : r.changes.length;
    $("sub").textContent = waiting ? waiting + (waiting === 1 ? " change is" : " changes are") + " applied. Keep or revert each one." : "";
    $("list-foot").innerHTML = reviewPager.footer();
    // The key legend describes rows; an empty list shows only its empty state.
    showKeyStrip(rows.length > 0);
    NM.reconcile(host, rows.join("") || '<div class="empty"><b class="empty-title">All caught up</b><p class="meta">Changes agents make show up here</p></div>');
    pendingChanges = r.changes.map(function (x) { return x.id; });
    paintAlsoWaiting();
    place.settle();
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

  /* Undo of a Keep or a Revert: the changes wait in Review once more (a reverted one is applied again). A change
     whose item was edited since is refused by the server and named in the error, never overwritten. */
  function putBack(ids, was) {
    // One at a time, oldest first (the list is newest first), so stacked changes to one item reapply in order.
    return NM.eachLimited(ids.slice().reverse(), function (id) { return NM.server.changes.restore(id, was); }, 1).then(function (res) {
      if (res.failed.length) fail(res.failed[0].error);
      return loadReview();
    }).then(NM.refreshNav).catch(fail);
  }
  /* Keep or Revert one change; the toast's Undo sends it back to Review. */
  function reviewOne(button, call, word, was) {
    var id = button.closest("[data-change]").getAttribute("data-change"), changed = rowTitle(button);
    markPlace(button);
    button.disabled = true;
    call(id).then(function () {
      NM.toast(NM.REVIEW.named(word, changed), function () { return putBack([id], was); });
      return loadReview();
    }).then(NM.refreshNav).catch(function (err) { button.disabled = false; fail(err); });
  }

  /* The title shown in the row a control sits in, for a toast that names the item. */
  function rowTitle(el) {
    var row = el.closest(".row"), link = row && row.querySelector("a.title, a.link[href^='/item/']");
    return link ? link.textContent : "";
  }

  /* Inbox: tasks with no project and no date, until each one is given a place. */
  /* The circle completes. Project and Date, what sorting is made of, are on every row; the rest is in its menu. */
  var inboxFocus = null, DAY_MS = 86400000;
  function unsortedRow(t) {
    var title = NM.title(t.title, "(untitled)"), id = NM.esc(t.id), plain = NM.title(t.title);
    var old = Date.now() - new Date(t.created_at).getTime() > DAY_MS;
    var folded = ["due-today", "snooze-long", "archive-one"].map(function (a) { return '<button type="button" data-' + a + '="' + id + '"></button>'; }).join("");
    return '<div class="row inbox-row" tabindex="-1" data-key="' + id + '"><button type="button" class="status-btn" data-done="' + id + '" aria-label="Complete: ' + plain + '">' + NM.completeGlyph(t.status) + "</button>" +
      '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(t.id) + '">' + title + '</a><div class="meta">' + [NM.refTag(t.ref), old ? "added " + NM.esc(NM.ago(t.created_at)) : "", NM.srcTag(t.source)].filter(Boolean).join(" · ") + "</div></div>" +
      '<div class="inbox-place"><button type="button" class="btn" data-move-open="' + id + '" aria-label="Project: ' + plain + '">Project</button><button type="button" class="btn" data-date="' + id + '" aria-label="Date: ' + plain + '">Date</button></div>' +
      "<span hidden>" + folded + '</span><button type="button" class="btn quiet row-more" data-row-more="' + id + '" aria-haspopup="menu" aria-label="Actions for ' + plain + '">' + NM.MORE_ICON + "</button></div>";
  }
  /* A due date takes a task out of the Inbox. A plain date is that day in the server's zone, as on the task page. */
  function setDue(control, date) {
    var id = control.getAttribute("data-date") || control.getAttribute("data-due-today"), title = rowTitle(control);
    markPlace(control);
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
    markPlace(control);
    control.disabled = true;
    NM.itemActions.snooze([id], until).then(function (res) {
      if (!res.ok.length) { control.disabled = false; NM.reportError(res.failed[0].error, function () { snoozeLong(control); }); return; }
      NM.toast("Snoozed until " + NM.day(until.toISOString()) + ": " + NM.plainTitle(title), function () {
        res.undo().then(function () { loadInbox(); NM.refreshNav(); }, fail);
      });
      loadInbox(); NM.refreshNav();
    }).catch(function (err) { control.disabled = false; fail(err); });
  }
  function rowMore(anchor) {
    NM.rowMenu(anchor, "Inbox row actions", [["due-today", "Due today"], ["snooze-long", "Not now (3 months)"], ["done", "Complete"], ["archive-one", "Archive"]]);
  }
  var inboxPager = NM.findItemsPager("is_task=true&done=false&no_project=true&has_due=false&order_by=created&order=desc&compact=true&with_total=true", 100);
  function fetchInbox() {
    return inboxPager.load().then(function (p) { return { items: p.items, total: p.total }; });
  }
  function paintInbox(r) {
    var items = r.items, n = r.total != null ? r.total : items.length;
    // An empty Inbox says so once, in its empty state.
    $("sub").textContent = n ? n + (n === 1 ? " task needs" : " tasks need") + " a project or a date" : "";
    $("list-foot").innerHTML = inboxPager.footer();
    NM.listContext.remember(items.map(function (t) { return t.id; }), n);
    showKeyStrip(items.length > 0);
    NM.reconcile(host, items.map(unsortedRow).join("") || '<div class="empty"><b class="empty-title">Inbox zero</b><p class="meta s-c94d43e">Tasks you capture without a project or a date wait here until you place them.</p></div>');
    place.settle();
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
      // Undo takes back exactly what this request kept; it is offered up to the number the page showed.
      var shown = pendingChanges.length;
      // One request; the list is newest first, so its first change is the newest one the person saw.
      NM.server.changes.acceptAll(pendingChanges[0]).then(function (res) { NM.toast(NM.REVIEW.kept + " " + res.accepted + (res.accepted === 1 ? " change" : " changes"), res.accepted && res.accepted <= shown ? function () { return putBack(res.change_ids, "accepted"); } : null); return loadReview(); }).then(NM.refreshNav).catch(fail).then(function () { markBtn.disabled = false; });
      return;
    }
    var grp = e.target.closest("[data-keep-group],[data-undo-group]");
    if (grp) {
      var keepIt = grp.hasAttribute("data-keep-group");
      if (!keepIt && !grp.hasAttribute("data-confirmed")) {
        var many = grp.getAttribute("data-undo-group").split(",").length + " changes";
        NM.confirm({ title: "Revert " + many + "?", body: "Each item goes back to how it was before these changes.", ok: "Revert " + many }).then(function (yes) {
          if (!yes) return;
          grp.setAttribute("data-confirmed", "");
          grp.click();
          grp.removeAttribute("data-confirmed");
        });
        return;
      }
      var ids2 = grp.getAttribute(keepIt ? "data-keep-group" : "data-undo-group").split(",");
      grp.disabled = true;
      var lastRow = host.querySelector('[data-change="' + ids2[ids2.length - 1] + '"]');
      if (lastRow) place.mark(lastRow);
      NM.eachLimited(ids2, function (id) { return (keepIt ? NM.server.changes.accept : NM.server.changes.revert)(id); }).then(function (res) {
        var reviewed = res.ok.slice();
        NM.toast((keepIt ? NM.REVIEW.kept : NM.REVIEW.undone) + " " + res.ok.length + (res.ok.length === 1 ? " change" : " changes") + (res.failed.length ? "; " + res.failed.length + " failed (" + res.failed[0].error.message + ")" : ""), reviewed.length ? function () { return putBack(reviewed, keepIt ? "accepted" : "reverted"); } : null);
        return loadReview();
      }).then(NM.refreshNav).catch(function (err) { grp.disabled = false; fail(err); });
      return;
    }
    var rv = e.target.closest("[data-revert]");
    if (rv) { reviewOne(rv, NM.server.changes.revert, NM.REVIEW.undone, "reverted"); return; }
    var kp = e.target.closest("[data-keep]");
    if (kp) { reviewOne(kp, NM.server.changes.accept, NM.REVIEW.kept, "accepted"); return; }
    var more = e.target.closest("[data-row-more]");
    if (more) { rowMore(more); return; }
    var mvOpen = e.target.closest("[data-move-open]");
    if (mvOpen) {
      inboxFocus = mvOpen.getAttribute("data-move-open");
      markPlace(mvOpen);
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
    var b = e.target.closest("[data-done],[data-archive-one]");
    if (!b) return;
    var done = b.hasAttribute("data-done");
    markPlace(b);
    b.disabled = true;
    var doneTitle = rowTitle(b);
    NM.itemActions.run(done ? "done" : "archive", [b.getAttribute(done ? "data-done" : "data-archive-one")], b).then(function (res) {
      if (!res.ok.length) { b.disabled = false; fail(res.failed[0].error); return; }
      NM.itemActions.report(res, loadInbox, { title: doneTitle });
      loadInbox(); NM.refreshNav();
    });
  });
  var INBOX_KEYS = { m: "[data-move-open]", d: "[data-date]", t: "[data-due-today]", s: "[data-snooze-long]", x: "[data-done]" };
  document.addEventListener("keydown", function (e) {
    if ((kind !== "review" && kind !== "inbox") || e.metaKey || e.ctrlKey || e.altKey) return;
    if (NM.isTyping(e)) return;
    var rows = listRows();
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
    } else if (kind === "review" && (k === "a" || k === "r") && at !== -1) {
      var act = rows[at].querySelector(k === "a" ? "[data-keep]" : "[data-revert]");
      if (act && !act.disabled) { e.preventDefault(); act.click(); }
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
