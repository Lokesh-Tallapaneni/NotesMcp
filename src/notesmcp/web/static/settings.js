/* Settings: every section loads from and saves to /api/v1/settings/*; nothing reloads the page. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var pane = $("pane");
  var tab = "mcp";
  var minted = null;

  function say(msg) { $("err").textContent = ""; $("ok").textContent = msg || ""; }
  function fail(e) { $("ok").textContent = ""; $("err").textContent = e.message || String(e); }
  function field(label, html, help) { return '<label style="display:grid;gap:4px;margin-bottom:12px"><span style="font-weight:500">' + label + "</span>" + html + (help ? '<span class="meta">' + help + "</span>" : "") + "</label>"; }

  /* ---------------- mcp server ---------------- */
  var mcpMode = "http";
  var mcpData = null;
  function mcp() {
    var load = mcpData ? Promise.resolve(mcpData) : NM.api("/api/v1/settings/mcp");
    return load.then(function (d) {
      mcpData = d;
      var cards = [["full", "Full", "Everything, including sync and admin."], ["core", "Core · " + d.core_tools + " tools", "Read, search, create and edit items and notes."], ["search", "Search · 3 tools", "Agents look tools up on demand. Smallest footprint."]].map(function (c) {
        var on = d.toolset === c[0];
        // Fixed at server start, so these read as facts: no border or pressed look that invites a click.
        return '<div class="info-card"><dt><b>' + (c[0] === "full" ? "Full" : c[1]) + "</b>" + (on ? ' <span class="meta">· in use</span>' : "") + '</dt><dd class="meta" style="margin:4px 0 0">' + c[2] + "</dd></div>";
      }).join("");
      var json = JSON.stringify(mcpMode === "http" ? d.http_config : d.stdio_config, null, 2);
      pane.innerHTML = '<section class="panel" id="connect-ai" style="padding:16px;margin-bottom:20px" aria-labelledby="h-connect"><h2 class="h2" id="h-connect" style="margin-bottom:4px">Connect an AI tool</h2><p class="meta" style="margin:0 0 12px">Pick your tool. NotesMCP makes a key for it and shows the exact text to paste, with the key already in it.</p><div style="display:flex;gap:8px;flex-wrap:wrap" role="group" aria-label="AI tool">' +
        [["claude-code", "Claude Code"], ["claude-desktop", "Claude Desktop"], ["cursor", "Cursor"], ["other", "Another client"]].map(function (c) { return '<button type="button" class="btn" data-connect="' + c[0] + '">' + c[1] + "</button>"; }).join("") +
        '</div><div id="connect-out" aria-live="polite" style="margin-top:12px"></div></section>' +
        '<section class="panel" id="connect-phone" style="padding:16px;margin-bottom:20px" aria-labelledby="h-phone"><h2 class="h2" id="h-phone" style="margin-bottom:4px">Connect a phone</h2><p class="meta" style="margin:0 0 12px">Makes a key for the NotesMCP app and a QR code. In the app, open Connect and tap Scan, or point your camera at the code.</p><button type="button" class="btn" data-connect-phone>Show QR code</button><div id="phone-out" aria-live="polite" style="margin-top:12px"></div></section>' +
        '<h2 class="h2" style="margin-bottom:8px">Tools agents can see</h2><dl style="margin:0">' + cards + '</dl><p class="meta" style="margin:8px 0 20px">The tool set is fixed when the server starts. Change it with NOTESMCP_MCP_TOOLSET and restart. Each key can narrow it further on the Agents page.</p>' +
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px"><b>Add to Claude Desktop or Claude Code</b><div class="seg" role="group" aria-label="Transport"><button type="button" data-mcp-mode="http" aria-pressed="' + (mcpMode === "http") + '">HTTP</button><button type="button" data-mcp-mode="stdio" aria-pressed="' + (mcpMode === "stdio") + '">Local (stdio)</button></div></div>' +
        '<pre class="panel mono" id="mcp-json" style="padding:14px;overflow:auto;font-size:13px;line-height:20px">' + NM.esc(json) + '</pre><div style="display:flex;gap:12px;align-items:center;margin-top:8px"><button class="btn" type="button" data-mcp-copy>Copy</button><a class="link solo" href="/settings?tab=keys">Create a key</a></div>';
    }).catch(fail);
  }

  /* ---------------- sources ---------------- */
  var STATE = { env: "set by environment", saved: "saved", unset: "not set" };
  function sources() {
    return NM.api("/api/v1/settings/sources").then(function (d) {
      if (d.locked) pane.innerHTML = '<div class="panel" style="padding:16px" role="alert"><b>Your source credentials are locked.</b><p class="muted" style="margin:6px 0">NotesMCP keeps tokens encrypted with the master key, and this run has no key to unlock them. The key is read when NotesMCP starts, from the NOTESMCP_MASTER_KEY setting or the master.key file.</p><ol style="margin:6px 0 0;padding-left:20px"><li>Put the master key where NotesMCP can read it (see <a class="link" href="/settings?tab=master">Master key</a> for where it looks).</li><li>Restart NotesMCP.</li><li>Come back here to connect your sources: the forms below turn on.</li></ol></div>';
      else pane.innerHTML = "";
      pane.innerHTML += d.sources.map(function (s) {
        var editable = s.fields.length > 0;
        return '<form class="panel" data-source="' + NM.esc(s.name) + '" style="padding:16px;margin-bottom:16px"><h2 class="h2" style="margin-bottom:12px">' + NM.esc(s.title) + "</h2>" +
          (editable ? s.fields.map(function (f) {
            var type = f.kind === "secret" ? "password" : "text";
            var ph = f.state === "unset" ? "" : "leave blank to keep (" + STATE[f.state] + ")";
            return field(NM.esc(f.label) + (f.required ? " *" : ""), '<input class="field" name="' + NM.esc(f.key) + '" type="' + type + '" placeholder="' + NM.esc(ph) + '" autocomplete="off"' + (f.state === "env" ? " disabled" : "") + ">", (f.help ? NM.esc(f.help) + " · " : "") + STATE[f.state]);
          }).join("") + '<button class="btn primary" type="submit"' + (d.locked ? " disabled" : "") + ">Test and save</button>" : '<p class="muted">No credentials needed.</p>') + "</form>";
      }).join("");
    }).catch(fail);
  }

  /* ---------------- access ---------------- */
  function access() {
    return Promise.all([NM.api("/api/v1/settings/security"), NM.api("/api/v1/settings/sign-in-password")]).then(function (r) {
      var c = r[0], pw = r[1];
      var gated = c.require_master_key_for_dashboard;
      pane.innerHTML = '<form id="access-form" class="panel" style="padding:16px">' +
        '<fieldset style="border:0;padding:0;margin:0 0 16px;display:grid;gap:8px"><legend style="padding:0;margin-bottom:6px;font-weight:600">Who can open NotesMCP?</legend>' +
        '<label class="panel kind-card" style="display:flex;gap:10px;align-items:flex-start;padding:12px;cursor:pointer"><input type="radio" name="gate" value="signed-in"' + (gated ? " checked" : "") + ' style="margin-top:3px"><span><b>Only people who are signed in</b><br><span class="meta">Everything asks for your password, also on this computer.</span></span></label>' +
        '<label class="panel kind-card" style="display:flex;gap:10px;align-items:flex-start;padding:12px;cursor:pointer"><input type="radio" name="gate" value="this-computer"' + (gated ? "" : " checked") + ' style="margin-top:3px"><span><b>Anyone on this computer</b><br><span class="meta">Pages open without signing in here. Settings always ask, and other computers always need a key or a sign-in.</span></span></label></fieldset>' +
        '<details style="margin-bottom:16px"><summary style="cursor:pointer;font-weight:500">Advanced: limit by website or address</summary><div style="margin-top:12px">' +
        field("Websites allowed to use the API (one per line)", '<textarea class="field" name="origins" rows="3" style="height:auto;padding:8px 10px">' + NM.esc(c.allowed_origins.join("\n")) + "</textarea>", "Technical name: CORS origins. Leave empty to allow only pages served by NotesMCP itself.") +
        field("Only these computers (one per line)", '<textarea class="field" name="ips" rows="3" style="height:auto;padding:8px 10px">' + NM.esc(c.allowed_ips.join("\n")) + "</textarea>", "Technical name: IP addresses or CIDR ranges. Leave empty to allow every address.") +
        '<label style="display:flex;gap:8px;margin-bottom:4px"><input type="checkbox" name="proxy"' + (c.trust_proxy_headers ? " checked" : "") + "> I run NotesMCP behind a proxy on this computer</label>" +
        '<span class="meta">Technical name: trust X-Forwarded-For. Turn it on only if a proxy you control forwards the real visitor address.</span></div></details>' +
        '<button class="btn primary" type="submit">Save</button></form>' +
        '<div class="panel" style="padding:16px;margin-top:12px"><b>Signed-in browsers</b><p class="meta" style="margin:6px 0 12px">Signs out every browser signed in with the master key, this one included. Use it after losing a device. The Sign out link in the sidebar ends only this browser. API keys are not affected.</p><button type="button" class="btn danger" data-sign-out-all>Sign out everywhere</button></div>' +
        '<form id="password-form" class="panel" style="padding:16px;margin-top:12px"><b>Sign-in password</b>' +
        '<p class="meta" style="margin:6px 0 12px">' + (pw.set ? "A password is set: it is what you type to sign in, and the master key no longer signs in here." : "Not set: you sign in with the master key. Choose a password you can remember; the master key keeps encrypting your source credentials.") + " Forgot it? On the computer that runs NotesMCP, run <span class=\"mono\">notesmcp --reset-password</span>.</p>" +
        (pw.set ? field("Current password", '<input class="field" name="current" type="password" autocomplete="current-password">') : "") +
        field("New password", '<input class="field" name="new_password" type="password" autocomplete="new-password" minlength="10">', "At least 10 characters, and not the master key.") +
        field("Repeat the new password", '<input class="field" name="confirm" type="password" autocomplete="new-password">') +
        '<button class="btn primary" type="submit">' + (pw.set ? "Change password" : "Set password") + "</button></form>";
    }).catch(fail);
  }

  /* ---------------- keys ---------------- */
  function confirmRevoke(label, prefix) {
    var dlg = $("revoke-dialog");
    dlg.innerHTML = '<h2 class="h2" style="font-size:18px">Revoke ' + NM.esc(label) + "'s key?</h2>" +
      '<p class="meta" style="margin:8px 0 12px">Its next call fails straight away. Anything still using <span class="mono">' + NM.esc(prefix) + '</span> stops until it gets a new key. This cannot be undone.</p>' +
      '<label style="display:grid;gap:4px"><span>Type <b>' + NM.esc(label) + '</b> to confirm</span><input class="field" id="revoke-type" autocomplete="off"></label>' +
      '<div style="display:flex;justify-content:flex-end;gap:8px;margin-top:16px"><button type="button" class="btn quiet" data-revoke-cancel>Cancel</button><button type="button" class="btn danger" data-revoke-go data-prefix="' + NM.esc(prefix) + '" disabled>Revoke key</button></div>';
    $("revoke-type").addEventListener("input", function () { dlg.querySelector("[data-revoke-go]").disabled = this.value.trim() !== label; });
    dlg.showModal();
    $("revoke-type").focus();
  }
  var KIND_CHOICES = [
    ["agent", "An AI tool", "Claude or another agent. Its changes are applied and shown for you to Keep or Undo."],
    ["person", "An app I use myself", "Like your phone. Its changes apply directly and count as yours."]
  ];
  function keys() {
    return NM.api("/api/v1/settings/api-keys").then(function (d) {
      var html = "";
      if (minted) html += '<div class="panel" style="padding:16px;margin-bottom:16px"><b>New key for ' + NM.esc(minted.label) + '</b><p class="muted">Copy it now. It is shown once.</p><input class="field mono" readonly value="' + NM.esc(minted.token) + '" style="width:100%" aria-label="New API key"></div>';
      html += '<form id="mint-form" class="panel" style="padding:16px;margin-bottom:16px;display:flex;gap:8px;flex-wrap:wrap;align-items:end">' +
        '<label style="display:grid;gap:4px">Label<input class="field" name="label" autocomplete="off"></label>' +
        '<label style="display:grid;gap:4px">Scope<select class="field" name="scope"><option value="read">read</option><option value="write" selected>write</option><option value="admin">admin</option></select></label>' +
        '<label style="display:grid;gap:4px">Expires<select class="field" name="days"><option value="">Never</option><option value="30">In 30 days</option><option value="90">In 90 days</option><option value="365">In a year</option></select></label>' +
        '<fieldset id="mint-kind" style="border:0;padding:0;margin:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:8px;flex-basis:100%"><legend style="padding:0;margin-bottom:6px">What is it for?</legend>' +
        KIND_CHOICES.map(function (c) { return '<label class="panel kind-card" style="display:flex;gap:10px;align-items:flex-start;padding:12px;cursor:pointer"><input type="radio" name="kind" value="' + c[0] + '"' + (c[0] === "agent" ? " checked" : "") + ' style="margin-top:3px"><span><b>' + c[1] + '</b><br><span class="meta">' + c[2] + "</span></span></label>"; }).join("") +
        '</fieldset><button class="btn primary" type="submit">Create key</button></form>';
      html += d.keys.length ? '<div class="panel" style="overflow-x:auto"><table class="grid"><thead><tr><th>Key</th><th>Scope</th><th>Kind</th><th>Last used</th><th>Expires</th><th></th></tr></thead><tbody>' + d.keys.map(function (k) {
        var dead = k.revoked_at || k.expired;
        return "<tr" + (dead ? ' style="opacity:.55"' : "") + "><td>" + NM.esc(k.label) + ' <span class="mono muted">' + NM.esc(k.prefix) + "</span></td><td>" + NM.esc(k.scope) + "</td><td>" + (k.kind === "person" ? "Person app" : "AI tool") + "</td><td>" + (k.last_used_at ? NM.esc(NM.ago(k.last_used_at)) : '<span class="muted">never</span>') + "</td><td>" + (k.revoked_at ? "revoked" : k.expires_at ? '<span title="' + NM.esc(NM.day(k.expires_at)) + '">' + NM.esc(NM.until(k.expires_at)) + "</span>" : "never") + '</td><td style="text-align:right">' + (dead ? "" : '<button class="btn quiet" data-revoke="' + NM.esc(k.prefix) + '" data-label="' + NM.esc(k.label) + '">Revoke</button>') + "</td></tr>";
      }).join("") + "</tbody></table></div>" : '<div class="empty">No keys yet.</div>';
      pane.innerHTML = html;
    }).catch(fail);
  }

  /* ---------------- master key ---------------- */
  function master() {
    return NM.api("/api/v1/settings/master-key").then(function (m) {
      pane.innerHTML = '<form id="master-form" class="panel" style="padding:16px"><p class="muted">Source: <b>' + NM.esc(m.source) + "</b>" + (m.path ? ' · <span class="mono">' + NM.esc(m.path) + "</span>" : "") + "</p>" +
        field("Current master key", '<input class="field" name="current" type="password" autocomplete="off">') +
        field("New master key", '<input class="field" name="new_key" type="password" autocomplete="new-password">') +
        field("Confirm new key", '<input class="field" name="confirm" type="password" autocomplete="new-password">', "Rotating re-encrypts every saved credential and signs you out.") +
        '<button class="btn primary" type="submit">Rotate</button></form>';
    }).catch(fail);
  }

  /* ---------------- appearance ---------------- */
  function appearance() {
    var cur = document.documentElement.getAttribute("data-theme");
    pane.innerHTML = '<div class="panel" style="padding:16px"><h2 class="h2" style="margin-bottom:8px">Theme</h2><div class="seg" id="theme-seg" role="group" aria-label="Theme"><button type="button" data-theme-set="light" aria-pressed="' + (cur === "light") + '">Light</button><button type="button" data-theme-set="dark" aria-pressed="' + (cur === "dark") + '">Dark</button></div></div>' +
      '<form class="panel" id="me-form" style="padding:16px;margin-top:16px"><h2 class="h2" style="margin-bottom:4px"><label for="me-name">Your name</label></h2><p class="meta" style="margin:0 0 12px">Local tasks assigned to this name count as yours in "Assigned to me". Synced tasks follow their source.</p><div style="display:flex;gap:8px;flex-wrap:wrap"><input class="field" id="me-name" maxlength="100" autocomplete="name" style="width:min(280px,100%)"><button class="btn primary" type="submit">Save</button></div><p class="meta" id="me-note" role="status"></p></form>';
    NM.api("/api/v1/settings/me").then(function (r) { var f = document.getElementById("me-name"); if (f) f.value = r.name; }).catch(function () { /* the field stays empty */ });
    NM.ink.sync(pane, true);
  }

  var ZONE_SOURCE = { setting: "set with NOTESMCP_TIMEZONE", detected: "this computer's zone (set NOTESMCP_TIMEZONE to change it)", fallback: "UTC, because this computer's zone could not be found (set NOTESMCP_TIMEZONE)" };
  function data() {
    return Promise.all([NM.api("/api/v1/sources/sync-rules"), NM.api("/api/v1/nav/counts")]).then(function (both) {
      var r = both[0], nav = both[1];
      var keep = r.archive_retention_days ? "Archived local items are deleted for good after " + r.archive_retention_days + " days." : "Archived items are kept until you delete them.";
      pane.innerHTML = '<div class="panel" style="padding:16px"><h2 class="h2" style="margin-bottom:8px">Export</h2><p class="muted" style="margin:0 0 12px">One JSON file with your items (archived ones too), projects, tags, dependencies, links, pins, priorities, assignees, project updates and saved views. Attached files, change history and stored source payloads are not in it; for a complete copy run <span class="mono">notesmcp --backup FILE</span> on the server.</p><a class="btn primary" id="export-link" href="/api/v1/export" download>Download JSON</a></div>' +
        '<div class="panel" style="padding:16px;margin-top:16px"><h2 class="h2" style="margin-bottom:8px">Time zone</h2><p class="muted" id="zone-note" style="margin:0">Days (today, overdue, due today) follow <b>' + NM.esc(nav.timezone) + "</b>: " + NM.esc(ZONE_SOURCE[nav.timezone_source] || "") + ". Restart to apply a change.</p></div>" +
        '<div class="panel" style="padding:16px;margin-top:16px"><h2 class="h2" style="margin-bottom:8px">Retention</h2><p class="muted" style="margin:0">' + NM.esc(keep) + ' Set with <span class="mono">NOTESMCP_ARCHIVE_RETENTION_DAYS</span>; restart to apply.</p></div>';
    });
  }
  function remindersTab() {
    var R = NM.reminders, s = R.settings(), perm = R.permission();
    var state = perm === "unsupported" ? "This browser cannot show notifications." : perm === "denied" ? "Notifications are blocked for this site. Allow them in your browser's site settings, then turn this on." : s.on ? "On. You will be told while NotesMCP is open in a tab." : "Off.";
    pane.innerHTML = '<section class="panel" style="padding:16px" aria-labelledby="h-rem"><h2 class="h2" id="h-rem" style="margin-bottom:4px">Reminders</h2><p class="meta" style="margin:0 0 12px">A notification when a task with a due time is about to be due. It works while NotesMCP is open in a browser tab. Add a time when you capture, like <span class="mono">Call Sam !14:00</span> or <span class="mono">Pay rent tomorrow !9am</span>. The Android app sets reminders on the phone.</p>' +
      '<div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap"><label for="rem-lead">Tell me</label><select class="field" id="rem-lead" style="width:auto">' + R.LEADS.map(function (l) { return '<option value="' + l[0] + '"' + (s.lead === l[0] ? " selected" : "") + ">" + l[1] + "</option>"; }).join("") + "</select>" +
      (s.on ? '<button type="button" class="btn" id="rem-off">Turn off</button><button type="button" class="btn" id="rem-test">Send a test</button>' : '<button type="button" class="btn primary" id="rem-on"' + (perm === "unsupported" ? " disabled" : "") + ">Turn on reminders</button>") +
      '</div><p class="meta" id="rem-state" role="status" style="margin-top:12px">' + NM.esc(state) + "</p></section>";
    return Promise.resolve();
  }
  var VIEWS = { mcp: mcp, sources: sources, access: access, keys: keys, master: master, data: data, reminders: remindersTab, appearance: appearance };
  function show(t) {
    tab = t; say("");
    document.querySelectorAll("#tabs .tab").forEach(function (b) {
      var on = b.getAttribute("data-tab") === t;
      b.setAttribute("aria-selected", on ? "true" : "false");
      b.tabIndex = on ? 0 : -1; // roving tabindex: one Tab stop, arrow keys move between tabs
      if (on) pane.setAttribute("aria-labelledby", b.id);
    });
    pane.innerHTML = '<div class="skeleton" style="width:40%"></div>';
    return VIEWS[t]();
  }

  $("tabs").addEventListener("keydown", function (e) {
    var keys = ["ArrowRight", "ArrowLeft", "Home", "End"];
    if (keys.indexOf(e.key) < 0) return;
    var tabs = Array.prototype.slice.call(document.querySelectorAll("#tabs .tab"));
    var at = tabs.indexOf(document.activeElement);
    if (at < 0) return;
    var next = e.key === "Home" ? 0 : e.key === "End" ? tabs.length - 1 : (at + (e.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
    e.preventDefault();
    tabs[next].focus();
    show(tabs[next].getAttribute("data-tab"));
  });

  document.addEventListener("submit", function (e) {
    if (e.target.id !== "me-form") return;
    e.preventDefault();
    var note = document.getElementById("me-note");
    NM.api("/api/v1/settings/me", { method: "PUT", body: { name: document.getElementById("me-name").value } }).then(function (r) {
      document.getElementById("me-name").value = r.name;
      NM.savedNote(note, r.name ? "Saved" : "Cleared");
    }).catch(function (err) { note.textContent = err.message; });
  });
  document.addEventListener("change", function (e) {
    if (e.target.id !== "rem-lead") return;
    NM.reminders.save({ on: NM.reminders.settings().on, lead: Number(e.target.value) });
    say("Saved.");
  });
  document.addEventListener("click", function (e) {
    var rem = e.target.closest("#rem-on, #rem-off, #rem-test");
    if (rem) {
      if (rem.id === "rem-off") { NM.reminders.disable(); remindersTab(); return; }
      if (rem.id === "rem-test") { new window.Notification("NotesMCP reminders are on", { body: "You will see this when a task is about to be due." }); return; }
      NM.reminders.enable(Number($("rem-lead").value)).then(function () { remindersTab(); });
      return;
    }
    var t = e.target.closest("[data-tab]");
    if (t) { show(t.getAttribute("data-tab")); return; }
    var cn = e.target.closest("[data-connect]");
    if (cn) {
      cn.disabled = true;
      NM.api("/api/v1/settings/connect-ai", { body: { client: cn.getAttribute("data-connect") } }).then(function (r) {
        $("connect-out").innerHTML = '<p style="margin:0 0 8px"><b>' + NM.esc(r.title) + "</b>: " + NM.esc(r.where) + '</p><pre class="panel mono" id="connect-text" style="padding:14px;overflow:auto;font-size:13px;line-height:20px;white-space:pre-wrap;word-break:break-all">' + NM.esc(r.text) + '</pre><div style="display:flex;gap:12px;align-items:center;margin-top:8px"><button type="button" class="btn" data-connect-copy>Copy</button><span class="meta">' + NM.esc(r.note) + "</span></div>";
      }).catch(fail).then(function () { cn.disabled = false; });
      return;
    }
    var ph = e.target.closest("[data-connect-phone]");
    if (ph) {
      ph.disabled = true;
      NM.api("/api/v1/settings/connect-phone", { body: {} }).then(function (r) {
        if (!r.reachable) { $("phone-out").innerHTML = '<p class="due-over" role="alert">' + NM.esc(r.note) + "</p>"; return; }
        var warn = r.reachable ? "" : '<p class="due-over" role="alert">This address (' + NM.esc(r.address) + ") only works on this computer. Open Settings from an address your phone can reach, such as this computer's network or Tailscale address, and try again.</p>";
        var others = r.other_addresses.length ? '<p class="meta">Other addresses of this computer: ' + r.other_addresses.map(function (a) { return '<span class="mono">' + NM.esc(a) + "</span>"; }).join(", ") + "</p>" : "";
        $("phone-out").innerHTML = warn + '<div style="display:flex;gap:20px;align-items:center;flex-wrap:wrap"><div id="phone-qr" style="background:#fff;padding:8px;border-radius:var(--r-panel);line-height:0">' + r.qr_svg + '</div><div><p style="margin:0 0 6px">The phone will connect to <span class="mono">' + NM.esc(r.address) + "</span>.</p>" + others + '<p class="meta">' + NM.esc(r.note) + '</p><button type="button" class="btn" data-phone-copy data-link="' + NM.esc(r.link) + '">Copy link</button></div></div>';
      }).catch(fail).then(function () { ph.disabled = false; });
      return;
    }
    var pc = e.target.closest("[data-phone-copy]");
    if (pc) { NM.copyText(pc.getAttribute("data-link"), "Link copied"); return; }
    if (e.target.closest("[data-connect-copy]")) { NM.copyText($("connect-text").textContent, "Copied"); return; }
    var r = e.target.closest("[data-revoke]");
    if (r) { confirmRevoke(r.getAttribute("data-label"), r.getAttribute("data-revoke")); return; }
    var dlg = $("revoke-dialog");
    if (e.target.closest("[data-revoke-cancel]") || e.target === dlg) { dlg.close(); return; }
    if (e.target.closest("[data-revoke-go]")) {
      var go = e.target.closest("[data-revoke-go]");
      go.disabled = true;
      NM.api("/api/v1/settings/api-keys/" + go.getAttribute("data-prefix") + "/revoke", { body: {} }).then(function () { dlg.close(); say("Key revoked."); return keys(); }).catch(function (err) { go.disabled = false; dlg.close(); fail(err); });
      return;
    }
    if (e.target.closest("[data-sign-out-all]")) {
      NM.api("/api/v1/settings/sessions/revoke", { body: {} }).then(function () { location.href = "/settings/login?next=/settings"; }).catch(fail);
      return;
    }
    var mm = e.target.closest("[data-mcp-mode]");
    if (mm) { mcpMode = mm.getAttribute("data-mcp-mode"); mcp(); return; }
    if (e.target.closest("[data-mcp-copy]")) {
      var txt = $("mcp-json").textContent;
      (navigator.clipboard ? navigator.clipboard.writeText(txt) : Promise.reject(new Error("Clipboard is not available here"))).then(function () { say("Copied."); }).catch(fail);
      return;
    }
    var th = e.target.closest("[data-theme-set]");
    if (th) { document.documentElement.setAttribute("data-theme", th.getAttribute("data-theme-set")); try { localStorage.setItem("nm-theme", th.getAttribute("data-theme-set")); } catch (x) {} appearance(); }
  });

  document.addEventListener("submit", function (e) {
    var f = e.target;
    e.preventDefault();
    say("");
    if (f.hasAttribute("data-source")) {
      var values = {};
      Array.prototype.forEach.call(f.elements, function (el) { if (el.name && el.value) values[el.name] = el.value; });
      var name = f.getAttribute("data-source");
      NM.api("/api/v1/settings/sources/" + name, { body: { values: values } }).then(function (r) { say(name + " connected (" + r.latency_ms + " ms). Source rebuilt."); NM.refreshNav(); return sources(); }).catch(fail);
    } else if (f.id === "access-form") {
      var lines = function (v) { return v.split("\n").map(function (x) { return x.trim(); }).filter(Boolean); };
      NM.api("/api/v1/settings/security", { method: "PUT", body: { allowed_origins: lines(f.elements.origins.value), allowed_ips: lines(f.elements.ips.value), require_master_key_for_dashboard: f.elements.gate.value === "signed-in", trust_proxy_headers: f.elements.proxy.checked } }).then(function () { say("Saved."); }).catch(fail);
    } else if (f.id === "mint-form") {
      var days = f.elements.days.value ? parseInt(f.elements.days.value, 10) : null;
      NM.api("/api/v1/settings/api-keys", { body: { label: f.elements.label.value, scope: f.elements.scope.value, kind: f.elements.kind.value, expires_days: days } }).then(function (m) { minted = m; return keys(); }).then(function () { minted = null; }).catch(fail);
    } else if (f.id === "password-form") {
      var current = f.elements.current ? f.elements.current.value : "";
      NM.api("/api/v1/settings/sign-in-password", { body: { current: current, new_password: f.elements.new_password.value, confirm: f.elements.confirm.value } })
        .then(function () { location.href = "/settings/login?next=/settings"; }).catch(fail);
    } else if (f.id === "master-form") {
      NM.api("/api/v1/settings/master-key", { body: { current: f.elements.current.value, new_key: f.elements.new_key.value, confirm: f.elements.confirm.value } }).then(function () { location.href = "/settings/login?next=/settings"; }).catch(fail);
    }
  });

  /* Live: keys and sources refresh on a timer and when something changes, unless you are typing. */
  function busy() {
    if (document.querySelector("dialog[open]")) return true;
    var a = document.activeElement;
    if (a && pane.contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)) return true;
    return Array.prototype.some.call(pane.querySelectorAll("input:not([type=checkbox]):not([type=radio]), textarea"), function (el) { return el.value; });
  }
  var refresh = NM.live(function () { if ((tab === "keys" || tab === "sources") && !busy()) VIEWS[tab]().catch(fail); }, 30000);
  document.addEventListener("nm:changed", refresh);

  var wanted = new URLSearchParams(location.search).get("tab");
  show(VIEWS[wanted] ? wanted : "mcp");
})();
