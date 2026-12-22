/* Welcome and Connect a source pages. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var host = $("list");
  var kind = host.getAttribute("data-kind");
  // The connect steps are a form: the message stays above it until the next step clears it.
  var fail = function (err) { $("err").textContent = (err && err.message) || String(err); };

  /* An agent counts however it connected: a key, the agent inbox (an agent on this computer needs no key),
     or one this server runs. A list the caller may not read (403) counts as empty; any other failure is shown. */
  var none = { items: [] };
  function emptyIfRefused(err) { if (err && err.status === 403) return none; throw err; }
  function fetchWelcome() {
    return Promise.all([
      NM.navCounts(),
      NM.server.agents.connectedKeys().catch(emptyIfRefused),
      NM.server.agents.list().catch(emptyIfRefused),
      NM.server.agentSessions.list().catch(emptyIfRefused)
    ]);
  }
  // Connecting a source is optional: it can be skipped, in this browser, and the skip undone.
  var SKIP_SOURCES = "nm-welcome-skip-sources";
  function sourcesSkipped() { try { return localStorage.getItem(SKIP_SOURCES) === "1"; } catch (_) { return false; } }
  function skipSources(on) { try { if (on) localStorage.setItem(SKIP_SOURCES, "1"); else localStorage.removeItem(SKIP_SOURCES); } catch (_) { /* nothing to keep it in */ } }
  var lastWelcome = null;
  function paintWelcome(r) {
    lastWelcome = r;
    var n = r[0];
    var items = n.tasks + n.notes;
    var remote = n.sources.filter(function (s) { return s.is_remote && s.state !== "not_configured"; }).length;
    var agents = r[1].items.length + r[2].items.length + r[3].items.length;
    // A touch screen has no keyboard to press C or Ctrl K on, so it gets the tap wording and no shortcut step.
    var touch = !!(window.matchMedia && window.matchMedia("(hover: none) and (pointer: coarse)").matches);
    var steps = [
      { done: items > 0, title: "Write your first note or task", body: touch ? "Tap + on any list, or capture on Today" : "Press C anywhere, or capture on Today.", cta: '<button class="btn primary" data-new-item>New item</button>' },
      { done: remote > 0, skipped: !remote && sourcesSkipped(), title: "Connect a source", body: "Pull in issues, work items, pages or tasks from the tools you already use. Optional.", cta: '<a class="btn" href="/settings/connect">Connect a source</a><button type="button" class="btn quiet" data-skip-sources>Skip this step</button>' },
      { done: agents > 0, title: "Connect an agent", body: "AI tools connect over MCP: on this computer with no key, from elsewhere with one. They show up under Agents.", cta: '<a class="btn" href="/settings?tab=mcp">Connect an AI tool</a>' },
    ];
    if (!touch) steps.push({ done: NM.searchUsed(), title: "Jump anywhere with " + NM.keyLabel("K"), body: "Search items, tags and pages from one box.", cta: '<button type="button" class="btn" data-open-palette>Try it now</button>' });
    if (steps.every(function (s) { return s.done || s.skipped; })) { paintSetUp(steps[1].skipped); return; }
    var finished = steps.filter(function (s) { return s.done; }).length;
    $("sub").textContent = finished + " of " + steps.length + " done";
    var segments = '<div class="welcome-steps" role="img" aria-label="' + finished + " of " + steps.length + ' steps done">' + steps.map(function (s) { return '<i class="' + (s.done ? "on" : "") + '"></i>'; }).join("") + "</div>";
    var list = steps.map(function (s, i) {
      var end = s.done ? '<span class="meta">Done</span>' : s.skipped ? '<span class="meta">Skipped</span><button type="button" class="btn quiet" data-unskip-sources>Undo</button>' : s.cta;
      return '<div class="row s-3589bfc welcome-step">' + NM.status(s.done ? "done" : "open") + '<div class="grow"><div class="title">' + (i + 1) + ". " + NM.esc(s.title) + '</div><div class="meta">' + NM.esc(s.body) + '</div></div><div class="step-end">' + end + "</div></div>";
    }).join("");
    var preview = '<aside class="welcome-preview" aria-label="Preview"><div class="meta s-ee7bbda">What you will see each morning</div><div class="panel s-01b9273"><h2 class="h2 s-761d3ad">Today</h2>' +
      '<div class="row s-dace990">' + NM.status("overdue") + '<span>Things that are late, first</span></div>' +
      '<div class="row s-dace990">' + NM.status("waiting") + "<span>What is waiting and on what</span></div>" +
      '<div class="row s-dace990"><span class="nav-glyph" aria-hidden="true">' + NM.navIcon("agents") + "</span><span>What your agents changed, to review</span></div>" +
      '<div class="row s-dace990"><span class="nav-glyph" aria-hidden="true">' + NM.navIcon("sources") + "</span><span>Which sources are fresh and which are not</span></div></div>" +
      '<p class="meta s-1b0f499">One list across every tool, with links between tasks and notes. Your agents use the same data through MCP.</p></aside>';
    host.innerHTML = '<div class="welcome-grid"><div>' + segments + '<div class="panel s-bd37e1a">' + list + "</div></div>" + preview + "</div>";
  }

  // Every step done or skipped: Welcome has done its job, so it says so instead of drawing the checklist.
  function paintSetUp(skippedSources) {
    $("sub").textContent = "Every step is done.";
    host.innerHTML = '<section class="panel welcome-done" aria-labelledby="h-set-up"><h2 class="h2" id="h-set-up">You\'re set up</h2>' +
      '<p class="meta">Today is where each day starts: what is late, what is waiting, and what your agents changed for you to Keep or Revert.</p>' +
      (skippedSources ? '<p class="meta"><a class="link" href="/settings/connect">Connect a source</a> any time.</p>' : "") +
      '<a class="btn primary" href="/today">Open Today</a></section>';
  }
  if (kind === "welcome") {
    document.addEventListener("nm:search-used", function () { if (lastWelcome) paintWelcome(lastWelcome); });
    host.addEventListener("click", function (e) {
      var skip = e.target.closest("[data-skip-sources], [data-unskip-sources]");
      if (!skip || !lastWelcome) return;
      skipSources(skip.hasAttribute("data-skip-sources"));
      paintWelcome(lastWelcome);
      var back = host.querySelector("[data-unskip-sources], [data-skip-sources], .welcome-done .btn");
      if (back) back.focus();
    });
  }

  // ?source=<name> (Edit sign-in, Reconnect, Finish setup) opens the wizard on that source's sign-in step;
  // a name that is not a source with a sign-in falls back to the list.
  var chosen = new URLSearchParams(location.search).get("source");
  var stage = chosen ? "signin" : "choose", checked = null, synced = null;
  var STEPS = ["Choose", "Sign in", "Check", "First sync"];
  function stepper() {
    var at = { choose: 0, signin: 1, check: 2, sync: 3 }[stage];
    return '<ol class="stepper" aria-label="Progress">' + STEPS.map(function (t, i) {
      var st = i < at ? "done" : i === at ? "now" : "next";
      return '<li class="' + st + '"' + (i === at ? ' aria-current="step"' : "") + '><span class="dot">' + (i < at ? "✓" : i + 1) + "</span><span class=\"step-label\">" + t + "</span></li>";
    }).join("") + "</ol>";
  }
  // Services are signed in to and take your changes back; a file feed is only read, each sync.
  var KINDS = [
    { kind: "service", heading: "Services", hint: "Sign in once; NotesMCP syncs them and sends your changes back." },
    { kind: "file_feed", heading: "Imported files", hint: "A task file NotesMCP reads on each sync and never writes to." },
  ];

  function isConnected(x) {
    return x.fields.filter(function (f) { return f.required; }).every(function (f) { return f.state !== "unset"; });
  }
  function connectRow(x) {
    return '<div class="row connect-row s-60bde02">' + NM.status("placeholder") + '<div class="grow"><div class="title">' + NM.esc(x.title) + '</div><div class="meta">Needs credentials</div></div><button class="btn" data-pick="' + NM.esc(x.name) + '">Connect</button></div>';
  }
  // A connected source is changed in its one form in Settings, which checks and saves in one step.
  function connectedRow(x) {
    return '<div class="row s-60bde02">' + NM.status("done") + '<div class="grow"><div class="title">' + NM.esc(x.title) + '</div><div class="meta">Connected</div></div><a class="btn" href="' + NM.sourceSignInUrl(x.name) + '">Edit sign-in</a></div>';
  }

  // One section per kind with a source still to connect, then the connected ones; an empty one draws nothing.
  function groupedRows(cards) {
    var open = cards.filter(function (c) { return !isConnected(c); }), done = cards.filter(isConnected);
    return KINDS.map(function (k) {
      var rows = open.filter(function (c) { return c.kind === k.kind; });
      if (!rows.length) return "";
      return '<section class="section connect-group" data-source-kind="' + k.kind + '"><div class="section-head"><h2 class="h2">' + k.heading + '</h2><span class="meta">' + k.hint + '</span></div><div class="panel u-clip">' + rows.map(connectRow).join("") + "</div></section>";
    }).join("") + (done.length ? '<section class="section connect-group" data-connected><div class="section-head"><h2 class="h2">Already connected</h2><span class="meta">They keep syncing. Change a sign-in in Settings, Sources.</span></div><div class="panel u-clip">' + done.map(connectedRow).join("") + "</div></section>" : "");
  }

  function fetchConnect() {
    return NM.server.settings.sources();
  }
  function paintConnect(d) {
    var cards = d.items.filter(function (s) { return s.fields.length; });
    var s = chosen && cards.filter(function (c) { return c.name === chosen; })[0];
    if (!s) { chosen = null; stage = "choose"; }
    // A locked store refuses every sign-in, so a Reconnect link shows how to unlock it instead of the form.
    if (d.locked && stage === "signin") stage = "choose";
    // The wizard only connects: a link to a source that already has a sign-in opens its form in Settings.
    if (s && stage === "signin" && isConnected(s)) { location.replace(NM.sourceSignInUrl(s.name)); return; }
    $("sub").textContent = stage === "choose" ? "Pick a tool to pull work from. Credentials are stored encrypted on this server." : "";
    // Nothing to connect: say so once and where to change it, without the four-step wizard.
    if (stage === "choose" && !cards.length && !d.locked) {
      $("sub").textContent = "";
      // The names a person can add come from the catalog, so a new provider is named without a change here.
      var others = Object.keys(NM.catalog().providers).filter(function (n) { return (NM.sourceNames || []).indexOf(n) === -1; });
      host.innerHTML = '<p class="muted s-e2b01b0" id="nothing-to-connect">There is nothing to connect: every enabled source works without signing in. To add another, list its name' + (others.length ? " (" + others.map(function (n) { return '<span class="mono">' + NM.esc(n) + "</span>"; }).join(", ") + ")" : "") + ' in <span class="mono">NOTESMCP_SOURCES</span> and restart NotesMCP.</p>';
      return;
    }
    var head = stepper();
    if (stage === "choose") {
      host.innerHTML = head + (d.locked ? '<div class="panel u-pad-16" id="locked-note" role="alert"><b>Your source credentials are locked.</b><p class="muted s-c1fafc2">NotesMCP keeps tokens encrypted with the master key, and this run has no key to unlock them. Put the master key where NotesMCP can read it (<a class="link" href="/settings?tab=master">where it looks</a>), restart NotesMCP, and come back.</p><ol class="muted s-51c2cdc" aria-label="What comes next"><li>Choose a source</li><li>Sign in to it</li><li>Check the connection</li><li>First sync</li></ol></div>' : (cards.length ? groupedRows(cards) : '<div class="panel u-clip"><div class="empty">No sources are enabled. Set <span class="mono">NOTESMCP_SOURCES</span> and restart.</div></div>'));
      return;
    }
    if (stage === "signin") {
      host.innerHTML = head + '<h2 class="h2 s-3cb92d2">Sign in to ' + NM.esc(s.title) + '</h2><form class="s-71e1793" id="connect-form">' + s.fields.map(function (f) {
        return '<label class="s-66bf959"><span class="u-weight-500">' + NM.esc(f.label) + (f.required ? " *" : "") + '</span><input class="field" name="' + NM.esc(f.key) + '" type="' + (f.kind === "secret" ? "password" : "text") + '" autocomplete="off"' + (f.state === "env" ? " disabled" : "") + ' placeholder="' + (f.state === "unset" ? "" : "leave blank to keep") + '"' + (f.required && f.state === "unset" ? " required" : "") + '><span class="meta">' + NM.esc(f.help || "") + (f.kind === "secret" ? " Stored encrypted on the server, never shown again." : "") + "</span></label>";
      }).join("") + '<div class="s-7b0ebb9"><button class="btn quiet" type="button" data-back>Back</button><button class="btn primary" type="submit" id="connect-go">Test connection</button></div></form>';
      return;
    }
    if (stage === "check") {
      host.innerHTML = head + '<div class="panel s-b01a929"><div class="s-5a5e368">' + NM.status("done") + '<b>Connected to ' + NM.esc(s.title) + '</b><span class="meta">' + (checked ? checked.latency_ms + " ms" : "") + '</span></div><p class="meta s-2da9f59">The credentials work and are saved. The first sync pulls your existing items in; later syncs only fetch what changed.</p>' + NM.saveNotes(checked).map(function (n) { return '<p class="meta">' + NM.esc(n) + "</p>"; }).join("") + '<div class="hstack"><button class="btn primary" data-run-sync>Run first sync</button><a class="btn quiet" href="/sources">Skip for now</a></div></div>';
      return;
    }
    var r = synced || {};
    var running = r.outcome === "running";
    var ok = r.outcome === "ok" || r.outcome === "partial";
    var title = running ? "First sync is running" : ok ? "First sync finished" : "First sync did not finish";
    var detail = running ? "It is taking a while, so it continues in the background. Items appear as it progresses; Sources shows when it is done." : ok ? NM.esc(String(r.items_upserted || 0)) + " items pulled in" + (r.outcome === "partial" ? ". It hit its per-run limit and will continue in the background." : ".") : NM.esc(r.error || "Open Sources to see what went wrong.");
    // The reward of connecting is the items, so they are the next step; Sources stays for health and errors.
    var items = "/search?q=" + encodeURIComponent("source:" + chosen);
    var next = running ? '<a class="btn primary" href="' + items + '">See what has arrived</a><a class="btn quiet" href="/sources">Go to Sources</a>'
      : ok && r.items_upserted ? '<a class="btn primary" href="' + items + '">See your items</a><a class="btn quiet" href="/sources">Go to Sources</a>'
      : '<a class="btn primary" href="/sources">Go to Sources</a>';
    host.innerHTML = head + '<div class="panel s-b01a929"><div class="s-5a5e368">' + NM.status(running ? "waiting" : ok ? "done" : "overdue") + "<b>" + title + '</b></div><p class="meta s-2da9f59">' + detail + '</p><div class="hstack">' + next + "</div></div>";
  }

  document.addEventListener("click", function (e) {
    // The whole row picks its source; its button stays the keyboard target.
    var row = e.target.closest(".connect-row");
    var pick = e.target.closest("[data-pick]") || (row && row.querySelector("[data-pick]"));
    if (pick) { chosen = pick.getAttribute("data-pick"); stage = "signin"; $("err").textContent = ""; loadConnect(); return; }
    if (e.target.closest("[data-back]")) { chosen = null; stage = "choose"; loadConnect(); return; }
    var go = e.target.closest("[data-run-sync]");
    if (go) {
      go.disabled = true; go.textContent = "Syncing…";
      NM.server.sources.sync(chosen).then(function (all) { synced = all.results[chosen]; stage = "sync"; NM.refreshNav(); return loadConnect(); }).catch(function (err) { go.disabled = false; go.textContent = "Run first sync"; fail(err); });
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
    NM.server.settings.connectSource(chosen, values).then(function (r) {
      checked = r; stage = "check"; NM.refreshNav(); return loadConnect();
    }).catch(function (err) { goBtn.disabled = false; goBtn.textContent = "Test connection"; fail(err); });
  });

  var welcome = kind === "welcome";
  var refresh = NM.page({
    host: function () { return host; },
    load: welcome ? fetchWelcome : fetchConnect,
    render: welcome ? paintWelcome : paintConnect,
    // A live refresh would redraw the sign-in form and lose what was typed (say, while fetching a token in another tab).
    when: function () { return welcome || stage !== "signin"; },
  });
  var load = refresh.load;
  // The wizard's steps reload through the wrapper too, so an older answer can never draw over a newer one.
  function loadConnect() { return load(); }
  load();
})();
