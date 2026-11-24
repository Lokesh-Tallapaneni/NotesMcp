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

  actions.undoSnooze = function (id, previous) {
    var back = futureOrNull(previous);
    if (back) return NM.api("/api/v1/items/" + id + "/snooze", { body: { until: back.toISOString() } });
    return NM.api("/api/v1/items/" + id + "/unsnooze", { body: {} });
  };

  actions.snooze = function (items, until) {
    var before = {}, ids = [];
    items.forEach(function (it) {
      var id = typeof it === "string" ? it : it.id;
      before[id] = typeof it === "string" ? null : it.snoozed_until || null;
      ids.push(id);
    });
    return NM.eachLimited(ids, function (id) {
      return NM.api("/api/v1/items/" + id + "/snooze", { body: { until: until.toISOString() } });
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
   * failed Undo. countLabel forces "Snoozed 1 task until" (Tasks page). reload() runs after Undo so the page shows the true state. */
  actions.reportSnooze = function (res, until, reload, countLabel, retry) {
    var n = res.ok.length, bad = res.failed.length;
    if (!n) { if (bad) NM.reportError(res.failed[0].error, retry); else NM.toast("Nothing was snoozed"); return; }
    var text = "Snoozed " + (countLabel || n > 1 ? n + " task" + (n === 1 ? "" : "s") + " " : "") + "until " + NM.snoozeLabel(until) + (bad ? "; " + bad + " failed (" + res.failed[0].error.message + ")" : "");
    NM.toast(text, function () {
      res.undo().then(function (u) {
        if (u.failed.length) NM.toast("Could not undo " + u.failed.length + " of " + n + ": " + u.failed[0].error.message);
        return reload();
      });
    });
  };
})();
