/* Settings › Webhooks: where this server sends its changes, signed, with a call log per webhook.
   settings.js owns the tab strip; this file draws the pane and handles its buttons and dialogs. */
(function () {
  "use strict";
  var NM = window.NM;
  var STATUS_WORDS = { sent: "Delivered", pending: "Will retry", failed: "Gave up" };
  var data = null, pane = null, reload = null;
  var secretShown = null; // { id, secret }: shown once, after a create or a new secret
  var notes = {}; // webhook id -> the last test's sentence, kept across a repaint
  var logs = {}; // webhook id -> its call log rows while open
  var rules = null; // the open form's rule builder

  function dialog() { return document.getElementById("webhook-dialog"); }
  // The one dialog shows a form or a question; each showing gets an owner, and an answer that arrives after
  // another one opened leaves that one alone.
  function show(dlg, html) { dlg.innerHTML = html; dlg.nmOwner = {}; dlg.showModal(); return dlg.nmOwner; }
  function closeIfOwned(dlg, owner) { if (dlg.nmOwner === owner) dlg.close(); }
  // A new secret replaces the old at once, so a second request while one runs could leave the page showing a
  // secret the server no longer uses: one at a time per webhook.
  var rotating = {};
  function projectPaths() {
    return NM.projectTree(data.projects).reduce(function (m, e) { m[e.project.id] = e.path; return m; }, {});
  }
  function label(event) {
    var t = data.catalog.triggers.filter(function (x) { return x.name === event; })[0];
    return t ? t.label : event;
  }
  function eventsText(events) {
    if (events.length === data.events.length) return "Every event";
    return events.map(label).join(", ");
  }
  function statusText(w) {
    if (!w.enabled) return w.disabled_reason ? "Off after 10 failed deliveries: " + w.disabled_reason : "Off";
    if (w.consecutive_failures) return "On · last " + w.consecutive_failures + (w.consecutive_failures === 1 ? " try failed" : " tries failed");
    return w.last_delivered_at ? "On · last delivered " + NM.ago(w.last_delivered_at) : "On · nothing sent yet";
  }

  function load() {
    return Promise.all([NM.server.settings.webhooks(), NM.server.projects.all(), NM.server.automations.catalog()]).then(function (r) {
      return Object.assign({}, r[0], { projects: r[1].items.filter(function (p) { return !p.archived; }), allProjects: r[1].items, catalog: r[2] });
    });
  }

  function logHtml(id) {
    var rows = logs[id];
    if (!rows) return "";
    if (!rows.length) return '<p class="meta wh-log">Nothing sent yet.</p>';
    return '<div class="u-scroll-x wh-log"><table class="grid stack-grid"><thead><tr><th>When</th><th>Event</th><th>Result</th><th>Took</th><th>Answer</th></tr></thead><tbody>' + rows.map(function (a) {
      var result = STATUS_WORDS[a.status] + (a.status_code ? " · HTTP " + a.status_code : "") + (a.attempts > 1 ? " · " + a.attempts + " tries" : "");
      var when = a.at ? NM.ago(a.at) : "queued";
      return "<tr><td>" + NM.esc(when) + "</td><td>" + NM.esc(label(a.event)) + "</td><td>" + NM.esc(result) + "</td><td>" + (a.duration_ms != null ? a.duration_ms + " ms" : "") +
        '</td><td class="mono wh-excerpt" title="' + NM.esc(a.response_excerpt || "") + '">' + NM.esc((a.response_excerpt || "").slice(0, 80)) + "</td></tr>";
    }).join("") + "</tbody></table></div>";
  }

  function rowHtml(w, paths) {
    var when = NM.ruleBuilder.summary(w.conditions, { catalog: data.catalog, projects: data.allProjects });
    var project = w.project_id ? paths[w.project_id] || "a removed project" : "Every project";
    var held = w.held_changes ? '<p class="meta">Holding ' + w.held_changes.toLocaleString() + " change-log rows for this webhook until it is on again or deleted.</p>" : "";
    return '<article class="panel set-card wh-card" data-key="' + NM.esc(w.id) + '" data-wh="' + NM.esc(w.id) + '" data-menu-row><div class="set-row"><div>' +
      '<div class="wh-head"><b class="wh-host">' + NM.esc(w.host) + '</b><span class="meta">' + NM.status(!w.enabled ? "placeholder" : w.consecutive_failures ? "waiting" : "done") + NM.esc(statusText(w)) + "</span></div>" +
      '<p class="meta mono wh-url">' + NM.esc(w.url) + "</p>" +
      '<p class="meta">' + NM.esc(eventsText(w.events)) + " · " + NM.esc(project) + (when ? " · if " + NM.esc(when) : "") + "</p>" + held + '<p class="meta wh-note" role="status">' + NM.esc(notes[w.id] || "") + "</p></div>" +
      // Send test is the one you press while setting up; the rest are rarer and sit in the ⋯ menu, which presses these.
      '<div class="set-ctl"><button type="button" class="btn" data-wh-test>Send test</button>' +
      '<button type="button" class="btn quiet row-more" data-wh-more aria-haspopup="menu" aria-label="Actions for ' + NM.esc(w.host) + '">' + NM.MORE_ICON + "</button>" +
      '<span hidden><button type="button" data-wh-log aria-expanded="' + !!logs[w.id] + '">Call log</button><button type="button" data-wh-edit>Edit</button><button type="button" data-wh-toggle>' + (w.enabled ? "Turn off" : "Turn on") + "</button>" +
      '<button type="button" data-wh-secret>New secret</button><button type="button" data-wh-delete>Delete</button></span></div></div>' + logHtml(w.id) + "</article>";
  }

  function paint(target, d, refresh) {
    pane = target; data = d; reload = refresh;
    var off = d.items.filter(function (w) { return !w.enabled && w.disabled_reason; }).length;
    var paths = projectPaths();
    // The same head as every Settings section, with its add button.
    var html = '<div class="set-top"><div><h2 class="h2 set-title" tabindex="-1">Webhooks</h2><p class="meta">Send each change to another site.</p></div>' +
      (d.items.length < 20 ? '<button type="button" class="btn primary" data-wh-add>New webhook</button>' : "") + "</div>";
    if (off) html += '<p class="status-chip" id="webhooks-off" role="status"><span>' + (off === 1 ? "1 webhook is off" : off + " webhooks are off") + " after failed deliveries</span></p>";
    if (secretShown) {
      html += '<div class="panel s-ec21eec"><b>Signing secret</b><p class="muted">Copy it now; it is shown once. Each delivery carries <span class="mono">X-NotesMCP-Signature: sha256=</span> and the HMAC-SHA256 of the body with this secret.</p>' +
        '<div class="hstack wrap"><input class="field mono s-0466783" readonly value="' + NM.esc(secretShown.secret) + '" aria-label="Signing secret"><button type="button" class="btn" data-wh-copy>Copy</button></div></div>';
    }
    html += d.items.length ? d.items.map(function (w) { return rowHtml(w, paths); }).join("") : '<div class="empty">No webhooks yet</div>';
    html += '<details id="wh-how"><summary>How deliveries work</summary><p class="meta wh-lede">Each change is posted as signed JSON and retried for about an hour. A receiver may get the same delivery twice; <span class="mono">X-NotesMCP-Delivery</span> tells them apart.</p></details>';
    // Cards are matched by id: a refresh leaves an unchanged card (and its open call log) alone, an added one fades in.
    NM.reconcile(pane, html);
  }

  // Opening or closing a call log changes only that card's log; the rest of the pane stays as it is.
  function showLog(id) {
    var card = pane.querySelector('[data-wh="' + CSS.escape(id) + '"]');
    if (!card) return;
    var toggle = card.querySelector("[data-wh-log]"), old = card.querySelector(".wh-log");
    toggle.disabled = false;
    toggle.setAttribute("aria-expanded", String(!!logs[id]));
    if (old) old.remove();
    if (!logs[id]) return;
    card.insertAdjacentHTML("beforeend", logHtml(id));
    NM.fillIn(card.querySelector(".wh-log"));
  }

  function byId(id) { return data.items.filter(function (w) { return w.id === id; })[0]; }

  function openForm(w) {
    var dlg = dialog(), chosen = w ? w.events : data.events;
    var hint = data.allow_private ? "" : '<span class="meta">Addresses on this computer or its network are refused unless NotesMCP runs with <span class="mono">NOTESMCP_WEBHOOKS_ALLOW_PRIVATE=1</span>.</span>';
    show(dlg, '<form id="webhook-form"' + (w ? ' data-id="' + NM.esc(w.id) + '"' : "") + '><h2 class="h2 u-dialog-title" id="webhook-dialog-h">' + (w ? "Edit webhook" : "New webhook") + "</h2>" +
      '<label class="s-fae00db"><span>Address</span><input class="field" name="url" type="url" required autocomplete="off" placeholder="https://hooks.example.com/notesmcp" value="' + NM.esc(w ? w.url : "") + '">' + hint + "</label>" +
      '<fieldset><legend class="s-22f4c29">When</legend>' + NM.ruleBuilder.eventBoxes(data.catalog.triggers, chosen, data.events) + "</fieldset>" +
      '<fieldset><legend class="s-22f4c29">Only if</legend>' +
      '<label class="s-fae00db"><span>Project</span><select class="field" name="project"><option value="">Every project</option>' + NM.projectOptions(data.projects, w ? w.project_id : "") + '</select><span class="meta">Sub-projects are included. A deleted item reaches only webhooks for every project.</span></label><div class="rule-builder" id="webhook-rules"></div></fieldset>' +
      '<p class="due-over" id="webhook-form-err" role="alert"></p>' +
      '<div class="dialog-actions"><button type="button" class="btn quiet" data-wh-cancel>Cancel</button><button type="submit" class="btn primary">' + (w ? "Save" : "Add webhook") + "</button></div></form>");
    rules = NM.ruleBuilder.mount(document.getElementById("webhook-rules"), { catalog: data.catalog, projects: data.allProjects, conditions: w ? w.conditions : {}, events: chosen });
    dlg.querySelector("[name=url]").focus();
  }

  // A new secret breaks the receiver until it is given the new one, so it asks first and says so.
  function confirmSecret(w) {
    var dlg = dialog();
    show(dlg, '<h2 class="h2 u-dialog-title" id="webhook-dialog-h">Make a new signing secret for ' + NM.esc(w.host) + "?</h2>" +
      '<p class="meta u-my-8-12">The current secret stops working at once: ' + NM.esc(w.host) + " rejects every delivery until you paste the new secret into it. The new one is shown once.</p>" +
      '<div class="dialog-actions"><button type="button" class="btn quiet" data-wh-cancel>Cancel</button><button type="button" class="btn danger" data-wh-secret-go data-id="' + NM.esc(w.id) + '"' + (rotating[w.id] ? " disabled" : "") + ">" + (rotating[w.id] ? "Making a new secret…" : "Make a new secret") + "</button></div>");
    dlg.querySelector("[data-wh-cancel]").focus();
  }

  function confirmDelete(w) {
    var dlg = dialog();
    show(dlg, '<h2 class="h2 u-dialog-title" id="webhook-dialog-h">Delete the webhook to ' + NM.esc(w.host) + "?</h2>" +
      '<p class="meta u-my-8-12">Nothing more is sent to <span class="mono">' + NM.esc(w.url) + "</span>. Its call log and signing secret are deleted too. This cannot be undone.</p>" +
      '<div class="dialog-actions"><button type="button" class="btn quiet" data-wh-cancel>Cancel</button><button type="button" class="btn danger" data-wh-delete-go data-id="' + NM.esc(w.id) + '">Delete webhook</button></div>');
  }

  // The cards show the change before the toast names it, as revoking a key does.
  function reloadThenToast(message, undo) {
    return reload().then(function () { NM.toast(message, undo); });
  }

  function submit(form) {
    var err = document.getElementById("webhook-form-err"), save = form.querySelector("[type=submit]");
    var events = NM.ruleBuilder.pickedEvents(form);
    if (!events.length) { err.textContent = "Pick at least one event."; return; }
    if (!rules.complete()) return;
    var project = form.elements.project.value, id = form.getAttribute("data-id");
    var body = { url: form.elements.url.value.trim(), events: events, conditions: rules.value() };
    if (id) { if (project) body.project_id = project; else body.all_projects = true; } else if (project) body.project_id = project;
    save.disabled = true; err.textContent = "";
    var dlg = dialog(), owner = dlg.nmOwner;
    var call = id ? NM.server.settings.updateWebhook(id, body) : NM.server.settings.addWebhook(body);
    call.then(function (r) {
      closeIfOwned(dlg, owner);
      if (!id) secretShown = { id: r.webhook.id, secret: r.secret };
      // Saved already: a failed refresh is reported, not written into the closed dialog.
      return reloadThenToast(id ? "Webhook saved: " + r.host : "Webhook added: " + r.webhook.host).catch(NM.showError);
    }).catch(function (e) {
      if (dlg.nmOwner !== owner) { NM.showError(e); return; }
      save.disabled = false; if (!rules.fail(e.message)) err.textContent = e.message;
    });
  }

  function act(card, btn) {
    var id = card.getAttribute("data-wh"), w = byId(id);
    if (!w) return;
    if (btn.matches("[data-wh-edit]")) { openForm(w); return; }
    if (btn.matches("[data-wh-delete]")) { confirmDelete(w); return; }
    if (btn.matches("[data-wh-secret]")) { confirmSecret(w); return; }
    if (btn.matches("[data-wh-more]")) {
      NM.rowMenu(btn, "Webhook actions", [["wh-log", logs[id] ? "Hide call log" : "Call log"], ["wh-edit", "Edit"], ["wh-toggle", w.enabled ? "Turn off" : "Turn on"], ["wh-secret", "New secret…"], ["wh-delete", "Delete…"]]);
      return;
    }
    if (btn.matches("[data-wh-log]")) {
      if (logs[id]) { delete logs[id]; showLog(id); return; }
      btn.disabled = true;
      NM.server.settings.webhookAttempts(id).then(function (r) { logs[id] = r.items; showLog(id); }).catch(function (e) { btn.disabled = false; NM.showError(e); });
      return;
    }
    btn.disabled = true;
    if (btn.matches("[data-wh-test]")) {
      card.querySelector(".wh-note").textContent = "Sending…";
      NM.server.settings.testWebhook(id).then(function (r) {
        notes[id] = r.ok ? "Test delivered: HTTP " + r.status_code + " in " + r.duration_ms + " ms." : "Test failed: " + r.failure;
        card.querySelector(".wh-note").textContent = notes[id];
        btn.disabled = false;
      }).catch(function (e) { btn.disabled = false; NM.showError(e); });
      return;
    }
    if (btn.matches("[data-wh-toggle]")) {
      NM.server.settings.updateWebhook(id, { enabled: !w.enabled }).then(function (r) {
        return reloadThenToast((r.enabled ? "Turned on: " : "Turned off: ") + r.host, function () { return NM.server.settings.updateWebhook(id, { enabled: w.enabled }).then(reload); });
      }).catch(function (e) { btn.disabled = false; NM.showError(e); });
      return;
    }
  }

  document.addEventListener("click", function (e) {
    var dlg = dialog();
    if (!dlg) return;
    if (e.target.closest("[data-wh-cancel]") || e.target === dlg) { dlg.close(); return; }
    var go = e.target.closest("[data-wh-delete-go]");
    var owner = dlg.nmOwner;
    if (go) {
      go.disabled = true;
      var w = byId(go.getAttribute("data-id"));
      NM.server.settings.deleteWebhook(w.id).then(function () {
        closeIfOwned(dlg, owner); delete logs[w.id]; delete notes[w.id];
        if (secretShown && secretShown.id === w.id) secretShown = null;
        return reloadThenToast("Webhook deleted: " + w.host);
      }).catch(function (err) { go.disabled = false; closeIfOwned(dlg, owner); NM.showError(err); });
      return;
    }
    var rotate = e.target.closest("[data-wh-secret-go]");
    if (rotate) {
      var id = rotate.getAttribute("data-id");
      if (rotating[id]) return;
      rotating[id] = true;
      rotate.disabled = true;
      NM.server.settings.rotateWebhookSecret(id).then(function (r) {
        delete rotating[id];
        closeIfOwned(dlg, owner);
        secretShown = { id: id, secret: r.secret };
        return reloadThenToast("New secret for: " + r.webhook.host);
      }).catch(function (err) { delete rotating[id]; rotate.disabled = false; closeIfOwned(dlg, owner); NM.showError(err); });
      return;
    }
    if (e.target.closest("[data-wh-add]")) { openForm(null); return; }
    if (e.target.closest("[data-wh-copy]")) { NM.copyText(secretShown.secret, "Secret copied"); return; }
    var btn = e.target.closest("[data-wh-test], [data-wh-log], [data-wh-more], [data-wh-edit], [data-wh-toggle], [data-wh-secret], [data-wh-delete]");
    var card = btn && btn.closest("[data-wh]");
    if (card) act(card, btn);
  });
  document.addEventListener("change", function (e) {
    if (e.target.matches("#webhook-form [name=events]")) rules.setEvents(NM.ruleBuilder.pickedEvents(e.target.form));
  });
  document.addEventListener("submit", function (e) {
    if (e.target.id !== "webhook-form") return;
    e.preventDefault();
    submit(e.target);
  });

  NM.webhooksTab = {
    load: load,
    paint: paint,
    /* The secret is shown until the tab is left. */
    leave: function () { secretShown = null; logs = {}; notes = {}; }
  };
})();
