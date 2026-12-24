/* Item actions shared by every page: one bulk call per action, with an Undo that is one call too.
 *
 * snooze(items, until) snoozes ids (or {id} objects) and resolves
 *   { ok: [{id, previous}], failed: [{id, error}], undo }
 * where previous is the item's snooze before (the server says), and undo is null when nothing
 * changed, otherwise a function that restores exactly the items that were snoozed (back to their
 * earlier snooze if it is still in the future, else awake) and resolves { ok, failed } without ever
 * rejecting. NM.api is read at call time so tests can stub it.
 */
(function () {
  "use strict";
  var NM = window.NM;
  if (!NM) return;

  var actions = (NM.itemActions = {});
  // Per-item refusals worth trying again (the batch ran out of time, or the source is rate limited).
  var RETRYABLE = { time_budget: true, ratelimit_floor: true };

  function futureOrNull(value) {
    var t = value ? new Date(value) : null;
    return t && !isNaN(t.getTime()) && t.getTime() > Date.now() ? t : null;
  }

  function itemError(r) {
    var e = new Error(r.error.message);
    e.code = r.error.code;
    if (RETRYABLE[r.error.code]) e.status = 429;
    return e;
  }

  actions.STALE_TICK = "This note changed since you opened it, so nothing was ticked. It now shows the latest version; tick again if you still want to.";

  /* A task box in a rendered body was clicked: tick or untick its line on the version shown (`version`
     is that version's updated_at). Called from the click handler, where the box has already flipped,
     so the box's own state is the one asked for. Returns null for a box that names no line, else a
     promise that rejects like the server (409: the body changed since it was shown). */
  actions.tickLine = function (itemId, box, version) {
    var line = parseInt(box.getAttribute("data-task-line"), 10);
    if (isNaN(line) || line < 0) return null;
    box.disabled = true;
    var release = function () { box.disabled = false; };
    return NM.server.items.checkTaskLine(itemId, { line: line, checked: box.checked, expected_updated_at: version })
      .then(function (out) { release(); return out; }, function (err) { release(); throw err; });
  };

  /* POST /items/bulk for `ids`. Resolves { ok: [ids], failed: [{id, error}], results } and never
     rejects: when the whole request fails, every id fails with that error. */
  actions.bulk = function (body, ids) {
    return NM.server.items.bulk(Object.assign({ ids: ids }, body)).then(function (out) {
      var res = { ok: [], failed: [], results: out.results };
      out.results.forEach(function (r) {
        if (r.ok) res.ok.push(r.id); else res.failed.push({ id: r.id, error: itemError(r) });
      });
      return res;
    }, function (err) {
      return { ok: [], failed: ids.map(function (id) { return { id: id, error: err }; }), results: [] };
    });
  };

  /* Runs several bulk calls and joins their results into one { ok, failed }. */
  function joined(calls) {
    return Promise.all(calls).then(function (all) {
      return all.reduce(function (acc, r) { return { ok: acc.ok.concat(r.ok), failed: acc.failed.concat(r.failed) }; }, { ok: [], failed: [] });
    });
  }

  /* Puts each id back to its own earlier value: one call per distinct value, `call(value, ids)`. */
  actions.restoreEach = function (previous, call) {
    var groups = {}, order = [];
    Object.keys(previous).forEach(function (id) {
      var key = JSON.stringify(previous[id]);
      if (!groups[key]) { groups[key] = []; order.push(key); }
      groups[key].push(id);
    });
    return joined(order.map(function (key) { return call(JSON.parse(key), groups[key]); }));
  };

  actions.snooze = function (items, until) {
    var ids = items.map(function (it) { return typeof it === "string" ? it : it.id; });
    return actions.bulk({ action: "snooze", until: until.toISOString() }, ids).then(function (res) {
      var before = {};
      res.results.forEach(function (r) { if (r.ok) before[r.id] = r.previous ? r.previous.snoozed_until : null; });
      var ok = res.ok.map(function (id) { return { id: id, previous: before[id] || null }; });
      var undo = null;
      if (ok.length) {
        undo = function () {
          var back = {};
          ok.forEach(function (o) { var t = futureOrNull(o.previous); back[o.id] = t ? t.toISOString() : null; });
          return actions.restoreEach(back, function (when, group) {
            return actions.bulk(when ? { action: "snooze", until: when } : { action: "wake" }, group);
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

  /* A new day for one task ({id, title, due_at}); it keeps its time of day (NM.dueOnDay). The toast's Undo puts the
     old date back. ``reload`` runs after each; ``retry`` is offered when the server could not be reached. */
  actions.moveDue = function (task, key, reload, retry) {
    return NM.server.items.edit(task.id, { due: NM.dueOnDay(key, task.due_at) }).then(function () {
      var when = key === NM.addDays(NM.todayKey(), 1) ? "tomorrow" : NM.day(NM.atInZone(key, 12, 0).toISOString());
      NM.toast("Due " + when + ": " + NM.plainTitle(task.title), function () {
        NM.server.items.edit(task.id, { due: task.due_at }).then(function () { NM.refreshNav(); return reload(); }, NM.showError);
      });
      NM.refreshNav();
      return reload();
    }).catch(function (err) { NM.reportError(err, retry); throw err; });
  };

  /* Complete, Reopen, Archive and Restore: one bulk call for all the ids, and the action that reverses it. */
  var KINDS = {
    done: { action: "complete", back: "undone", past: "Completed", verb: "complete", can: "done" },
    undone: { action: "reopen", back: "done", past: "Reopened", verb: "reopen", can: "undone" },
    archive: { action: "archive", back: "restore", past: "Archived", verb: "archive", can: "archive" },
    restore: { action: "restore", back: "archive", past: "Restored", verb: "restore", can: "archive" },
  };
  actions.KINDS = KINDS;

  /* Resolves { kind, ok: [ids], failed: [{id, error}], undo } like snooze(); undo reverses only what changed,
     and only on items whose source can take the reverse (a provider that cannot reopen gets no Undo). */
  actions.run = function (kind, ids, button) {
    var spec = KINDS[kind];
    return NM.withBusy(button, actions.bulk({ action: spec.action }, ids)).then(function (res) {
      var back = KINDS[spec.back], source = {}, nextDue = {};
      res.results.forEach(function (r) { source[r.id] = r.source; if (r.next_due) nextDue[r.id] = r.next_due; });
      var undoable = res.ok.filter(function (id) { return NM.can({ source: source[id] }, back.can); });
      var undo = undoable.length ? function () { return actions.bulk({ action: back.action }, undoable); } : null;
      return { kind: kind, ok: res.ok, failed: res.failed, undo: undo, nextDue: nextDue };
    });
  };

  /* Show a task as done the moment its Complete control is pressed, before the server answers. The control stays
     enabled (aria-disabled instead of disabled), so keyboard focus is kept, and a second press while it waits is
     refused. Returns null when it is already waiting, else a function that puts the control back. */
  actions.tick = function (button) {
    if (button.getAttribute("aria-disabled") === "true") return null;
    var before = button.innerHTML;
    button.setAttribute("aria-disabled", "true");
    if (button.classList.contains("status-btn")) button.innerHTML = NM.status("done");
    return function () { button.removeAttribute("aria-disabled"); button.innerHTML = before; };
  };

  /* ". Next one due tomorrow." when completing ``id`` made the next copy of a repeating task. */
  function nextOne(res, id) {
    var due = res.nextDue && res.nextDue[id], day = due ? NM.day(due) : "";
    if (!day) return "";
    return ". Next one due " + (/^(Today|Tomorrow)$/.test(day) ? day.toLowerCase() : day) + ".";
  }

  /* The toast for a run() result: "Completed: Call Sam" for one task with opts.title, else "Completed" or
     "Completed 3 tasks" (countLabel names the noun, "item" by default); failures named, Undo only for what changed, Retry when nothing went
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
    var text = n === 1 && !bad && opts.title ? past + ": " + NM.plainTitle(opts.title) + nextOne(res, res.ok[0]) : past + (opts.countLabel || n > 1 ? " " + n + " " + (typeof opts.countLabel === "string" ? opts.countLabel : "item") + (n === 1 ? "" : "s") : "") +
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

  /* A Copy button on each code block of rendered markdown under root, as code hosts do: selecting
     a command by hand is fiddly, worst on a phone. Safe to call again after a repaint. */
  NM.codeCopy = function (root) {
    root.querySelectorAll(".md pre").forEach(function (pre) {
      if (pre.parentNode.classList.contains("md-code")) return;
      var box = document.createElement("div");
      box.className = "md-code";
      pre.parentNode.insertBefore(box, pre);
      box.appendChild(pre);
      box.insertAdjacentHTML("beforeend", '<button type="button" class="btn quiet md-copy" aria-label="Copy code">Copy</button>');
    });
  };
  document.addEventListener("click", function (e) {
    var btn = e.target.closest && e.target.closest(".md-copy");
    if (!btn) return;
    var text = btn.parentNode.querySelector("pre").textContent.replace(/\n$/, "");
    NM.copyText(text, "Copied: " + (text.split("\n")[0].trim().slice(0, 60) || "code"));
  });
})();
