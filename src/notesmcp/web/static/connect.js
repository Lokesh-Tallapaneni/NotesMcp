/* Welcome and Connect a source pages. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var host = $("list");
  var kind = host.getAttribute("data-kind");
  var fail = NM.showError;

  function loadWelcome() {
    return Promise.all([NM.api("/api/v1/nav/counts"), NM.api("/api/v1/agents/connected-keys")]).then(function (r) {
      var n = r[0], keys = r[1].keys;
      var items = n.tasks + n.notes;
      var remote = n.sources.filter(function (s) { return s.remote && s.state !== "setup"; }).length;
      var steps = [
        { done: items > 0, title: "Write your first note or task", body: "Press C anywhere, or capture on Today.", cta: '<button class="btn primary" data-new-item>New item</button>' },
        { done: remote > 0, title: "Connect a source", body: "Pull in GitHub issues, Azure DevOps work items, Notion pages or Todoist tasks.", cta: '<a class="btn" href="/settings?tab=sources">Connect a source</a>' },
        { done: keys.length > 0, title: "Give an agent a key", body: "Agents connect over MCP with an API key and show up under Agents.", cta: '<a class="btn" href="/settings?tab=keys">Create a key</a>' },
        { done: false, title: "Jump anywhere with " + NM.keyLabel("K"), body: "Search items, tags and pages from one box.", cta: '<button type="button" class="btn" data-open-palette>Try it now</button>' },
      ];
      var finished = steps.filter(function (s) { return s.done; }).length;
      $("sub").textContent = finished + " of " + steps.length + " done";
      var segments = '<div class="welcome-steps" role="img" aria-label="' + finished + " of " + steps.length + ' steps done">' + steps.map(function (s) { return '<i class="' + (s.done ? "on" : "") + '"></i>'; }).join("") + "</div>";
      var list = steps.map(function (s, i) {
        return '<div class="row" style="padding:14px 0">' + NM.status(s.done ? "done" : "open") + '<div class="grow"><div class="title">' + (i + 1) + ". " + NM.esc(s.title) + '</div><div class="meta">' + NM.esc(s.body) + "</div></div>" + (s.done ? '<span class="meta">Done</span>' : s.cta) + "</div>";
      }).join("");
      var preview = '<aside class="welcome-preview" aria-label="Preview"><div class="meta" style="font-weight:500;margin-bottom:12px">What you will see each morning</div><div class="panel" style="padding:16px 20px"><h2 class="h2" style="margin-bottom:10px">Today</h2>' +
        '<div class="row" style="min-height:32px">' + NM.status("overdue") + '<span>Things that are late, first</span></div>' +
        '<div class="row" style="min-height:32px">' + NM.status("waiting") + "<span>What is waiting and on what</span></div>" +
        '<div class="row" style="min-height:32px"><span class="who agent" aria-hidden="true">AI</span><span>What your agents changed, to review</span></div>' +
        '<div class="row" style="min-height:32px"><span class="src-tag">AZ</span><span>Which sources are fresh and which are not</span></div></div>' +
        '<p class="meta" style="margin-top:16px">One list across every tool, with links between tasks and notes. Your agents use the same data through MCP.</p></aside>';
      host.innerHTML = '<div class="welcome-grid"><div>' + segments + '<div class="panel" style="padding:4px 16px">' + list + "</div></div>" + preview + "</div>";
    }).catch(fail);
  }

  var chosen = null;
  var stage = "choose", checked = null, synced = null;
  var STEPS = ["Choose", "Sign in", "Check", "First sync"];
  function stepper() {
    var at = { choose: 0, signin: 1, check: 2, sync: 3 }[stage];
    return '<ol class="stepper" aria-label="Progress">' + STEPS.map(function (t, i) {
      var st = i < at ? "done" : i === at ? "now" : "next";
      return '<li class="' + st + '"' + (i === at ? ' aria-current="step"' : "") + '><span class="dot">' + (i < at ? "✓" : i + 1) + "</span><span class=\"step-label\">" + t + "</span></li>";
    }).join("") + "</ol>";
  }
  function loadConnect() {
    return NM.api("/api/v1/settings/sources").then(function (d) {
      var cards = d.sources.filter(function (s) { return s.fields.length; });
      var s = chosen && cards.filter(function (c) { return c.name === chosen; })[0];
      if (!s) { chosen = null; stage = "choose"; }
      $("sub").textContent = stage === "choose" ? "Pick a tool to pull work from. Credentials are stored encrypted on this server." : "";
      // Nothing to connect: say so once and where to change it, without the four-step wizard.
      if (stage === "choose" && !cards.length && !d.locked) {
        $("sub").textContent = "";
        host.innerHTML = '<p class="muted" id="nothing-to-connect" style="max-width:640px">There is nothing to connect: every enabled source works without signing in. To add GitHub, Todoist, Notion or Azure DevOps, list them in <span class="mono">NOTESMCP_SOURCES</span> and restart NotesMCP.</p>';
        return;
      }
      var head = stepper();
      if (stage === "choose") {
        host.innerHTML = head + (d.locked ? '<div class="panel" id="locked-note" role="alert" class="u-pad-16"><b>Your source credentials are locked.</b><p class="muted" style="margin:6px 0">NotesMCP keeps tokens encrypted with the master key, and this run has no key to unlock them. Put the master key where NotesMCP can read it (<a class="link" href="/settings?tab=master">where it looks</a>), restart NotesMCP, and come back.</p><ol class="muted" aria-label="What comes next" style="margin:6px 0 0;padding-left:20px"><li>Choose a source</li><li>Sign in to it</li><li>Check the connection</li><li>First sync</li></ol></div>' : '<div class="panel u-clip">' + (cards.map(function (x) {
          var done = x.fields.filter(function (f) { return f.required; }).every(function (f) { return f.state !== "unset"; });
          return '<div class="row" style="padding:12px 14px">' + NM.status(done ? "done" : "placeholder") + '<div class="grow"><div class="title">' + NM.esc(x.title) + '</div><div class="meta">' + (done ? "Connected" : "Needs credentials") + '</div></div><button class="btn' + (done ? "" : " primary") + '" data-pick="' + NM.esc(x.name) + '">' + (done ? "Edit" : "Connect") + "</button></div>";
        }).join("") || '<div class="empty">No sources are enabled. Set NOTESMCP_SOURCES and restart.</div>') + "</div>");
        return;
      }
      if (stage === "signin") {
        host.innerHTML = head + '<h2 class="h2" style="margin:24px 0 16px;font-size:20px">Sign in to ' + NM.esc(s.title) + '</h2><form id="connect-form" style="max-width:760px">' + s.fields.map(function (f) {
          return '<label style="display:grid;gap:4px;margin-bottom:14px"><span class="u-weight-500">' + NM.esc(f.label) + (f.required ? " *" : "") + '</span><input class="field" name="' + NM.esc(f.key) + '" type="' + (f.kind === "secret" ? "password" : "text") + '" autocomplete="off"' + (f.state === "env" ? " disabled" : "") + ' placeholder="' + (f.state === "unset" ? "" : "leave blank to keep") + '"' + (f.required && f.state === "unset" ? " required" : "") + '><span class="meta">' + NM.esc(f.help || "") + (f.kind === "secret" ? " Stored encrypted on the server, never shown again." : "") + "</span></label>";
        }).join("") + '<div style="display:flex;justify-content:space-between;align-items:center;border-top:1px solid var(--line);padding-top:16px;margin-top:8px"><button class="btn quiet" type="button" data-back>Back</button><button class="btn primary" type="submit" id="connect-go">Test connection</button></div></form>' + '</details>';
        return;
      }
      if (stage === "check") {
        host.innerHTML = head + '<div class="panel" style="padding:20px;margin-top:24px;max-width:760px"><div style="display:flex;gap:10px;align-items:center">' + NM.status("done") + '<b>Connected to ' + NM.esc(s.title) + '</b><span class="meta">' + (checked ? checked.latency_ms + " ms" : "") + '</span></div><p class="meta" style="margin:8px 0 16px">The credentials work and are saved. The first sync pulls your existing items in; later syncs only fetch what changed.</p><div class="hstack"><button class="btn primary" data-run-sync>Run first sync</button><a class="btn quiet" href="/sources">Skip for now</a></div></div>';
        return;
      }
      var r = synced || {};
      var running = r.outcome === "running";
      var ok = r.outcome === "ok" || r.outcome === "partial";
      var title = running ? "First sync is running" : ok ? "First sync finished" : "First sync did not finish";
      var detail = running ? "It is taking a while, so it continues in the background. Items appear as it progresses; Sources shows when it is done." : ok ? NM.esc(String(r.items_upserted || 0)) + " items pulled in" + (r.outcome === "partial" ? ". It hit its per-run limit and will continue in the background." : ".") : NM.esc(r.error || "Open Sources to see what went wrong.");
      host.innerHTML = head + '<div class="panel" style="padding:20px;margin-top:24px;max-width:760px"><div style="display:flex;gap:10px;align-items:center">' + NM.status(running ? "waiting" : ok ? "done" : "overdue") + "<b>" + title + '</b></div><p class="meta" style="margin:8px 0 16px">' + detail + '</p><a class="btn primary" href="/sources">Go to Sources</a></div>';
    }).catch(fail);
  }

  document.addEventListener("click", function (e) {
    var pick = e.target.closest("[data-pick]");
    if (pick) { chosen = pick.getAttribute("data-pick"); stage = "signin"; $("err").textContent = ""; loadConnect(); return; }
    if (e.target.closest("[data-back]")) { chosen = null; stage = "choose"; loadConnect(); return; }
    var go = e.target.closest("[data-run-sync]");
    if (go) {
      go.disabled = true; go.textContent = "Syncing…";
      NM.api("/api/v1/sources/sync-source", { body: { name: chosen } }).then(function (r) { synced = r; stage = "sync"; NM.refreshNav(); return loadConnect(); }).catch(function (err) { go.disabled = false; go.textContent = "Run first sync"; fail(err); });
      return;
    }
  });
  document.addEventListener("submit", function (e) {
    if (e.target.id !== "connect-form") return;
    e.preventDefault();
    var values = {};
    Array.prototype.forEach.call(e.target.elements, function (el) { if (el.name && el.value) values[el.name] = el.value; });
    $("err").textContent = "";
    var goBtn = $("connect-go");
    goBtn.disabled = true; goBtn.textContent = "Testing…";
    NM.api("/api/v1/settings/sources/" + chosen, { body: { values: values } }).then(function (r) {
      checked = r; stage = "check"; NM.refreshNav(); return loadConnect();
    }).catch(function (err) { goBtn.disabled = false; goBtn.textContent = "Test connection"; fail(err); });
  });

  var load = kind === "welcome" ? loadWelcome : loadConnect;
  load();
  var refresh = NM.live(load, 60000);
  document.addEventListener("nm:changed", refresh);
})();
