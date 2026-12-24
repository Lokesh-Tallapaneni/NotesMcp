/* New, Rename, Move and Archive for a project, shared by the Projects list and the project page: one dialog, so
   both ask the same way and a failure is said where it was typed. ``page`` is what the caller adds:
   {load: () => Promise (reads the page again), closed: () => void (puts focus back)}. */
(function () {
  "use strict";
  var NM = window.NM;
  // ``turn`` counts openings: an answer that comes after the dialog was opened again leaves the new one alone.
  var doIt = null, onPage = null, turn = 0;
  function $(id) { return document.getElementById(id); }
  function dialog() {
    var d = $("manage-dialog");
    if (d) return d;
    d = document.createElement("dialog");
    d.id = "manage-dialog";
    d.className = "panel dialog-box phone-sheet";
    d.setAttribute("aria-labelledby", "pm-h");
    d.style.setProperty("--dialog-w", "440px");
    d.innerHTML = '<form id="manage-form" method="dialog"><h2 class="h2 u-dialog-title" id="pm-h"></h2><div id="pm-body"></div><p id="pm-err" class="due-over" role="alert"></p>' +
      '<div class="dialog-actions"><button type="button" class="btn" id="pm-cancel">Cancel</button><button type="submit" class="btn primary" id="pm-go"></button></div></form>';
    document.body.appendChild(d);
    $("pm-cancel").addEventListener("click", function () { d.close(); });
    d.addEventListener("close", function () { if (onPage.closed) onPage.closed(); });
    $("manage-form").addEventListener("submit", function (e) {
      e.preventDefault();
      // Off until the answer is in, so a second click or Enter never sends the change twice.
      var go = $("pm-go"), page = onPage, mine = turn;
      if (go.disabled) return;
      go.disabled = true;
      $("pm-err").textContent = "";
      doIt().then(function (said) {
        if (mine === turn) d.close();
        if (said) NM.toast(said);
        return page.load();
      }).then(NM.refreshNav).catch(function (err) {
        if (d.open && mine === turn) $("pm-err").textContent = err.message; else NM.showError(err);
      }).then(function () { if (mine === turn) go.disabled = false; });
    });
    return d;
  }
  /* ``act`` answers with the words for the toast, or null when there is nothing more to say. */
  function ask(o) {
    var d = dialog();
    onPage = o.page; doIt = o.act; turn += 1;
    $("pm-go").disabled = false;
    $("pm-h").textContent = o.title;
    $("pm-go").textContent = o.go;
    $("pm-go").className = "btn " + (o.danger ? "danger" : "primary");
    $("pm-body").innerHTML = o.body;
    $("pm-err").textContent = "";
    d.showModal();
    var first = o.focus ? $(o.focus) : $("pm-cancel");
    first.focus();
    if (first.select) first.select();
  }
  function nameField(value) { return '<label class="meta s-9f45cd8" for="pm-name">Name</label><input class="field" id="pm-name" maxlength="200" autocomplete="off" value="' + NM.esc(value) + '">'; }
  function intoField(label, projects, chosen) {
    return '<label class="meta s-9f45cd8" for="pm-parent">' + label + '</label><select class="field" id="pm-parent"><option value="">Top level</option>' + NM.projectOptions(projects, chosen) + "</select>";
  }
  function typedName() {
    var name = $("pm-name").value.trim();
    if (!name) throw new Error("Give the project a name.");
    return name;
  }
  // A thrown sentence (an empty name) is shown like a refusal by the server.
  function trying(act) { return function () { return Promise.resolve().then(act); }; }

  NM.projectActions = {
    create: function (projects, page) {
      ask({ title: "New project", go: "Create", focus: "pm-name", page: page, body: nameField("") + intoField("Inside", projects, ""), act: trying(function () {
        var name = typedName();
        return NM.server.projects.create(name, $("pm-parent").value || null).then(function () { return "Created project: " + name; });
      }) });
    },
    rename: function (p, page) {
      ask({ title: "Rename " + p.name, go: "Save", focus: "pm-name", page: page, body: nameField(p.name), act: trying(function () {
        var name = typedName();
        return name === p.name ? null : NM.server.projects.update(p.id, { name: name }).then(function () { return "Renamed to " + name; });
      }) });
    },
    /* ``projects`` are the active ones; a project never moves into itself or one of its own sub-projects. */
    move: function (p, projects, page) {
      var inside = function (q) { for (var at = q; at; at = projects.filter(function (x) { return x.id === at.parent_id; })[0]) { if (at.id === p.id) return true; } return false; };
      ask({ title: "Move " + p.name, go: "Move", focus: "pm-parent", page: page, body: intoField("Into", projects.filter(function (q) { return !inside(q); }), p.parent_id || ""), act: function () {
        var to = $("pm-parent"), value = to.value || null, into = to.selectedOptions[0].textContent;
        if (value === (p.parent_id || null)) return Promise.resolve(null);
        return NM.server.projects.update(p.id, { parent_id: value }).then(function () { return value ? "Moved into " + into : "Moved to the top level"; });
      } });
    },
    archive: function (p, open, page) {
      ask({ title: "Archive " + p.name + (open ? " with " + open + (open === 1 ? " open task" : " open tasks") : "") + "?", go: "Archive", danger: true, page: page, body: '<p class="meta">Its tasks and notes are hidden until you restore it.</p>', act: function () {
        return NM.server.projects.archive(p.id).then(function () {
          NM.toast("Archived: " + p.name, function () { NM.server.projects.restore(p.id).then(page.load).then(NM.refreshNav).catch(NM.showError); });
          return null;
        });
      } });
    },
  };
})();
