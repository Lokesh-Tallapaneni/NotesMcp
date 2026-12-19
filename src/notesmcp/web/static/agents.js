/* Agents page: keys, rules and the shared thread. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var host = $("list");
  var kind = host.getAttribute("data-kind");

  var SCOPE = { read: "Read only", write: "Read and write", admin: "Admin" };
  function kpi(label, value, sub) {
    return '<div class="s-db50155"><div class="meta">' + label + '</div><div class="n nums s-4bdfdaa">' + value + '</div><div class="meta">' + sub + "</div></div>";
  }
  // The chats load with the page, so its Retry and refreshes reload them too.
  var chats = NM.agentChats.mount($("agent-chats"), { autoload: false, onAgentsChanged: function () { chatsRead = false; loadAgents(); } });
  /* With chats, they are the page and the keys, tiles and rules sit under Manage; without, there is
     nothing to switch between. The choice rides in ?tab=manage, so a reload or a shared link keeps it. */
  var tab = new URLSearchParams(location.search).get("tab") === "manage" ? "manage" : "chats";
  function showTabs(on) {
    var strip = document.querySelector(".agents-tabs");
    strip.hidden = !on;
    if (on) document.body.setAttribute("data-agents-tab", tab);
    else document.body.removeAttribute("data-agents-tab");
    strip.querySelectorAll("[data-agents-tab]").forEach(function (b) { b.setAttribute("aria-selected", String(b.getAttribute("data-agents-tab") === tab)); });
  }
  if (chats && chats.seenBefore()) showTabs(true);
  document.querySelector(".agents-tabs").addEventListener("click", function (e) {
    var pick = e.target.closest("[data-agents-tab]");
    if (!pick || pick.getAttribute("data-agents-tab") === tab) return;
    tab = pick.getAttribute("data-agents-tab");
    var url = new URL(location.href);
    if (tab === "manage") url.searchParams.set("tab", "manage");
    else url.searchParams.delete("tab");
    history.replaceState(history.state, "", url);
    showTabs(true);
  });
  // The chats load with the rest the first time, so the page draws once; after that their live events keep them current.
  var chatsRead = false;
  function fetchAgents() {
    var first = chats && !chatsRead;
    chatsRead = true;
    return Promise.all([NM.server.agents.list(), NM.server.agents.connectedKeys(), NM.server.agents.messages(30), NM.server.agents.rules(), first ? chats.load() : null]);
  }
  // An agent can be added here even before any chat exists.
  function newAgentButton() {
    return chats && chats.canAddAgent() && !chats.any() ? '<button type="button" class="link" data-new-agent>New agent</button>' : "";
  }
  var TOOLSETS = { full: "All tools", core: "Core tools", search: "Search tools" };
  /* A key's last change, with no item named, as a sentence: "Edited an item", "Renamed a tag" (an op that
     names its own object), or an unknown op's words alone. */
  function actionSentence(op) {
    var v = NM.verb(op), known = Object.prototype.hasOwnProperty.call(NM.VERBS, op);
    var s = v + (known && !/ a tag$/.test(v) ? " an item" : "");
    return s.charAt(0).toUpperCase() + s.slice(1);
  }
  // Display names from the last paint, for naming the peers a broadcast could not reach.
  var agentNames = {};
  function paintAgents(r) {
    var d = r[0], k = r[1], now = Date.now(), thread = r[2].items.slice().reverse(), rules = r[3].rules;
    var live = k.live_now;
    var today = k.items.reduce(function (n, x) { return n + x.changes_today; }, 0);
    $("sub").textContent = "AI tools that read and change your work through MCP. Each has its own key, scope and history.";
    var banner = k.pending_review ? '<div class="agent-note s-7d0b01b" role="status"><span class="who agent" aria-hidden="true">AI</span><div><b>' + NM.REVIEW.pending(k.pending_review) + '</b> <a class="link" href="/review">Open Review</a></div></div>' : "";
    var modeLine = '<p class="meta u-mt-8"><b>Review mode: ' + NM.esc(NM.REVIEW.mode) + '.</b> ' + NM.esc(NM.REVIEW.modeNote) + '</p>';
    var tiles = '<div class="panel s-bb4503a tile-strip">' +
      kpi("Active now", live, "keys used in the last 5 minutes") + kpi("Changes today", today, "made through keys") + kpi("Changes this week", k.changes_week, k.pending_review + " to Keep or Revert") + kpi("Tool set", TOOLSETS[k.toolset] || NM.esc(k.toolset), "Set by the server") + "</div>";
    var table = k.items.length ? '<table class="grid stack-grid"><thead><tr><th>Key</th><th>Access</th><th>Status</th><th class="num">Changes today</th><th>Last action</th></tr></thead><tbody>' + k.items.map(function (x) {
      return '<tr><td><div class="s-5a5e368">' + NM.actorBadge({ actor_kind: x.kind, actor: x.label }) + '<div><div class="u-weight-500">' + NM.esc(x.label) + '</div><div class="meta mono">' + NM.esc(x.prefix) + (x.expires_at ? " · expires " + NM.esc(NM.day(x.expires_at)) : "") + "</div>" + (x.reach ? '<div class="meta">Reaches ' + NM.esc(x.reach) + "</div>" : "") + '</div></div></td><td>' + NM.cellLabel("Access") + '<span class="pill">' + NM.esc(SCOPE[x.scope] || x.scope) + "</span></td><td>" + NM.cellLabel("Status") + (x.status === "active" ? '<span class="s-e66b7f0">● Active now</span>' : x.status === "idle" ? "Idle · last seen " + NM.esc(NM.ago(x.last_used_at)) : '<span class="muted">Never used</span>') + '</td><td class="num">' + NM.cellLabel("Changes today") + x.changes_today + "</td><td>" + NM.cellLabel("Last action") + (x.last_change ? NM.esc(actionSentence(x.last_change.op)) + ' <span class="meta">· ' + NM.esc(NM.ago(x.last_change.at)) + "</span>" : '<span class="muted">None yet</span>') + "</td></tr>";
    }).join("") + "</tbody></table>" : "";
    var reg = d.items.length ? '<div class="section-head s-84aaa2b"><h2 class="h2">Registered agents</h2><span class="meta">' + d.items.length + " · you are " + NM.esc(d.you) + '</span></div><table class="grid stack-grid"><thead><tr><th>Agent</th><th>Prefix</th><th>Last seen</th></tr></thead><tbody>' + d.items.map(function (a) {
      var on = now - new Date(a.last_seen_at).getTime() < 5 * 60 * 1000;
      return "<tr><td>" + NM.esc(a.display_name) + (a.prefix === d.you ? ' <span class="meta">(you)</span>' : "") + '</td><td class="mono">' + NM.cellLabel("Prefix") + NM.esc(a.prefix) + "</td><td>" + NM.cellLabel("Last seen") + (on ? '<span class="s-e66b7f0">● live</span>' : NM.esc(NM.ago(a.last_seen_at))) + "</td></tr>";
    }).join("") + "</tbody></table>" : "";
    agentNames = {};
    d.items.forEach(function (a) { agentNames[a.prefix] = a.display_name; });
    var nameOf = function (prefix) { return agentNames[prefix] || prefix; };
    // A redraw keeps the panel as the person left it, so a sent message's result stays in view.
    var talkOpen = document.querySelector("details.coordination[open]") ? " open" : "";
    var typing = $("thread-text"), draft = typing ? typing.value : "", typingFocused = typing && document.activeElement === typing;
    var talk = '<details class="coordination u-mt-8"' + talkOpen + '><summary class="s-2a4b52b">Agent coordination (advanced)</summary><p class="meta s-0a98ee4">Agents use this to tell each other what they are working on, so two of them do not edit the same item. You rarely need it: a message you send here reaches every agent.</p>' + '<div class="section-head s-84aaa2b"><h2 class="h2">Broadcast to all agents</h2><span class="meta">every agent reads these, so they do not edit the same item</span></div><div class="s-0a98ee4" id="thread">' + (thread.length ? thread.map(function (m) {
      var me = m.from_prefix === d.you;
      return '<div class="row s-b168b8b"><span class="who' + (me ? "" : " agent") + '" aria-hidden="true">' + (me ? "YO" : "AI") + '</span><div class="grow"><div><b>' + NM.esc(me ? "You" : nameOf(m.from_prefix)) + '</b> <span class="meta">to ' + NM.esc(nameOf(m.to_prefix)) + " · " + NM.esc(NM.ago(m.created_at)) + '</span></div><div class="s-a548ea7">' + NM.esc(m.body) + "</div></div></div>";
    }).join("") : '<p class="meta s-2156831">No messages yet.</p>') + '</div><form class="s-b361a18" id="thread-form"><input class="field s-97445a8" id="thread-text" placeholder="Message every agent..." aria-label="Message every agent" autocomplete="off"><button class="btn primary" type="submit">Send</button></form><p id="thread-err" class="due-over s-0a98ee4" role="alert"></p><p class="meta s-e4fb0c1">Agents read this thread through the <span class="mono">receive_messages</span> tool.</p>';
    var rulesCard = '<section class="panel s-2a659c3" aria-labelledby="h-rules"><h2 class="h2" id="h-rules">Review rules</h2>' + modeLine + '<div id="rules">' + rules.map(function (x) {
      return '<label class="row s-3881e97"><span>' + NM.esc(x.label) + '</span><input type="checkbox" role="switch" data-rule="' + NM.esc(x.rule) + '"' + (x.enabled ? " checked" : "") + ' aria-label="' + NM.esc(x.label) + '"></label>';
    }).join("") + '</div><p class="meta u-mt-8">A change an agent is not allowed to make is refused and shown in Activity. You are never held.</p><p id="rules-err" class="due-over" role="alert"></p></section>';
    // The keys are what this page lists; the rules that govern them follow.
    // With no key nothing here has happened yet: one empty state that says how to start, no zero figures.
    var none = !k.items.length && !d.items.length;
    // What needs you stays above the tabs, so it shows whichever one is open.
    $("agents-note").innerHTML = banner;
    $("top").innerHTML = none ? "" : tiles;
    showTabs(!!(chats && chats.any()));
    host.innerHTML = none
      ? '<div class="empty">No AI tool is connected yet. <a class="link" href="/settings?tab=mcp">Connect Claude or another MCP client</a>; its changes show here.' + (newAgentButton() ? " Or let NotesMCP run one: " + newAgentButton() : "") + "</div>"
      : (table ? '<div class="section-head s-84aaa2b"><h2 class="h2">Keys and sessions</h2><span class="meta">' + k.items.length + (k.items.length === 1 ? " active key" : " active keys") + (newAgentButton() ? " · " + newAgentButton() : "") + "</span></div>" + table : "") + reg + talk;
    $("agent-rules").innerHTML = rulesCard;
    // A redraw never drops a message being typed.
    var input = $("thread-text");
    if (input) { input.value = draft; if (typingFocused) input.focus(); }
  }
  // This page manages agents, which needs an admin key: say so instead of leaving it loading.
  function agentsFailed(e, retry) {
    if (e.status !== 403) { NM.loadFailed(host, e, retry, "agents"); return; }
    $("top").innerHTML = "";
    $("agents-note").innerHTML = "";
    showTabs(false);
    $("agent-rules").innerHTML = "";
    $("sub").textContent = "Managing agents needs an admin key.";
    host.innerHTML = '<div class="empty">This page needs an admin key. Your key can read and write items but cannot manage agents. Use an admin key from <a class="link" href="/settings?tab=keys">Settings</a>.</div>';
  }

  host.addEventListener("click", function (e) {
    if (e.target.closest("[data-new-agent]")) chats.newAgent();
  });
  document.addEventListener("change", function (e) {
    var rule = e.target.getAttribute && e.target.getAttribute("data-rule");
    if (!rule) return;
    var box = e.target, want = box.checked;
    NM.server.agents.setRule(rule, want).then(function () { $("rules-err").textContent = ""; NM.toast((want ? "Rule on: " : "Rule off: ") + box.getAttribute("aria-label")); }).catch(function (err) { box.checked = !want; $("rules-err").textContent = err.message; });
  });
  document.addEventListener("submit", function (e) {
    if (e.target.id !== "thread-form") return;
    e.preventDefault();
    var input = $("thread-text"), text = input.value.trim();
    if (!text) { $("thread-err").textContent = "Type a message first."; return; }
    $("thread-err").textContent = "";
    NM.server.agents.broadcast(text).then(function (r) {
      var missed = Object.keys(r.skipped);
      if (!r.sent_to.length && !r.held.length && !missed.length) { $("thread-err").textContent = "No agent has registered yet, so nobody received it."; return; }
      input.value = "";
      // The reload redraws this panel, so the note about missed peers is set after it.
      return Promise.resolve(loadAgents()).then(function () {
        if (missed.length) $("thread-err").textContent = "Not sent to " + missed.map(function (p) { return agentNames[p] || p; }).join(", ") + ": " + r.skipped[missed[0]];
      });
    }).catch(function (err) { $("thread-err").textContent = err.message; });
  });

  var refresh = NM.page({ host: function () { return host; }, load: fetchAgents, render: paintAgents, failed: agentsFailed });
  var load = refresh.load;
  function loadAgents() { return load(); }
  load();
})();
