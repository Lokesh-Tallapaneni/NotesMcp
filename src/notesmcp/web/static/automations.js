/* Settings › Automations: when something happens, send a message anywhere (Telegram, Slack, ntfy, your own URL).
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
      return { catalog: r[0], automations: r[1].items, channels: r[2], allProjects: r[3].items, projects: r[3].items.filter(function (p) { return !p.archived; }), agents: r[4].items || [] };
    });
  }

  /* The projects the picker offers: the active ones, and the saved one even when it was archived,
     so an unrelated edit never drops the automation's project. */
  function pickable(saved) {
    var found = data.projects.some(function (p) { return p.id === saved; });
    var archived = saved && !found && data.allProjects.filter(function (p) { return p.id === saved; })[0];
    return archived ? data.projects.concat([archived]) : data.projects;
  }

  /* What an automation does, in one line: its events, what it is narrowed to, and where it goes. */
  function summary(a) {
    var c = a.conditions || {}, bits = [];
    if (c.projects) bits.push("in " + c.projects.length + (c.projects.length === 1 ? " project" : " projects"));
    if (c.tags_any) bits.push("tagged " + c.tags_any.join(" or "));
    if (c.tags_all) bits.push("tagged " + c.tags_all.join(" and "));
    if (c.who) bits.push("by " + c.who.join(" or "));
    if (c.assignee) bits.push({ me: "assigned to me", set: "assigned", none: "unassigned" }[c.assignee]);
    if (c.kind) bits.push(c.kind + "s only");
    if (c.expression) bits.push("when " + c.expression);
    return a.events.map(label).join(", ") + (bits.length ? " · " + bits.join(", ") : "") + " → " + (a.channel_name || "a removed channel");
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
      '<div class="wh-head"><b>' + NM.esc(a.name) + '</b><span class="meta">' + NM.status(state[0]) + NM.esc(state[1]) + "</span></div>" +
      '<p class="meta">' + NM.esc(summary(a)) + "</p></div>" +
      '<div class="set-ctl"><button type="button" class="btn" data-auto-toggle>' + (a.enabled ? "Turn off" : "Turn on") + "</button>" +
      '<button type="button" class="btn quiet row-more" data-auto-more aria-haspopup="menu" aria-label="Actions for ' + NM.esc(a.name) + '">' + NM.MORE_ICON + "</button>" +
      '<span hidden><button type="button" data-auto-edit>Edit</button><button type="button" data-auto-log aria-expanded="' + !!logs[a.id] + '">History</button><button type="button" data-auto-delete>Delete</button></span></div></div>' +
      logHtml(a.id) + "</article>";
  }

  function channelCard(c) {
    var state = !c.enabled ? ["placeholder", c.disabled_reason ? "Off after 10 failed sends: " + c.disabled_reason : "Off"]
      : c.consecutive_failures ? ["waiting", "On · last " + c.consecutive_failures + " sends failed"]
      : ["done", c.last_delivered_at ? "On · last sent " + NM.ago(c.last_delivered_at) : "On · nothing sent yet"];
    var preset = data.channels.presets.filter(function (p) { return p.name === c.preset; })[0];
    return '<article class="panel set-card wh-card" data-key="c-' + NM.esc(c.id) + '" data-chan="' + NM.esc(c.id) + '" data-menu-row><div class="set-row"><div>' +
      '<div class="wh-head"><b>' + NM.esc(c.name) + '</b><span class="meta">' + NM.status(state[0]) + NM.esc(state[1]) + "</span></div>" +
      '<p class="meta">' + NM.esc((preset ? preset.label : c.preset) + " · used by " + c.automations + (c.automations === 1 ? " automation" : " automations")) + "</p>" +
      '<p class="meta wh-note" role="status">' + NM.esc(notes[c.id] || "") + "</p></div>" +
      '<div class="set-ctl"><button type="button" class="btn" data-chan-test>Send test</button>' +
      '<button type="button" class="btn quiet row-more" data-chan-more aria-haspopup="menu" aria-label="Actions for ' + NM.esc(c.name) + '">' + NM.MORE_ICON + "</button>" +
      '<span hidden><button type="button" data-chan-edit>Edit</button><button type="button" data-chan-toggle>' + (c.enabled ? "Turn off" : "Turn on") + '</button><button type="button" data-chan-delete>Delete</button></span></div></div></article>';
  }

  function describeHtml() {
    if (!data.channels.items.length) return "";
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
    var chans = d.channels.items;
    var html = '<div class="set-top"><div><h2 class="h2 set-title" tabindex="-1">Automations</h2><p class="meta">When something happens, send a message anywhere.</p></div>' +
      (chans.length ? '<button type="button" class="btn primary" data-auto-add>New automation</button>' : "") + "</div>";
    if (signingShown) {
      html += '<div class="panel s-ec21eec"><b>Signing secret for ' + NM.esc(signingShown.name) + '</b><p class="muted">Copy it now; it is shown once. Each send carries <span class="mono">X-NotesMCP-Signature: sha256=</span> and the HMAC-SHA256 of the body.</p>' +
        '<div class="hstack wrap"><input class="field mono s-0466783" readonly value="' + NM.esc(signingShown.secret) + '" aria-label="Signing secret"><button type="button" class="btn" data-auto-copy>Copy</button></div></div>';
    }
    if (!chans.length) {
      // First a destination: nothing can be sent anywhere without one.
      html += '<div class="empty"><b class="empty-title">Start with where messages go</b><p class="meta">Add Telegram, Slack, Discord, ntfy or your own address.</p><button type="button" class="btn primary" data-chan-add>Add a channel</button></div>';
    } else {
      html += describeHtml();
      html += d.automations.map(automationCard).join(""); // none yet: the hint above and New automation say enough
      html += '<div class="set-top"><div><h3 class="h2">Channels</h3><p class="meta">Where messages go. Secrets are kept encrypted and never shown again.</p></div><button type="button" class="btn" data-chan-add>Add channel</button></div>';
      html += chans.map(channelCard).join("");
    }
    NM.reconcile(pane, html);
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

  /* The automation editor: When (events), If (conditions), Then (channel and message), with a field reference and
     Preview / Backtest that render real events here without sending anything. */
  function openAutomation(a) {
    var dlg = dialog(), c = (a && a.conditions) || {}, chosen = a ? a.events : ["item.completed"];
    var shown = { projects: (c.projects || []).length <= 1, tags_any: 1, who: (c.who || []).indexOf("system") < 0, kind: 1, assignee: 1, expression: 1 };
    var kept = Object.keys(c).filter(function (k) { return !shown[k]; });
    var groups = {};
    data.catalog.triggers.forEach(function (t) { (groups[t.group] = groups[t.group] || []).push(t); });
    var events = Object.keys(groups).map(function (g) {
      return '<div class="auto-group"><span class="meta">' + NM.esc(g) + "</span>" + groups[g].map(function (t) {
        return '<label class="hstack" title="' + NM.esc(t.description) + '"><input type="checkbox" name="events" value="' + NM.esc(t.name) + '"' + (chosen.indexOf(t.name) >= 0 ? " checked" : "") + "> " + NM.esc(t.label) + "</label>";
      }).join("") + "</div>";
    }).join("");
    var who = ["person", "agent", "source"].map(function (k) {
      return '<label class="hstack"><input type="checkbox" name="who" value="' + k + '"' + ((c.who || []).indexOf(k) >= 0 ? " checked" : "") + "> " + { person: "You", agent: "An agent", source: "A sync" }[k] + "</label>";
    }).join("");
    var option = function (v, text, on) { return '<option value="' + v + '"' + (on ? " selected" : "") + ">" + text + "</option>"; };
    show(dlg, '<form id="automation-form"' + (a ? ' data-id="' + NM.esc(a.id) + '"' : "") + '><h2 class="h2 u-dialog-title" id="automation-dialog-h">' + (a ? "Edit automation" : "New automation") + "</h2>" +
      '<label class="s-fae00db"><span>Name</span><input class="field" name="name" required maxlength="80" value="' + NM.esc(a ? a.name : "") + '" placeholder="Tell me when tasks are done"></label>' +
      '<fieldset><legend class="s-22f4c29">When</legend>' + events + "</fieldset>" +
      '<fieldset><legend class="s-22f4c29">Only if</legend>' +
      '<label class="s-fae00db"><span>Project</span><select class="field" name="project"><option value="">Any project</option>' + NM.projectOptions(pickable((c.projects || [])[0]), (c.projects || [])[0] || "") + "</select></label>" +
      '<label class="s-fae00db"><span>Tagged with any of</span><input class="field" name="tags" value="' + NM.esc((c.tags_any || []).join(", ")) + '" placeholder="urgent, money"></label>' +
      '<div class="hstack wrap"><span class="meta">Done by</span>' + who + "</div>" +
      '<div class="hstack wrap"><select class="field" name="kind" aria-label="Kind">' + option("", "Tasks and notes", !c.kind) + option("task", "Tasks only", c.kind === "task") + option("note", "Notes only", c.kind === "note") + "</select>" +
      '<select class="field" name="assignee" aria-label="Assignee">' + option("", "Anyone", !c.assignee) + option("me", "Assigned to me", c.assignee === "me") + option("set", "Assigned", c.assignee === "set") + option("none", "Unassigned", c.assignee === "none") + "</select></div>" +
      '<label class="s-fae00db"><span>And this is true (optional)</span><input class="field mono" name="expression" value="' + NM.esc(c.expression || "") + '" placeholder="item.priority == &quot;high&quot;"></label>' +
      // Conditions an agent set that this form has no control for stay as they are.
      (kept.length ? '<p class="meta">Also kept as set: ' + NM.esc(kept.map(function (k) { return k.replace(/_/g, " "); }).join(", ")) + ".</p>" : "") + "</fieldset>" +
      '<fieldset><legend class="s-22f4c29">Then send</legend>' +
      '<label class="s-fae00db"><span>Through</span><select class="field" name="channel">' + data.channels.items.map(function (ch) { return option(NM.esc(ch.id), NM.esc(ch.name), a && a.channel_id === ch.id); }).join("") + "</select></label>" +
      '<label class="s-fae00db"><span>Message</span><textarea class="field mono" name="message" rows="4" required>' + NM.esc(a ? a.message : "✅ {{ who.name }} completed {{ item.title }}{% if item.project %} in {{ item.project }}{% endif %}\n{{ item.url }}") + "</textarea></label>" +
      '<details><summary class="meta">Fields you can use</summary><div class="auto-fields" id="auto-fields"></div></details>' +
      '<label class="s-fae00db"><span>At most per minute</span><input class="field" name="per_minute" type="number" min="1" max="120" value="' + (a ? a.per_minute : 20) + '"><span class="meta">More than that in a minute is folded into one message.</span></label></fieldset>' +
      '<div class="auto-try" id="auto-try" role="status"></div><p class="due-over" id="automation-form-err" role="alert"></p>' +
      '<div class="dialog-actions"><button type="button" class="btn quiet" data-auto-cancel>Cancel</button><button type="button" class="btn" data-auto-try="preview">Preview</button><button type="button" class="btn" data-auto-try="backtest">Last 7 days</button>' +
      '<button type="submit" class="btn primary">' + (a ? "Save" : "Save, off") + "</button></div></form>");
    fieldList();
    dlg.querySelector("[name=name]").focus();
  }

  /* The fields the chosen events offer; clicking one puts {{ path }} where the cursor is in the message. */
  function fieldList() {
    var form = document.getElementById("automation-form"), host = document.getElementById("auto-fields");
    if (!form || !host) return;
    var picked = Array.prototype.map.call(form.querySelectorAll("[name=events]:checked"), function (i) { return i.value; });
    var seen = {}, rows = [];
    picked.forEach(function (e) { (trigger(e) || { fields: [] }).fields.forEach(function (f) { if (!seen[f.path]) { seen[f.path] = 1; rows.push(f); } }); });
    host.innerHTML = rows.map(function (f) {
      return '<button type="button" class="chip mono" data-auto-field="' + NM.esc(f.path) + '" title="' + NM.esc(f.description + " · e.g. " + f.example) + '">' + NM.esc(f.path) + "</button>";
    }).join(" ") + '<p class="meta">Templates are Jinja: <span class="mono">{% if item.due %}…{% endif %}</span>, filters such as <span class="mono">| date("%d %b")</span>, <span class="mono">| truncate(200)</span>.</p>';
  }

  function formBody(form) {
    var el = form.elements, id = form.getAttribute("data-id"), before = id ? automation(id).conditions : {};
    // Start from what is saved: a condition the form does not show (several projects, tags_all,
    // changed_fields, sources, "system") is kept, never dropped by a save.
    var conditions = Object.assign({}, before);
    ["tags_any", "who", "kind", "assignee", "expression"].forEach(function (k) { delete conditions[k]; });
    if ((before.projects || []).length <= 1) delete conditions.projects;
    if ((before.who || []).indexOf("system") >= 0) conditions.who = ["system"];
    var tags = el.tags.value.split(",").map(function (t) { return t.trim(); }).filter(Boolean);
    var who = Array.prototype.map.call(form.querySelectorAll("[name=who]:checked"), function (i) { return i.value; });
    if (el.project.value && !conditions.projects) conditions.projects = [el.project.value];
    if (tags.length) conditions.tags_any = tags;
    if (who.length) conditions.who = (conditions.who || []).concat(who);
    if (el.kind.value) conditions.kind = el.kind.value;
    if (el.assignee.value) conditions.assignee = el.assignee.value;
    if (el.expression.value.trim()) conditions.expression = el.expression.value.trim();
    return {
      name: el.name.value.trim(),
      events: Array.prototype.map.call(form.querySelectorAll("[name=events]:checked"), function (i) { return i.value; }),
      conditions: conditions,
      message: el.message.value,
      channel_id: el.channel.value,
      per_minute: parseInt(el.per_minute.value, 10) || 20,
    };
  }

  function renderedHtml(r) {
    if (r.error) return '<p class="due-over">' + NM.esc(r.error) + "</p>";
    return '<pre class="auto-msg">' + NM.esc(r.message) + "</pre>";
  }

  function tryIt(form, mode, btn) {
    var out = document.getElementById("auto-try"), body = formBody(form);
    if (!body.events.length) { out.textContent = "Pick at least one event."; return; }
    btn.disabled = true; out.textContent = mode === "preview" ? "Rendering…" : "Looking at the last 7 days…";
    // try takes the rule only; the name and the minute limit do not change what it renders.
    var rule = { mode: mode, days: 7, events: body.events, conditions: body.conditions, message: body.message, channel_id: body.channel_id };
    A().tryIt(rule).then(function (r) {
      btn.disabled = false;
      if (mode === "preview") {
        out.innerHTML = '<p class="meta">' + (r.real_event ? "Your newest matching event:" : "No matching event this week; a sample:") + "</p>" + renderedHtml(r.preview);
        out.scrollIntoView({ block: "nearest" });
        return;
      }
      var days = Object.keys(r.per_day).length;
      out.innerHTML = '<p class="meta"><b>' + r.matched + (r.matched === 1 ? " message" : " messages") + "</b> in the last 7 days" + (r.matched ? " (on " + days + (days === 1 ? " day" : " days") + ")" : "") +
        (r.capped ? ", from the newest " + r.changes_read + " changes" : "") + ". Nothing was sent; items are shown as they are now.</p>" + r.samples.slice(0, 5).map(renderedHtml).join("");
      // The result sits under the form: bring it into view, or the button seems to do nothing.
      out.scrollIntoView({ block: "nearest" });
    }).catch(function (e) { btn.disabled = false; out.innerHTML = '<p class="due-over">' + NM.esc(e.message) + "</p>"; });
  }

  function submitAutomation(form) {
    var err = document.getElementById("automation-form-err"), save = form.querySelector("[type=submit]"), id = form.getAttribute("data-id");
    var body = formBody(form);
    if (!body.events.length) { err.textContent = "Pick at least one event."; return; }
    if (id) { body.automation_id = id; body.enabled = automation(id).enabled; }
    save.disabled = true; err.textContent = "";
    var dlg = dialog(), owner = dlg.nmOwner;
    A().save(body).then(function (r) {
      closeIfOwned(dlg, owner);
      return reload().then(function () { NM.toast((id ? "Saved: " : "Saved, off: ") + r.name); }).catch(NM.showError);
    }).catch(function (e) {
      if (dlg.nmOwner !== owner) { NM.showError(e); return; }
      save.disabled = false; err.textContent = e.message;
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
    var what = kind === "auto" ? "Its history is deleted too." : "Its secrets and the " + item.automations + (item.automations === 1 ? " automation that sends through it are" : " automations that send through it are") + " deleted too.";
    show(dlg, '<h2 class="h2 u-dialog-title" id="automation-dialog-h">Delete ' + NM.esc(item.name) + "?</h2>" +
      '<p class="meta u-my-8-12">' + NM.esc(what) + " This cannot be undone.</p>" +
      '<div class="dialog-actions"><button type="button" class="btn quiet" data-auto-cancel>Cancel</button><button type="button" class="btn danger" data-delete-go="' + kind + '" data-id="' + NM.esc(item.id) + '">Delete</button></div>');
  }

  function actOnAutomation(card, btn) {
    var a = automation(card.getAttribute("data-auto"));
    if (!a) return;
    if (btn.matches("[data-auto-more]")) { NM.rowMenu(btn, "Automation actions", [["auto-edit", "Edit"], ["auto-log", logs[a.id] ? "Hide history" : "History"], ["auto-delete", "Delete…"]]); return; }
    if (btn.matches("[data-auto-edit]")) { openAutomation(a); return; }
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
      '<p class="meta u-my-8-12">It sends what happens from now on, never what happened before.</p>' +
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
    if (e.target.matches("#automation-form [name=events]")) fieldList();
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
    var tryBtn = e.target.closest("[data-auto-try]");
    if (tryBtn) { tryIt(document.getElementById("automation-form"), tryBtn.getAttribute("data-auto-try"), tryBtn); return; }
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
    var btn = e.target.closest("[data-auto-toggle], [data-auto-more], [data-auto-edit], [data-auto-log], [data-auto-delete]");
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
