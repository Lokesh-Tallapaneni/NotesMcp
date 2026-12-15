/* Project page: one fetch of the project view; the id comes from the URL. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var pid = location.pathname.split("/").filter(Boolean)[1];
  var view = null;
  // Tasks is where the page opens; Overview (figures, chart, updates) is kept in the address so a link reopens it.
  var tab = location.hash === "#overview" ? "overview" : "tasks";
  var PANELS = { tasks: "project-body", overview: "project-overview" };
  var WHOLE_PAGE = ["project-actions", "project-tabs", "project-body", "project-overview"];
  function showTab(name, moved) {
    tab = name;
    Object.keys(PANELS).forEach(function (key) {
      $("tab-" + key).setAttribute("aria-selected", String(key === name));
      $(PANELS[key]).hidden = key !== name;
    });
    history.replaceState(null, "", location.pathname + location.search + (name === "overview" ? "#overview" : ""));
    if (name === "overview" && view) drawBurn();
    if (moved) NM.swapIn($(PANELS[name]), name === "overview" ? 1 : -1);
  }
  /* The whole project, or none of it: an archived or unknown project shows one notice instead. */
  function showProject(shown) {
    WHOLE_PAGE.forEach(function (id) { $(id).hidden = !shown; });
    if (shown) showTab(tab, false);
  }
  function drawBurn() {
    NM.fitChart($("burn"), function (width) { return burnup(view.burnup, width); });
  }

  function tile(label, value, sub, cls) {
    return '<div class="s-db50155"><div class="meta">' + label + '</div><div class="nums ' + (cls || "") + ' s-4bdfdaa">' + value + (sub ? ' <span class="meta s-57a3141">' + sub + "</span>" : "") + "</div></div>";
  }
  /* A task row: its circle completes it, as on Today, Tasks and Inbox (X does the same on the focused row). */
  function line(t, detail) {
    var lead = t.status === "done" ? NM.status(t.status)
      : '<button type="button" class="status-btn" data-act="done" data-id="' + NM.esc(t.id) + '" aria-label="Complete: ' + NM.title(t.title) + '">' + NM.completeGlyph(t.status) + "</button>";
    return '<div class="row s-fdd09d8">' + lead + '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(t.id) + '">' + NM.title(t.title) + '</a><div class="meta">' + detail + "</div></div></div>";
  }
  function burnup(points, width) {
    // Drawn at the real width, so text keeps the type scale instead of scaling with the SVG; the right pad keeps the last date inside.
    var W = width || 520, H = 200, left = 34, base = H - 28, top = 14, max = Math.max.apply(null, points.map(function (p) { return p.scope; }).concat([1]));
    var x = function (i) { return left + i * ((W - left - 30) / Math.max(points.length - 1, 1)); }, y = function (v) { return base - v / max * (base - top); };
    var line = function (key, color, dash) { return '<polyline fill="none" stroke="' + color + '" stroke-width="2"' + (dash ? ' stroke-dasharray="5 4"' : "") + ' points="' + points.map(function (p, i) { return x(i) + "," + y(p[key]); }).join(" ") + '"/>'; };
    var labels = points.map(function (p, i) { return '<text x="' + x(i) + '" y="' + (H - 8) + '" font-size="12" fill="var(--ink-2)" text-anchor="middle">' + NM.esc(new Date(p.at).toLocaleDateString("en-GB", { day: "numeric", month: "short" })) + "</text>"; }).join("");
    var last = points[points.length - 1];
    return '<svg class="chart" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Burn-up: scope ' + last.scope + ", done " + last.done + '"><line x1="' + left + '" x2="' + W + '" y1="' + base + '" y2="' + base + '" stroke="var(--line)"/>' + line("scope", "var(--ink-3)", true) + line("done", "var(--ink)", false) +
      '<text x="' + (W - 12) + '" y="' + (Math.max(y(last.scope) - 6, 12) - (last.scope === last.done ? 16 : 0)) + '" font-size="12" fill="var(--ink-2)" text-anchor="end">Scope ' + last.scope + '</text><text x="' + (W - 12) + '" y="' + (y(last.done) - 6) + '" font-size="12" fill="var(--ink)" text-anchor="end">Done ' + last.done + "</text>" + labels + "</svg>";
  }
  function render(d) {
    view = d;
    var c = d.counts, health = d.health;
    document.title = d.project.name + " · NotesMCP";
    // An archived project's items are hidden everywhere, so its figures would all read 0; it is one notice with Restore.
    var archived = !!d.project.archived;
    showProject(!archived);
    $("project-missing").hidden = !archived;
    if (archived) {
      $("title").textContent = d.project.name;
      $("sub").textContent = "Archived";
      $("project-missing").innerHTML = '<div class="empty"><b class="empty-title">Archived</b><p class="meta">Its tasks and notes are hidden until you restore it.</p><button type="button" class="btn" id="restore-project">Restore</button></div>';
      return;
    }
    $("title").innerHTML = NM.esc(d.project.name) + ' <span class="pill ' + NM.HEALTH[health][1] + ' s-0e09fe0">' + NM.HEALTH[health][0] + "</span>";
    $("sub").textContent = c.total + " task" + (c.total === 1 ? "" : "s") + (d.target_at ? " · target " + NM.day(d.target_at) : "");
    $("set-target").textContent = d.target_at ? "Change target" : "Set target";
    $("tiles").innerHTML = tile("Done", c.done, "of " + c.total) + tile("Overdue", c.overdue, "", c.overdue ? "due-over" : "") + tile("Waiting", c.waiting, "", c.waiting ? "due-wait" : "") + tile("Open", c.total - c.done, "") + tile("Days to target", d.days_to_target === null ? "—" : d.days_to_target, d.days_to_target !== null && d.days_to_target < 0 ? "past" : "", d.days_to_target !== null && d.days_to_target < 0 ? "due-over" : "");
    // Measured only while Overview shows; a hidden chart is drawn when its tab is chosen.
    if (tab === "overview") drawBurn();
    $("updates").innerHTML = d.updates.length ? d.updates.map(function (u) {
      var mine = u.author === "web" || u.author === "local";
      var h = u.health ? ' <span class="pill ' + NM.HEALTH[u.health][1] + '">' + NM.HEALTH[u.health][0] + "</span>" : "";
      return '<div class="row s-b168b8b"><span class="who' + (mine ? "" : " agent") + '" aria-hidden="true">' + (mine ? "YO" : "AI") + '</span><div class="grow"><div><b>' + NM.esc(mine ? "You" : u.author) + '</b> <span class="meta">' + NM.esc(NM.ago(u.created_at)) + "</span>" + h + '</div><div class="s-a548ea7">' + NM.esc(u.body) + "</div></div></div>";
    }).join("") : "";
    // Nothing posted yet: the section stays hidden; Post update above the figures is how one starts.
    $("updates-section").hidden = !d.updates.length;
    $("tasks-n").textContent = d.tasks.length + " open";
    $("tasks").innerHTML = d.tasks.length ? d.tasks.map(function (t) {
      var due = t.status === "overdue" ? '<span class="due-over">' + NM.overdueLabel(t.days_overdue) + "</span>" : t.due_at ? "Due " + NM.esc(NM.day(t.due_at)) : "";
      return line(t, [due, t.waiting_on ? "waits on " + t.waiting_on : ""].filter(Boolean).join(" · "));
    }).join("") : '<div class="empty">Nothing open in this project.</div>';
    // The side sections are drawn only when they have something in them.
    $("blocking-sec").hidden = !d.blocking.length;
    $("next-sec").hidden = !d.next_due.length;
    $("notes-sec").hidden = !d.notes.length;
    $("blocking").innerHTML = d.blocking.map(function (t) { return line(t, "holds up " + t.holds_up); }).join("");
    $("next").innerHTML = d.next_due.map(function (t) { return '<div class="row s-9efc871"><a class="title grow" href="/item/' + encodeURIComponent(t.id) + '">' + NM.title(t.title) + '</a><span class="meta">' + NM.esc(NM.day(t.due_at)) + "</span></div>"; }).join("");
    $("notes").innerHTML = d.notes.map(function (n) { return '<div class="row s-9efc871"><a class="title grow" href="/notes?note=' + encodeURIComponent(n.id) + '">' + NM.title(n.title, "(untitled)") + "</a></div>"; }).join("");
  }
  /* Where the project sits: its parents as a path above the title, its sub-projects at the side. */
  function place(projects) {
    var tree = NM.projectTree(projects), byId = {};
    tree.forEach(function (e) { byId[e.project.id] = e.project; });
    var chain = [];
    for (var at = byId[pid] && byId[byId[pid].parent_id]; at && chain.length < 20; at = byId[at.parent_id]) chain.unshift(at);
    $("crumbs").innerHTML = '<a class="link" href="/projects">Projects</a>' + chain.map(function (p) { return ' › <a class="link" href="/projects/' + encodeURIComponent(p.id) + '">' + NM.esc(p.name) + "</a>"; }).join("");
    var kids = tree.filter(function (e) { return e.project.parent_id === pid; });
    $("sub-sec").hidden = !kids.length;
    $("sub-n").textContent = kids.length ? String(kids.length) : "";
    $("subprojects").innerHTML = kids.map(function (e) { return '<div class="row s-9efc871"><a class="title grow" href="/projects/' + encodeURIComponent(e.project.id) + '">' + NM.esc(e.project.name) + "</a></div>"; }).join("");
  }
  var refresh = NM.page({
    host: function () { return $("error"); },
    load: function () {
      NM.server.projects.all({ include_archived: true }).then(function (r) { place(r.items); }).catch(function () {});
      return NM.server.projects.view(pid);
    },
    render: function (d) { $("error").hidden = true; render(d); },
    failed: function (e) {
      $("sub").textContent = "";
      // A project that does not exist is one empty state, without the controls of a project.
      var missing = e && e.status === 404;
      showProject(!missing);
      $("project-missing").hidden = !missing;
      if (missing) {
        $("project-missing").innerHTML = '<div class="empty">This project does not exist. <a class="link" href="/projects">See all projects</a>.</div>';
        $("error").hidden = true;
        return;
      }
      $("error").hidden = false;
      $("error").textContent = e.message;
    },
  });
  var load = refresh.load;
  // Local projects keep their own People list (the assignee picker reads it); a source lists its own.
  function people() {
    return NM.server.projects.people(pid).then(function (r) {
      $("people-sec").hidden = !r.can_add;
      $("people").innerHTML = r.items.map(function (p) {
        return '<div class="row s-9efc871"><span class="grow">' + NM.esc(p.name) + '</span><button type="button" class="btn quiet" data-rm-person="' + NM.esc(p.id) + '" data-name="' + NM.esc(p.name) + '" aria-label="Remove ' + NM.esc(p.name) + '">Remove</button></div>';
      }).join("");
    }).catch(function () { $("people-sec").hidden = true; });
  }
  function addPerson(name) {
    return NM.server.projects.addPerson(pid, name).then(function (p) { return people().then(function () { return p; }); });
  }
  people();
  $("add-person").addEventListener("submit", function (e) {
    e.preventDefault();
    var input = $("add-person-input"), name = input.value.trim();
    if (!name) return;
    $("add-person-err").textContent = "";
    addPerson(name).then(function (p) {
      input.value = "";
      NM.toast("Added to People: " + p.name, function () { return NM.server.projects.removePerson(pid, p.id).then(people); });
    }).catch(function (err) { $("add-person-err").textContent = err.message; });
  });
  $("people").addEventListener("click", function (e) {
    var btn = e.target.closest("[data-rm-person]");
    if (!btn) return;
    var name = btn.getAttribute("data-name");
    btn.disabled = true;
    NM.server.projects.removePerson(pid, btn.getAttribute("data-rm-person")).then(function () {
      NM.toast("Removed from People: " + name, function () { return addPerson(name); });
      return people();
    }).catch(function (err) { btn.disabled = false; NM.toast(err.message); });
  });
  showTab(tab, false);
  $("project-tabs").addEventListener("click", function (e) {
    var chosen = e.target.closest("[data-ptab]");
    if (chosen && chosen.getAttribute("data-ptab") !== tab) showTab(chosen.getAttribute("data-ptab"), true);
  });
  $("add-task-btn").addEventListener("click", function () {
    if (tab !== "tasks") showTab("tasks", true);
    $("add-task-input").focus();
  });
  function titleOf(id) {
    var hit = view ? view.tasks.concat(view.blocking).filter(function (t) { return t.id === id; })[0] : null;
    return hit ? hit.title : "";
  }
  function complete(id, b) {
    var untick = NM.itemActions.tick(b);
    if (!untick) return;
    var title = titleOf(id);
    NM.itemActions.run("done", [id], b).then(function (res) {
      if (!res.ok.length) untick();
      NM.itemActions.report(res, load, { title: title, retry: function () { complete(id, b); } });
      load(); NM.refreshNav();
    });
  }
  var dlg = $("update-dialog");
  document.addEventListener("click", function (e) {
    var done = e.target.closest('#main [data-act="done"]');
    if (done) { complete(done.getAttribute("data-id"), done); return; }
    if (e.target.id === "post-update") { $("ud-err").textContent = ""; $("ud-body").value = ""; $("ud-health").value = ""; dlg.showModal(); $("ud-body").focus(); return; }
    if (e.target.id === "ud-cancel") { dlg.close(); return; }
    if (e.target.id === "restore-project") {
      var btn = e.target, name = view ? view.project.name : "";
      btn.disabled = true;
      // As on the Projects list: undoable, and a taken name comes back as the server's sentence.
      NM.server.projects.restore(pid).then(function (r) {
        NM.toast("Restored: " + name + (r.moved_to_root ? " (at the top level, its parent is archived)" : ""), function () {
          NM.server.projects.archive(pid).then(load).then(NM.refreshNav).catch(function (err) { NM.toast(err.message); });
        });
        return load();
      }).then(NM.refreshNav).catch(function (err) { btn.disabled = false; NM.toast(err.message); });
      return;
    }
    if (e.target.id === "set-target") {
      NM.pickDate(e.target, { value: view && view.target_at ? view.target_at.slice(0, 10) : "" }).then(function (c) {
        if (!c) return;
        NM.server.projects.setTarget(pid, c.clear ? null : c.date).then(function () { NM.toast((c.clear ? "Target cleared: " : "Target set: ") + (view ? view.project.name : "")); return load(); }).catch(function (err) { NM.toast(err.message); });
      });
    }
  });
  document.addEventListener("submit", function (e) {
    if (e.target.id !== "update-form") return;
    e.preventDefault();
    var body = $("ud-body").value.trim(), health = $("ud-health").value || null;
    if (!body) { $("ud-err").textContent = "Write what changed first."; return; }
    $("ud-send").disabled = true;
    NM.server.projects.postUpdate(pid, body, health).then(function () { dlg.close(); NM.toast("Update posted"); return load(); }).catch(function (err) { $("ud-err").textContent = err.message; }).then(function () { $("ud-send").disabled = false; });
  });
  load();
  /* "+ Add task": the same capture parser as everywhere, with the project already chosen. */
  var capture = NM.quickAdd.session();
  $("add-task").addEventListener("submit", function (e) {
    e.preventDefault();
    var input = $("add-task-input"), form = this;
    if (capture.busy() || !input.value.trim()) return;
    $("add-task-err").textContent = "";
    NM.quickAdd.busyUi(form, input, true);
    capture.submit(input.value, { projectId: pid, isTask: true }).then(function (item) {
      input.value = "";
      NM.toast("Added: " + NM.plainTitle(item.title), function () { return NM.itemActions.run("archive", [item.id]).then(function () { return load(); }); });
      return load();
    }).catch(function (err) { $("add-task-err").textContent = err.message; }).then(function () { NM.quickAdd.busyUi(form, input, false); input.focus(); });
  });
  NM.listKeys(function () { return Array.prototype.slice.call(document.querySelectorAll("#main .row")); });
})();
