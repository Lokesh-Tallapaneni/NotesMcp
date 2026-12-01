/* Agents page: keys, rules and the shared thread. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var host = $("list");
  var kind = host.getAttribute("data-kind");
  var fail = NM.showError;

  var SCOPE = { read: "Read only", write: "Read and write", admin: "Admin" };
  function kpi(label, value, sub) {
    return '<div style="padding:14px 18px;border-right:1px solid var(--line)"><div class="meta">' + label + '</div><div class="n nums" style="font-size:28px;line-height:36px;font-weight:600">' + value + '</div><div class="meta">' + sub + "</div></div>";
  }
  function loadAgents() {
    return Promise.all([NM.api("/api/v1/agents/list"), NM.api("/api/v1/agents/connected-keys"), NM.api("/api/v1/agents/thread?limit=30"), NM.api("/api/v1/agents/rules")]).then(function (r) {
      var d = r[0], k = r[1], now = Date.now(), thread = r[2].messages.slice().reverse(), rules = r[3].rules;
      var live = k.live_now;
      var today = k.keys.reduce(function (n, x) { return n + x.changes_today; }, 0);
      $("sub").textContent = "AI tools that read and change your work through MCP. Each has its own key, scope and history.";
      var banner = k.pending_review ? '<div class="agent-note" style="margin:0 0 16px" role="status"><span class="who agent" aria-hidden="true">AI</span><div><b>' + NM.REVIEW.pending(k.pending_review) + '</b> <a class="link" href="/review">Open Review</a></div></div>' : "";
      var modeLine = '<p class="meta u-mb-12"><b>Review mode: ' + NM.esc(NM.REVIEW.mode) + '.</b> ' + NM.esc(NM.REVIEW.modeNote) + '</p>';
      var tiles = '<div class="panel" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));margin:0 0 20px;overflow:hidden">' +
        kpi("Active now", live, "keys used in the last 5 minutes") + kpi("Changes today", today, "made through keys") + kpi("Changes this week", k.changes_week, k.pending_review + " to Keep or Undo") + kpi("Tool set", NM.esc(k.toolset), "Change with NOTESMCP_MCP_TOOLSET") + "</div>";
      var table = k.keys.length ? '<table class="grid"><thead><tr><th>Key</th><th>Access</th><th>Status</th><th class="num">Changes today</th><th>Last action</th></tr></thead><tbody>' + k.keys.map(function (x) {
        return '<tr><td><div style="display:flex;gap:10px;align-items:center"><span class="who agent" aria-hidden="true">AI</span><div><div class="u-weight-500">' + NM.esc(x.label) + '</div><div class="meta mono">' + NM.esc(x.prefix) + (x.expires_at ? " · expires " + NM.esc(NM.day(x.expires_at)) : "") + '</div></div></div></td><td><span class="pill">' + NM.esc(SCOPE[x.scope] || x.scope) + "</span></td><td>" + (x.status === "active" ? '<span style="color:var(--positive)">● Active now</span>' : x.status === "idle" ? "Idle · last seen " + NM.esc(NM.ago(x.last_used_at)) : '<span class="muted">Never used</span>') + '</td><td class="num">' + x.changes_today + "</td><td>" + (x.last_change ? NM.esc(x.last_change.op) + ' <span class="meta">· ' + NM.esc(NM.ago(x.last_change.at)) + "</span>" : '<span class="muted">none</span>') + "</td></tr>";
      }).join("") + "</tbody></table>" : '<div class="empty">No keys yet. Create one in <a class="link" href="/settings?tab=keys">Settings</a>.</div>';
      var reg = d.agents.length ? '<div class="section-head" style="padding:16px 14px 8px"><h2 class="h2">Registered agents</h2><span class="meta">' + d.agents.length + " · you are " + NM.esc(d.you) + '</span></div><table class="grid"><thead><tr><th>Agent</th><th>Prefix</th><th>Last seen</th></tr></thead><tbody>' + d.agents.map(function (a) {
        var on = now - new Date(a.last_seen_at).getTime() < 5 * 60 * 1000;
        return "<tr><td>" + NM.esc(a.display_name) + (a.prefix === d.you ? ' <span class="meta">(you)</span>' : "") + '</td><td class="mono">' + NM.esc(a.prefix) + "</td><td>" + (on ? '<span style="color:var(--positive)">● live</span>' : NM.esc(NM.ago(a.last_seen_at))) + "</td></tr>";
      }).join("") + "</tbody></table>" : '<p class="meta" style="padding:12px 14px">No agent has introduced itself yet. The keys above show when each tool was last used.</p>';
      var nameOf = function (prefix) { var a = d.agents.filter(function (x) { return x.prefix === prefix; })[0]; return a ? a.display_name : prefix; };
      var talk = '<details class="coordination u-mt-8"><summary style="cursor:pointer;padding:12px 14px;font-weight:600">Agent coordination (advanced)</summary><p class="meta" style="padding:0 14px">Agents use this to tell each other what they are working on, so two of them do not edit the same item. You rarely need it: a message you send here reaches every agent.</p>' + '<div class="section-head" style="padding:16px 14px 8px"><h2 class="h2">Messages between agents</h2><span class="meta">agents coordinate here so they do not edit the same item</span></div><div id="thread" style="padding:0 14px">' + (thread.length ? thread.map(function (m) {
        var me = m.from_prefix === d.you;
        return '<div class="row" style="align-items:flex-start;padding:12px 0"><span class="who' + (me ? "" : " agent") + '" aria-hidden="true">' + (me ? "YO" : "AI") + '</span><div class="grow"><div><b>' + NM.esc(me ? "You" : nameOf(m.from_prefix)) + '</b> <span class="meta">to ' + NM.esc(nameOf(m.to_prefix)) + " · " + NM.esc(NM.ago(m.created_at)) + '</span></div><div style="white-space:pre-wrap">' + NM.esc(m.body) + "</div></div></div>";
      }).join("") : '<p class="meta" style="padding:12px 0">No messages yet.</p>') + '</div><form id="thread-form" style="display:flex;gap:8px;padding:12px 14px 16px"><input class="field" id="thread-text" style="flex:1" placeholder="Message every agent..." aria-label="Message every agent" autocomplete="off"><button class="btn primary" type="submit">Send</button></form><p id="thread-err" class="due-over" role="alert" style="padding:0 14px"></p><p class="meta" style="padding:0 14px 12px">Agents read this thread through the <span class="mono">agent_recv</span> tool.</p>';
      var rulesCard = '<section class="panel" style="padding:16px 20px;margin:0 0 16px" aria-labelledby="h-rules"><h2 class="h2" id="h-rules">Review rules</h2><div id="rules">' + rules.map(function (x) {
        return '<label class="row" style="justify-content:space-between;padding:10px 0;cursor:pointer"><span>' + NM.esc(x.label) + '</span><input type="checkbox" role="switch" data-rule="' + NM.esc(x.rule) + '"' + (x.enabled ? " checked" : "") + ' aria-label="' + NM.esc(x.label) + '"></label>';
      }).join("") + '</div><p class="meta u-mt-8">A change an agent is not allowed to make is refused and shown in Activity. You are never held.</p><p id="rules-err" class="due-over" role="alert"></p></section>';
      $("top").innerHTML = banner + modeLine + tiles + rulesCard;
      host.innerHTML = '<div class="section-head" style="padding:16px 14px 8px"><h2 class="h2">Keys and sessions</h2><span class="meta">' + k.keys.length + " active keys</span></div>" + table + reg + talk;
    }).catch(function (e) {
      if (e.status !== 403) return fail(e);
      // This page manages agents, which needs an admin key: say so instead of leaving it loading.
      $("top").innerHTML = "";
      $("sub").textContent = "Managing agents needs an admin key.";
      host.innerHTML = '<div class="empty">This page needs an admin key. Your key can read and write items but cannot manage agents. Use an admin key from <a class="link" href="/settings?tab=keys">Settings</a>.</div>';
    });
  }

  document.addEventListener("change", function (e) {
    var rule = e.target.getAttribute && e.target.getAttribute("data-rule");
    if (!rule) return;
    var box = e.target, want = box.checked;
    NM.api("/api/v1/agents/rules", { body: { rule: rule, enabled: want } }).then(function () { $("rules-err").textContent = ""; NM.toast(want ? "Rule on" : "Rule off"); }).catch(function (err) { box.checked = !want; $("rules-err").textContent = err.message; });
  });
  document.addEventListener("submit", function (e) {
    if (e.target.id !== "thread-form") return;
    e.preventDefault();
    var input = $("thread-text"), text = input.value.trim();
    if (!text) { $("thread-err").textContent = "Type a message first."; return; }
    $("thread-err").textContent = "";
    NM.api("/api/v1/agents/broadcast", { body: { body: text } }).then(function (r) {
      if (!r.sent_to.length) { $("thread-err").textContent = "No agent has registered yet, so nobody received it."; return; }
      input.value = "";
      return loadAgents();
    }).catch(function (err) { $("thread-err").textContent = err.message; });
  });

  var load = loadAgents;
  load();
  var refresh = NM.live(load, 60000);
  document.addEventListener("nm:changed", refresh);
})();
