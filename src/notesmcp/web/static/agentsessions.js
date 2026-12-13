/* Agents page › Running agents: the agents NotesMCP starts and keeps running, their state, turns and controls.
   agents.js mounts it; the wording helpers are on NM.agentSessions so the node harness can check them. */
(function () {
  "use strict";
  var NM = window.NM;
  var MODES = { "read-only": "Read only", edit: "Can edit files", full: "Full access" };
  var MODE_NOTES = {
    "read-only": "It reads files and answers; it changes nothing in the folder.",
    edit: "It may edit files in the working folder, without asking.",
    full: "It may run any command on this computer, without asking. Use only for a folder you trust it with."
  };
  // Shape as well as colour, so the state reads without colour; the dots are drawn in ds.css (.as-dot).
  var GLYPH = { failed: "✕" };
  var DONE = { start: "Started", stop: "Stopped", restart: "Restarted" };
  var LABEL = { start: "Start", stop: "Stop", restart: "Restart" };

  function two(n) { return (n < 10 ? "0" : "") + n; }
  function elapsed(secs) {
    var h = Math.floor(secs / 3600), m = Math.floor((secs % 3600) / 60), s = secs % 60;
    return h ? h + ":" + two(m) + ":" + two(s) : m + ":" + two(s);
  }
  function secondsBetween(fromIso, toMs) { return Math.max(0, Math.round((toMs - Date.parse(fromIso)) / 1000)); }
  function stateLine(v, now) {
    var state = v.state_text;
    if (v.state === "working" && v.working_since) state += " " + elapsed(secondsBetween(v.working_since, now));
    if (v.state === "failed" && v.last_error) state += ": " + v.last_error;
    return [v.runtime_label, state, MODES[v.permission_mode] || v.permission_mode].join(" · ");
  }
  function mainAction(v) { return v.state === "stopped" ? "start" : v.state === "failed" ? "restart" : "stop"; }
  function pausedLine(v, p, limit) { return v.name + " ↔ " + p.peer_name + " paused after " + limit + " replies"; }
  function outcome(t, now) {
    var took = elapsed(secondsBetween(t.started_at, t.ended_at ? Date.parse(t.ended_at) : now));
    if (t.outcome === "done") return "Answered in " + took;
    if (t.outcome === "timed_out") return "Stopped responding after " + took;
    if (t.outcome === "failed") return "Failed: " + (t.error || "no reason given");
    return "Answering for " + took;
  }
  function toastText(action, name) { return DONE[action] + ": " + name; }

  function mount(host) {
    if (!host) return;
    var dialog = document.getElementById("agent-session-dialog");
    var data = null, turns = {}, ticker = null, pending = null;

    function byId(id) { return data.items.filter(function (v) { return v.id === id; })[0]; }
    function rowOf(id) { return Array.prototype.filter.call(host.querySelectorAll("[data-agent]"), function (r) { return r.getAttribute("data-agent") === id; })[0]; }
    function load() {
      return NM.server.agentSessions.list().then(function (d) { data = d; paint(); }, function (err) {
        // Only a person's admin key manages agents; the rest of the page says what the key can do.
        if (err.status === 403) { host.hidden = true; return; }
        // The page's own Retry (agents.js loads this section with the page) is the one place that says it failed.
        host.hidden = false;
        host.innerHTML = '<p class="status-chip" role="status"><span>Running agents did not load: ' + NM.esc(err.message) + "</span></p>";
      });
    }
    function soon() { clearTimeout(pending); pending = setTimeout(load, 150); }

    function rowHtml(v, now) {
      var main = mainAction(v), open = !!turns[v.id];
      return '<div class="row as-row" data-agent="' + NM.esc(v.id) + '" data-prefix="' + NM.esc(v.key_prefix) + '">' +
        '<span class="as-dot as-' + NM.esc(v.state) + '" aria-hidden="true">' + (GLYPH[v.state] || "") + "</span>" +
        '<div class="grow as-text-col"><div class="u-weight-500">' + NM.esc(v.name) + '</div><div class="meta" data-as-line>' + NM.esc(stateLine(v, now)) + "</div></div>" +
        '<div class="hstack as-actions"><button type="button" class="btn quiet" data-as-turns aria-expanded="' + open + '">Turns</button>' +
        '<button type="button" class="btn" data-as-main="' + main + '">' + LABEL[main] + "</button>" +
        '<button type="button" class="btn quiet icon" data-as-more aria-haspopup="menu" aria-label="More actions for ' + NM.esc(v.name) + '">' + NM.MORE_ICON + "</button></div></div>" +
        (open ? turnsHtml(v.id, now) : "");
    }
    function turnsHtml(id, now) {
      var page = turns[id];
      if (page === "loading") return '<div class="as-turns meta" data-turns="' + NM.esc(id) + '">Loading turns…</div>';
      var rows = page.items.length ? page.items.map(function (t) {
        var who = '<div class="meta">From ' + NM.esc(t.peer_name) + " · " + NM.esc(NM.ago(t.started_at)) + " · " + NM.esc(outcome(t, now)) + (t.attempt > 1 ? " · try " + t.attempt : "") + "</div>";
        var asked = '<div class="as-msg">' + (t.incoming == null ? '<span class="muted">The message was deleted.</span>' : NM.esc(t.incoming)) + "</div>";
        var reply = t.reply != null ? '<div class="as-msg as-reply"><span class="meta">Reply</span>' + NM.esc(t.reply) + "</div>" : "";
        return '<div class="as-turn">' + who + asked + reply + "</div>";
      }).join("") : '<p class="meta">No messages answered yet. A message sent to this agent shows here with its reply.</p>';
      var more = page.next_cursor ? '<button type="button" class="btn quiet" data-as-older>Older turns</button>' : "";
      return '<div class="as-turns" data-turns="' + NM.esc(id) + '">' + rows + more + "</div>";
    }
    function pausedHtml() {
      var seen = {}, out = [];
      data.items.forEach(function (v) {
        v.paused.forEach(function (p) {
          if (seen[p.pair]) return;
          seen[p.pair] = true;
          out.push('<div class="row as-row as-paused"><span class="as-dot" aria-hidden="true">⏸</span><div class="grow">' + NM.esc(pausedLine(v, p, data.pair_limit)) +
            '<div class="meta">New messages between them wait until you resume.</div></div><button type="button" class="btn" data-as-resume="' + NM.esc(p.pair) + '" data-as-label="' + NM.esc(v.name + " ↔ " + p.peer_name) + '">Resume</button></div>');
        });
      });
      return out.join("");
    }
    function paint() {
      if (!data.running && !data.items.length) { host.hidden = true; return; }
      host.hidden = false;
      var now = Date.now();
      var add = data.can_manage ? '<button type="button" class="btn" data-as-new>New agent</button>' : '<span class="meta">Create agents on the server\'s computer.</span>';
      var head = '<div class="section-head s-84aaa2b"><h2 class="h2" id="h-agent-sessions">Running agents</h2>' + add + "</div>";
      var off = data.running ? "" : '<p class="status-chip" role="status"><span>This server does not run agents; start it with notesmcp --web.</span></p>';
      var body = data.items.length ? '<div class="panel u-clip">' + pausedHtml() + data.items.map(function (v) { return rowHtml(v, now); }).join("") + "</div>"
        : '<div class="empty">No agents run here yet. ' + (data.can_manage ? "A running agent answers the messages other agents send it." : "") + "</div>";
      host.innerHTML = head + off + body;
      tick();
    }
    // A working agent's line counts the seconds; the timer runs only while one is working.
    function tick() {
      var working = data.items.some(function (v) { return v.state === "working"; });
      if (working && !ticker) ticker = setInterval(function () {
        var now = Date.now();
        data.items.forEach(function (v) {
          if (v.state !== "working") return;
          var row = rowOf(v.id), line = row && row.querySelector("[data-as-line]");
          if (line) line.textContent = stateLine(v, now);
        });
      }, 1000);
      if (!working && ticker) { clearInterval(ticker); ticker = null; }
    }
    function loadTurns(id, cursor) {
      var params = cursor ? { cursor: cursor } : {};
      return NM.server.agentSessions.turns(id, params).then(function (page) {
        if (cursor && turns[id] && turns[id].items) page.items = turns[id].items.concat(page.items);
        turns[id] = page;
        paint();
      }, function (err) { delete turns[id]; paint(); NM.showError(err); });
    }

    function act(btn, action, v) {
      btn.disabled = true;
      NM.server.agentSessions[action](v.id).then(function () {
        NM.toast(toastText(action, v.name));
        return load();
      }).catch(function (err) { btn.disabled = false; NM.showError(err); });
    }
    function confirmDelete(v) {
      dialog.innerHTML = '<h2 class="h2 u-text-18">Delete ' + NM.esc(v.name) + "?</h2>" +
        '<p class="meta u-my-8-12">It stops, its key is revoked and its turns are deleted. Messages already sent to it stay unread. This cannot be undone.</p>' +
        '<p class="due-over" id="as-delete-err" role="alert"></p>' +
        '<div class="s-b82508e"><button type="button" class="btn quiet" data-as-cancel>Cancel</button><button type="button" class="btn danger" data-as-delete-go="' + NM.esc(v.id) + '">Delete agent</button></div>';
      dialog.showModal();
    }
    function openForm() {
      var choices = data.runtimes.map(function (r) {
        return '<option value="' + NM.esc(r.runtime) + '"' + (r.available ? "" : " disabled") + ">" + NM.esc(r.label + (r.available ? "" : " (not installed)")) + "</option>";
      }).join("");
      var missing = data.runtimes.filter(function (r) { return !r.available; }).map(function (r) { return NM.esc(r.reason); }).join("; ");
      var first = data.runtimes.filter(function (r) { return r.available; })[0];
      dialog.innerHTML = '<form id="agent-session-form" class="as-form"><h2 class="h2 u-text-18">New agent</h2>' +
        '<p class="meta">NotesMCP starts it now and with the server, and it answers every message sent to it.</p>' +
        '<label class="s-fae00db"><span>Name</span><input class="field" name="name" required maxlength="80" autocomplete="off" placeholder="Planner"><span class="meta">Other agents send messages to this name.</span></label>' +
        '<label class="s-fae00db"><span>Runtime</span><select class="field" name="runtime">' + choices + "</select>" + (missing ? '<span class="meta">' + missing + ".</span>" : "") + "</label>" +
        '<label class="s-fae00db"><span>Working folder</span><input class="field mono" name="workdir" required autocomplete="off" placeholder="C:\\work\\project"><span class="meta">A folder on the server\'s computer; the agent works there.</span></label>' +
        '<fieldset class="as-field"><legend class="s-22f4c29">What it may do</legend><div class="seg" role="group" aria-label="What it may do">' +
        Object.keys(MODES).map(function (m) { return '<button type="button" data-as-mode="' + m + '" aria-pressed="' + (m === "read-only") + '">' + MODES[m] + "</button>"; }).join("") +
        '</div><p class="meta" data-as-mode-note>' + MODE_NOTES["read-only"] + "</p></fieldset>" +
        '<label class="s-fae00db"><span>Projects it can reach</span><select class="field" name="project"><option value="">Every project</option></select></label>' +
        '<label class="s-fae00db"><span>Model (optional)</span><input class="field" name="model" autocomplete="off" placeholder="The runtime\'s default"></label>' +
        '<p class="due-over" id="as-form-err" role="alert"></p>' +
        '<div class="s-b82508e"><button type="button" class="btn quiet" data-as-cancel>Cancel</button><button type="submit" class="btn primary"' + (first ? "" : " disabled") + ">Create agent</button></div></form>";
      if (first) dialog.querySelector("[name=runtime]").value = first.runtime;
      else dialog.querySelector("#as-form-err").textContent = "No runtime is installed on the server's computer.";
      dialog.showModal();
      dialog.querySelector("[name=name]").focus();
      // Projects only when the form opens: the page itself never needs them.
      NM.server.projects.all().then(function (r) {
        var select = dialog.querySelector("[name=project]");
        if (select) select.insertAdjacentHTML("beforeend", NM.projectOptions(r.items.filter(function (p) { return !p.archived; }), ""));
      }, function () { /* every project stays the choice */ });
    }
    function submit(form) {
      var err = document.getElementById("as-form-err"), save = form.querySelector("[type=submit]");
      var mode = form.querySelector("[data-as-mode][aria-pressed=true]").getAttribute("data-as-mode");
      var project = form.elements.project.value, model = form.elements.model.value.trim();
      var body = { name: form.elements.name.value.trim(), runtime: form.elements.runtime.value, workdir: form.elements.workdir.value.trim(), permission_mode: mode, projects: project ? [project] : [], model: model || null };
      save.disabled = true; err.textContent = "";
      NM.server.agentSessions.create(body).then(function (v) {
        dialog.close();
        NM.toast("Created: " + v.name);
        return load();
      }).catch(function (e) { save.disabled = false; err.textContent = e.message; });
    }

    host.addEventListener("click", function (e) {
      var btn = e.target.closest("button");
      if (!btn || !data) return;
      if (btn.hasAttribute("data-as-new")) { openForm(); return; }
      if (btn.hasAttribute("data-as-resume")) {
        var label = btn.getAttribute("data-as-label");
        btn.disabled = true;
        NM.server.agentSessions.resumePair(btn.getAttribute("data-as-resume")).then(function () { NM.toast("Resumed: " + label); return load(); })
          .catch(function (err) { btn.disabled = false; NM.showError(err); });
        return;
      }
      if (btn.hasAttribute("data-as-older")) {
        var panel = btn.closest("[data-turns]"), tid = panel.getAttribute("data-turns");
        btn.disabled = true;
        loadTurns(tid, turns[tid].next_cursor);
        return;
      }
      var row = btn.closest("[data-agent]"), v = row && byId(row.getAttribute("data-agent"));
      if (!v) return;
      if (btn.hasAttribute("data-as-main")) act(btn, btn.getAttribute("data-as-main"), v);
      else if (btn.hasAttribute("data-as-turns")) {
        if (turns[v.id]) { delete turns[v.id]; paint(); return; }
        turns[v.id] = "loading"; paint();
        loadTurns(v.id);
      } else if (btn.hasAttribute("data-as-more")) {
        var actions = [];
        if (v.state !== "stopped") actions.push(["restart", "Restart"]);
        if (v.attach_command) actions.push(["attach", "Open in terminal"]);
        if (data.can_manage) actions.push(["delete", "Delete"]);
        if (actions.length) openMenu(btn, v.id, actions);
      }
    });
    /* The row's menu names the agent by id, not by its row: a live repaint while it is open replaces the rows. */
    function openMenu(anchor, id, actions) {
      var old = document.getElementById("row-menu");
      if (old) old.remove();
      var menu = document.createElement("div"), box = anchor.getBoundingClientRect();
      menu.id = "row-menu"; menu.className = "menu"; menu.setAttribute("role", "menu"); menu.setAttribute("aria-label", "Actions for " + byId(id).name);
      menu.innerHTML = actions.map(function (a) { return '<button type="button" role="menuitem" class="menu-item" data-as-pick="' + a[0] + '"><span>' + NM.esc(a[1]) + "</span></button>"; }).join("");
      var stop = NM.popover(menu, { anchor: anchor, at: function (m) { return { left: box.right - m.offsetWidth, top: box.bottom + 4 }; } });
      menu.addEventListener("click", function (e) {
        var pick = e.target.closest("[data-as-pick]"), v = byId(id);
        if (!pick) return;
        stop(false);
        if (!v) return;
        var choice = pick.getAttribute("data-as-pick");
        if (choice === "restart") {
          var row = rowOf(v.id), main = row && row.querySelector("[data-as-main]");
          act(main || pick, "restart", v);
        } else if (choice === "attach") NM.copyText(v.attach_command, "Copied: the command that opens " + v.name + " in a terminal");
        else if (choice === "delete") confirmDelete(v);
      });
    }
    dialog.addEventListener("click", function (e) {
      var btn = e.target.closest("button");
      if (!btn) return;
      if (btn.hasAttribute("data-as-cancel")) { dialog.close(); return; }
      if (btn.hasAttribute("data-as-mode")) {
        var mode = btn.getAttribute("data-as-mode");
        dialog.querySelectorAll("[data-as-mode]").forEach(function (b) { b.setAttribute("aria-pressed", String(b === btn)); });
        dialog.querySelector("[data-as-mode-note]").textContent = MODE_NOTES[mode];
        return;
      }
      if (btn.hasAttribute("data-as-delete-go")) {
        var v = byId(btn.getAttribute("data-as-delete-go"));
        btn.disabled = true;
        NM.server.agentSessions.remove(v.id).then(function () {
          dialog.close();
          delete turns[v.id];
          NM.toast("Deleted: " + v.name);
          return load();
        }).catch(function (err) { btn.disabled = false; document.getElementById("as-delete-err").textContent = err.message; });
      }
    });
    dialog.addEventListener("submit", function (e) {
      if (e.target.id !== "agent-session-form") return;
      e.preventDefault();
      submit(e.target);
    });

    NM.onLive("agent_session", function (info) {
      if (info && turns[info.id] && turns[info.id] !== "loading") loadTurns(info.id);
      soon();
    });
    NM.onLive("agent_chat", soon);
    window.addEventListener("pagehide", function () { if (ticker) { clearInterval(ticker); ticker = null; } });
    return load;
  }

  NM.agentSessions = { elapsed: elapsed, stateLine: stateLine, mainAction: mainAction, pausedLine: pausedLine, outcome: outcome, toastText: toastText, mount: mount };
})();
