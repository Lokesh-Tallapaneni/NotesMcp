/* Item actions shared by every page. Today: snooze with a real Undo.
 *
 * snooze(items, until) snoozes ids (or {id, snoozed_until} objects) and resolves
 *   { ok: [{id, previous}], failed: [{id, error}], undo }
 * where undo is null when nothing changed, otherwise a function that restores exactly the items
 * that were snoozed (back to their earlier snooze if it was still in the future, else awake) and
 * resolves { ok, failed } without ever rejecting. NM.api is read at call time so tests can stub it.
 */
(function () {
  "use strict";
  var NM = window.NM;
  if (!NM) return;

  var actions = (NM.itemActions = {});

  function futureOrNull(value) {
    var t = value ? new Date(value) : null;
    return t && !isNaN(t.getTime()) && t.getTime() > Date.now() ? t : null;
  }

  /* Snooze, wake, complete and archive are fields of the one item edit: PATCH /items/{id}. */
  function edit(id, fields) {
    return NM.server.items.edit(id, fields);
  }

  actions.undoSnooze = function (id, previous) {
    var back = futureOrNull(previous);
    return edit(id, { snoozed_until: back ? back.toISOString() : null });
  };

  actions.snooze = function (items, until) {
    var before = {}, ids = [];
    items.forEach(function (it) {
      var id = typeof it === "string" ? it : it.id;
      before[id] = typeof it === "string" ? null : it.snoozed_until || null;
      ids.push(id);
    });
    return NM.eachLimited(ids, function (id) {
      return edit(id, { snoozed_until: until.toISOString() });
    }).then(function (res) {
      var ok = res.ok.map(function (id) { return { id: id, previous: before[id] }; });
      var undo = null;
      if (ok.length) {
        undo = function () {
          var prev = {};
          ok.forEach(function (o) { prev[o.id] = o.previous; });
          return NM.eachLimited(ok.map(function (o) { return o.id; }), function (id) {
            return actions.undoSnooze(id, prev[id]);
          });
        };
      }
      return { ok: ok, failed: res.failed, undo: undo };
    });
  };

  /* Toast for a snooze result: names failures, offers Undo only for what changed, and reports a
   * failed Undo. One task with its ``title`` reads "Snoozed until Thu 08:30: Call Sam"; countLabel forces
   * "Snoozed 1 task until" when there is no title. reload() runs after Undo so the page shows the true state. */
  actions.reportSnooze = function (res, until, reload, countLabel, retry, title) {
    var n = res.ok.length, bad = res.failed.length;
    if (!n) { if (bad) NM.reportError(res.failed[0].error, retry); else NM.toast("Nothing was snoozed"); return; }
    var named = n === 1 && !bad && title;
    var text = named ? "Snoozed until " + NM.snoozeLabel(until) + ": " + NM.plainTitle(title)
      : "Snoozed " + (countLabel || n > 1 ? n + " task" + (n === 1 ? "" : "s") + " " : "") + "until " + NM.snoozeLabel(until) + (bad ? "; " + bad + " failed (" + res.failed[0].error.message + ")" : "");
    NM.toast(text, function () {
      res.undo().then(function (u) {
        if (u.failed.length) NM.toast("Could not undo " + u.failed.length + " of " + n + ": " + u.failed[0].error.message);
        return reload();
      });
    });
  };

  /* Complete, Reopen, Archive and Restore: one call per id (at most four at once) and the call that reverses it. */
  var KINDS = {
    done: { fields: { done: true }, back: "undone", past: "Completed", verb: "complete", can: "done" },
    undone: { fields: { done: false }, back: "done", past: "Reopened", verb: "reopen", can: "undone" },
    archive: { fields: { archived: true }, back: "restore", past: "Archived", verb: "archive", can: "archive" },
    restore: { fields: { archived: false }, back: "archive", past: "Restored", verb: "restore", can: "archive" },
  };
  actions.KINDS = KINDS;

  /* Resolves { kind, ok: [ids], failed: [{id, error}], undo } like snooze(); undo reverses only what changed,
     and only on items whose source can take the reverse (a provider that cannot reopen gets no Undo). */
  actions.run = function (kind, ids, button) {
    var spec = KINDS[kind], written = {};
    return NM.withBusy(button, NM.eachLimited(ids, function (id) {
      return edit(id, spec.fields).then(function (r) { written[id] = r && r.item ? r.item : r; });
    })).then(function (res) {
      var back = KINDS[spec.back], undoable = res.ok.filter(function (id) { return !written[id] || NM.can(written[id], back.can); });
      var undo = undoable.length ? function () {
        return NM.eachLimited(undoable, function (id) { return edit(id, back.fields); });
      } : null;
      return { kind: kind, ok: res.ok, failed: res.failed, undo: undo };
    });
  };

  /* The toast for a run() result: "Completed: Call Sam" for one task with opts.title, else "Completed" or
     "Completed 3 tasks" (countLabel); failures named, Undo only for what changed, Retry when nothing went
     through and trying again can help. reload() runs after Undo. */
  actions.report = function (res, reload, opts) {
    opts = opts || {};
    var past = KINDS[res.kind].past, n = res.ok.length, bad = res.failed.length;
    if (!n && bad === 1 && opts.title) {
      var err = res.failed[0].error;
      NM.toast("Could not " + KINDS[res.kind].verb + ": " + NM.plainTitle(opts.title) + ". " + (err && err.message ? err.message : "Something went wrong."), opts.retry && NM.isRetryable(err) ? opts.retry : null, "Retry");
      return;
    }
    if (!n) { if (bad) NM.reportError(res.failed[0].error, opts.retry); return; }
    var text = n === 1 && !bad && opts.title ? past + ": " + NM.plainTitle(opts.title) : past + (opts.countLabel || n > 1 ? " " + n + " task" + (n === 1 ? "" : "s") : "") +
      (bad ? "; " + bad + " failed (" + res.failed[0].error.message + ")." + (opts.keepSelectedNote ? " They are still selected." : "") : "");
    NM.toast(text, res.undo ? function () {
      res.undo().then(function (u) {
        if (u.failed.length) NM.toast("Could not undo " + u.failed.length + " of " + n + ": " + u.failed[0].error.message);
        return reload();
      });
    } : null);
  };

  /* Copy text and say so; one place for the clipboard rules and the message when it is unavailable. */
  NM.copyText = function (text, done) {
    return (navigator.clipboard ? navigator.clipboard.writeText(text) : Promise.reject(new Error("Clipboard is not available here")))
      .then(function () { NM.toast(done || "Copied"); }, function (err) { NM.toast(err.message); });
  };
})();
