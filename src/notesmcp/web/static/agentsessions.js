/* Agents page › the agents NotesMCP runs: their state words and the controls a chat's header uses
   (New agent, Start, Stop, Restart, Open in terminal, Delete). agentchats.js draws them; the wording
   helpers are on NM.agentSessions so the node harness can check them. */
(function () {
  "use strict";
  var NM = window.NM;
  var MODES = { "read-only": "Read only", edit: "Can edit files", ask: "Ask me", full: "Full access" };
  var FULL_HERE_ONLY = "Full access (run any command) can be given only on the server's computer.";
  var FULL_ELSEWHERE = "Warning: it may run any command on the server's computer, without asking. It can read, change or delete any file there and use saved passwords and keys. Anyone who can sign in to this NotesMCP, from any device, can then tell it to.";
  var MODE_NOTES = {
    "read-only": "It reads files and answers; it changes nothing in the folder.",
    edit: "It may edit files in the working folder, without asking, but not the folder's agent or git settings.",
    ask: "It reads files in the working folder on its own and asks you in the conversation before anything else. No answer in 30 minutes means no.",
    full: "It may run any command on this computer as you, without asking, so it can read any file you can. Use only for a folder you trust it with."
  };
  var DONE = { start: "Started", stop: "Stopped", restart: "Restarted" };
  var LABEL = { start: "Start", stop: "Stop agent", restart: "Restart" };
  // A start usually takes a few seconds; past this the line says it is slow, before the runtime's own timeout ends it with a reason.
  var SLOW_START_S = 30;

  function two(n) { return (n < 10 ? "0" : "") + n; }
  function elapsed(secs) {
    var h = Math.floor(secs / 3600), m = Math.floor((secs % 3600) / 60), s = secs % 60;
    return h ? h + ":" + two(m) + ":" + two(s) : m + ":" + two(s);
  }
  function secondsBetween(fromIso, toMs) { return Math.max(0, Math.round((toMs - Date.parse(fromIso)) / 1000)); }
  function stateLine(v, now) {
    var state = v.state_text;
    if (v.state === "working" && v.working_since) state += " " + elapsed(secondsBetween(v.working_since, now));
    if (v.state === "starting" && v.state_since) {
      var secs = secondsBetween(v.state_since, now);
      state += " " + elapsed(secs) + (secs >= SLOW_START_S ? ", longer than usual" : "");
    }
    if (v.state === "limited" && v.resume_at) state += " until " + NM.clockIn(new Date(v.resume_at));
    if (v.state === "failed" && v.last_error) state += ": " + v.last_error;
    return [v.runtime_label, state, MODES[v.permission_mode] || v.permission_mode].join(" · ");
  }
  /* What a mode lets the agent do; for a runtime that runs commands without asking (Codex, Hermes), the
     read-only and edit notes say they do not stop it from running them. */
  function modeNote(mode, v) {
    var note = MODE_NOTES[mode];
    if (v && v.asks_before_commands === false && mode !== "full") note += " " + v.runtime_label + " runs commands and code without asking, so " + (mode === "ask" ? "it asks you only before file edits." : "this does not stop it from running them.");
    return note;
  }
  /* The model's name from the provider's list; an id it does not list shows as given. */
  function modelName(v) {
    if (!v.model) return "Default model";
    var found = (v.models || []).filter(function (m) { return m.id === v.model; })[0];
    return found ? found.name : v.model;
  }
  function mainAction(v) { return v.state === "stopped" ? "start" : v.state === "failed" ? "restart" : "stop"; }
  function toastText(action, name) { return DONE[action] + ": " + name; }

  /* The agents and what this computer may do with them; ``onChange`` runs after every change. */
  function controls(dialog, onChange) {
    var data = null;

    function load() {
      return NM.server.agentSessions.list().then(function (d) { data = d; return d; });
    }
    function byId(id) { return data ? data.items.filter(function (v) { return v.id === id; })[0] : null; }
    function changed() { return load().then(function () { if (onChange) onChange(); }); }

    function act(btn, action, id, toastPrefix) {
      var v = byId(id);
      if (!v) return;
      if (btn) btn.disabled = true;
      NM.server.agentSessions[action](v.id).then(function () {
        NM.toast(toastPrefix ? toastPrefix + v.name : toastText(action, v.name));
        return changed();
      }).catch(function (err) { if (btn) btn.disabled = false; NM.showError(err); });
    }
    function attach(id) {
      var v = byId(id);
      if (v && v.attach_command) NM.copyText(v.attach_command, "Copied: the command that opens " + v.name + " in a terminal");
    }
    function confirmDelete(id) {
      var v = byId(id);
      if (!v) return;
      dialog.innerHTML = '<h2 class="h2 u-dialog-title" id="agent-session-dialog-h">Delete ' + NM.esc(v.name) + "?</h2>" +
        '<p class="meta u-my-8-12">It stops, its key is revoked and its turns are deleted. Messages already sent to it stay unread. This cannot be undone.</p>' +
        '<p class="due-over" id="as-delete-err" role="alert"></p>' +
        '<div class="dialog-actions"><button type="button" class="btn quiet" data-as-cancel>Cancel</button><button type="button" class="btn danger" data-as-delete-go="' + NM.esc(v.id) + '">Delete agent</button></div>';
      dialog.showModal();
    }
    function openForm() {
      var choices = data.runtimes.map(function (r) {
        return '<option value="' + NM.esc(r.runtime) + '"' + (r.available ? "" : " disabled") + ">" + NM.esc(r.label + (r.available ? "" : " (not installed)")) + "</option>";
      }).join("");
      var missing = data.runtimes.filter(function (r) { return !r.available; }).map(function (r) { return NM.esc(r.reason); }).join("; ");
      var first = data.runtimes.filter(function (r) { return r.available; })[0];
      dialog.innerHTML = '<form id="agent-session-form" class="as-form"><h2 class="h2 u-dialog-title" id="agent-session-dialog-h">New agent</h2>' +
        '<p class="meta">NotesMCP starts it now and with the server, and it answers every message sent to it.</p>' +
        '<label class="s-fae00db"><span>Name</span><input class="field" name="name" required maxlength="80" autocomplete="off" placeholder="Planner"><span class="meta">You and other agents send messages to this name.</span></label>' +
        '<label class="s-fae00db"><span>Role (optional)</span><input class="field" name="role" maxlength="120" autocomplete="off" placeholder="Writes and runs tests"><span class="meta">Sent with every message, so it knows its job in a group.</span></label>' +
        '<label class="s-fae00db"><span>Runtime</span><select class="field" name="runtime">' + choices + "</select>" + (missing ? '<span class="meta">' + missing + ".</span>" : "") + "</label>" +
        '<label class="s-fae00db"><span>Working folder</span><input class="field mono" name="workdir" required autocomplete="off" placeholder="' + NM.esc(data.workdir_example) + '"><span class="meta">A folder on the server\'s computer; the agent works there.</span></label>' + folderChips() +
        (data.full_here ? '<button type="button" class="btn as-browse" data-as-browse aria-expanded="false" aria-controls="as-folders">Browse folders</button><div id="as-folders" class="as-folders" hidden></div>' : "") +
        '<fieldset class="as-field"><legend class="s-22f4c29">What it may do</legend><div class="seg" role="group" aria-label="What it may do">' +
        Object.keys(MODES).map(function (m) { return '<button type="button" data-as-mode="' + m + '" aria-pressed="' + (m === "read-only") + '">' + MODES[m] + "</button>"; }).join("") +
        '</div><p class="meta" data-as-mode-note>' + MODE_NOTES["read-only"] + "</p>" +
        (data.full_here ? "" : '<p class="meta">' + FULL_HERE_ONLY + "</p>") +
        '<label class="as-full-ok" hidden><input type="checkbox" name="full_ok"> I trust it to run any command on ' + (data.can_manage ? "this" : "the server's") + ' computer</label></fieldset>' +
        '<label class="s-fae00db"><span>Projects it can reach</span><select class="field" name="project"><option value="">Every project</option></select></label>' +
        '<label class="s-fae00db"><span>Model (optional)</span><input class="field" name="model" autocomplete="off" placeholder="The runtime\'s default"></label>' +
        '<p class="due-over" id="as-form-err" role="alert"></p>' +
        '<div class="dialog-actions"><button type="button" class="btn quiet" data-as-cancel>Cancel</button><button type="submit" class="btn primary"' + (first ? "" : " disabled") + ">Create agent</button></div></form>";
      if (first) dialog.querySelector("[name=runtime]").value = first.runtime;
      else dialog.querySelector("#as-form-err").textContent = "No runtime is installed on the server's computer.";
      fitModes();
      paintRisk();
      dialog.showModal();
      dialog.querySelector("[name=name]").focus();
      // Projects only when the form opens: the page itself never needs them.
      NM.server.projects.all().then(function (r) {
        var select = dialog.querySelector("[name=project]");
        if (select) select.insertAdjacentHTML("beforeend", NM.projectOptions(r.items.filter(function (p) { return !p.archived; }), ""));
      }, function () { /* every project stays the choice */ });
    }
    /* The folders other agents work in, one tap each; typing another stays open. */
    function folderChips() {
      var dirs = data.workdirs || [];
      if (!dirs.length) return "";
      return '<div class="as-chips" role="group" aria-label="Folders other agents use">' + dirs.map(function (d) {
        return '<button type="button" class="chip mono" data-as-workdir="' + NM.esc(d) + '" title="' + NM.esc(d) + '">' + NM.esc(NM.agentDirectory ? NM.agentDirectory.shortPath(d) : d) + "</button>";
      }).join("") + "</div>";
    }
    /* The server computer's folders, one level at a time: a folder opens on a tap, Use this folder picks it. */
    var opening = 0;
    function openFolder(path) {
      var box = document.getElementById("as-folders"), mine = ++opening;
      return NM.server.agentSessions.folders(path).then(function (d) {
        if (mine !== opening || !box.isConnected) return;
        var had = box.contains(document.activeElement);
        box.innerHTML = folderList(d);
        if (had) box.querySelector(".as-folder-path").focus();
      }, function (e) {
        if (mine !== opening || !box.isConnected) return;
        // The folder that was open stays, so another can be tried.
        if (!box.querySelector(".as-folder-path")) box.innerHTML = '<p class="due-over" role="alert"></p>';
        var line = box.querySelector("[role=alert]");
        line.textContent = e.message;
        line.hidden = false;
      });
    }
    function folderList(d) {
      function open(path, label, cls) { return '<button type="button" class="' + cls + '" data-as-open="' + NM.esc(path) + '">' + label + "</button>"; }
      return '<div class="as-chips" role="group" aria-label="Start from">' + d.places.map(function (p) { return open(p.path, NM.esc(p.name), "chip"); }).join("") + "</div>" +
        '<p class="mono as-folder-path" tabindex="-1">' + NM.esc(d.path) + "</p>" +
        '<div class="as-folder-list" role="group" aria-label="Folders in ' + NM.esc(d.path) + '">' +
        (d.parent ? open(d.parent, "\u2191 Up one folder", "as-folder") : "") +
        d.folders.map(function (f) { return open(f.path, NM.esc(f.name), "as-folder"); }).join("") + "</div>" +
        (d.folders.length ? "" : '<p class="meta">No folders inside this one.</p>') +
        (d.total > d.folders.length ? '<p class="meta">Only the first ' + d.folders.length + " folders are listed. Type the path to use another.</p>" : "") +
        '<p class="due-over" role="alert" hidden></p>' +
        (d.refusal ? '<p class="meta">' + NM.esc(d.refusal) + "</p>" : "") +
        '<button type="button" class="btn" data-as-use="' + NM.esc(d.path) + '"' + (d.refusal ? " disabled" : "") + ">Use this folder</button>";
    }
    function toggleFolders(show) {
      var box = document.getElementById("as-folders");
      box.hidden = !show;
      dialog.querySelector("[data-as-browse]").setAttribute("aria-expanded", String(show));
      if (show && !box.querySelector(".as-folder-path")) openFolder("");
    }
    /* Ask me only for a runtime that can put a tool call to you; picking another falls back to Read only. */
    function fitModes() {
      var form = document.getElementById("agent-session-form");
      if (!form) return;
      var r = data.runtimes.filter(function (x) { return x.runtime === form.elements.runtime.value; })[0];
      var allowed = r && r.modes && r.modes.length ? r.modes : Object.keys(MODES);
      form.querySelectorAll("[data-as-mode]").forEach(function (b) {
        var ok = allowed.indexOf(b.getAttribute("data-as-mode")) >= 0;
        b.hidden = !ok;
        // Full access is given on the server's computer or by a signed-in person: else it shows, switched off.
        b.disabled = b.getAttribute("data-as-mode") === "full" && !data.full_here;
        if (!ok && b.getAttribute("aria-pressed") === "true") form.querySelector('[data-as-mode="read-only"]').click();
      });
    }
    function pickedMode(form) { return form.querySelector("[data-as-mode][aria-pressed=true]").getAttribute("data-as-mode"); }
    function pickedRuntime(form) { return data.runtimes.filter(function (r) { return r.runtime === form.elements.runtime.value; })[0]; }
    /* Whether the agent will run commands unasked: with full access, or on a runtime that never asks. */
    function runsUnasked(form) { var r = pickedRuntime(form); return pickedMode(form) === "full" || !!(r && r.asks_before_commands === false); }
    /* What the picked mode means; an agent that runs commands unasked reads as a warning and needs a tick. */
    function paintRisk() {
      var form = document.getElementById("agent-session-form");
      if (!form) return;
      var mode = pickedMode(form), risky = runsUnasked(form), note = form.querySelector("[data-as-mode-note]");
      note.textContent = mode === "full" ? (data.can_manage ? MODE_NOTES.full : FULL_ELSEWHERE)
        : MODE_NOTES[mode] + (risky ? " Warning: " + pickedRuntime(form).label + " runs commands on " + (data.can_manage ? "this" : "the server's") + " computer without asking, whatever you pick here." : "");
      note.className = risky ? "due-over" : "meta";
      form.querySelector(".as-full-ok").hidden = !risky;
      form.elements.full_ok.checked = false;
      fullGate();
    }
    function fullGate() {
      var form = document.getElementById("agent-session-form");
      if (!form) return;
      form.querySelector("[type=submit]").disabled = !data.runtimes.some(function (r) { return r.available; }) || (runsUnasked(form) && !form.elements.full_ok.checked);
    }
    function submit(form) {
      var err = document.getElementById("as-form-err"), save = form.querySelector("[type=submit]");
      var mode = form.querySelector("[data-as-mode][aria-pressed=true]").getAttribute("data-as-mode");
      var project = form.elements.project.value, model = form.elements.model.value.trim(), role = form.elements.role.value.trim();
      var body = { name: form.elements.name.value.trim(), runtime: form.elements.runtime.value, workdir: form.elements.workdir.value.trim(), permission_mode: mode, projects: project ? [project] : [], model: model || null, role: role || null, runs_unasked_ok: runsUnasked(form) && form.elements.full_ok.checked };
      save.disabled = true; err.textContent = "";
      NM.server.agentSessions.create(body).then(function (v) {
        dialog.close();
        NM.toast("Created: " + v.name);
        return changed();
      }).catch(function (e) { save.disabled = false; err.textContent = e.message; });
    }

    dialog.addEventListener("click", function (e) {
      var btn = e.target.closest("button");
      if (!btn) return;
      if (btn.hasAttribute("data-as-cancel")) { dialog.close(); return; }
      if (btn.hasAttribute("data-as-browse")) { toggleFolders(document.getElementById("as-folders").hidden); return; }
      if (btn.hasAttribute("data-as-open")) { openFolder(btn.getAttribute("data-as-open")); return; }
      if (btn.hasAttribute("data-as-use")) {
        dialog.querySelector("[name=workdir]").value = btn.getAttribute("data-as-use");
        toggleFolders(false);
        dialog.querySelector("[data-as-browse]").focus();
        return;
      }
      if (btn.hasAttribute("data-as-workdir")) {
        var box = dialog.querySelector("[name=workdir]");
        box.value = btn.getAttribute("data-as-workdir");
        dialog.querySelectorAll("[data-as-workdir]").forEach(function (b) { b.setAttribute("aria-pressed", String(b === btn)); });
        box.focus();
        return;
      }
      if (btn.hasAttribute("data-as-mode")) {
        var mode = btn.getAttribute("data-as-mode");
        dialog.querySelectorAll("[data-as-mode]").forEach(function (b) { b.setAttribute("aria-pressed", String(b === btn)); });
        paintRisk();
        return;
      }
      if (btn.hasAttribute("data-as-delete-go")) {
        var v = byId(btn.getAttribute("data-as-delete-go"));
        btn.disabled = true;
        NM.server.agentSessions.remove(v.id).then(function () {
          dialog.close();
          NM.toast("Deleted: " + v.name);
          return changed();
        }).catch(function (err) { btn.disabled = false; document.getElementById("as-delete-err").textContent = err.message; });
      }
    });
    dialog.addEventListener("change", function (e) {
      if (e.target.name === "full_ok") fullGate();
      if (e.target.name === "runtime") { fitModes(); paintRisk(); }
    });
    dialog.addEventListener("submit", function (e) {
      if (e.target.id !== "agent-session-form") return;
      e.preventDefault();
      submit(e.target);
    });

    return {
      load: load,
      data: function () { return data; },
      byId: byId,
      newAgent: openForm,
      act: act,
      attach: attach,
      confirmDelete: confirmDelete
    };
  }

  NM.agentSessions = {
    elapsed: elapsed, stateLine: stateLine, mainAction: mainAction, toastText: toastText,
    modes: function () { return Object.keys(MODES); }, modeLabel: function (mode) { return MODES[mode] || mode; },
    modeNote: modeNote, modelName: modelName,
    label: function (action) { return LABEL[action]; }, controls: controls
  };
})();
