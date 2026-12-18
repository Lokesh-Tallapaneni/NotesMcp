/* Settings: every section loads from and saves to the settings routes; nothing reloads the page. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var pane = $("pane");
  var tab = "profile";
  var minted = null;

  function clearMessages() { $("err").textContent = ""; $("ok").textContent = ""; }
  var fail = NM.showError;
  function field(label, html, help) { return '<label class="s-110d163"><span class="u-weight-500">' + label + "</span>" + html + (help ? '<span class="meta">' + help + "</span>" : "") + "</label>"; }

  /* ---------------- mcp server ---------------- */
  var mcpMode = "http";
  var mcpData = null;
  function fetchMcp() {
    var load = mcpData ? Promise.resolve(mcpData) : NM.server.settings.mcp();
    return load;
  }
  function paintMcp(d) {
    mcpData = d;
    var cards = [["full", "Full", "Everything, including sync and admin."], ["core", "Core · " + d.core_tools + " tools", "Read, search, create and edit items and notes."], ["search", "Search · 3 tools", "Agents look tools up on demand. Smallest footprint."]].map(function (c) {
      var on = d.toolset === c[0];
      // Fixed at server start, so these read as facts: no border or pressed look that invites a click.
      return '<div class="info-card"><dt><b>' + (c[0] === "full" ? "Full" : c[1]) + "</b>" + (on ? ' <span class="meta">· in use</span>' : "") + '</dt><dd class="meta s-63e775f">' + c[2] + "</dd></div>";
    }).join("");
    var json = JSON.stringify(mcpMode === "http" ? d.http_config : d.stdio_config, null, 2);
    pane.innerHTML = '<section class="panel s-beb77d9" id="connect-ai" aria-labelledby="h-connect"><h2 class="h2 s-c81ce4b" id="h-connect">Connect an AI tool</h2><p class="meta u-mb-12">Pick your tool. NotesMCP makes a key for it and shows the exact text to paste, with the key already in it. A tool keeps its key: pressing its button again makes no new one. Its changes wait in Review for you to Keep or Undo.</p><label class="hstack u-mb-8"><input type="checkbox" id="connect-direct"> Apply its changes directly</label><div class="hstack wrap" role="group" aria-label="AI tool">' +
      [["claude-code", "Claude Code"], ["claude-desktop", "Claude Desktop"], ["cursor", "Cursor"], ["other", "Another client"]].map(function (c) { return '<button type="button" class="btn" data-connect="' + c[0] + '">' + c[1] + "</button>"; }).join("") +
      '</div><div id="connect-out" aria-live="polite" class="u-mt-12"></div></section>' +
      '<section class="panel s-beb77d9" id="connect-phone" aria-labelledby="h-phone"><h2 class="h2 s-c81ce4b" id="h-phone">Connect a phone</h2><p class="meta u-mb-12">Makes a key for the NotesMCP app and a QR code. In the app, open Connect and tap Scan, or point your camera at the code.</p><label class="hstack u-mb-12"><input type="checkbox" id="phone-admin"> Let this phone run agents <span class="meta">(the app then always asks for your screen lock or an app PIN)</span></label><button type="button" class="btn" data-connect-phone>Show QR code</button><div id="phone-out" aria-live="polite" class="u-mt-12"></div></section>' +
      '<h2 class="h2 u-mb-8">Tools agents can see</h2><dl class="s-1169661">' + cards + '</dl><p class="meta s-f2f42d5">The tool set is fixed when the server starts. Change it with <span class="mono">NOTESMCP_MCP_TOOLSET</span> and restart. Each agent key can be limited to some projects and actions when you create it.</p>' +
      '<div class="s-5c9f90e"><b>Add to Claude Desktop or Claude Code</b><div class="seg" role="group" aria-label="Transport"><button type="button" data-mcp-mode="http" aria-pressed="' + (mcpMode === "http") + '">HTTP</button><button type="button" data-mcp-mode="stdio" aria-pressed="' + (mcpMode === "stdio") + '">Local (stdio)</button></div></div>' +
      '<pre class="panel mono s-6b7278c" id="mcp-json">' + NM.esc(json) + '</pre><div class="s-71abb05"><button class="btn" type="button" data-mcp-copy>Copy</button><a class="link solo" href="/settings?tab=keys">Create a key</a></div>';
  }

  /* ---------------- sources ---------------- */
  var STATE = { env: "set by environment", saved: "saved" };
  // One source's form is open at a time; the name survives the 30-second refresh. A link may name it
  // (?source=, from Edit sign-in or Reconnect), and its first field then takes focus once.
  var openSource = new URLSearchParams(location.search).get("source"), focusSource = openSource;
  // The source list says how many items each holds, which Disconnect names before it asks.
  function fetchSources() {
    return Promise.all([NM.server.settings.sources(), NM.server.sources.list()]).then(function (r) {
      var held = {};
      r[1].sources.forEach(function (s) { held[s.name] = s.items_total; });
      r[0].held = held;
      return r[0];
    });
  }
  function sourceState(s) {
    var needed = s.fields.filter(function (f) { return f.required; });
    if (!needed.length) needed = s.fields;
    if (needed.every(function (f) { return f.state === "env"; })) return { label: "Set by environment", shape: "done" };
    if (needed.every(function (f) { return f.state !== "unset"; })) return { label: "Saved", shape: "done" };
    return { label: "Needs setup", shape: "placeholder" };
  }
  function paintSources(d) {
    if (d.locked) pane.innerHTML = '<div class="panel u-pad-16" role="alert"><b>Your source credentials are locked.</b><p class="muted s-c1fafc2">NotesMCP keeps tokens encrypted with the master key, and this run has no key to unlock them. The key is read when NotesMCP starts, from the <span class="mono">NOTESMCP_MASTER_KEY</span> setting or the <span class="mono">master.key</span> file.</p><ol class="s-51c2cdc"><li>Put the master key where NotesMCP can read it (see <a class="link" href="/settings?tab=master">Master key</a> for where it looks).</li><li>Restart NotesMCP.</li><li>Come back here to connect your sources: the forms below turn on.</li></ol></div>';
    else pane.innerHTML = "";
    // A source with nothing to fill in (Local notes) is not drawn.
    var cards = d.sources.filter(function (s) { return s.fields.length > 0; });
    if (!cards.length) { pane.innerHTML += '<div class="empty">No source needs a sign-in. <a class="link" href="/settings/connect">Connect a source</a></div>'; return; }
    pane.innerHTML += cards.map(function (s) {
      var st = sourceState(s), open = openSource === s.name;
      return '<details class="panel src-cred" name="src-cred" data-source-card="' + NM.esc(s.name) + '"' + (open ? " open" : "") + '><summary><h2 class="h2">' + NM.esc(s.title) + '</h2><span class="meta src-cred-state">' + NM.status(st.shape) + NM.esc(st.label) + '</span><span class="btn src-cred-act" aria-hidden="true">' + (open ? "Close" : "Edit") + "</span></summary>" +
        '<form data-source="' + NM.esc(s.name) + '">' + s.fields.map(function (f) {
          var type = f.kind === "secret" ? "password" : "text";
          var ph = f.state === "unset" ? "" : "leave blank to keep (" + STATE[f.state] + ")";
          // An optional value saved here can be removed; it goes on the next save.
          var remove = !f.required && f.state === "saved" ? ' <button type="button" class="btn quiet" data-clear="' + NM.esc(f.key) + '" aria-pressed="false">Remove</button>' : "";
          // An empty box already says "not set", so only a saved or environment value is named.
          var help = [f.help ? NM.esc(f.help) : "", STATE[f.state] || ""].filter(Boolean).join(" · ");
          return field(NM.esc(f.label) + (f.required ? " *" : ""), '<input class="field" name="' + NM.esc(f.key) + '" type="' + type + '" placeholder="' + NM.esc(ph) + '" autocomplete="off"' + (f.state === "env" ? " disabled" : "") + ">" + remove, help);
        }).join("") + '<div class="hstack wrap"><button class="btn primary" type="submit"' + (d.locked ? " disabled" : "") + ">Test and save</button>" +
          // A saved sign-in can be forgotten here too; one set in the environment can only be removed there.
          (st.label === "Saved" && !d.locked ? '<button type="button" class="btn danger" data-disconnect-ask="' + NM.esc(s.name) + '" data-items="' + ((d.held || {})[s.name] || 0) + '">Disconnect…</button>' : "") +
          "</div></form></details>";
    }).join("");
    var named = focusSource && pane.querySelector('details[data-source-card="' + CSS.escape(focusSource) + '"][open]');
    if (named) {
      focusSource = null;
      named.scrollIntoView({ block: "nearest" });
      var first = named.querySelector("input:not([disabled])");
      if (first) first.focus();
    }
  }
  document.addEventListener("toggle", function (e) {
    var card = e.target.closest && e.target.closest("details[data-source-card]");
    if (!card || card !== e.target) return;
    card.querySelector(".src-cred-act").textContent = card.open ? "Close" : "Edit";
    if (card.open) openSource = card.getAttribute("data-source-card");
    else if (openSource === card.getAttribute("data-source-card")) openSource = null;
  }, true);

  /* ---------------- profile ---------------- */
  // Who you are here: the name "Assigned to me" counts, and the password you sign in with.
  function fetchProfile() {
    return Promise.all([NM.server.settings.me(), NM.server.settings.signInPassword(), NM.server.settings.signInCodes()]);
  }
  function paintProfile(r) {
    var pw = r[1];
    pane.innerHTML =
      '<form class="panel u-pad-16" id="me-form"><h2 class="h2 s-c81ce4b"><label for="me-name">Your name</label></h2><p class="meta u-mb-12">Local tasks assigned to this name count as yours in "Assigned to me". Synced tasks follow their source.</p><div class="hstack wrap"><input class="field s-f3407a8" id="me-name" maxlength="100" autocomplete="name"><button class="btn primary" type="submit">Save</button></div><p class="meta" id="me-note" role="status"></p></form>' +
      '<form id="password-form" class="panel s-fa21ad4"><h2 class="h2">Sign-in password</h2>' +
      '<p class="meta s-c8ccf97">' + (pw.set ? "A password is set: it is what you type to sign in, and the master key no longer signs in here." : "Not set: you sign in with the master key. Choose a password you can remember; the master key keeps encrypting your source credentials.") + " Forgot it? On the computer that runs NotesMCP, run <span class=\"mono\">notesmcp --reset-password</span>.</p>" +
      (pw.set ? field("Current password", '<input class="field" name="current" type="password" autocomplete="current-password">') : "") +
      field("New password", '<input class="field" name="new_password" type="password" autocomplete="new-password" minlength="10">', "At least 10 characters, and not the master key.") +
      field("Repeat the new password", '<input class="field" name="confirm" type="password" autocomplete="new-password">') +
      '<p class="meta" id="password-relogin">Saving signs out every browser, this one included, and every phone that signed in with the password. Sign in again with the new password.</p>' +
      '<button class="btn primary" type="submit">' + (pw.set ? "Change password" : "Set password") + " and sign in again</button></form>" +
      '<form id="codes-form" class="panel s-fa21ad4" aria-labelledby="h-codes"></form>';
    $("me-name").value = r[0].name;
    paintCodes($("codes-form"), r[2]);
  }
  // Sign-in codes: after the password, a code from an authenticator app (or a recovery code).
  var CODE_INPUT = '<input class="field mono s-f3407a8" name="code" autocomplete="one-time-code" autocapitalize="none" spellcheck="false" maxlength="20" required>';
  function paintCodes(f, st) {
    f.setAttribute("data-step", st.on ? "off" : "start");
    f.innerHTML = '<h2 class="h2" id="h-codes">Sign-in codes</h2>' + (st.on
      ? '<p class="meta s-c8ccf97">On: after the password, signing in asks for the code your authenticator app shows. ' + st.recovery_left + (st.recovery_left === 1 ? " recovery code" : " recovery codes") + " left.</p>" +
        field("Code from your app, or a recovery code", CODE_INPUT, "Turning codes off needs one, so someone at an open browser cannot.") +
        '<button class="btn danger" type="submit">Turn off sign-in codes</button>'
      : '<p class="meta s-c8ccf97">Off. Turn them on and signing in, on the web and on a phone, also asks for a six-digit code from an authenticator app (Google Authenticator, Microsoft Authenticator, 1Password and others), so a password alone is not enough.</p>' +
        '<button class="btn" type="submit">Set up sign-in codes</button>');
  }
  function paintCodesSetup(f, s) {
    f.setAttribute("data-step", "confirm");
    f.innerHTML = '<h2 class="h2" id="h-codes">Sign-in codes</h2>' +
      '<p class="meta s-c8ccf97">In your authenticator app, add an account and scan this code.</p>' +
      '<div class="u-mb-12">' + s.qr_svg + "</div>" +
      '<p class="meta s-c8ccf97">Cannot scan? Type this key instead: <span class="mono" translate="no">' + NM.esc(s.secret.replace(/(.{4})/g, "$1 ").trim()) + "</span></p>" +
      field("The six-digit code the app shows now", CODE_INPUT) +
      '<button class="btn primary" type="submit">Turn on sign-in codes</button>';
    f.elements.code.focus();
  }
  function paintRecovery(f, codes) {
    f.setAttribute("data-step", "done");
    f.innerHTML = '<h2 class="h2" id="h-codes">Sign-in codes are on</h2>' +
      '<p class="meta s-c8ccf97"><b>Save these recovery codes now; they are not shown again.</b> Each one signs in once instead of an app code, if you lose your phone.</p>' +
      '<ul class="mono u-mb-12" translate="no">' + codes.map(function (c) { return "<li>" + NM.esc(c) + "</li>"; }).join("") + "</ul>" +
      '<div class="hstack wrap"><button class="btn" type="button" data-copy-codes>Copy codes</button><button class="btn primary" type="submit">I saved them</button></div>';
    f.querySelector("[data-copy-codes]").addEventListener("click", function () { NM.copyText(codes.join("\n"), "Copied " + codes.length + " recovery codes"); });
  }
  function codesStep(f, fail) {
    var step = f.getAttribute("data-step");
    var code = f.elements.code ? f.elements.code.value : "";
    var codes = NM.server.settings;
    if (step === "start") codes.setupSignInCodes().then(function (s) { paintCodesSetup(f, s); }).catch(fail);
    else if (step === "confirm") codes.confirmSignInCodes(code).then(function (r) { paintRecovery(f, r.recovery_codes); }).catch(fail);
    else if (step === "off") codes.signInCodesOff(code).then(function (st) { NM.toast("Turned off: sign-in codes"); paintCodes(f, st); }).catch(fail);
    else codes.signInCodes().then(function (st) { NM.toast("Turned on: sign-in codes"); paintCodes(f, st); }).catch(fail);
  }

  /* ---------------- network and sign-in ---------------- */
  // Where NotesMCP can be reached from; the panel loads and saves itself.
  function paintNetwork() {
    pane.innerHTML = '<div id="reach-panel"></div>';
    NM.reach.mount($("reach-panel"), { first: false }).catch(fail);
  }
  function fetchAccess() {
    return NM.server.settings.security();
  }
  // Who can open NotesMCP, and signing browsers out.
  function paintSignIn(c) {
    var gated = c.require_master_key_for_dashboard;
    pane.innerHTML = '<form id="access-form" class="panel u-pad-16">' +
      '<fieldset class="s-5c9d879"><legend class="s-80affcc"><h2 class="h2">Who can open NotesMCP?</h2></legend>' +
      '<label class="panel kind-card"><input type="radio" name="gate" value="signed-in"' + (gated ? " checked" : "") + ' class="s-c00d391"><span><b>Only people who are signed in</b><br><span class="meta">Every page asks for your password, also on this computer. Programs on this computer can still use the API and MCP without a key; other computers always need a key.</span></span></label>' +
      '<label class="panel kind-card"><input type="radio" name="gate" value="this-computer"' + (gated ? "" : " checked") + ' class="s-c00d391"><span><b>Anyone on this computer</b><br><span class="meta">Pages open without signing in here. Settings always ask, and other computers always need a key or a sign-in.</span></span></label></fieldset>' +
      '<details class="s-87c136d"><summary class="s-ec5cc49">Advanced: limit by website or address</summary><div class="u-mt-12">' +
      field("Websites allowed to use the API (one per line)", '<textarea class="field s-1b6873a" name="origins" rows="3">' + NM.esc(c.allowed_origins.join("\n")) + "</textarea>", "Technical name: CORS origins. Leave empty to allow only pages served by NotesMCP itself.") +
      field("Only these computers (one per line)", '<textarea class="field s-1b6873a" name="ips" rows="3">' + NM.esc(c.allowed_ips.join("\n")) + "</textarea>", "Technical name: IP addresses or CIDR ranges. Leave empty to allow every address.") +
      '<label class="s-f74eb22"><input type="checkbox" name="proxy"' + (c.trust_proxy_headers ? " checked" : "") + "> I run NotesMCP behind a proxy on this computer</label>" +
      '<span class="meta">Technical name: trust X-Forwarded-For. Turn it on only if a proxy you control forwards the real visitor address.</span></div></details>' +
      '<button class="btn primary" type="submit">Save</button></form>' +
      '<div class="panel s-fa21ad4"><h2 class="h2">Signed-in browsers</h2><p class="meta s-c8ccf97">Signs out every browser signed in with the master key or the password, this one included, and every phone that signed in with the password. Use it after losing a device. The Sign out link in the sidebar ends only this browser. Other API keys keep working.</p><button type="button" class="btn danger" data-sign-out-all>Sign out everywhere</button></div>';
  }

  /* ---------------- keys ---------------- */
  function confirmRevoke(label, prefix) {
    var dlg = $("revoke-dialog");
    dlg.innerHTML = '<h2 class="h2 u-text-18">Revoke ' + NM.esc(label) + "'s key?</h2>" +
      '<p class="meta u-my-8-12">Its next call fails straight away. Anything still using <span class="mono">' + NM.esc(prefix) + '</span> stops until it gets a new key. This cannot be undone.</p>' +
      '<label class="s-fae00db"><span>Type <b>' + NM.esc(label) + '</b> to confirm</span><input class="field" id="revoke-type" autocomplete="off"></label>' +
      '<div class="s-b82508e"><button type="button" class="btn quiet" data-revoke-cancel>Cancel</button><button type="button" class="btn danger" data-revoke-go data-prefix="' + NM.esc(prefix) + '" data-label="' + NM.esc(label) + '" disabled>Revoke key</button></div>';
    $("revoke-type").addEventListener("input", function () { dlg.querySelector("[data-revoke-go]").disabled = this.value.trim() !== label; });
    dlg.showModal();
    $("revoke-type").focus();
  }
  // Ending every signed-in browser also ends this one, so it asks first (the same dialog as Revoke).
  function confirmSignOutAll() {
    var dlg = $("revoke-dialog");
    dlg.innerHTML = '<h2 class="h2 u-text-18">Sign out every browser, this one included?</h2>' +
      '<p class="meta u-my-8-12">Each one, and every phone that signed in with the password, has to sign in again. Other API keys, such as a phone paired with the QR code, keep working.</p>' +
      '<div class="s-b82508e"><button type="button" class="btn quiet" data-revoke-cancel>Cancel</button><button type="button" class="btn danger" data-sign-out-go>Sign out every browser</button></div>';
    dlg.showModal();
    dlg.querySelector("[data-revoke-cancel]").focus();
  }
  var KIND_CHOICES = [
    ["agent", "An AI tool", "Claude or another agent. Its changes are applied and shown for you to Keep or Undo."],
    ["person", "An app I use myself", "Like your phone. Its changes apply directly and count as yours."]
  ];
  // Scopes in the words of what a key may do; the table shows the same words.
  var SCOPE_CHOICES = [
    ["read", "Read only", "Finds and reads notes and tasks. Changes nothing."],
    ["write", "Read and change", "Also adds, edits and completes items."],
    ["admin", "Everything", "Also manages keys, sources and settings. It cannot be limited to projects."]
  ];
  function choiceCards(name, choices, picked) {
    return choices.map(function (c) { return '<label class="panel kind-card"><input type="radio" name="' + name + '" value="' + c[0] + '"' + (c[0] === picked ? " checked" : "") + ' class="s-c00d391"><span><b>' + c[1] + '</b><br><span class="meta">' + c[2] + "</span></span></label>"; }).join("");
  }
  function fetchKeys() {
    return Promise.all([NM.server.settings.apiKeys(), NM.server.projects.all()]).then(function (r) {
      return Object.assign({}, r[0], { projects: r[1].items.filter(function (p) { return !p.archived; }) });
    });
  }
  /* Limits of an agent key: projects (each read or read and write) and, optionally, action groups.
     No project rows reach every project; leaving "Only some actions" off allows every action. */
  var keyData = null, showDead = false;
  function limitRow(projects, pick) {
    var write = !pick || pick.access === "write";
    return '<div class="hstack wrap" data-limit-row><select class="field" data-limit-project aria-label="Project">' + NM.projectOptions(projects, pick ? pick.project_id : "") + "</select>" +
      '<div class="seg" role="group" aria-label="Access"><button type="button" data-access="read" aria-pressed="' + !write + '">Read</button><button type="button" data-access="write" aria-pressed="' + write + '">Read and change</button></div>' +
      '<button type="button" class="btn quiet" data-limit-remove aria-label="Remove this project">Remove</button></div>';
  }
  function limitsFields(d, key, legend) {
    var held = key && key.action_groups ? key.action_groups.reduce(function (m, g) { m[g.key] = g.state !== "none"; return m; }, {}) : null;
    return '<fieldset class="key-limits" data-limits><legend class="' + (legend ? "s-22f4c29" : "sr-only") + '">Limit what it reaches (optional)</legend>' +
      '<p class="meta">With no projects listed, the key reaches every project. Anything outside its projects looks missing to it.</p>' +
      '<div data-limit-rows>' + (key ? key.projects.map(function (p) { return limitRow(d.projects, p); }).join("") : "") + "</div>" +
      (d.projects.length ? '<button type="button" class="btn" data-limit-add>Add a project</button>' : '<p class="meta">Create a project first to limit a key to it.</p>') +
      '<label class="hstack"><input type="checkbox" data-limit-actions' + (held ? " checked" : "") + "> Only some actions</label>" +
      '<div data-limit-groups' + (held ? "" : " hidden") + ">" + d.group_choices.map(function (g) {
        var read = g.key === "read";
        return '<label class="hstack"><input type="checkbox" value="' + NM.esc(g.key) + '"' + (read || (held && held[g.key]) ? " checked" : "") + (read ? " disabled" : "") + "> " + NM.esc(g.label) + (read ? ' <span class="meta">(always on)</span>' : "") + "</label>";
      }).join("") + "</div></fieldset>";
  }
  function readLimits(root) {
    var projects = Array.prototype.map.call(root.querySelectorAll("[data-limit-row]"), function (row) {
      return { project_id: row.querySelector("[data-limit-project]").value, access: row.querySelector('[data-access][aria-pressed="true"]').getAttribute("data-access") };
    });
    var only = root.querySelector("[data-limit-actions]").checked;
    var groups = only ? Array.prototype.map.call(root.querySelectorAll("[data-limit-groups] input:checked:not(:disabled)"), function (i) { return i.value; }) : null;
    return { projects: projects, action_groups: groups };
  }
  function editLimits(prefix) {
    var key = keyData.items.filter(function (k) { return k.prefix === prefix; })[0];
    if (!key) return;
    var dlg = $("limits-dialog");
    dlg.innerHTML = '<form id="limits-form" data-prefix="' + NM.esc(prefix) + '"><h2 class="h2 u-text-18">What ' + NM.esc(key.label) + " can reach</h2>" + limitsFields(keyData, key, false) +
      '<p class="meta">The key keeps its token; its next call uses these limits.</p><div class="s-b82508e"><button type="button" class="btn quiet" data-limits-cancel>Cancel</button><button type="submit" class="btn primary">Save limits</button></div></form>';
    dlg.showModal();
  }
  var SCOPE_WORDS = SCOPE_CHOICES.reduce(function (m, c) { m[c[0]] = c[1]; return m; }, {});
  // Asked in the order a person decides: what the key is for, what it may do, then its name and expiry.
  function openMint() {
    var dlg = $("mint-dialog");
    dlg.innerHTML = '<form id="mint-form"><h2 class="h2 u-text-18" id="mint-h">New key</h2>' +
      '<fieldset class="s-31706c9" id="mint-kind"><legend class="s-22f4c29">What is it for?</legend>' + choiceCards("kind", KIND_CHOICES, "agent") + "</fieldset>" +
      '<fieldset class="s-31706c9" id="mint-scope"><legend class="s-22f4c29">What may it do?</legend>' + choiceCards("scope", SCOPE_CHOICES, "write") + "</fieldset>" +
      '<div class="mint-name-row">' + field("Name", '<input class="field" name="label" autocomplete="off" required placeholder="Claude on my laptop">') +
      field("Expires", '<select class="field" name="days"><option value="">Never</option><option value="30">In 30 days</option><option value="90">In 90 days</option><option value="365">In a year</option></select>') + "</div>" +
      '<details class="mint-limits" data-limits-more><summary>Limit to some projects or actions</summary>' + limitsFields(keyData, null, false) + "</details>" +
      '<p class="due-over" role="alert" data-form-err></p>' +
      '<div class="s-b82508e"><button type="button" class="btn quiet" data-mint-cancel>Cancel</button><button type="submit" class="btn primary">Create key</button></div></form>';
    dlg.showModal();
    dlg.querySelector("input[name=kind]:checked").focus();
  }
  function paintKeys(d) {
    keyData = d;
    var html = "";
    if (d.fence_notice) html += '<p class="status-chip" id="fence-notice" role="status" title="' + NM.esc(d.fence_notice) + '"><span>' + NM.esc(d.fence_notice) + "</span></p>";
    if (minted) html += '<div class="panel s-ec21eec"><b>New key for ' + NM.esc(minted.label) + '</b><p class="muted">Copy it now. It is shown once.</p><textarea class="field mono key-token" rows="2" readonly aria-label="New API key">' + NM.esc(minted.token) + '</textarea><button type="button" class="btn u-mt-8" data-key-copy data-label="' + NM.esc(minted.label) + '">Copy key</button></div>';
    html += '<div class="section-head head-tools"><h2 class="h2">Your keys</h2><button type="button" class="btn primary" data-mint-open>New key</button></div>';
    // Revoked and expired keys wait behind one button, so the keys that work are what the table shows.
    var dead = d.items.filter(function (k) { return k.revoked_at || k.expired; });
    var shown = showDead ? d.items : d.items.filter(function (k) { return !(k.revoked_at || k.expired); });
    var deadWord = dead.some(function (k) { return !k.revoked_at; }) ? "revoked and expired" : "revoked";
    var deadBtn = dead.length ? '<button type="button" class="btn quiet u-mt-8" data-show-dead aria-expanded="' + showDead + '">' + (showDead ? "Hide " + deadWord : "Show " + deadWord + " (" + dead.length + ")") + "</button>" : "";
    html += shown.length ? '<div class="panel u-scroll-x"><table class="grid stack-grid"><thead><tr><th>Key</th><th>May do</th><th>Kind</th><th>Last used</th><th>Expires</th><th></th></tr></thead><tbody>' + shown.map(function (k) {
      var dead = k.revoked_at || k.expired;
      var reach = k.reach;
      return "<tr" + (dead ? ' class="s-7bdef09"' : "") + "><td>" + NM.esc(k.label) + ' <span class="mono muted">' + NM.esc(k.prefix) + "</span>" + (reach ? '<div class="meta">' + NM.esc(reach) + "</div>" : "") + "</td><td>" + NM.esc(SCOPE_WORDS[k.scope] || k.scope) + "</td><td>" + (k.kind === "person" ? "Person app" : "AI tool") + "</td><td>" + NM.cellLabel("Last used") + (k.last_used_at ? NM.esc(NM.ago(k.last_used_at)) : '<span class="muted">Never</span>') + "</td><td>" + NM.cellLabel("Expires") + (k.revoked_at ? "Revoked" : k.expires_at ? '<span title="' + NM.esc(NM.day(k.expires_at)) + '">' + NM.esc(NM.until(k.expires_at)) + "</span>" : "Never") + '</td><td class="s-54c2afb">' + (dead ? "" : '<div class="key-actions">' + (k.kind === "agent" ? '<button class="btn quiet" data-edit-limits="' + NM.esc(k.prefix) + '">Edit limits</button>' : "") + '<button class="btn quiet" data-revoke="' + NM.esc(k.prefix) + '" data-label="' + NM.esc(k.label) + '">Revoke</button></div>') + "</td></tr>";
    }).join("") + "</tbody></table></div>" + deadBtn : (dead.length ? '<div class="empty">No keys in use.</div>' + deadBtn : '<div class="empty">No keys yet. Make one for each AI tool or app that connects from another computer.</div>');
    pane.innerHTML = html;
  }

  /* ---------------- master key ---------------- */
  function fetchMaster() {
    return NM.server.settings.masterKey();
  }
  function paintMaster(m) {
    var file = '<span class="mono">' + NM.esc(m.path || "master.key") + "</span>";
    // The variable wins at every start, so the server refuses a rotation: the card is information only.
    if (m.source === "env") {
      pane.innerHTML = '<div class="panel u-pad-16"><h2 class="h2 u-mb-8">Master key</h2><p class="muted">Read from the <span class="mono">NOTESMCP_MASTER_KEY</span> setting where NotesMCP starts.</p><p class="meta u-mt-8">To change it, change that setting, restart, and enter your source credentials again.</p></div>';
      return;
    }
    pane.innerHTML = '<form id="master-form" class="panel u-pad-16"><h2 class="h2 u-mb-8">Master key</h2><p class="muted">' + (m.source === "auto" ? "Made by NotesMCP on its first start and kept in " : "Kept in ") + file + ".</p>" +
      field("Current master key", '<input class="field" name="current" type="password" autocomplete="off">') +
      field("New master key", '<input class="field" name="new_key" type="password" autocomplete="new-password">') +
      field("Confirm new key", '<input class="field" name="confirm" type="password" autocomplete="new-password">', "Rotating re-encrypts every saved credential and signs every browser out, this one included.") +
      '<button class="btn danger" type="submit">Rotate and sign everyone out</button></form>';
  }

  /* ---------------- appearance ---------------- */
  var PALETTES = [
    ["graphite", "Graphite", "Grey with one blue accent."],
    ["paper", "Paper", "Warm paper and ink."],
    ["console", "Console", "Stone grey with a rose-red accent, serif titles and mono labels."]
  ];
  function applyPalette(p) {
    if (p === "graphite") document.documentElement.removeAttribute("data-palette");
    else document.documentElement.setAttribute("data-palette", p);
  }
  function appearance() {
    var cur = NM.themeChoice();
    var pal = document.documentElement.getAttribute("data-palette") || "graphite";
    pane.innerHTML = '<div class="panel u-pad-16"><h2 class="h2 u-mb-8">Theme</h2><div class="seg" id="theme-seg" role="group" aria-label="Theme">' +
      [["light", "Light"], ["dark", "Dark"], ["system", "System"]].map(function (t) { return '<button type="button" data-theme-set="' + t[0] + '" aria-pressed="' + (cur === t[0]) + '">' + t[1] + "</button>"; }).join("") + "</div>" +
      '<p class="meta palette-note" id="theme-note">Kept in this browser only.</p>' +
      '<h2 class="h2 u-mb-8 palette-head">Palette</h2><div class="seg" id="palette-seg" role="group" aria-label="Palette">' +
      PALETTES.map(function (p) { return '<button type="button" data-palette-set="' + p[0] + '" aria-pressed="' + (pal === p[0]) + '">' + p[1] + "</button>"; }).join("") + "</div>" +
      '<p class="meta palette-note" id="palette-note" role="status">' + NM.esc(PALETTES.filter(function (p) { return p[0] === pal; })[0][2]) + " Saved for every device you sign in from.</p></div>" +
      '<section class="panel s-7995b8d" aria-labelledby="h-tabs"><h2 class="h2 u-mb-8" id="h-tabs">Bottom bar</h2><p class="meta u-mb-12">The tabs along the bottom of the screen on a phone, here and in the Android app. On a phone you can also hold the bar to change them.</p><div id="tab-picker"></div></section>';
    NM.wireTabPicker(document.getElementById("tab-picker"));
    NM.ink.sync(pane, true);
  }

  var ZONE_ENV = '<span class="mono">NOTESMCP_TIMEZONE</span>';
  var ZONE_SOURCE = { setting: "set with " + ZONE_ENV, detected: "this computer's zone (set " + ZONE_ENV + " to change it)", fallback: "UTC, because this computer's zone could not be found (set " + ZONE_ENV + ")" };
  function fetchData() {
    return Promise.all([NM.server.sources.syncRules(), NM.navCounts(), NM.server.settings.update(), NM.server.settings.database()]);
  }
  function paintData(both) {
    var r = both[0], nav = both[1], update = both[2], db = both[3];
    var keep = r.archive_retention_days ? "Archived local items are deleted for good after " + r.archive_retention_days + " days." : "Archived items are kept until you delete them.";
    pane.innerHTML = '<div class="panel u-pad-16"><h2 class="h2 u-mb-8">Export</h2><p class="muted" id="export-lede">Download everything you keep in NotesMCP as one JSON file.</p>' +
      '<details class="export-more"><summary>What is included</summary><p class="meta">One JSON file with your items (archived ones too), projects, tags, dependencies, links, pins, priorities, assignees, project updates, saved views, plans, repeat rules, project targets, project stars, project people, attachment details, agent rules, record types with their version history, records and their links to items, and the comments kept on local items and records. The attached files themselves, change history and stored source payloads are not in it; for a copy of the database run <span class="mono">notesmcp --backup FILE</span> on the server and copy the attachments folder beside it.</p></details>' +
      '<a class="btn primary" id="export-link" href="' + NM.server.urls.export() + '" download>Download JSON</a></div>' +
      // Read-only: each is set where NotesMCP starts, so the list states them and says where.
      '<section class="panel u-pad-16 s-7995b8d" id="server-config" aria-labelledby="h-server-config"><h2 class="h2 u-mb-8" id="h-server-config">Server configuration</h2><dl class="config-list">' +
      '<dt>Time zone</dt><dd id="zone-note">Days (today, overdue, due today) follow <b>' + NM.esc(nav.timezone) + "</b>: " + (ZONE_SOURCE[nav.timezone_source] || "") + ". Restart to apply a change.</dd>" +
      '<dt>Database</dt><dd id="db-note">Your data is kept in <b>' + NM.esc(db.database) + '</b>. Set with <span class="mono">NOTESMCP_DATABASE_URL</span>; restart to apply.</dd>' +
      '<dt>Retention</dt><dd>' + NM.esc(keep) + ' Set with <span class="mono">NOTESMCP_ARCHIVE_RETENTION_DAYS</span>; restart to apply.</dd></dl></section>' +
      NM.appUpdate.panels(update);
    NM.appUpdate.wire(pane, update, load);
  }
  function remindersTab() {
    var R = NM.reminders, s = R.settings(), perm = R.permission();
    var state = perm === "unsupported" ? "This browser cannot show notifications." : perm === "denied" ? "Notifications are blocked for this site. Allow them in your browser's site settings" + (s.on ? "; reminders show again once they are allowed." : ", then reload this page and turn this on.") : s.on ? "On. You will be told while NotesMCP is open in a tab." : "Off.";
    pane.innerHTML = '<section class="panel u-pad-16" aria-labelledby="h-rem"><h2 class="h2 s-c81ce4b" id="h-rem">Reminders</h2><p class="meta u-mb-12">A notification when a task with a due time is about to be due. It works while NotesMCP is open in a browser tab. Add a time when you capture, like <span class="mono">Call Sam !14:00</span> or <span class="mono">Pay rent tomorrow !9am</span>. The Android app sets reminders on the phone.</p>' +
      '<div class="s-009cb13"><label for="rem-lead">Tell me</label><select class="field s-30e741d" id="rem-lead">' + R.LEADS.map(function (l) { return '<option value="' + l[0] + '"' + (s.lead === l[0] ? " selected" : "") + ">" + l[1] + "</option>"; }).join("") + "</select>" +
      // A blocked browser answers "no" without asking again, so neither Turn on nor a test can work.
      (s.on ? '<button type="button" class="btn" id="rem-off">Turn off</button>' + (perm === "granted" ? '<button type="button" class="btn" id="rem-test">Send a test</button>' : "") : '<button type="button" class="btn primary" id="rem-on" aria-describedby="rem-state"' + (perm === "unsupported" || perm === "denied" ? " disabled" : "") + ">Turn on reminders</button>") +
      '</div><p class="meta u-mt-12" id="rem-state" role="status">' + NM.esc(state) + "</p></section>";
    return Promise.resolve();
  }
  /* ---------------- agents: how many conversations run, how long an idle one stays ---------------- */
  function fetchAgentLimits() { return NM.server.agentConversations.limits(); }
  function paintAgentLimits(l) {
    pane.innerHTML = '<form id="agent-limits-form" class="panel u-pad-16"><h2 class="h2 u-mb-8">Agent conversations</h2>' +
      '<p class="meta u-mb-12">Each conversation with an agent runs its own copy of the agent, so it keeps its own memory. These limits apply to every agent at once, here and in the Android app.</p>' +
      field("Conversations at once", '<input class="field" name="at_once" type="number" inputmode="numeric" min="1" max="10" required value="' + l.at_once + '">', "Per agent, 1 to 10. A message in another conversation waits until one finishes.") +
      field("Stop an idle conversation after", '<span class="hstack"><input class="field" name="idle_minutes" type="number" inputmode="numeric" min="1" max="1440" required value="' + l.idle_minutes + '"><span>minutes</span></span>', "1 to 1440. It picks up where it left off on its next message.") +
      '<button class="btn primary" type="submit">Save</button></form>';
  }
  var refresh = NM.page({
    host: function () { return $("err"); },
    load: function () { return FETCH[tab] ? FETCH[tab]() : Promise.resolve(); },
    render: function (r) { PAINT[tab](r); },
    failed: fail,
    when: function () { return (tab === "keys" || tab === "sources" || tab === "webhooks") && !busy(); },
    every: 30000,
  });
  var load = refresh.load;
  var FETCH = { agents: fetchAgentLimits, profile: fetchProfile, mcp: fetchMcp, sources: fetchSources, signin: fetchAccess, keys: fetchKeys, master: fetchMaster, data: fetchData, webhooks: NM.webhooksTab.load };
  var PAINT = { agents: paintAgentLimits, profile: paintProfile, mcp: paintMcp, sources: paintSources, network: paintNetwork, signin: paintSignIn, keys: paintKeys, master: paintMaster, data: paintData, reminders: remindersTab, appearance: appearance, webhooks: function (d) { NM.webhooksTab.paint(pane, d, load); } };
  function show(t) {
    if (tab === "webhooks" && t !== "webhooks") NM.webhooksTab.leave();
    tab = t; clearMessages();
    document.querySelectorAll("#tabs .tab").forEach(function (b) {
      var on = b.getAttribute("data-tab") === t;
      b.setAttribute("aria-selected", on ? "true" : "false");
      b.tabIndex = on ? 0 : -1; // roving tabindex: one Tab stop, arrow keys move between tabs
      if (on) {
        pane.setAttribute("aria-labelledby", b.id);
        // On a phone the strip scrolls sideways; the chosen tab is brought into it, with no smooth scroll.
        b.scrollIntoView({ block: "nearest", inline: "nearest" });
      }
    });
    // The URL names the tab, so a reload or a shared link opens it again.
    var url = new URL(location.href);
    url.searchParams.set("tab", t);
    if (t !== "sources") url.searchParams.delete("source");
    history.replaceState(history.state, "", url.pathname + url.search + url.hash);
    pane.innerHTML = '<div class="skeleton s-dc39b8f"></div>';
    return load();
  }
  // The tab that is open reloads through the wrapper, so an answer for a tab you have left never draws over the one you are on.
  function mcp() { return load(); }
  function sources() { return load(); }
  function keys() { return load(); }

  // With room for two panes the tabs are a vertical list (the arrow keys are handled by NM's shared tablist keys).
  var vertical = NM.atLeast("panes");
  function orient() { $("tabs").setAttribute("aria-orientation", vertical.matches ? "vertical" : "horizontal"); }
  orient();
  if (vertical.addEventListener) vertical.addEventListener("change", orient);

  // Limits are for agent keys below Everything; any other key reaches all its scope allows.
  document.addEventListener("change", function (e) {
    var form = (e.target.name === "kind" || e.target.name === "scope") && e.target.closest("#mint-form");
    if (form) form.querySelector("[data-limits-more]").hidden = form.elements.kind.value !== "agent" || form.elements.scope.value === "admin";
  });

  document.addEventListener("submit", function (e) {
    if (e.target.id !== "me-form") return;
    e.preventDefault();
    var note = document.getElementById("me-note");
    NM.server.settings.setMe(document.getElementById("me-name").value).then(function (r) {
      document.getElementById("me-name").value = r.name;
      NM.savedNote(note, r.name ? "Saved" : "Cleared");
    }).catch(function (err) { note.textContent = err.message; });
  });
  document.addEventListener("change", function (e) {
    if (e.target.id !== "rem-lead") return;
    NM.reminders.save({ on: NM.reminders.settings().on, lead: Number(e.target.value) });
    NM.toast("Saved: reminder time");
  });
  document.addEventListener("click", function (e) {
    var ask = e.target.closest("[data-disconnect-ask]");
    if (!ask || !pane.contains(ask)) return;
    NM.disconnectSource({ name: ask.getAttribute("data-disconnect-ask"), items: Number(ask.getAttribute("data-items")) })
      .then(function (done) { if (done) { openSource = null; sources(); } });
  });
  document.addEventListener("click", function (e) {
    var copyKey = e.target.closest("[data-key-copy]");
    if (copyKey) { NM.copyText(pane.querySelector(".key-token").value, "Copied: key for " + copyKey.getAttribute("data-label")); return; }
    var clear = e.target.closest("[data-clear]");
    if (clear) {
      // Marks the saved value for removal (or keeps it again); the form's save sends it.
      var on = clear.getAttribute("aria-pressed") !== "true", input = clear.form.elements[clear.getAttribute("data-clear")];
      clear.setAttribute("aria-pressed", on ? "true" : "false");
      clear.textContent = on ? "Keep" : "Remove";
      input.disabled = on;
      if (on) input.value = "";
      input.placeholder = on ? "removed when you save" : "leave blank to keep (saved)";
      return;
    }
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
      var tool = cn.getAttribute("data-connect");
      NM.server.settings.connectAi(tool, $("connect-direct").checked ? "person" : "agent", cn.getAttribute("data-existing"), cn.getAttribute("data-replaces")).then(function (r) {
        if (r.kept) { $("connect-out").innerHTML = NM.keptKey(r, [NM.keptKey.replaceTool(r, 'data-connect="' + NM.esc(tool) + '"')]); return; }
        $("connect-out").innerHTML = '<p class="s-df67184"><b>' + NM.esc(r.title) + "</b>: " + NM.esc(r.where) + '</p><pre class="panel mono s-bfd95d9" id="connect-text">' + NM.esc(r.text) + '</pre><div class="s-71abb05"><button type="button" class="btn" data-connect-copy>Copy</button><span class="meta">' + NM.esc(r.note) + "</span></div>";
      }).catch(fail).then(function () { cn.disabled = false; });
      return;
    }
    var ph = e.target.closest("[data-connect-phone]");
    if (ph) {
      ph.disabled = true;
      NM.server.settings.connectPhone(ph.getAttribute("data-existing"), ph.getAttribute("data-replaces"), $("phone-admin").checked).then(function (r) {
        if (!r.reachable) { $("phone-out").innerHTML = '<p class="due-over" role="alert">' + NM.esc(r.note) + ' <a class="link" href="/settings?tab=network">Open Network</a></p>'; return; }
        if (r.kept) {
          $("phone-out").innerHTML = NM.keptKey(r, [
            { label: "Connect another phone", attrs: 'data-connect-phone data-existing="another"' },
            { label: "Replace the key", attrs: NM.keptKey.replaceAttrs(r, "data-connect-phone"), ask: "Replace this phone's key? The phone keeps working until the new code is scanned, then the old key stops." }
          ]);
          return;
        }
        var others = r.other_addresses.length ? '<p class="meta">Other addresses of this computer: ' + r.other_addresses.map(function (a) { return '<span class="mono">' + NM.esc(a) + "</span>"; }).join(", ") + "</p>" : "";
        $("phone-out").innerHTML = '<div class="s-dc89d3d"><div class="s-00486df" id="phone-qr">' + r.qr_svg + '</div><div><p class="s-ad7f18b">The phone will connect to <span class="mono">' + NM.esc(r.address) + "</span>.</p>" + others + '<p class="meta">' + NM.esc(r.note) + '</p><button type="button" class="btn" data-phone-copy data-link="' + NM.esc(r.link) + '">Copy link</button></div></div>';
      }).catch(fail).then(function () { ph.disabled = false; });
      return;
    }
    var pc = e.target.closest("[data-phone-copy]");
    if (pc) { NM.copyText(pc.getAttribute("data-link"), "Link copied"); return; }
    if (e.target.closest("[data-connect-copy]")) { NM.copyText($("connect-text").textContent, "Copied"); return; }
    if (e.target.closest("[data-show-dead]")) { showDead = !showDead; paintKeys(keyData); pane.querySelector("[data-show-dead]").focus(); return; }
    var lim = e.target.closest("[data-edit-limits]");
    if (lim) { editLimits(lim.getAttribute("data-edit-limits")); return; }
    var fs = e.target.closest("fieldset[data-limits]");
    if (fs && e.target.closest("[data-limit-add]")) { fs.querySelector("[data-limit-rows]").insertAdjacentHTML("beforeend", limitRow(keyData.projects, null)); fs.querySelector("[data-limit-row]:last-child select").focus(); return; }
    if (fs && e.target.closest("[data-limit-remove]")) { e.target.closest("[data-limit-row]").remove(); return; }
    var acc = fs && e.target.closest("[data-access]");
    if (acc) { acc.parentNode.querySelectorAll("[data-access]").forEach(function (b) { b.setAttribute("aria-pressed", b === acc ? "true" : "false"); }); return; }
    if (fs && e.target.matches("[data-limit-actions]")) { fs.querySelector("[data-limit-groups]").hidden = !e.target.checked; return; }
    if (e.target.closest("[data-mint-open]")) { openMint(); return; }
    var mdlg = $("mint-dialog");
    if (e.target.closest("[data-mint-cancel]") || e.target === mdlg) { mdlg.close(); return; }
    var ldlg = $("limits-dialog");
    if (e.target.closest("[data-limits-cancel]") || e.target === ldlg) { ldlg.close(); return; }
    var r = e.target.closest("[data-revoke]");
    if (r) { confirmRevoke(r.getAttribute("data-label"), r.getAttribute("data-revoke")); return; }
    var dlg = $("revoke-dialog");
    if (e.target.closest("[data-revoke-cancel]") || e.target === dlg) { dlg.close(); return; }
    if (e.target.closest("[data-revoke-go]")) {
      var go = e.target.closest("[data-revoke-go]");
      go.disabled = true;
      NM.server.settings.revokeApiKey(go.getAttribute("data-prefix")).then(function () { dlg.close(); return keys(); }).then(function () { NM.toast("Revoked: " + go.getAttribute("data-label")); }).catch(function (err) { go.disabled = false; dlg.close(); fail(err); });
      return;
    }
    if (e.target.closest("[data-sign-out-all]")) { confirmSignOutAll(); return; }
    var out = e.target.closest("[data-sign-out-go]");
    if (out) {
      out.disabled = true;
      NM.server.settings.revokeSessions().then(function () { location.href = "/settings/login?next=/settings"; }).catch(function (err) { out.disabled = false; dlg.close(); fail(err); });
      return;
    }
    var mm = e.target.closest("[data-mcp-mode]");
    if (mm) { mcpMode = mm.getAttribute("data-mcp-mode"); mcp(); return; }
    if (e.target.closest("[data-mcp-copy]")) {
      var txt = $("mcp-json").textContent;
      NM.copyText(txt, "Copied.");
      return;
    }
    var th = e.target.closest("[data-theme-set]");
    if (th) { NM.setTheme(th.getAttribute("data-theme-set")); appearance(); }
    var pl = e.target.closest("[data-palette-set]");
    if (pl) {
      var was = document.documentElement.getAttribute("data-palette") || "graphite", v = pl.getAttribute("data-palette-set");
      applyPalette(v);
      appearance();
      NM.server.settings.setAppearance(v).catch(function (err) {
        applyPalette(was);
        appearance();
        document.getElementById("palette-note").textContent = "Not saved: " + err.message;
      });
    }
  });

  /* A server error about one of the form's fields goes under that field, tied to it, and takes focus there;
     any other error goes to the pane's line. */
  function failIn(f) {
    return function (err) {
      var name = err && err.details && err.details.field, el = name && f.elements[name];
      // A form in a dialog says it there: the page's own error line sits under the dialog.
      var box = f.querySelector("[data-form-err]");
      if (!el || !el.setAttribute) { if (box) box.textContent = err.message; else fail(err); return; }
      var id = f.id + "-" + name + "-err", p = document.getElementById(id);
      if (!p) { p = document.createElement("p"); p.id = id; p.className = "due-over field-err"; p.setAttribute("role", "alert"); (el.closest("label") || el).after(p); }
      p.textContent = err.message;
      el.setAttribute("aria-invalid", "true");
      el.setAttribute("aria-describedby", id);
      el.focus();
    };
  }
  function clearFieldErrors(f) {
    f.querySelectorAll(".field-err").forEach(function (p) { p.remove(); });
    var box = f.querySelector("[data-form-err]");
    if (box) box.textContent = "";
    f.querySelectorAll("[aria-invalid]").forEach(function (el) { el.removeAttribute("aria-invalid"); el.removeAttribute("aria-describedby"); });
  }
  document.addEventListener("submit", function (e) {
    var f = e.target;
    // Other forms (Sign out in the shell) must still submit.
    if (!(f.hasAttribute("data-source") || ["access-form", "mint-form", "limits-form", "password-form", "master-form", "codes-form", "agent-limits-form"].indexOf(f.id) >= 0)) return;
    e.preventDefault();
    clearMessages();
    clearFieldErrors(f);
    var fail = failIn(f);
    if (f.hasAttribute("data-source")) {
      var values = {};
      Array.prototype.forEach.call(f.elements, function (el) { if (el.name && el.value) values[el.name] = el.value; });
      var name = f.getAttribute("data-source");
      var clear = Array.prototype.map.call(f.querySelectorAll('[data-clear][aria-pressed="true"]'), function (b) { return b.getAttribute("data-clear"); });
      NM.server.settings.connectSource(name, values, clear).then(function (r) { NM.toast(["Connected: " + NM.srcName(name) + " (" + r.latency_ms + " ms)."].concat(NM.saveNotes(r)).join(" ")); NM.refreshNav(); openSource = null; return sources(); }).catch(fail);
    } else if (f.id === "access-form") {
      var lines = function (v) { return v.split("\n").map(function (x) { return x.trim(); }).filter(Boolean); };
      NM.server.settings.saveSecurity({ allowed_origins: lines(f.elements.origins.value), allowed_ips: lines(f.elements.ips.value), require_master_key_for_dashboard: f.elements.gate.value === "signed-in", trust_proxy_headers: f.elements.proxy.checked }).then(function () { NM.toast("Saved: who can open NotesMCP"); }).catch(fail);
    } else if (f.id === "mint-form") {
      var days = f.elements.days.value ? parseInt(f.elements.days.value, 10) : null;
      var body = { label: f.elements.label.value, scope: f.elements.scope.value, kind: f.elements.kind.value, expires_days: days };
      if (body.kind === "agent" && body.scope !== "admin") Object.assign(body, readLimits(f));
      NM.server.settings.mintApiKey(body).then(function (m) {
        // Closing gives focus back to New key, so Copy takes it once the dialog has gone.
        var dlg = $("mint-dialog"), gone = new Promise(function (ok) { dlg.addEventListener("close", ok, { once: true }); });
        dlg.close();
        minted = m;
        return Promise.all([keys(), gone]);
      }).then(function () {
        minted = null;
        var copy = pane.querySelector("[data-key-copy]");
        if (copy) copy.focus();
      }).catch(fail);
    } else if (f.id === "limits-form") {
      var save = f.querySelector('[type="submit"]');
      save.disabled = true;
      NM.server.settings.setKeyLimits(f.getAttribute("data-prefix"), readLimits(f)).then(function (k) { $("limits-dialog").close(); NM.toast("Limits saved: " + k.label); return keys(); }).catch(function (err) { save.disabled = false; fail(err); });
    } else if (f.id === "codes-form") {
      codesStep(f, fail);
    } else if (f.id === "password-form") {
      var current = f.elements.current ? f.elements.current.value : "";
      NM.server.settings.setSignInPassword({ current: current, new_password: f.elements.new_password.value, confirm: f.elements.confirm.value })
        .then(function () { location.href = "/settings/login?next=/settings"; }).catch(fail);
    } else if (f.id === "agent-limits-form") {
      var limits = { at_once: parseInt(f.elements.at_once.value, 10), idle_minutes: parseInt(f.elements.idle_minutes.value, 10) };
      NM.server.agentConversations.setLimits(limits).then(function (l) {
        NM.toast("Saved: " + l.at_once + " conversations at once, idle ones stop after " + l.idle_minutes + " min");
      }).catch(fail);
    } else if (f.id === "master-form") {
      NM.server.settings.changeMasterKey({ current: f.elements.current.value, new_key: f.elements.new_key.value, confirm: f.elements.confirm.value }).then(function () { location.href = "/settings/login?next=/settings"; }).catch(fail);
    }
  });

  /* Live: keys and sources refresh on a timer and when something changes, unless you are typing. */
  function busy() {
    if (document.querySelector("dialog[open]")) return true;
    if (pane.querySelector('[data-clear][aria-pressed="true"]')) return true;
    var a = document.activeElement;
    if (a && pane.contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)) return true;
    return Array.prototype.some.call(pane.querySelectorAll("input:not([type=checkbox]):not([type=radio]), textarea"), function (el) { return el.value; });
  }

  var wanted = new URLSearchParams(location.search).get("tab");
  // Settings opens on Profile; a link may name any other tab.
  show(PAINT[wanted] ? wanted : "profile");
})();
