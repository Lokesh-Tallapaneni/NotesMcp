/* Settings › Automations: when something happens, send a message anywhere (Telegram, Slack, ntfy, your own URL)
   or ask one of your agents to do something; its runs show on the Agents page.
   settings.js owns the tab strip; this file draws the pane and handles its buttons and dialogs. Channels hold the
   destinations and their secrets (never shown again); automations pick a channel, events, conditions and a message.
   "Describe it" asks one of your agents to draft one; what an agent saves is a draft you turn on yourself. */
(function () {
  "use strict";
  var NM = window.NM;
  var A = function () { return NM.server.automations; };
  var STATUS_WORDS = { sent: "Delivered", pending: "Will retry", failed: "Gave up" };
  var data = null, pane = null, reload = null;
  var signingShown = null; // { name, secret }: shown once, after signing is turned on
  var notes = {}; // channel id -> the last test's sentence
  var logs = {}; // automation id -> its run rows while open
  var rules = null; // the open editor's rule builder
  var then = null; // what the open editor does when its rules match (thenOf)

  function dialog() { return document.getElementById("automation-dialog"); }
  function show(dlg, html) { dlg.innerHTML = html; dlg.nmOwner = {}; dlg.showModal(); return dlg.nmOwner; }
  function closeIfOwned(dlg, owner) { if (dlg.nmOwner === owner) dlg.close(); }
  function label(name) { var t = trigger(name); return t ? t.label : name; }
  function trigger(name) { return data.catalog.triggers.filter(function (t) { return t.name === name; })[0]; }
  function channel(id) { return data.channels.items.filter(function (c) { return c.id === id; })[0]; }
  function automation(id) { return data.automations.filter(function (a) { return a.id === id; })[0]; }

  function load() {
    var agents = NM.server.agentSessions.list().catch(function () { return { items: [] }; });
    return Promise.all([A().catalog(), A().list(), A().channels(), NM.server.projects.all(), agents]).then(function (r) {
      return { catalog: r[0], automations: r[1].items, channels: r[2], allProjects: r[3].items, agents: r[4].items || [] };
    });
  }

  /* What an automation does, in one line: its events, what it is narrowed to, and where it goes. */
  function summary(a) {
    var when = NM.ruleBuilder.summary(a.conditions, { catalog: data.catalog, projects: data.allProjects });
    return a.events.map(label).join(", ") + (when ? " · if " + when : "") + " → " + (a.agent ? "ask " + a.agent.name + (a.agent.start === "ask" ? ", you approve each run" : ", automatic") : a.channel_name || "a removed channel");
  }
  /* What an automation's runs need or did, each part a link to the Agents page. */
  function runsLine(a) {
    if (!a.agent) return "";
    var id = encodeURIComponent(a.id), parts = [];
    if (a.agent.waiting) parts.push('<a class="link run-need" href="/agents?waiting=' + id + '">' + (a.agent.waiting === 1 ? "1 waits for you" : a.agent.waiting + " wait for you") + "</a>");
    if (a.agent.runs_this_week) parts.push('<a class="link" href="/agents?automation=' + id + '">' + a.agent.runs_this_week + (a.agent.runs_this_week === 1 ? " run" : " runs") + " this week</a>");
    return parts.length ? '<p class="meta">' + parts.join(" · ") + "</p>" : "";
  }
  /* On, off or waiting on something, as a dot and words; Off has no dot. */
  function stateHtml(state) {
    var dot = { done: "ok", waiting: "wait" }[state[0]];
    return '<span class="meta wh-state">' + (dot ? '<span class="src-dot ' + dot + '" aria-hidden="true"></span>' : "") + NM.esc(state[1]) + "</span>";
  }
  function stateOf(a) {
    if (a.enabled) return ["done", "On"];
    if (a.disabled_reason) return ["waiting", "Off: " + a.disabled_reason];
    return a.updated_by.indexOf("agent:") === 0 ? ["waiting", "Draft by " + a.updated_by.slice(6) + " · turn it on to start"] : ["placeholder", "Off"];
  }

  function logHtml(id) {
    var rows = logs[id];
    if (!rows) return "";
    if (!rows.length) return '<p class="meta wh-log">Nothing sent yet.</p>';
    return '<div class="u-scroll-x wh-log"><table class="grid stack-grid"><thead><tr><th>When</th><th>Event</th><th>Result</th><th>Answer</th></tr></thead><tbody>' + rows.map(function (r) {
      var result = STATUS_WORDS[r.status] + (r.status_code ? " · HTTP " + r.status_code : "") + (r.attempts > 1 ? " · " + r.attempts + " tries" : "");
      var answer = r.failure || r.response_excerpt || "";
      return "<tr><td>" + NM.esc(NM.ago(r.at || r.queued_at)) + "</td><td>" + NM.esc(r.event === "folded" ? "Folded burst" : label(r.event)) + "</td><td>" + NM.esc(result) +
        '</td><td class="mono wh-excerpt" title="' + NM.esc(answer) + '">' + NM.esc(answer.slice(0, 80)) + "</td></tr>";
    }).join("") + "</tbody></table></div>";
  }

  function automationCard(a) {
    var state = stateOf(a);
    return '<article class="panel set-card wh-card" data-key="a-' + NM.esc(a.id) + '" data-auto="' + NM.esc(a.id) + '" data-menu-row><div class="set-row"><div>' +
      '<div class="wh-head"><b>' + NM.esc(a.name) + '</b>' + stateHtml(state) + "</div>" +
      '<p class="meta">' + NM.esc(summary(a)) + "</p>" + runsLine(a) + "</div>" +
      '<div class="set-ctl"><button type="button" class="btn" data-auto-toggle>' + (a.enabled ? "Turn off" : "Turn on") + "</button>" +
      '<button type="button" class="btn quiet row-more" data-auto-more aria-haspopup="menu" aria-label="Actions for ' + NM.esc(a.name) + '">' + NM.MORE_ICON + "</button>" +
      '<span hidden><button type="button" data-auto-edit>Edit</button>' + (a.agent ? '<button type="button" data-auto-runs>Runs</button>' : '<button type="button" data-auto-log aria-expanded="' + !!logs[a.id] + '">History</button>') + '<button type="button" data-auto-delete>Delete</button></span></div></div>' +
      logHtml(a.id) + "</article>";
  }

  function channelCard(c) {
    var state = !c.enabled ? ["placeholder", c.disabled_reason ? "Off after 10 failed sends: " + c.disabled_reason : "Off"]
      : c.consecutive_failures ? ["waiting", "On · last " + c.consecutive_failures + " sends failed"]
      : ["done", c.last_delivered_at ? "On · last sent " + NM.ago(c.last_delivered_at) : "On · nothing sent yet"];
    var preset = data.channels.presets.filter(function (p) { return p.name === c.preset; })[0];
    return '<article class="panel set-card wh-card" data-key="c-' + NM.esc(c.id) + '" data-chan="' + NM.esc(c.id) + '" data-menu-row><div class="set-row"><div>' +
      '<div class="wh-head"><b>' + NM.esc(c.name) + '</b>' + stateHtml(state) + "</div>" +
      '<p class="meta">' + NM.esc((preset ? preset.label : c.preset) + " · used by " + c.automations + (c.automations === 1 ? " automation" : " automations")) + "</p>" +
      '<p class="meta wh-note" role="status">' + NM.esc(notes[c.id] || "") + "</p></div>" +
      '<div class="set-ctl"><button type="button" class="btn" data-chan-test>Send test</button>' +
      '<button type="button" class="btn quiet row-more" data-chan-more aria-haspopup="menu" aria-label="Actions for ' + NM.esc(c.name) + '">' + NM.MORE_ICON + "</button>" +
      '<span hidden><button type="button" data-chan-edit>Edit</button><button type="button" data-chan-toggle>' + (c.enabled ? "Turn off" : "Turn on") + '</button><button type="button" data-chan-delete>Delete</button></span></div></div></article>';
  }

  function describeHtml() {
    if (!data.agents.length) {
      return '<p class="meta">Or let an AI write one: ask any AI connected over MCP, such as "send me a Telegram message when a task in Work is done". It drafts it here for you to turn on.</p>';
    }
    return '<form class="panel set-card" id="auto-describe"><div class="set-pad"><b>Describe it</b><p class="meta">Say what you want; one of your agents drafts it, and you turn it on here.</p>' +
      '<textarea class="field" name="text" rows="2" maxlength="2000" required placeholder="Telegram me when an agent completes a task in Work" aria-label="What the automation should do"></textarea>' +
      '<div class="hstack wrap"><select class="field" name="agent" aria-label="Agent">' + data.agents.map(function (g) { return '<option value="' + NM.esc(g.id) + '">' + NM.esc(g.name) + "</option>"; }).join("") +
      '</select><button type="submit" class="btn">Ask</button></div><p class="meta" id="auto-describe-note" role="status"></p></div></form>';
  }

  function paint(target, d, refresh) {
    pane = target; data = d; reload = refresh;
    var chans = d.channels.items, usable = chans.length || d.catalog.agents.length;
    var html = '<div class="set-top"><div><h2 class="h2 set-title" tabindex="-1">Automations</h2><p class="meta">When something happens, send a message or ask an agent.</p></div>' +
      (usable ? '<button type="button" class="btn primary" data-auto-add>New automation</button>' : "") + "</div>";
    if (signingShown) {
      html += '<div class="panel s-ec21eec"><b>Signing secret for ' + NM.esc(signingShown.name) + '</b><p class="muted">Copy it now; it is shown once. Each send carries <span class="mono">X-NotesMCP-Signature: sha256=</span> and the HMAC-SHA256 of the body.</p>' +
        '<div class="hstack wrap"><input class="field mono s-0466783" readonly value="' + NM.esc(signingShown.secret) + '" aria-label="Signing secret"><button type="button" class="btn" data-auto-copy>Copy</button></div></div>';
    }
    if (!usable) {
      // First a destination: nothing can be sent or asked without a channel or an agent.
      html += '<div class="empty"><b class="empty-title">Start with where messages go</b><p class="meta">Add Telegram, Slack, Discord, ntfy or your own address, or <a class="link" href="/agents">add an agent</a> to ask.</p><button type="button" class="btn primary" data-chan-add>Add a channel</button></div>';
    } else {
      html += describeHtml();
      html += d.automations.map(automationCard).join(""); // none yet: the hint above and New automation say enough
      html += '<div class="set-top"><div><h3 class="h2">Channels</h3><p class="meta">Where messages go. Secrets are kept encrypted and never shown again.</p></div><button type="button" class="btn" data-chan-add>Add channel</button></div>';
      html += chans.map(channelCard).join("");
    }
    NM.reconcile(pane, html);
    openLinked();
  }
  /* ?edit=<id>, the Edit of an automation's page under Agents, opens its editor once. */
  function openLinked() {
    var url = new URL(location.href), a = automation(url.searchParams.get("edit"));
    if (!url.searchParams.has("edit")) return;
    url.searchParams.delete("edit");
    history.replaceState(history.state, "", url.pathname + url.search + url.hash);
    if (a) openAutomation(a); else NM.toast("That automation was deleted");
  }

  function showLog(id) {
    var card = pane.querySelector('[data-auto="' + CSS.escape(id) + '"]');
    if (!card) return;
    var old = card.querySelector(".wh-log");
    if (old) old.remove();
    card.querySelector("[data-auto-log]").setAttribute("aria-expanded", String(!!logs[id]));
    if (!logs[id]) return;
    card.insertAdjacentHTML("beforeend", logHtml(id));
    NM.fillIn(card.querySelector(".wh-log"));
  }

  /* The Then part. ``then`` holds both kinds while the editor is open, so switching between them keeps
     what you typed; the note under Start and Chat keeps its place whatever it says. */
  var MESSAGE = "✅ {{ who.name }} completed {{ item.title }}{% if item.project %} in {{ item.project }}{% endif %}\n{{ item.url }}";
  var MODE_WORDS = { "read-only": "read only", edit: "can edit files", ask: "asks before commands", full: "full access" };
  function thenOf(a) {
    var g = a && a.agent;
    return {
      kind: g ? "agent" : a || data.channels.items.length ? "message" : "agent",
      channel: a && a.channel_id || (data.channels.items[0] || {}).id || "", message: a && !g ? a.message : MESSAGE, per_minute: a ? a.per_minute : 20,
      agent: g ? (agentOf(g.agent_id) ? g.agent_id : "") : (data.catalog.agents[0] || {}).id || "", prompt: g ? a.message : "",
      start: g ? g.start : "ask", chat: g ? g.chat : "new", per_hour: g ? g.per_hour : 10,
    };
  }
  function agentOf(id) { return data.catalog.agents.filter(function (g) { return g.id === id; })[0]; }
  function option(value, text, on) { return '<option value="' + NM.esc(value) + '"' + (on ? " selected" : "") + ">" + NM.esc(text) + "</option>"; }
  function segHtml(name, text, choices) {
    return '<div class="then-field"><span id="then-' + name + '">' + text + '</span><div class="seg" role="group" aria-labelledby="then-' + name + '">' + choices.map(function (c) {
      return '<button type="button" data-then="' + name + '" data-value="' + c[0] + '" aria-pressed="' + (then[name] === c[0]) + '">' + c[1] + "</button>";
    }).join("") + "</div></div>";
  }
  function noteHtml() {
    var g = agentOf(then.agent);
    if (then.start === "ask") return '<p class="then-note">Each run waits on the Agents page, web and phone, until you press Run or Skip. After 24 hours it is skipped.</p>';
    if (g && g.permission_mode === "full") return '<p class="then-note then-warn"><b>' + NM.esc(g.name) + " can change anything on this computer</b> and starts without asking you. Text in an item, such as a GitHub issue, could mislead it.</p>";
    return '<p class="then-note">It starts at once. Its changes show in Review, where you can undo them.</p>';
  }
  function capHtml(name, text, max, note) {
    return '<label class="then-field"><span>' + text + '</span><input class="field number-field" name="' + name + '" type="number" min="1" max="' + max + '" value="' + then[name] + '"><span class="meta">' + note + "</span></label>";
  }
  function thenHtml() {
    var fields = '<details><summary class="meta">Fields you can use</summary><div class="auto-fields" id="auto-fields"></div></details>';
    if (then.kind === "message") {
      if (!data.channels.items.length) return '<p class="meta">There is no channel to send through yet. Close this and press Add channel first.</p>';
      return '<label class="then-field"><span>Through</span><select class="field" name="channel">' + data.channels.items.map(function (ch) { return option(ch.id, ch.name, ch.id === then.channel); }).join("") + "</select></label>" +
        '<label class="then-field"><span>Message</span><textarea class="field mono" name="message" rows="4" required>' + NM.esc(then.message) + "</textarea></label>" + fields +
        capHtml("per_minute", "At most per minute", 120, "More than that is folded into one message");
    }
    if (!data.catalog.agents.length) return '<p class="meta">There is no agent to ask yet. <a class="link" href="/agents">Add one on the Agents page</a> first.</p>';
    return '<label class="then-field"><span>Agent</span><select class="field" name="agent" required>' + (then.agent ? "" : '<option value="" selected disabled>Pick an agent</option>') +
      data.catalog.agents.map(function (g) { return option(g.id, g.name + " · " + (MODE_WORDS[g.permission_mode] || g.permission_mode), g.id === then.agent); }).join("") + "</select></label>" +
      '<label class="then-field"><span>Prompt</span><textarea class="field" name="message" rows="4" required placeholder="Look for duplicates of this and link them. Set a priority, then draft a reply as a comment.">' + NM.esc(then.prompt) + '</textarea><span class="meta">The agent also gets the item that started it</span></label>' + fields +
      '<div class="then-two">' + segHtml("start", "Start", [["ask", "Ask me first"], ["auto", "Automatic"]]) + segHtml("chat", "Chat", [["new", "New for each run"], ["one", "One ongoing chat"]]) + "</div>" +
      '<div id="then-note" role="status">' + noteHtml() + "</div>" + capHtml("per_hour", "At most per hour", 60, "The rest wait their turn");
  }
  function ready() { return then.kind === "message" ? data.channels.items.length > 0 : data.catalog.agents.length > 0; }
  /* What is typed in the Then part, kept before it is drawn again or sent. */
  function readThen(form) {
    var el = form.elements;
    if (!el.message) return;
    if (then.kind === "message") { then.message = el.message.value; then.channel = el.channel.value; then.per_minute = parseInt(el.per_minute.value, 10) || 20; }
    else { then.prompt = el.message.value; then.agent = el.agent.value; then.per_hour = parseInt(el.per_hour.value, 10) || 10; }
  }
  function paintThen(form) {
    document.getElementById("then-fields").innerHTML = thenHtml();
    form.querySelectorAll("[data-needs-then]").forEach(function (b) { b.disabled = !ready(); });
    document.getElementById("auto-try").textContent = "";
    fieldList();
    lookBack(form);
  }

  /* The automation editor: When (events), If (conditions), Then (a message through a channel, or a prompt for an
     agent), with a field reference, Preview, and how often its rules matched in the last 7 days. */
  function openAutomation(a) {
    var dlg = dialog(), c = (a && a.conditions) || {}, chosen = a ? a.events : ["item.completed"];
    then = thenOf(a);
    show(dlg, '<form id="automation-form"' + (a ? ' data-id="' + NM.esc(a.id) + '"' : "") + '><h2 class="h2 u-dialog-title" id="automation-dialog-h">' + (a ? "Edit automation" : "New automation") + "</h2>" +
      '<label class="s-fae00db"><span>Name</span><input class="field" name="name" required maxlength="80" value="' + NM.esc(a ? a.name : "") + '" placeholder="Tell me when tasks are done"></label>' +
      '<fieldset><legend class="s-22f4c29">When</legend>' + NM.ruleBuilder.eventBoxes(data.catalog.triggers, chosen) + "</fieldset>" +
      '<fieldset><legend class="s-22f4c29">Only if</legend>' +
      '<div class="rule-builder" id="auto-rules"></div>' +
      '<details' + (c.expression ? " open" : "") + '><summary class="meta">And an expression (advanced)</summary><label class="s-fae00db"><span>A Jinja expression that must also be true</span><input class="field mono" name="expression" maxlength="500" value="' + NM.esc(c.expression || "") + '" placeholder="item.title | length &gt; 10"></label></details></fieldset>' +
      '<fieldset><legend class="s-22f4c29">Then</legend>' + segHtml("kind", "Do this", [["message", "Send a message"], ["agent", "Ask an agent"]]) +
      '<div class="then-fields" id="then-fields"></div></fieldset>' +
      '<section class="look-back" id="look-back" aria-live="polite"></section>' +
      '<div class="auto-try" id="auto-try" role="status"></div><p class="due-over" id="automation-form-err" role="alert"></p>' +
      '<div class="dialog-actions"><button type="button" class="btn quiet" data-auto-cancel>Cancel</button><button type="button" class="btn" data-auto-try data-needs-then>Preview</button>' +
      '<button type="submit" class="btn primary" data-needs-then>' + (a ? "Save" : "Save, off") + "</button></div></form>");
    rules = NM.ruleBuilder.mount(document.getElementById("auto-rules"), { catalog: data.catalog, projects: data.allProjects, conditions: c, events: chosen });
    paintThen(dlg.querySelector("form"));
    dlg.querySelector("[name=name]").focus();
  }

  function pickThen(form, btn) {
    var name = btn.getAttribute("data-then"), value = btn.getAttribute("data-value");
    if (then[name] === value) return;
    readThen(form);
    then[name] = value;
    btn.parentNode.querySelectorAll("button").forEach(function (b) { b.setAttribute("aria-pressed", String(b === btn)); });
    if (name === "kind") paintThen(form);
    else if (name === "start") document.getElementById("then-note").innerHTML = noteHtml();
  }

  /* The fields the chosen events offer; clicking one puts {{ path }} where the cursor is in the message. */
  function fieldList() {
    var form = document.getElementById("automation-form"), host = document.getElementById("auto-fields");
    if (!form || !host) return;
    var picked = NM.ruleBuilder.pickedEvents(form), seen = {}, rows = [];
    picked.forEach(function (e) {
      (trigger(e) || { fields: [] }).fields.forEach(function (f) {
        if (seen[f.path]) return;
        seen[f.path] = 1;
        // A record's own fields by name, for the types the rules are about.
        var own = f.path === "record.fields" ? rules.types() : [];
        if (!own.length) { rows.push(f); return; }
        own.forEach(function (t) { t.fields.forEach(function (x) { rows.push({ path: "record.fields." + x.name, description: t.name + ": " + x.name, example: x.kind }); }); });
      });
    });
    host.innerHTML = rows.map(function (f) {
      return '<button type="button" class="chip mono" data-auto-field="' + NM.esc(f.path) + '" title="' + NM.esc(f.description + " · e.g. " + f.example) + '">' + NM.esc(f.path) + "</button>";
    }).join(" ") + '<p class="meta">Templates are Jinja: <span class="mono">{% if item.due %}…{% endif %}</span>, filters such as <span class="mono">| date("%d %b")</span>, <span class="mono">| truncate(200)</span>.</p>';
  }

  function formBody(form) {
    var el = form.elements, conditions = rules.value(), expression = el.expression.value.trim();
    if (expression) conditions.expression = expression;
    readThen(form);
    var body = { name: el.name.value.trim(), events: NM.ruleBuilder.pickedEvents(form), conditions: conditions };
    if (then.kind === "agent") {
      body.message = then.prompt;
      body.agent = { agent_id: then.agent, start: then.start, chat: then.chat, per_hour: then.per_hour };
    } else { body.message = then.message; body.channel_id = then.channel; body.per_minute = then.per_minute; }
    return body;
  }
  // try takes the rule only; the name and the message limit do not change what it renders.
  function ruleOf(body, mode) {
    return { mode: mode, days: 7, events: body.events, conditions: body.conditions, message: body.message, channel_id: body.channel_id, agent: body.agent };
  }

  function renderedHtml(r) {
    if (r.error) return '<p class="due-over">' + NM.esc(r.error) + "</p>";
    var about = r.subject ? '<p class="meta">With this ' + (r.record_id ? "record" : "item") + ', as information only</p><pre class="auto-msg">' + NM.esc(r.subject.title + (r.subject.about ? "\n" + r.subject.about : "")) + "</pre>" : "";
    return '<pre class="auto-msg">' + NM.esc(r.message) + "</pre>" + about;
  }

  function preview(form, btn) {
    var out = document.getElementById("auto-try"), body = formBody(form), dlg = dialog(), owner = dlg.nmOwner, mine = rules;
    if (!body.events.length) { out.textContent = "Pick at least one event."; return; }
    if (!rules.complete()) { out.textContent = ""; return; }
    if (then.kind === "agent" && !(then.agent && body.message.trim())) { out.textContent = then.agent ? "Write a prompt first." : "Pick an agent first."; return; }
    btn.disabled = true; out.textContent = "Rendering…";
    A().tryIt(ruleOf(body, "preview")).then(function (r) {
      btn.disabled = false;
      if (dlg.nmOwner !== owner) return;
      out.innerHTML = '<p class="meta">' + (r.real_event ? "Your newest matching event:" : "No matching event this week; a sample:") + "</p>" + renderedHtml(r.preview);
      out.scrollIntoView({ block: "nearest" });
    }).catch(function (e) { btn.disabled = false; if (dlg.nmOwner !== owner) return; if (mine.fail(e.message)) { out.textContent = ""; return; } out.innerHTML = '<p class="due-over">' + NM.esc(e.message) + "</p>"; });
  }

  /* How often these rules matched in the last 7 days, drawn again a moment after the events, the rules or the
     kind of step change. It says nothing while the rules are not finished; Preview and Save say what is wrong. */
  var lookTimer = null, looks = 0;
  function lookBack(form) {
    clearTimeout(lookTimer);
    var mine = ++looks;
    lookTimer = setTimeout(function () {
      var host = document.getElementById("look-back");
      if (!host || !form.isConnected) return;
      var events = NM.ruleBuilder.pickedEvents(form);
      if (!events.length || !ready() || !rules.finished()) { host.innerHTML = ""; return; }
      var body = formBody(form), agent = then.kind === "agent";
      if (agent && !then.agent) { host.innerHTML = ""; return; }
      // Only the rules count here; an empty prompt must not hide them.
      if (!body.message.trim()) body.message = "-";
      NM.dimWhile(host, A().tryIt(ruleOf(body, "backtest"))).then(function (r) {
        if (mine === looks && host.isConnected) paintLook(host, r, agent);
      }, function () { if (mine === looks && host.isConnected) host.innerHTML = ""; });
    }, 400);
  }
  function paintLook(host, r, agent) {
    var one = agent ? "run" : "message", many = agent ? "runs" : "messages";
    var rows = Object.keys(r.per_day).sort().map(function (day) {
      var n = r.per_day[day], at = new Date(day + "T12:00:00Z");
      return { label: at.toLocaleDateString("en-GB", { weekday: "short", timeZone: "UTC" }), n: n, tip: at.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" }) + ": " + n + " " + (n === 1 ? one : many) };
    });
    host.innerHTML = "<p><b>" + r.matched + " " + (r.matched === 1 ? one : many) + "</b> in the last 7 days with these rules" + (r.capped ? ", from the newest " + r.changes_read + " changes" : "") + "</p>" +
      (r.matched ? '<p class="meta">At most ' + r.busiest + " in one " + (agent ? "hour" : "minute") + '</p><div class="col-chart"></div>' : "");
    if (r.matched) NM.fitChart(host.querySelector(".col-chart"), function (W) { return NM.columnChart(rows, W, { height: 112, values: true, label: "Matches in the last 7 days" }); });
  }

  function submitAutomation(form) {
    var err = document.getElementById("automation-form-err"), save = form.querySelector("[type=submit]"), id = form.getAttribute("data-id");
    var body = formBody(form);
    if (!body.events.length) { err.textContent = "Pick at least one event."; return; }
    if (body.agent && !body.agent.agent_id) { err.textContent = "Pick an agent."; return; }
    if (!rules.complete()) return;
    if (id) { body.automation_id = id; body.enabled = automation(id).enabled; }
    save.disabled = true; err.textContent = "";
    var dlg = dialog(), owner = dlg.nmOwner;
    A().save(body).then(function (r) {
      closeIfOwned(dlg, owner);
      return reload().then(function () { NM.toast((id ? "Saved: " : "Saved, off: ") + r.name); }).catch(NM.showError);
    }).catch(function (e) {
      if (dlg.nmOwner !== owner) { NM.showError(e); return; }
      save.disabled = false; if (!rules.fail(e.message)) err.textContent = e.message;
    });
  }

  /* The channel editor: a preset fills the request; secrets are typed here and never shown back. */
  function openChannel(c) {
    var dlg = dialog(), presets = data.channels.presets, chosen = c ? c.preset : presets[0].name;
    show(dlg, '<form id="channel-form"' + (c ? ' data-id="' + NM.esc(c.id) + '" data-generation="' + c.generation + '"' : "") + '><h2 class="h2 u-dialog-title" id="automation-dialog-h">' + (c ? "Edit channel" : "Add a channel") + "</h2>" +
      '<label class="s-fae00db"><span>Kind</span><select class="field" name="preset"' + (c ? " disabled" : "") + ">" + presets.map(function (p) {
        return '<option value="' + NM.esc(p.name) + '"' + (p.name === chosen ? " selected" : "") + ">" + NM.esc(p.label) + "</option>";
      }).join("") + "</select></label><div id=\"channel-fields\"></div>" +
      '<p class="due-over" id="channel-form-err" role="alert"></p>' +
      '<div class="dialog-actions"><button type="button" class="btn quiet" data-auto-cancel>Cancel</button><button type="submit" class="btn primary">' + (c ? "Save" : "Add channel") + "</button></div></form>");
    channelFields(c, chosen);
    dlg.querySelector("[name=" + (c ? "name" : "preset") + "]").focus();
  }

  function channelFields(c, presetName) {
    var p = data.channels.presets.filter(function (x) { return x.name === presetName; })[0];
    var host = document.getElementById("channel-fields");
    var names = c ? c.secrets : p.secrets;
    var headers = c ? c.headers : p.headers;
    var custom = presetName === "generic";
    host.innerHTML = '<label class="s-fae00db"><span>Name</span><input class="field" name="name" required maxlength="80" value="' + NM.esc(c ? c.name : p.label) + '"></label>' +
      (p.hint ? '<p class="meta">' + NM.esc(p.hint) + "</p>" : "") +
      '<div id="channel-secrets" data-kept="' + NM.esc((c ? c.secrets : []).join(",")) + '"></div>' +
      '<details' + (custom ? " open" : "") + '><summary class="meta">Request (address, headers, body)</summary>' +
      '<label class="s-fae00db"><span>Address</span><input class="field mono" name="url" required value="' + NM.esc(c ? c.url : p.url) + '"></label>' +
      '<label class="s-fae00db"><span>Headers, one per line</span><textarea class="field mono" name="headers" rows="2" placeholder="Title: {{ event.label }}">' + NM.esc(Object.keys(headers).map(function (k) { return k + ": " + headers[k]; }).join("\n")) + "</textarea></label>" +
      '<label class="s-fae00db"><span>Body</span><textarea class="field mono" name="body" rows="4">' + NM.esc(c ? c.body : p.body) + "</textarea></label>" +
      '<p class="meta">Write <span class="mono">{{ secrets.name }}</span> anywhere here for a value kept encrypted; a box for it appears above.</p>' +
      (custom ? '<label class="hstack"><input type="checkbox" name="sign"' + (c && c.sign ? " checked" : "") + "> Sign each send (HMAC-SHA256), as webhooks do</label>" : "") +
      (data.channels.allow_private ? "" : '<p class="meta">Addresses on this computer or its network are refused unless NotesMCP runs with <span class="mono">NOTESMCP_WEBHOOKS_ALLOW_PRIVATE=1</span>.</p>') +
      "</details>";
    secretInputs(names);
  }

  /* One password box per secret the request names (and per secret the channel keeps); typed values survive a
     redraw. The server refuses a template that names a secret with no value, so the boxes follow the templates. */
  var SECRET_USE = /secrets\.([a-z][a-z0-9_]{0,39})|secrets\[['"]([a-z][a-z0-9_]{0,39})['"]\]/g;
  function secretInputs(fromPreset) {
    var form = document.getElementById("channel-form"), host = document.getElementById("channel-secrets");
    if (!form || !host) return;
    var kept = host.getAttribute("data-kept").split(",").filter(Boolean), names = [], typed = {};
    var text = [form.elements.url, form.elements.headers, form.elements.body].map(function (el) { return el ? el.value : ""; }).join("\n");
    var m;
    SECRET_USE.lastIndex = 0;
    while ((m = SECRET_USE.exec(text))) { var n = m[1] || m[2]; if (names.indexOf(n) < 0) names.push(n); }
    (fromPreset || []).concat(kept).forEach(function (n) { if (names.indexOf(n) < 0 && text.indexOf(n) >= 0) names.push(n); });
    Array.prototype.forEach.call(host.querySelectorAll("input"), function (i) { typed[i.name] = i.value; });
    if (host.getAttribute("data-names") === names.join(",")) return;
    host.setAttribute("data-names", names.join(","));
    host.innerHTML = names.map(function (n) {
      var keep = kept.indexOf(n) >= 0;
      return '<label class="s-fae00db"><span>' + NM.esc(n.replace(/_/g, " ")) + '</span><input class="field" name="secret:' + NM.esc(n) + '" type="password" autocomplete="off"' +
        (keep ? ' placeholder="kept; type to replace"' : " required") + "></label>";
    }).join("");
    // Typed values go back through the property, never an attribute: a secret must not sit in the markup.
    Array.prototype.forEach.call(host.querySelectorAll("input"), function (i) { i.value = typed[i.name] || ""; });
  }

  function submitChannel(form) {
    var err = document.getElementById("channel-form-err"), save = form.querySelector("[type=submit]"), id = form.getAttribute("data-id");
    var el = form.elements, secrets = {}, headers = {};
    Array.prototype.forEach.call(form.querySelectorAll('[name^="secret:"]'), function (i) { if (i.value) secrets[i.name.slice(7)] = i.value; });
    el.headers.value.split("\n").forEach(function (line) { var at = line.indexOf(":"); if (at > 0) headers[line.slice(0, at).trim()] = line.slice(at + 1).trim(); });
    var body = { name: el.name.value.trim(), preset: id ? channel(id).preset : el.preset.value, url: el.url.value.trim(), headers: headers, body: el.body.value, sign: el.sign ? el.sign.checked : (id ? channel(id).sign : false), secrets: secrets };
    // The generation the editor opened with, not one a refresh brought in since: a channel changed meanwhile is refused.
    if (id) body.generation = parseInt(form.getAttribute("data-generation"), 10);
    save.disabled = true; err.textContent = "";
    var dlg = dialog(), owner = dlg.nmOwner;
    (id ? A().saveChannel(id, body) : A().addChannel(body)).then(function (r) {
      closeIfOwned(dlg, owner);
      if (dlg.nmOwner === owner) dlg.innerHTML = ""; // the typed secrets leave the page with the form
      if (r.signing_secret) signingShown = { name: r.channel.name, secret: r.signing_secret };
      return reload().then(function () { NM.toast((id ? "Channel saved: " : "Channel added: ") + r.channel.name); }).catch(NM.showError);
    }).catch(function (e) {
      if (dlg.nmOwner !== owner) { NM.showError(e); return; }
      save.disabled = false; err.textContent = e.message;
    });
  }

  function confirmDelete(kind, item) {
    var dlg = dialog();
    var what = kind === "auto" ? (item.agent ? "Its runs are deleted too; the conversations stay with " + item.agent.name + "." : "Its history is deleted too.") : "Its secrets and the " + item.automations + (item.automations === 1 ? " automation that sends through it are" : " automations that send through it are") + " deleted too.";
    show(dlg, '<h2 class="h2 u-dialog-title" id="automation-dialog-h">Delete ' + NM.esc(item.name) + "?</h2>" +
      '<p class="meta u-my-8-12">' + NM.esc(what) + " This cannot be undone.</p>" +
      '<div class="dialog-actions"><button type="button" class="btn quiet" data-auto-cancel>Cancel</button><button type="button" class="btn danger" data-delete-go="' + kind + '" data-id="' + NM.esc(item.id) + '">Delete</button></div>');
  }

  function actOnAutomation(card, btn) {
    var a = automation(card.getAttribute("data-auto"));
    if (!a) return;
    if (btn.matches("[data-auto-more]")) { NM.rowMenu(btn, "Automation actions", [["auto-edit", "Edit"], a.agent ? ["auto-runs", "Runs"] : ["auto-log", logs[a.id] ? "Hide history" : "History"], ["auto-delete", "Delete…"]]); return; }
    if (btn.matches("[data-auto-edit]")) { openAutomation(a); return; }
    if (btn.matches("[data-auto-runs]")) { location.href = "/agents?automation=" + encodeURIComponent(a.id); return; }
    if (btn.matches("[data-auto-delete]")) { confirmDelete("auto", a); return; }
    if (btn.matches("[data-auto-log]")) {
      if (logs[a.id]) { delete logs[a.id]; showLog(a.id); return; }
      A().runs(a.id).then(function (r) { logs[a.id] = r.items; showLog(a.id); }).catch(NM.showError);
      return;
    }
    if (btn.matches("[data-auto-toggle]")) {
      if (!a.enabled) { reviewToTurnOn(a); return; }
      btn.disabled = true;
      A().setEnabled(a.id, false).then(function (r) {
        return reload().then(function () {
          // Undo turns back on what was on: the version just turned off, not one changed since.
          NM.toast("Turned off: " + r.name, function () { return A().setEnabled(a.id, true, r.updated_at).then(reload); });
        });
      }).catch(function (e) { btn.disabled = false; NM.showError(e); });
    }
  }

  /* Turning one on shows everything it will do first and sends the version shown, so a draft an
     agent changed meanwhile (even while the list refreshed) is refused, never turned on unread. */
  function reviewToTurnOn(a) {
    var dlg = dialog(), seen = a.updated_at;
    show(dlg, '<h2 class="h2 u-dialog-title" id="automation-dialog-h">Turn on ' + NM.esc(a.name) + "?</h2>" +
      '<p class="meta">' + NM.esc(summary(a)) + "</p>" +
      (a.updated_by.indexOf("agent:") === 0 ? '<p class="meta">Written by ' + NM.esc(a.updated_by.slice(6)) + ".</p>" : "") +
      '<pre class="auto-msg">' + NM.esc(a.message) + "</pre>" +
      (a.agent && a.agent.start === "auto" && a.agent.permission_mode === "full" ? '<p class="then-note then-warn"><b>' + NM.esc(a.agent.name) + " can change anything on this computer</b> and starts without asking you. Text in an item, such as a GitHub issue, could mislead it.</p>" : "") +
      '<p class="meta u-my-8-12">' + (a.agent ? "It starts" : "It sends") + ' with what happens from now on, never what happened before.</p>' +
      '<div class="dialog-actions"><button type="button" class="btn quiet" data-auto-cancel>Cancel</button><button type="button" class="btn primary" data-turn-on="' + NM.esc(a.id) + '" data-seen="' + NM.esc(seen) + '">Turn on</button></div>');
    dlg.querySelector("[data-turn-on]").focus();
  }

  function actOnChannel(card, btn) {
    var c = channel(card.getAttribute("data-chan"));
    if (!c) return;
    if (btn.matches("[data-chan-more]")) { NM.rowMenu(btn, "Channel actions", [["chan-edit", "Edit"], ["chan-toggle", c.enabled ? "Turn off" : "Turn on"], ["chan-delete", "Delete…"]]); return; }
    if (btn.matches("[data-chan-edit]")) { openChannel(c); return; }
    if (btn.matches("[data-chan-delete]")) { confirmDelete("chan", c); return; }
    btn.disabled = true;
    if (btn.matches("[data-chan-test]")) {
      card.querySelector(".wh-note").textContent = "Sending…";
      A().testChannel(c.id).then(function (r) {
        notes[c.id] = r.ok ? "Test sent: HTTP " + r.status_code + " in " + r.duration_ms + " ms." : "Test failed: " + r.failure;
        card.querySelector(".wh-note").textContent = notes[c.id];
        btn.disabled = false;
      }).catch(function (e) { btn.disabled = false; NM.showError(e); });
      return;
    }
    if (btn.matches("[data-chan-toggle]")) {
      A().setChannelEnabled(c.id, !c.enabled).then(function (r) {
        return reload().then(function () { NM.toast((r.enabled ? "Turned on: " : "Turned off: ") + r.name); });
      }).catch(function (e) { btn.disabled = false; NM.showError(e); });
    }
  }

  document.addEventListener("input", function (e) {
    if (e.target.matches("#channel-form [name=url], #channel-form [name=headers], #channel-form [name=body]")) secretInputs(null);
  });
  document.addEventListener("change", function (e) {
    if (e.target.matches("#automation-form [name=events]")) rules.setEvents(NM.ruleBuilder.pickedEvents(e.target.form));
    // The path, not closest(): the rule builder may have redrawn the control that changed.
    var form = e.composedPath().filter(function (n) { return n.id === "automation-form"; })[0];
    if (form) {
      fieldList();
      if (e.target.name === "agent") { readThen(form); document.getElementById("then-note").innerHTML = noteHtml(); }
      if (e.target.name !== "name" && e.target.name !== "message") lookBack(form);
    }
    if (e.target.matches("#channel-form [name=preset]")) channelFields(null, e.target.value);
  });
  document.addEventListener("click", function (e) {
    var dlg = dialog();
    if (!dlg || !pane) return;
    if (e.target.closest("[data-auto-cancel]") || e.target === dlg) { dlg.close(); return; }
    var field = e.target.closest("[data-auto-field]");
    if (field) {
      var box = document.querySelector("#automation-form [name=message]"), insert = "{{ " + field.getAttribute("data-auto-field") + " }}";
      var at = box.selectionStart == null ? box.value.length : box.selectionStart;
      box.value = box.value.slice(0, at) + insert + box.value.slice(box.selectionEnd == null ? at : box.selectionEnd);
      box.focus(); box.selectionStart = box.selectionEnd = at + insert.length;
      return;
    }
    var pick = e.target.closest("[data-then]");
    if (pick) { pickThen(document.getElementById("automation-form"), pick); return; }
    // Add and Remove in the rule builder change the rules without a change event.
    if (e.target.closest("#auto-rules button")) lookBack(document.getElementById("automation-form"));
    var tryBtn = e.target.closest("[data-auto-try]");
    if (tryBtn) { preview(document.getElementById("automation-form"), tryBtn); return; }
    var on = e.target.closest("[data-turn-on]");
    if (on) {
      var who = dlg.nmOwner, onId = on.getAttribute("data-turn-on");
      on.disabled = true;
      A().setEnabled(onId, true, on.getAttribute("data-seen")).then(function (r) {
        closeIfOwned(dlg, who);
        return reload().then(function () { NM.toast("Turned on: " + r.name, function () { return A().setEnabled(onId, false).then(reload); }); });
      }).catch(function (err) { on.disabled = false; closeIfOwned(dlg, who); NM.showError(err); return reload(); });
      return;
    }
    var go = e.target.closest("[data-delete-go]");
    if (go) {
      var owner = dlg.nmOwner, kind = go.getAttribute("data-delete-go"), id = go.getAttribute("data-id");
      var item = kind === "auto" ? automation(id) : channel(id);
      go.disabled = true;
      (kind === "auto" ? A().remove(id) : A().removeChannel(id)).then(function () {
        closeIfOwned(dlg, owner); delete logs[id]; delete notes[id];
        return reload().then(function () { NM.toast("Deleted: " + item.name); });
      }).catch(function (err) { go.disabled = false; closeIfOwned(dlg, owner); NM.showError(err); });
      return;
    }
    if (e.target.closest("[data-auto-add]")) { openAutomation(null); return; }
    if (e.target.closest("[data-chan-add]")) { openChannel(null); return; }
    if (e.target.closest("[data-auto-copy]")) { NM.copyText(signingShown.secret, "Secret copied"); return; }
    var btn = e.target.closest("[data-auto-toggle], [data-auto-more], [data-auto-edit], [data-auto-runs], [data-auto-log], [data-auto-delete]");
    var card = btn && btn.closest("[data-auto]");
    if (card) { actOnAutomation(card, btn); return; }
    btn = e.target.closest("[data-chan-test], [data-chan-more], [data-chan-edit], [data-chan-toggle], [data-chan-delete]");
    card = btn && btn.closest("[data-chan]");
    if (card) actOnChannel(card, btn);
  });
  document.addEventListener("submit", function (e) {
    if (e.target.id === "automation-form") { e.preventDefault(); submitAutomation(e.target); return; }
    if (e.target.id === "channel-form") { e.preventDefault(); submitChannel(e.target); return; }
    if (e.target.id === "auto-describe") {
      e.preventDefault();
      var f = e.target, note = document.getElementById("auto-describe-note"), send = f.querySelector("[type=submit]");
      send.disabled = true; note.textContent = "Asking…";
      A().describe(f.elements.agent.value, f.elements.text.value).then(function (r) {
        send.disabled = false; f.elements.text.value = "";
        note.innerHTML = NM.esc(r.agent_name) + ' is drafting it. <a class="link" href="/agents?chat=' + encodeURIComponent(r.chat_id) + '">Open the conversation</a>; the draft shows up here.';
      }).catch(function (err) { send.disabled = false; note.textContent = ""; NM.showError(err); });
    }
  });

  NM.automationsTab = {
    load: load,
    paint: paint,
    leave: function () { signingShown = null; logs = {}; notes = {}; }
  };
})();
