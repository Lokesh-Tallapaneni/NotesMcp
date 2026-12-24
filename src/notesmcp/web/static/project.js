/* Project page: one fetch of the project view; the id comes from the URL. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var pid = location.pathname.split("/").filter(Boolean)[1];
  var view = null;
  // Tasks is where the page opens at every width; Overview (chart, updates) is kept in the address so a link
  // reopens it. The figures are one line under the title, on both tabs.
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

  /* The figures as one line under the title, on both tabs: "3 of 12 done · 2 overdue · target 3 Jan (9 days left)".
     A part shows only when it says something (no "0 waiting", no target dash), as the Android facts do. */
  function summary(c, d) {
    var parts = [c.total ? c.done + " of " + c.total + " done" : "No tasks yet"];
    if (c.overdue) parts.push('<span class="due-over">' + c.overdue + " overdue</span>");
    if (c.waiting) parts.push('<span class="due-wait">' + c.waiting + " waiting</span>");
    if (d.target_at) {
      var days = d.days_to_target, left = days === null ? "" : days > 0 ? " (" + days + (days === 1 ? " day left)" : " days left)")
        : days === 0 ? " (today)" : ' <span class="due-over">(' + -days + (days === -1 ? " day past)" : " days past)") + "</span>";
      parts.push("target " + NM.esc(NM.day(d.target_at)) + left);
    }
    return parts.join(" · ");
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
    var labels = points.map(function (p, i) { return '<text x="' + x(i) + '" y="' + (H - 8) + '" fill="var(--ink-2)" text-anchor="middle">' + NM.esc(new Date(p.at).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: NM.zoneId() })) + "</text>"; }).join("");
    var last = points[points.length - 1];
    return '<svg class="chart" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Burn-up: scope ' + last.scope + ", done " + last.done + '"><line x1="' + left + '" x2="' + W + '" y1="' + base + '" y2="' + base + '" stroke="var(--line)"/>' + line("scope", "var(--ink-3)", true) + line("done", "var(--ink)", false) +
      '<text x="' + (W - 12) + '" y="' + (Math.max(y(last.scope) - 6, 12) - (last.scope === last.done ? 16 : 0)) + '" fill="var(--ink-2)" text-anchor="end">Scope ' + last.scope + '</text><text x="' + (W - 12) + '" y="' + (y(last.done) - 6) + '" fill="var(--ink)" text-anchor="end">Done ' + last.done + "</text>" + labels + "</svg>";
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
    $("sub").innerHTML = summary(c, d);
    $("set-target").textContent = d.target_at ? "Change target" : "Set target";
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
    $("tasks").innerHTML = d.tasks.length ? taskRows(d) : '<div class="empty">Nothing open in this project.</div>';
    // The side sections are drawn only when they have something in them.
    $("blocking-sec").hidden = !d.blocking.length;
    $("notes-sec").hidden = !d.notes.length;
    $("blocking").innerHTML = d.blocking.map(function (t) { return line(t, "holds up " + t.holds_up); }).join("");
    $("notes").innerHTML = d.notes.map(function (n) { return '<div class="row s-9efc871"><a class="title grow" href="/notes?note=' + encodeURIComponent(n.id) + '">' + NM.title(n.title, "(untitled)") + "</a></div>"; }).join("");
  }
  /* Where the project sits: its parents as a path above the title, its sub-projects at the side. */
  function place(p) {
    var link = function (x) { return '<a class="link" href="/projects/' + encodeURIComponent(x.id) + '">' + NM.esc(x.name) + "</a>"; };
    $("crumbs").innerHTML = '<a class="link" href="/projects">Projects</a>' + p.path.map(function (x) { return " › " + link(x); }).join("");
    $("sub-sec").hidden = !p.children.length;
    $("sub-n").textContent = p.children.length ? String(p.children.length) : "";
    $("subprojects").innerHTML = p.children.map(function (x) { return '<div class="row s-9efc871">' + link(x).replace('class="link"', 'class="title grow"') + "</div>"; }).join("");
  }
  // The open tasks are drawn a hundred at a time; a refresh keeps as many as were shown.
  var TASK_STEP = 100, shownTasks = TASK_STEP;
  function taskRows(d) {
    var rows = d.tasks.slice(0, shownTasks).map(function (t) {
      var due = t.status === "overdue" ? '<span class="due-over">' + NM.overdueLabel(t.days_overdue) + "</span>" : t.due_at ? "Due " + NM.esc(NM.day(t.due_at)) : "";
      return line(t, [due, t.waiting_on ? "waits on " + t.waiting_on : ""].filter(Boolean).join(" · "));
    }).join("");
    var left = d.tasks.length - shownTasks;
    return rows + (left > 0 ? '<div class="more-bar" role="status"><span class="meta">Showing the first ' + shownTasks + " of " + d.tasks.length + '</span><button type="button" class="btn" data-tasks-more>Show more</button></div>' : "");
  }
  var refresh = NM.page({
    host: function () { return $("error"); },
    load: function () { return NM.server.projects.view(pid); },
    render: function (d) { $("error").hidden = true; place(d.project); render(d); },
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
  /* --- Rename, Move, Archive: the Projects list's row actions, here for the project in view ---------------- */
  var manage = $("manage-dialog"), manageForm = $("manage-form"), manageDo = null;
  function openManage(title, go, danger, body, focus, run) {
    $("pm-h").textContent = title;
    $("pm-go").textContent = go;
    $("pm-go").className = "btn " + (danger ? "danger" : "primary");
    $("pm-body").innerHTML = body;
    $("pm-err").textContent = "";
    manageDo = run;
    manage.showModal();
    var first = focus ? manage.querySelector(focus) : null;
    (first || $("pm-cancel")).focus();
  }
  function renameProject() {
    var p = view.project;
    openManage("Rename " + p.name, "Save", false, '<label class="meta s-9f45cd8" for="pm-name">Name</label><input class="field" id="pm-name" maxlength="200" value="' + NM.esc(p.name) + '">', "#pm-name", function () {
      var name = $("pm-name").value.trim();
      if (!name || name === p.name) return Promise.resolve(null);
      return NM.server.projects.update(pid, { name: name }).then(function () { return "Renamed to " + name; });
    });
  }
  function moveProject() {
    var p = view.project;
    NM.server.projects.all().then(function (r) {
      var active = r.items.filter(function (q) { return !q.archived; });
      // Never into itself or one of its own sub-projects.
      var inside = function (q) { for (var at = q; at; at = active.filter(function (x) { return x.id === at.parent_id; })[0]) { if (at.id === pid) return true; } return false; };
      var targets = active.filter(function (q) { return !inside(q); });
      openManage("Move " + p.name, "Move", false, '<label class="meta s-9f45cd8" for="pm-parent">Into</label><select class="field" id="pm-parent"><option value="">Top level</option>' + NM.projectOptions(targets, p.parent_id || "") + "</select>", "#pm-parent", function () {
        var to = $("pm-parent"), value = to.value || null;
        if (value === (p.parent_id || null)) return Promise.resolve(null);
        return NM.server.projects.update(pid, { parent_id: value }).then(function () { return value ? "Moved into " + to.selectedOptions[0].textContent : "Moved to the top level"; });
      });
    }).catch(function (err) { NM.toast(err.message); });
  }
  function archiveProject() {
    var p = view.project, c = view.counts, open = Math.max(0, (c.total || 0) - (c.done || 0));
    openManage("Archive " + p.name + (open ? " with " + open + (open === 1 ? " open task" : " open tasks") : "") + "?", "Archive", true, '<p class="meta">Its tasks and notes are hidden until you restore it.</p>', null, function () {
      return NM.server.projects.archive(pid).then(function () {
        NM.toast("Archived: " + p.name, function () { NM.server.projects.restore(pid).then(load).then(NM.refreshNav).catch(function (err) { NM.toast(err.message); }); });
        return null;
      });
    });
  }
  manageForm.addEventListener("submit", function (e) {
    e.preventDefault();
    if (!manageDo) return;
    $("pm-go").disabled = true;
    manageDo().then(function (said) {
      manage.close();
      if (said) NM.toast(said);
      return load();
    }).then(NM.refreshNav).catch(function (err) { $("pm-err").textContent = err.message; })
      .then(function () { $("pm-go").disabled = false; });
  });

  document.addEventListener("click", function (e) {
    if (e.target.closest("#project-actions [data-row-more]") && view) {
      NM.rowMenu(e.target.closest("[data-row-more]"), "Project actions", [["proj-rename", "Rename…"], ["proj-move", "Move…"], ["proj-archive", "Archive…"]]);
      return;
    }
    if (view && e.target.closest("[data-proj-rename]")) { renameProject(); return; }
    if (view && e.target.closest("[data-proj-move]")) { moveProject(); return; }
    if (view && e.target.closest("[data-proj-archive]")) { archiveProject(); return; }
    if (e.target.id === "pm-cancel") { manage.close(); return; }
    var done = e.target.closest('#main [data-act="done"]');
    if (done) { complete(done.getAttribute("data-id"), done); return; }
    if (e.target.closest("[data-tasks-more]") && view) {
      // The next hundred arrive below; focus moves to the first of them, where reading goes on.
      var from = shownTasks;
      shownTasks += TASK_STEP;
      $("tasks").innerHTML = taskRows(view);
      var next = $("tasks").querySelectorAll(".row a.title")[from];
      if (next) next.focus();
      return;
    }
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
