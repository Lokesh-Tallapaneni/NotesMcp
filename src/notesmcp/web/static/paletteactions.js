/* Palette actions: Ctrl+K runs commands on the item in view or the selected rows.
 * context()  - which items the actions apply to (item page, or the selection / focused row on Tasks)
 * entries()  - the action rows to show for what is typed
 * run()      - performs one; Move, Due and Tag ask a second question inside the palette (a "mode")  */
(function () {
  var NM = (window.NM = window.NM || {});
  var pa = (NM.paletteActions = {});

  /* Items in scope: the item page's item, or the Tasks selection (else the focused row). */
  pa.context = function () {
    var m = /^\/item\/([^/?#]+)/.exec(window.location.pathname);
    if (m) return { ids: [decodeURIComponent(m[1])], page: "item" };
    if (typeof NM.paletteSelection === "function") {
      var ids = NM.paletteSelection();
      if (ids.length) return { ids: ids, page: "tasks" };
    }
    return { ids: [], page: "" };
  };

  /* The actions that make sense for the context; `view` is the item's /view when exactly one item is in scope. */
  pa.available = function (ctx, view) {
    if (!ctx.ids.length) return [];
    var one = ctx.ids.length === 1 && view ? view : null;
    var isNote = one && !one.item.is_task, done = one && one.item.done;
    var out = [];
    if (!isNote) out.push(done ? ["undone", "Reopen", ""] : ["done", "Complete", ""]);
    if (!isNote) out.push(["snooze", "Snooze…", ""]);
    out.push(["move", "Move to project…", ""]);
    if (ctx.ids.length === 1) {
      out.push(["parent", "Put under another item…", ""]);
      if (!isNote) out.push(["blocker", "Waits on another item…", ""]);
    }
    if (!isNote) out.push(["due", "Set due date…", ""]);
    if (!isNote) out.push(["assign", "Assign to…", ""]);
    out.push(["tag", "Add tag…", ""]);
    out.push(["pin", one && one.pinned ? "Unpin" : "Pin", ""]);
    out.push(["archive", "Archive", ""]);
    if (ctx.ids.length === 1) out.push(["link", "Copy link", ""]);
    return out;
  };

  pa.entries = function (ctx, view, typed) {
    var frag = String(typed || "").replace(/^>/, "").trim().toLowerCase();
    var n = ctx.ids.length;
    var scope = n === 1 ? (view ? view.item.title : "this item") : n + " selected";
    return pa.available(ctx, view)
      .filter(function (a) { return !frag || a[1].toLowerCase().indexOf(frag) !== -1; })
      .map(function (a) { return { kind: "action", group: "action", label: a[1], sub: scope, href: "#act-" + a[0], paletteAction: a[0] }; });
  };

  function reload() { document.dispatchEvent(new CustomEvent("nm:changed")); NM.refreshNav(); }
  function each(ids, call) { return NM.eachLimited(ids, call); }
  /* Items matching what is typed, as palette choices; the item itself is never offered. */
  function itemChoices(typed, self, first) {
    return NM.api("/api/v1/palette?q=" + encodeURIComponent(typed.trim())).then(function (d) {
      var found = (d.items || []).filter(function (x) { return (x.kind === "item" || x.kind === "note") && x.id && x.id !== self; });
      return (first || []).concat(found.slice(0, 12).map(function (x) { return { label: NM.plainTitle(x.label), sub: "", value: { id: x.id, title: NM.plainTitle(x.label) } }; }));
    });
  }

  /* ui: { close(), mode(spec) }. A mode is { placeholder, choices(typed) -> Promise<[{label, sub, value}]>, apply(value) }. */
  pa.run = function (id, ctx, ui) {
    var ids = ctx.ids, plural = function (n) { return n + (n === 1 ? " item" : " items"); };
    if (id === "done" || id === "undone" || id === "archive") {
      ui.close();
      return NM.itemActions.run(id, ids).then(function (res) { NM.itemActions.report(res, reload, { title: ctx.title, retry: function () { pa.run(id, ctx, ui); } }); reload(); });
    }
    if (id === "link") {
      ui.close();
      NM.copyText(window.location.origin + "/item/" + encodeURIComponent(ids[0]), "Link copied");
      return Promise.resolve();
    }
    if (id === "pin") {
      ui.close();
      return NM.api("/api/v1/pins").then(function (p) {
        var pinned = p.ids.indexOf(ids[0]) !== -1;
        return NM.api("/api/v1/items/" + ids[0] + (pinned ? "/unpin" : "/pin"), { body: {} }).then(function () {
          NM.toast(pinned ? "Unpinned" : "Pinned", function () { return NM.api("/api/v1/items/" + ids[0] + (pinned ? "/pin" : "/unpin"), { body: {} }).then(reload); });
          reload();
        });
      }).catch(function (err) { NM.reportError(err, null); });
    }
    if (id === "snooze") {
      ui.close();
      return NM.pickSnooze(document.body).then(function (c) {
        if (!c) return;
        return NM.itemActions.snooze(ids, c.until).then(function (res) { NM.itemActions.reportSnooze(res, c.until, reload, ids.length > 1, null, ctx.title); reload(); });
      });
    }
    if (id === "move") {
      ui.mode({
        placeholder: "Move to which project?",
        choices: function (typed) {
          var q = typed.trim().toLowerCase();
          return NM.api("/api/v1/projects/list", { body: { include_archived: false, limit: 200 } }).then(function (r) {
            return NM.projectTree(r.projects).filter(function (e) { return !q || e.path.toLowerCase().indexOf(q) !== -1; }).map(function (e) { return { label: e.path, sub: "", value: { id: e.project.id, path: e.path } }; });
          });
        },
        apply: function (target) {
          var projectId = target.id;
          ui.close();
          var before = {};
          return each(ids, function (itemId) { return NM.api("/api/v1/items/" + itemId).then(function (d) { before[itemId] = d.item.project_id || null; return d; }); }).then(function () {
            return each(ids, function (itemId) { return NM.api("/api/v1/items/" + itemId, { method: "PATCH", body: { project_id: projectId } }); });
          }).then(function (res) {
            if (!res.ok.length) { if (res.failed.length) NM.reportError(res.failed[0].error, null); return; }
            NM.toast(res.ok.length === 1 && ctx.title ? "Moved to " + target.path + ": " + NM.plainTitle(ctx.title) : "Moved " + plural(res.ok.length) + " to " + target.path, function () {
              return each(res.ok, function (itemId) { return NM.api("/api/v1/items/" + itemId, { method: "PATCH", body: before[itemId] ? { project_id: before[itemId] } : { clear_project: true } }); }).then(reload);
            });
            reload();
          });
        },
      });
      return Promise.resolve();
    }
    if (id === "parent") {
      var self = ids[0];
      ui.mode({
        placeholder: "Put under which item? Type to search",
        choices: function (typed) { return itemChoices(typed, self, typed.trim() ? [] : [{ label: "No parent", sub: "Take it out from under its parent", value: { id: "", title: "" } }]); },
        apply: function (to) {
          ui.close();
          return NM.api("/api/v1/items/" + self).then(function (d) {
            var before = d.item.parent_id || "", title = NM.plainTitle(d.item.title);
            return NM.api("/api/v1/items/" + self, { method: "PATCH", body: { parent_id: to.id } }).then(function () {
              NM.toast(to.id ? "Put under " + to.title + ": " + title : "No longer under another item: " + title, function () {
                return NM.api("/api/v1/items/" + self, { method: "PATCH", body: { parent_id: before } }).then(reload);
              });
              reload();
            });
          }).catch(function (err) { NM.reportError(err, null); });
        },
      });
      return Promise.resolve();
    }
    if (id === "blocker") {
      var blocked = ids[0];
      ui.mode({
        placeholder: "Waits on which item? Type to search",
        choices: function (typed) { return itemChoices(typed, blocked); },
        apply: function (blocker) {
          ui.close();
          return NM.api("/api/v1/dependencies/manage", { body: { action: "add", blocker_id: blocker.id, blocked_id: blocked } }).then(function () {
            NM.toast(NM.plainTitle(ctx.title || "This item") + " now waits on " + blocker.title, function () {
              return NM.api("/api/v1/dependencies/manage", { body: { action: "remove", blocker_id: blocker.id, blocked_id: blocked } }).then(reload);
            });
            reload();
          }).catch(function (err) { NM.reportError(err, null); });
        },
      });
      return Promise.resolve();
    }
    if (id === "assign") {
      // Any name works for a local task; names used lately come first, "Nobody" clears it.
      ui.mode({
        placeholder: "Assign to whom? Type a name",
        choices: function (typed) {
          var t = typed.trim();
          return NM.api("/api/v1/queries/assignees").then(function (r) {
            var names = r.assignees.filter(function (n) { return !t || n.toLowerCase().indexOf(t.toLowerCase()) !== -1; });
            var out = t && !names.some(function (n) { return n.toLowerCase() === t.toLowerCase(); }) ? [{ label: t, sub: "New name", value: t }] : [];
            return out.concat(names.map(function (n) { return { label: n, sub: "", value: n }; })).concat([{ label: "Nobody", sub: "Clears it", value: "" }]);
          });
        },
        apply: function (name) {
          ui.close();
          var before = {};
          return each(ids, function (itemId) { return NM.api("/api/v1/items/" + itemId).then(function (d) { before[itemId] = d.item.assignee || null; }); }).then(function () {
            return each(ids, function (itemId) { return NM.api("/api/v1/items/" + itemId + "/assignee", { body: { assignee: name || null } }); });
          }).then(function (res) {
            if (!res.ok.length) { if (res.failed.length) NM.reportError(res.failed[0].error, null); return; }
            var what = res.ok.length === 1 && ctx.title ? NM.plainTitle(ctx.title) : plural(res.ok.length);
            NM.toast((name ? "Assigned to " + name + ": " : "Unassigned: ") + what + (res.failed.length ? "; " + res.failed.length + " failed (" + res.failed[0].error.message + ")" : ""), function () {
              return each(res.ok, function (itemId) { return NM.api("/api/v1/items/" + itemId + "/assignee", { body: { assignee: before[itemId] } }); }).then(reload);
            });
            reload();
          });
        },
      });
      return Promise.resolve();
    }
    if (id === "due") {
      ui.mode({
        placeholder: "Due when? (tomorrow, fri 3pm, 2026-12-01)",
        choices: function (typed) {
          if (!typed.trim()) return Promise.resolve([{ label: "Today", sub: "", value: "today" }, { label: "Tomorrow", sub: "", value: "tomorrow" }, { label: "Next week", sub: "", value: "next monday" }, { label: "Clear the due date", sub: "", value: "" }]);
          return NM.dateFor(typed.trim()).then(function (r) { return r ? [{ label: NM.day(r.iso), sub: "Press Enter", value: typed.trim() }] : [{ label: "Not a date I can read", sub: "", value: null }]; });
        },
        apply: function (text) {
          if (text === null) return Promise.resolve();
          ui.close();
          var after = text ? NM.dateFor(text) : Promise.resolve(null);
          var before = {};
          return each(ids, function (itemId) { return NM.api("/api/v1/items/" + itemId).then(function (d) { before[itemId] = d.item.due_at || null; return d; }); }).then(function () { return after; }).then(function (when) {
            var body = text && when ? { due: when.iso } : { clear_due: true };
            return each(ids, function (itemId) { return NM.api("/api/v1/items/" + itemId, { method: "PATCH", body: body }); });
          }).then(function (res) {
            if (!res.ok.length) { if (res.failed.length) NM.reportError(res.failed[0].error, null); return; }
            NM.toast((text ? "Due date set on " : "Due date cleared on ") + plural(res.ok.length), function () {
              return each(res.ok, function (itemId) { return NM.api("/api/v1/items/" + itemId, { method: "PATCH", body: before[itemId] ? { due: before[itemId] } : { clear_due: true } }); }).then(reload);
            });
            reload();
          });
        },
      });
      return Promise.resolve();
    }
    if (id === "tag") {
      ui.mode({
        placeholder: "Tag name",
        choices: function (typed) {
          var name = typed.trim().replace(/^#/, "").toLowerCase();
          return NM.api("/api/v1/tags/list", { body: {} }).then(function (r) {
            var known = (r.tags || []).map(function (t) { return t.name; }).filter(function (t) { return !name || t.indexOf(name) !== -1; }).slice(0, 8);
            var out = known.map(function (t) { return { label: "#" + t, sub: "", value: t }; });
            if (name && known.indexOf(name) === -1) out.unshift({ label: 'New tag "#' + name + '"', sub: "", value: name });
            return out;
          }).catch(function () { return name ? [{ label: "#" + name, sub: "", value: name }] : []; });
        },
        apply: function (tag) {
          ui.close();
          return each(ids, function (itemId) { return NM.api("/api/v1/items/" + itemId, { method: "PATCH", body: { add_tags: [tag] } }); }).then(function (res) {
            if (!res.ok.length) { if (res.failed.length) NM.reportError(res.failed[0].error, null); return; }
            NM.toast("Tagged " + plural(res.ok.length) + " #" + tag, function () {
              return each(res.ok, function (itemId) { return NM.api("/api/v1/items/" + itemId, { method: "PATCH", body: { remove_tags: [tag] } }); }).then(reload);
            });
            reload();
          });
        },
      });
      return Promise.resolve();
    }
    return Promise.resolve();
  };
})();
