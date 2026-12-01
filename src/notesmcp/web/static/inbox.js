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
    if (p.project) bits.push("in " + p.project);
    if (p.due_at) bits.push("due " + NM.day(p.due_at));
    return '<div class="panel preview-card" style="padding:8px 12px;margin-top:6px"><b>' + NM.title(p.title, "(untitled)") + '</b><div class="meta">' + NM.esc(bits.join(" · ")) + "</div>" + (p.excerpt ? '<div class="meta" style="margin-top:4px;white-space:normal">' + NM.esc(p.excerpt) + "</div>" : "") + "</div>";
  }
  function diffHtml(diff, preview) {
    if (diff.__created__ && preview) return previewCard(preview);
    var lines = NM.diff(diff, names);
    return lines.length ? '<ul class="diff-lines" style="list-style:none;margin:6px 0 0;padding:0;display:grid;gap:2px">' + lines.map(function (l) { return "<li>" + NM.esc(l) + "</li>"; }).join("") + "</ul>" : "";
  }

  var pendingChanges = [];

  function changeRow(c) {
    return '<div class="row" tabindex="-1" style="padding:12px 14px;align-items:flex-start"><span class="who agent" aria-hidden="true">AI</span><div class="grow"><div><b>' + NM.esc(c.actor) + "</b> " + NM.esc(NM.verb(c.op)) + ' <a class="link" href="/item/' + encodeURIComponent(c.item_id) + '">' + NM.title(c.item_title, c.item_id) + '</a></div>' + diffHtml(c.diff, c.preview) + '<div class="meta" style="margin-top:6px">' + NM.esc(NM.REVIEW.state) + " · " + NM.esc(NM.ago(c.at)) + (NM.srcTag(c.source || "local", "") ? " · " + NM.srcTag(c.source || "local", "") : "") + '</div></div><div class="inbox-actions hstack"><button class="btn primary" data-accept="' + NM.esc(c.id) + '">' + NM.REVIEW.keep + '</button><button class="btn" data-revert="' + NM.esc(c.id) + '">' + NM.REVIEW.undo + '</button></div></div>';
  }

  /* Review: the agents' changes that are already applied and wait for Keep or Undo. */
  function loadReview() {
    return NM.api("/api/v1/inbox/changes").then(function (r) {
      names = r.names || {};
      var rows = NM.groupRuns(r.changes).map(function (run) {
        if (run.changes.length < 2) return changeRow(run.changes[0]);
        var ids = run.changes.map(function (c) { return c.id; }).join(","), n = run.changes.length;
        return '<div class="group-head" data-key="run:' + run.changes[0].id + '" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;padding:8px 14px"><span><b>' + NM.esc(run.actor) + "</b> · " + n + " changes · " + NM.esc(NM.ago(run.newest)) + '</span><span class="hstack"><button type="button" class="btn" data-keep-group="' + ids + '">Keep ' + n + '</button><button type="button" class="btn" data-undo-group="' + ids + '">Undo ' + n + "</button></span></div>" + run.changes.map(changeRow).join("");
      });
      $("sub").textContent = rows.length ? rows.length + (rows.length === 1 ? " change is" : " changes are") + " applied and waiting for your Keep or Undo · newest first" : "Nothing to review.";
      NM.reconcile(host, rows.join("") || '<div class="empty">Nothing to review. When an agent changes something, it shows up here.</div>');
      pendingChanges = r.changes.map(function (x) { return x.id; });
      var all = $("mark-all-read");
      if (all) {
        all.hidden = !pendingChanges.length;
        all.textContent = "Keep " + pendingChanges.length + (pendingChanges.length === 1 ? " change" : " changes");
      }
    }).catch(fail);
  }

  /* The title shown in the row a control sits in, for a toast that names the item. */
  function rowTitle(el) {
    var row = el.closest(".row"), link = row && row.querySelector("a.title");
    return link ? link.textContent : "";
  }

  /* Inbox: tasks with no project and no date, until each one is given a place. */
  /* The circle completes; Move and Schedule show on hover or focus (always on touch), as on Today. */
  var inboxFocus = null;
  function unsortedRow(t) {
    var title = NM.title(t.title, "(untitled)"), id = NM.esc(t.id);
    return '<div class="row inbox-row" tabindex="-1" data-key="' + id + '"><button type="button" class="status-btn" data-done="' + id + '" aria-label="Complete: ' + NM.title(t.title) + '">' + NM.status(t.status || "open") + "</button>" +
      '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(t.id) + '">' + title + '</a><div class="meta">' + ["captured " + NM.esc(NM.ago(t.created_at)), NM.srcTag(t.source, "")].filter(Boolean).join(" · ") + "</div></div>" +
      '<div class="row-actions"><button type="button" class="btn quiet" data-move-open="' + id + '">Move…</button><button type="button" class="btn quiet" data-schedule="' + id + '">Schedule</button></div>' +
      '<button type="button" class="btn quiet row-more" data-row-more="' + id + '" aria-haspopup="menu" aria-label="Actions for ' + NM.title(t.title) + '"><svg viewBox="0 0 18 18" width="18" height="18" aria-hidden="true"><circle cx="3.5" cy="9" r="1.5" fill="currentColor"/><circle cx="9" cy="9" r="1.5" fill="currentColor"/><circle cx="14.5" cy="9" r="1.5" fill="currentColor"/></svg></button></div>';
  }
  /* Phones get one "…" button per row; it opens the same three actions the desktop row shows on hover. */
  function closeRowMore() { var m = document.getElementById("row-menu"); if (m) m.remove(); }
  function rowMore(anchor, id) {
    closeRowMore();
    var menu = document.createElement("div"), row = anchor.closest(".row");
    menu.id = "row-menu"; menu.className = "menu"; menu.setAttribute("role", "menu"); menu.setAttribute("aria-label", "Inbox row actions");
    menu.innerHTML = [["move-open", "Move to project…"], ["schedule", "Schedule…"], ["done", "Mark done"]].map(function (a) {
      return '<button type="button" role="menuitem" class="menu-item" data-pick-action="' + a[0] + '"><span>' + a[1] + "</span></button>";
    }).join("");
    var box = anchor.getBoundingClientRect();
    var stop = NM.popover(menu, { anchor: anchor, at: function (m) { return { left: box.right - m.offsetWidth, top: box.bottom + 4 }; } });
    menu.addEventListener("click", function (e) {
      var pick = e.target.closest("[data-pick-action]");
      if (!pick) return;
      stop(false);
      var control = row.querySelector("[data-" + pick.getAttribute("data-pick-action") + "]");
      if (control) control.click();
    });
  }
  function loadInbox() {
    var query = "/api/v1/queries/find-items?is_task=true&done=false&no_project=true&has_due=false&order_by=created&order=desc&limit=100&compact=true";
    return NM.api(query).then(function (r) {
      var items = r.items, more = r.has_more;
      $("sub").textContent = items.length ? items.length + (more ? "+" : "") + (items.length === 1 ? " task needs" : " tasks need") + " a place · no project, no date" : "Inbox zero. Everything has a place.";
      NM.reconcile(host, items.map(unsortedRow).join("") || '<div class="empty"><b class="empty-title">Inbox zero</b><p class="meta" style="margin:8px 0 0">Tasks you capture without a project or a date wait here until you place them.</p></div>');
    }).catch(fail);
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
      var ids = pendingChanges.slice(), markBtn = e.target;
      markBtn.disabled = true;
      NM.eachLimited(ids, function (id) { return NM.api("/api/v1/inbox/changes/" + id + "/accept", { body: {} }); }).then(function (res) { NM.toast(NM.REVIEW.kept + " " + res.ok.length + (res.ok.length === 1 ? " change" : " changes") + (res.failed.length ? "; " + res.failed.length + " failed (" + res.failed[0].error.message + ")" : "")); return loadReview(); }).then(NM.refreshNav).catch(fail).then(function () { markBtn.disabled = false; });
      return;
    }
    var grp = e.target.closest("[data-keep-group],[data-undo-group]");
    if (grp) {
      var keepIt = grp.hasAttribute("data-keep-group");
      var ids2 = grp.getAttribute(keepIt ? "data-keep-group" : "data-undo-group").split(",");
      grp.disabled = true;
      NM.eachLimited(ids2, function (id) { return NM.api("/api/v1/inbox/changes/" + id + (keepIt ? "/accept" : "/revert"), { body: {} }); }).then(function (res) {
        NM.toast((keepIt ? NM.REVIEW.kept : NM.REVIEW.undone) + " " + res.ok.length + (res.ok.length === 1 ? " change" : " changes") + (res.failed.length ? "; " + res.failed.length + " failed (" + res.failed[0].error.message + ")" : ""));
        return loadReview();
      }).then(NM.refreshNav).catch(function (err) { grp.disabled = false; fail(err); });
      return;
    }
    var rv = e.target.closest("[data-accept],[data-revert]");
    if (rv) {
      var accept = rv.hasAttribute("data-accept");
      var cid = rv.getAttribute(accept ? "data-accept" : "data-revert");
      rv.disabled = true;
      NM.api("/api/v1/inbox/changes/" + cid + "/" + (accept ? "accept" : "revert"), { body: {} }).then(function () { NM.toast(accept ? NM.REVIEW.kept : NM.REVIEW.undone); return loadReview(); }).then(NM.refreshNav).catch(function (err) { rv.disabled = false; fail(err); });
      return;
    }
    var more = e.target.closest("[data-row-more]");
    if (more) { rowMore(more, more.getAttribute("data-row-more")); return; }
    var mvOpen = e.target.closest("[data-move-open]");
    if (mvOpen) {
      inboxFocus = mvOpen.getAttribute("data-move-open");
      NM.runPaletteAction("move");
      return;
    }
    var sch = e.target.closest("[data-schedule]");
    if (sch) {
      var sid = sch.getAttribute("data-schedule"), schTitle = rowTitle(sch);
      var anchor = sch.offsetParent ? sch : sch.closest(".row").querySelector(".row-more") || sch;
      NM.pickSnooze(anchor).then(function (c) {
        if (!c) return;
        NM.api("/api/v1/items/" + sid, { method: "PATCH", body: { due: c.until.toISOString() } }).then(function () {
          NM.toast("Scheduled for " + NM.snoozeLabel(c.until) + (schTitle ? ": " + schTitle : ""), function () { NM.api("/api/v1/items/" + sid, { method: "PATCH", body: { clear_due: true } }).then(function () { loadInbox(); NM.refreshNav(); }); });
          loadInbox(); NM.refreshNav();
        }).catch(function (err) { NM.reportError(err, function () { sch.click(); }); });
      });
      return;
    }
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
    } else if (kind === "inbox" && at !== -1 && (k === "m" || k === "h" || k === "x")) {
      var control = rows[at].querySelector(k === "m" ? "[data-move-open]" : k === "h" ? "[data-schedule]" : "[data-done]");
      if (control && !control.disabled) { e.preventDefault(); control.click(); }
    } else if (kind === "review" && (k === "a" || k === "r") && at !== -1) {
      var btn = rows[at].querySelector(k === "a" ? "[data-accept]" : "[data-revert]");
      if (btn && !btn.disabled) { e.preventDefault(); btn.click(); }
    } else if (k === "enter" && at !== -1 && t === rows[at]) {
      var link = rows[at].querySelector("a[href]");
      if (link) location.href = link.getAttribute("href");
    }
  });

  var load = kind === "review" ? loadReview : loadInbox;
  load();
  var refresh = NM.live(load, 60000);
  document.addEventListener("nm:changed", refresh);
})();
