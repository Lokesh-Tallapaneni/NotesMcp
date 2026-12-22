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

  /* The actions that make sense for the context; `view` is the item's /view when exactly one item is in scope.
     With one item, an action its source cannot take is left out (the item page reads the same `can`); with
     several, every action is offered and each item the server refuses is named. */
  pa.available = function (ctx, view) {
    if (!ctx.ids.length) return [];
    var one = ctx.ids.length === 1 && view ? view : null;
    var isNote = one && !one.item.is_task, done = one && one.item.done;
    var can = function (key) { return !one || NM.can(one, key); };
    var out = [];
    if (!isNote && (done ? can("undone") : can("done"))) out.push(done ? ["undone", "Reopen", ""] : ["done", "Complete", ""]);
    if (!isNote && can("snooze")) out.push(["snooze", "Snooze…", ""]);
    if (can("move")) out.push(["move", "Move to project…", ""]);
    if (ctx.ids.length === 1) {
      out.push(["parent", "Put under another item…", ""]);
      if (!isNote) out.push(["blocker", "Waits on another item…", ""]);
    }
    if (!isNote && can("due")) out.push(["due", "Set due date…", ""]);
    if (!isNote && can("assignee")) out.push(["assign", "Assign to…", ""]);
    if (can("tags")) out.push(["tag", "Add tag…", ""]);
    out.push(["pin", one && one.item.pinned ? "Unpin" : "Pin", ""]);
    if (can("archive")) out.push(["archive", "Archive", ""]);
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
  /* {id: the field's value before} for the items a bulk call changed. */
  function previousOf(res, field) {
    var out = {};
    res.results.forEach(function (r) { if (r.ok) out[r.id] = r.previous ? r.previous[field] : null; });
    return out;
  }
  /* Items matching what is typed, as palette choices; the item itself is never offered. */
  function itemChoices(typed, self, first) {
    return NM.server.palette.search(typed.trim()).then(function (d) {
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
      return NM.server.items.get(ids[0]).then(function (current) {
        var pinned = current.item.pinned;
        return (pinned ? NM.server.pins.unpin : NM.server.pins.pin)(ids[0]).then(function () {
          NM.toast((pinned ? "Unpinned: " : "Pinned: ") + NM.plainTitle(current.item.title), function () { return (pinned ? NM.server.pins.pin : NM.server.pins.unpin)(ids[0]).then(reload); });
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
      // The projects are read once for this choice; each key filters them here.
      var projectsOnce = null;
      ui.mode({
        placeholder: "Move to which project?",
        choices: function (typed) {
          var q = typed.trim().toLowerCase();
          projectsOnce = projectsOnce || NM.server.projects.all({ include_archived: false }).catch(function (e) { projectsOnce = null; throw e; });
          return projectsOnce.then(function (r) {
            return NM.projectTree(r.items).filter(function (e) { return !q || e.path.toLowerCase().indexOf(q) !== -1; }).map(function (e) { return { label: e.path, sub: "", value: { id: e.project.id, path: e.path } }; });
          });
        },
        apply: function (target) {
          ui.close();
          return NM.itemActions.bulk({ action: "move", project_id: target.id }, ids).then(function (res) {
            if (!res.ok.length) { if (res.failed.length) NM.reportError(res.failed[0].error, null); return; }
            NM.toast(res.ok.length === 1 && ctx.title ? "Moved to " + target.path + ": " + NM.plainTitle(ctx.title) : "Moved " + plural(res.ok.length) + " to " + target.path, function () {
              return NM.itemActions.restoreEach(previousOf(res, "project_id"), function (projectId, group) {
                return NM.itemActions.bulk({ action: "move", project_id: projectId }, group);
              }).then(reload);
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
        choices: function (typed) { return itemChoices(typed, self, typed.trim() ? [] : [{ label: "No parent", sub: "Take it out from under its parent", value: { id: null, title: "" } }]); },
        apply: function (to) {
          ui.close();
          return NM.server.items.get(self).then(function (d) {
            var before = d.item.parent_id || null, title = NM.plainTitle(d.item.title);
            return NM.server.items.edit(self, { parent_id: to.id }).then(function () {
              NM.toast(to.id ? "Put under " + to.title + ": " + title : "No longer under another item: " + title, function () {
                return NM.server.items.edit(self, { parent_id: before }).then(reload);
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
          return NM.server.dependencies.add(blocker.id, blocked).then(function () {
            NM.toast(NM.plainTitle(ctx.title || "This item") + " now waits on " + blocker.title, function () {
              return NM.server.dependencies.remove(blocker.id, blocked).then(reload);
            });
            reload();
          }).catch(function (err) { NM.reportError(err, null); });
        },
      });
      return Promise.resolve();
    }
    if (id === "assign") {
      // The first item's project lists who can be picked; a local project also takes a new name.
      var peopleOf = null;
      var listed = function () {
        if (!peopleOf) {
          peopleOf = NM.server.items.get(ids[0]).then(function (d) {
            return d.item.project_id ? NM.server.projects.people(d.item.project_id) : { items: [], can_assign: true, can_add: true, note: null };
          });
        }
        return peopleOf;
      };
      var names = {};
      ui.mode({
        placeholder: "Assign to whom? Type a name",
        choices: function (typed) {
          var t = typed.trim(), q = t.toLowerCase();
          return listed().then(function (r) {
            if (!r.can_assign) return [{ label: r.note || "Nobody can be assigned here", sub: "", value: null }];
            var found = r.items.filter(function (p) { return !q || p.name.toLowerCase().indexOf(q) !== -1 || (p.detail || "").toLowerCase().indexOf(q) !== -1; });
            found.forEach(function (p) { names[p.id] = p.name; });
            var out = r.can_add && t && !r.items.some(function (p) { return p.name.toLowerCase() === q; }) ? [{ label: "Add " + t, sub: "New", value: t }] : [];
            return out.concat(found.map(function (p) { return { label: p.name, sub: p.detail || "", value: p.id }; })).concat([{ label: "Nobody", sub: "Clears it", value: "" }]);
          });
        },
        apply: function (value) {
          ui.close();
          if (value === null) return Promise.resolve(); // the note line explains; it changes nothing
          var name = value ? names[value] || value : "";
          // One request; each result carries who had the item before, which Undo puts back.
          return NM.itemActions.bulk({ action: "assign", assignee: value || null }, ids).then(function (res) {
            if (!res.ok.length) { if (res.failed.length) NM.reportError(res.failed[0].error, null); return; }
            var what = res.ok.length === 1 && ctx.title ? NM.plainTitle(ctx.title) : plural(res.ok.length);
            NM.toast((name ? "Assigned to " + name + ": " : "Unassigned: ") + what + (res.failed.length ? "; " + res.failed.length + " failed (" + res.failed[0].error.message + ")" : ""), function () {
              return NM.itemActions.restoreEach(previousOf(res, "assignee"), function (who, group) {
                return NM.itemActions.bulk({ action: "assign", assignee: who }, group);
              }).then(reload);
            });
            reload();
          });
        },
      });
      return Promise.resolve();
    }
    if (id === "due") {
      var dueTimer = null;
      ui.mode({
        placeholder: "Due when? (tomorrow, fri 3pm, 2026-12-01)",
        choices: function (typed) {
          if (!typed.trim()) return Promise.resolve([{ label: "Today", sub: "", value: "today" }, { label: "Tomorrow", sub: "", value: "tomorrow" }, { label: "Next week", sub: "", value: "next monday" }, { label: "Clear the due date", sub: "", value: "" }]);
          // Read after a pause in typing; the palette shows only the answer for the newest text.
          return new Promise(function (wait) { clearTimeout(dueTimer); dueTimer = setTimeout(wait, 150); }).then(function () { return NM.dateFor(typed.trim()); }).then(function (r) { return r ? [{ label: NM.day(r.iso), sub: "Press Enter", value: typed.trim() }] : [{ label: "Not a date I can read", sub: "", value: null }]; });
        },
        apply: function (text) {
          if (text === null) return Promise.resolve();
          ui.close();
          var after = text ? NM.dateFor(text) : Promise.resolve(null);
          return after.then(function (when) {
            return NM.itemActions.bulk({ action: "set_due", due: text && when ? when.iso : null }, ids);
          }).then(function (res) {
            if (!res.ok.length) { if (res.failed.length) NM.reportError(res.failed[0].error, null); return; }
            var what = res.ok.length === 1 && ctx.title ? ": " + NM.plainTitle(ctx.title) : " on " + plural(res.ok.length);
            NM.toast((text ? "Due date set" : "Due date cleared") + what, function () {
              return NM.itemActions.restoreEach(previousOf(res, "due"), function (due, group) {
                return NM.itemActions.bulk({ action: "set_due", due: due }, group);
              }).then(reload);
            });
            reload();
          });
        },
      });
      return Promise.resolve();
    }
    if (id === "tag") {
      var tagsOnce = null;
      ui.mode({
        placeholder: "Tag name",
        choices: function (typed) {
          var name = typed.trim().replace(/^#/, "").toLowerCase();
          tagsOnce = tagsOnce || NM.server.tags.all({}).catch(function (e) { tagsOnce = null; throw e; });
          return tagsOnce.then(function (r) {
            var known = (r.items || []).map(function (t) { return t.name; }).filter(function (t) { return !name || t.indexOf(name) !== -1; }).slice(0, 8);
            var out = known.map(function (t) { return { label: "#" + t, sub: "", value: t }; });
            if (name && known.indexOf(name) === -1) out.unshift({ label: 'New tag "#' + name + '"', sub: "", value: name });
            return out;
          }).catch(function () { return name ? [{ label: "#" + name, sub: "", value: name }] : []; });
        },
        apply: function (tag) {
          ui.close();
          // One request; the server writes a synced item's tag as its label at the provider.
          return NM.itemActions.bulk({ action: "tag", add_tags: [tag] }, ids).then(function (res) {
            if (!res.ok.length) { if (res.failed.length) NM.reportError(res.failed[0].error, null); return; }
            // Undo takes the tag off only where this added it, not where it already was.
            var before = previousOf(res, "tags");
            var added = res.ok.filter(function (itemId) { return (before[itemId] || []).indexOf(tag) === -1; });
            NM.toast(res.ok.length === 1 && ctx.title ? "Tagged #" + tag + ": " + NM.plainTitle(ctx.title) : "Tagged " + plural(res.ok.length) + " #" + tag, added.length ? function () {
              return NM.itemActions.bulk({ action: "tag", remove_tags: [tag] }, added).then(reload);
            } : null);
            reload();
          });
        },
      });
      return Promise.resolve();
    }
    return Promise.resolve();
  };
})();
