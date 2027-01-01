/* Settings: every section loads from and saves to the settings routes; nothing reloads the page. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var pane = $("pane");
  var tab = "profile";
  var minted = null;

  function clearMessages() { $("err").textContent = ""; $("ok").textContent = ""; }
  // Settings is a form: its message stays beside the form until the next action clears it.
  var fail = function (err) { $("ok").textContent = ""; $("err").textContent = (err && err.message) || String(err); };
  function field(label, html, help) { return '<label class="s-110d163"><span class="u-weight-500">' + label + "</span>" + html + (help ? '<span class="meta">' + help + "</span>" : "") + "</label>"; }

  /* Every section is a title with one line under it, then cards. ``row`` is a label with its control on the right. */
  function head(title, sub, action) { return '<div class="set-top"><div><h2 class="h2 set-title" tabindex="-1">' + title + "</h2>" + (sub ? '<p class="meta">' + sub + "</p>" : "") + "</div>" + (action || "") + "</div>"; }
  function row(title, help, control) { return '<div class="set-row"><div><b>' + title + "</b>" + (help ? '<div class="meta">' + help + "</div>" : "") + "</div>" + (control ? '<div class="set-ctl">' + control + "</div>" : "") + "</div>"; }
  function secret(label, name, autocomplete, help, extra) {
    var id = "secret-" + name;
    return '<div class="set-field"><label class="u-weight-500" for="' + id + '">' + label + '</label><span class="set-secret"><input class="field" id="' + id + '" name="' + name + '" type="password" autocomplete="' + autocomplete + '"' + (extra || "") + '><button type="button" class="btn" data-secret-show aria-label="Show ' + label.toLowerCase() + '">Show</button></span>' + (help ? '<span class="meta">' + help + "</span>" : "") + "</div>";
  }
  function choices(name, list, picked) {
    return list.map(function (c) { return '<label class="choice"><input type="radio" name="' + name + '" value="' + c[0] + '"' + (c[0] === picked ? " checked" : "") + "><span><b>" + c[1] + '</b><span class="meta">' + c[2] + "</span></span></label>"; }).join("");
  }
  /* The foot of a form that is saved as a whole (``data-save``): Save wakes when something differs from what is stored. */
  NM.saveFoot = '<div class="set-foot"><span class="meta" role="status" data-unsaved></span><button type="button" class="btn quiet" data-discard hidden>Discard</button><button class="btn primary" type="submit" disabled>Save</button></div>';
  function changed(el) {
    if (el.type === "checkbox" || el.type === "radio") return el.checked !== el.defaultChecked;
    if (el.tagName === "SELECT") { var first = Array.prototype.findIndex.call(el.options, function (o) { return o.defaultSelected; }); return el.selectedIndex !== Math.max(first, 0); }
    return "defaultValue" in el && el.value !== el.defaultValue;
  }
  function saveForms() { return Array.prototype.slice.call(pane.querySelectorAll("form[data-save]")); }
  function isChanged(f) { return Array.prototype.some.call(f.elements, changed); }
  function showUnsaved(f) {
    var on = isChanged(f);
    f.querySelector("[data-unsaved]").textContent = on ? "Unsaved changes" : "";
    f.querySelector("[data-discard]").hidden = !on;
    if (!f.nmBusy) f.querySelector('[type="submit"]').disabled = !on;
    markTabs();
  }
  /* What was typed on a tab you left waits here, and its tab carries a dot, until it is saved or discarded. */
  var drafts = {};
  function markTabs() {
    document.querySelectorAll("#tabs .tab").forEach(function (b) {
      var t = b.getAttribute("data-tab"), on = t === tab ? saveForms().some(isChanged) : !!drafts[t], dot = b.querySelector(".tab-unsaved");
      if (on && !dot) b.insertAdjacentHTML("beforeend", '<span class="tab-unsaved" role="img" aria-label="Unsaved changes"></span>');
      if (!on && dot) dot.remove();
    });
  }
  function keepDraft() {
    var forms = saveForms();
    if (!forms.some(isChanged)) return;
    // Only the fields you changed: the others show what the server has by the time you come back.
    drafts[tab] = forms.map(function (f) { return Array.prototype.map.call(f.elements, function (el) { return changed(el) ? [el.value, el.checked] : null; }); });
  }
  function restoreDraft() {
    var forms = saveForms(), kept = drafts[tab];
    if (!forms.length) return;
    delete drafts[tab];
    forms.forEach(function (f, n) {
      if (kept && kept[n]) Array.prototype.forEach.call(f.elements, function (el, i) {
        if (!kept[n][i] || el.type === "submit" || el.type === "button") return;
        if (el.type === "checkbox" || el.type === "radio") el.checked = kept[n][i][1]; else el.value = kept[n][i][0];
      });
      settled(f);
    });
  }
  // What depends on a choice (the internet's fields) follows a value set by the page, not only one you press.
  function settled(f) {
    f.querySelectorAll("input[type=radio]:checked, select").forEach(function (el) { el.dispatchEvent(new Event("change", { bubbles: true })); });
    showUnsaved(f);
  }
  /* What was sent is now what is stored; anything typed since the press stays, unsaved. */
  function stored(f) {
    Array.prototype.forEach.call(f.elements, function (el, i) {
      var sent = f.nmSent[i], now = el.value;
      if (el.type === "checkbox" || el.type === "radio") el.defaultChecked = sent[1];
      else if (el.tagName === "SELECT") { Array.prototype.forEach.call(el.options, function (o) { o.defaultSelected = o.value === sent[0]; }); el.value = now; }
      else if ("defaultValue" in el) el.defaultValue = sent[0];
    });
  }
  /* One request per press: the button says what it is doing and takes no second press until it is answered. */
  function working(f, word, call) {
    if (f.nmBusy) return Promise.resolve();
    var btn = f.querySelector('[type="submit"]'), label = btn.textContent;
    f.nmSent = Array.prototype.map.call(f.elements, function (el) { return [el.value, el.checked]; });
    f.nmBusy = true; btn.style.minWidth = btn.offsetWidth + "px"; btn.disabled = true; btn.textContent = word;
    var done = function () { f.nmBusy = false; btn.style.minWidth = ""; btn.disabled = false; btn.textContent = label; if (f.hasAttribute("data-save") && f.isConnected) showUnsaved(f); };
    return call().then(function (r) { done(); return r; }, function (err) { done(); throw err; });
  }
  ["input", "change"].forEach(function (type) {
    pane.addEventListener(type, function (e) { var f = e.target.closest("form[data-save]"); if (f) showUnsaved(f); });
  });
  // Network draws its own form, when its answer arrives and after each save.
  pane.addEventListener("nm:painted", restoreDraft);
  document.addEventListener("click", function (e) {
    var show = e.target.closest("[data-secret-show]");
    if (show) {
      var input = show.previousElementSibling, hide = input.type === "text";
      input.type = hide ? "password" : "text";
      show.textContent = hide ? "Show" : "Hide";
      show.setAttribute("aria-label", show.textContent + " " + show.getAttribute("aria-label").replace(/^\w+ /, ""));
      return;
    }
    var discard = e.target.closest("[data-discard]");
    if (discard) {
      var f = discard.closest("form"), field1 = f.querySelector("input:not([type=radio]), input:checked, textarea");
      f.reset(); clearFieldErrors(f); settled(f);
      if (field1) field1.focus();
    }
  });

  /* ---------------- ai tools ---------------- */
  var mcpMode = "http";
  var mcpData = null;
  function fetchMcp() {
    var load = mcpData ? Promise.resolve(mcpData) : NM.server.settings.mcp();
    return load;
  }
  function paintMcp(d) {
    mcpData = d;
    var sets = { full: "<b>Full:</b> everything, including sync and admin.", core: "<b>Core (" + d.core_tools + " tools):</b> read, search, create and edit items and notes.", search: "<b>Search:</b> agents look tools up when they need them." };
    pane.innerHTML = head("AI tools", "Connect Claude, Cursor and other AI tools to your notes over MCP.") +
      // Connect an AI tool is the same panel as in the first-run steps (reach.js), fed by the server's list of tools.
      '<div id="connect-ai"></div>' +
      '<section class="panel set-card" id="toolset">' + row("Tools agents can see", sets[d.toolset]) +
      '<details class="set-more"><summary>How to change this</summary><p class="meta">Set <span class="mono">NOTESMCP_MCP_TOOLSET</span> to <span class="mono">full</span>, <span class="mono">core</span> (' + d.core_tools + ' tools: read, search, create, edit; agents message each other through it only with <span class="mono">NOTESMCP_MCP_CORE_MESSAGING=1</span>) or <span class="mono">search</span> (agents look tools up), then restart. Each agent key can also be limited to some projects and actions.</p></details></section>' +
      // Writing the client's config by hand, with a key made under API keys, is the advanced path.
      '<details id="mcp-advanced"><summary>Write the config by hand</summary>' +
      '<div class="s-5c9f90e"><b>The MCP config</b><div class="seg" role="group" aria-label="Transport"><button type="button" data-mcp-mode="http" aria-pressed="true">HTTP</button><button type="button" data-mcp-mode="stdio" aria-pressed="false">Local (stdio)</button></div></div>' +
      '<pre class="panel mono s-6b7278c" id="mcp-json"></pre><div class="s-71abb05"><button class="btn" type="button" data-mcp-copy>Copy</button><a class="link solo" href="/settings?tab=keys">Create a key</a></div></details>';
    showMcpConfig();
    NM.reach.mountAi($("connect-ai")).catch(fail);
  }
  function showMcpConfig() {
    pane.querySelectorAll("[data-mcp-mode]").forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-mcp-mode") === mcpMode)); });
    $("mcp-json").textContent = JSON.stringify(mcpMode === "http" ? mcpData.http_config : mcpData.stdio_config, null, 2);
  }

  /* ---------------- sources ---------------- */
  // One source's form is open at a time; the name survives the 30-second refresh. A link may name it
  // (?source=, from Edit sign-in or Reconnect), and its first field then takes focus once.
  var openSource = new URLSearchParams(location.search).get("source"), focusSource = openSource;
  // The source list says how many items each holds, which Disconnect names before it asks.
  function fetchSources() {
    return Promise.all([NM.server.settings.sources(), NM.server.sources.list()]).then(function (r) {
      var held = {};
      r[1].items.forEach(function (s) { held[s.name] = s.items_total; });
      r[0].held = held;
      return r[0];
    });
  }
  function sourceState(s) {
    var needed = s.fields.filter(function (f) { return f.required; });
    if (!needed.length) needed = s.fields;
    if (needed.every(function (f) { return f.state === "env"; })) return { label: "Set by environment", shape: "done" };
    if (needed.every(function (f) { return f.state !== "unset"; })) return { label: "Saved", shape: "done" };
    return { label: "", shape: "" };
  }
  function sourceAct(s, open) { return open ? "Close" : sourceState(s).label ? "Edit" : "Set up"; }
  function sourceCard(d, s) {
    var st = sourceState(s), open = openSource === s.name;
    return '<details class="src-cred" name="src-cred" data-source-card="' + NM.esc(s.name) + '"' + (open ? " open" : "") + "><summary><b>" + NM.esc(s.title) + '</b><span class="meta src-cred-state">' + (st.label ? NM.status(st.shape) + NM.esc(st.label) : "") + '</span><span class="btn src-cred-act" aria-hidden="true" data-closed="' + sourceAct(s, false) + '">' + sourceAct(s, open) + "</span></summary>" +
      '<form data-source="' + NM.esc(s.name) + '" novalidate>' + NM.sourceForm.fieldsHtml(s) + '<div class="hstack wrap"><button class="btn primary" type="submit"' + (d.locked ? " disabled" : "") + ">Test and save</button>" +
        // A saved sign-in can be forgotten here too; one set in the environment can only be removed there.
        (st.label === "Saved" && !d.locked ? '<button type="button" class="btn danger" data-disconnect-ask="' + NM.esc(s.name) + '" data-items="' + ((d.held || {})[s.name] || 0) + '">Disconnect…</button>' : "") +
        "</div></form></details>";
  }
  // The 30-second refresh leaves the cards alone when nothing changed, so an open one keeps its fields and does not fade in again.
  var sourcesShown = null;
  function paintSources(d) {
    var seen = JSON.stringify(d);
    if (seen === sourcesShown) return;
    sourcesShown = seen;
    var html = head("Sources", "Where your tasks and notes sync from. Sign-ins are encrypted on this server.");
    if (d.locked) html += '<div class="panel u-pad-16" role="alert"><b>Your source credentials are locked.</b><p class="muted s-c1fafc2">NotesMCP keeps tokens encrypted with the master key, and this run has no key to unlock them. The key is read when NotesMCP starts, from the <span class="mono">NOTESMCP_MASTER_KEY</span> setting or the <span class="mono">master.key</span> file.</p><ol class="s-51c2cdc"><li>Put the master key where NotesMCP can read it (see <a class="link" href="/settings?tab=master">Master key</a> for where it looks).</li><li>Restart NotesMCP.</li><li>Come back here to connect your sources: the forms below turn on.</li></ol></div>';
    // A source with nothing to fill in (Local notes) is not drawn.
    var cards = d.items.filter(function (s) { return s.fields.length > 0; });
    if (!cards.length) { pane.innerHTML = html + '<div class="empty">No source needs a sign-in. <a class="link" href="/settings/connect">Connect a source</a></div>'; return; }
    pane.innerHTML = html + [["service", "Services", "Two-way: your changes go back."], ["file_feed", "Files", "Read only: a task file, read on each sync."]].map(function (g) {
      var mine = cards.filter(function (s) { return s.kind === g[0]; });
      return mine.length ? '<section class="panel set-card"><div class="set-pad"><h3 class="h2">' + g[1] + '</h3><p class="meta">' + g[2] + "</p></div>" + mine.map(function (s) { return sourceCard(d, s); }).join("") + "</section>" : "";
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
    var act = card.querySelector(".src-cred-act");
    act.textContent = card.open ? "Close" : act.getAttribute("data-closed");
    if (card.open) openSource = card.getAttribute("data-source-card");
    else if (openSource === card.getAttribute("data-source-card")) openSource = null;
  }, true);

  /* ---------------- profile ---------------- */
  // Who you are here: the name "Assigned to me" counts.
  function fetchProfile() { return NM.server.settings.me(); }
  function paintProfile(me) {
    pane.innerHTML = head("Profile") + '<form class="panel set-card" id="me-form" data-save><div class="set-pad"><h3 class="h2"><label for="me-name">Your name</label></h3><p class="meta">Local tasks assigned to this name count as yours in "Assigned to me". Synced tasks follow their source.</p><input class="field set-short" id="me-name" name="name" maxlength="100" autocomplete="name" value="' + NM.esc(me.name) + '"></div>' + NM.saveFoot + "</form>";
  }
  function passwordForm(pw) {
    return '<form id="password-form" class="panel set-card"><div class="set-pad"><h3 class="h2">Password</h3><p class="meta">' + (pw.set ? "A password is set." : "Not set. You sign in with the master key.") + "</p>" +
      (pw.set ? secret("Current password", "current", "current-password") : "") +
      secret("New password", "new_password", "new-password", "At least 10 characters, and not the master key.", ' minlength="10"') +
      secret("Repeat the new password", "confirm", "new-password") +
      '<div><button class="btn primary" type="submit">' + (pw.set ? "Change password" : "Set password") + '</button></div><p class="meta" id="password-relogin">Saving signs out every browser, this one too, and every phone that signed in with the password</p>' +
      '<details><summary>Forgot your password?</summary><p class="meta">Run <span class="mono cmd">notesmcp --reset-password</span> on the computer that runs NotesMCP.</p></details></div></form>';
  }
  // Sign-in codes: after the password, a code from an authenticator app (or a recovery code).
  var CODE_INPUT = '<input class="field mono s-f3407a8" name="code" autocomplete="one-time-code" autocapitalize="none" spellcheck="false" maxlength="20" required>';
  function paintCodes(f, st) {
    f.setAttribute("data-step", st.on ? "off" : "start");
    f.innerHTML = st.on
      ? '<div class="set-pad"><h3 class="h2" id="h-codes">Sign-in codes</h3><p class="meta">On: after the password, signing in asks for the code your authenticator app shows. ' + st.recovery_left + (st.recovery_left === 1 ? " recovery code" : " recovery codes") + " left.</p>" +
        field("Code from your app, or a recovery code", CODE_INPUT, "Turning codes off needs one, so someone at an open browser cannot.") +
        '<div><button class="btn danger" type="submit">Turn off sign-in codes</button></div></div>'
      : row('<span id="h-codes">Sign-in codes</span>', "Off. Signing in on the web or a phone can also ask for a six-digit code from an authenticator app.", '<button class="btn" type="submit">Set up</button>');
  }
  function paintCodesSetup(f, s) {
    f.setAttribute("data-step", "confirm");
    f.innerHTML = '<div class="set-pad"><h3 class="h2" id="h-codes">Set up sign-in codes</h3>' +
      '<p class="meta">In your authenticator app, add an account and scan this code.</p><div>' + s.qr_svg + "</div>" +
      '<details><summary>Cannot scan?</summary><p class="meta">Type this key instead: <span class="mono" translate="no">' + NM.esc(s.secret.replace(/(.{4})/g, "$1 ").trim()) + "</span></p></details>" +
      field("The six-digit code the app shows now", CODE_INPUT) +
      '<div class="hstack"><button class="btn primary" type="submit">Turn on sign-in codes</button><button type="button" class="btn quiet" data-codes-cancel>Cancel</button></div></div>';
    NM.fillIn(f.firstChild);
    f.elements.code.focus();
    // Nothing is on until a code is confirmed, so leaving needs no request.
    f.querySelector("[data-codes-cancel]").addEventListener("click", function () { clearMessages(); paintCodes(f, { on: false }); f.querySelector("button").focus(); });
  }
  function paintRecovery(f, codes) {
    f.setAttribute("data-step", "done");
    f.innerHTML = '<div class="set-pad"><h3 class="h2" id="h-codes">Sign-in codes are on</h3>' +
      '<p class="meta"><b>Save these recovery codes now; they are not shown again.</b> Each one signs in once instead of an app code, if you lose your phone.</p>' +
      '<ul class="mono set-codes" translate="no">' + codes.map(function (c) { return "<li>" + NM.esc(c) + "</li>"; }).join("") + "</ul>" +
      '<div class="hstack wrap"><button class="btn" type="button" data-copy-codes>Copy codes</button><button class="btn primary" type="submit">I saved them</button></div></div>';
    f.querySelector("[data-copy-codes]").addEventListener("click", function () { NM.copyText(codes.join("\n"), "Copied " + codes.length + " recovery codes"); });
  }
  function codesStep(f, fail) {
    var step = f.getAttribute("data-step");
    var code = f.elements.code ? f.elements.code.value : "";
    var codes = NM.server.settings, call = {
      start: ["Setting up…", function () { return codes.setupSignInCodes().then(function (s) { return function () { paintCodesSetup(f, s); }; }); }],
      confirm: ["Checking…", function () { return codes.confirmSignInCodes(code).then(function (r) { return function () { paintRecovery(f, r.recovery_codes); }; }); }],
      off: ["Checking…", function () { return codes.signInCodesOff(code).then(function (st) { return function () { NM.toast("Turned off: sign-in codes"); paintCodes(f, st); }; }); }],
      done: ["Saving…", function () { return codes.signInCodes().then(function (st) { return function () { NM.toast("Turned on: sign-in codes"); paintCodes(f, st); }; }); }]
    }[step];
    working(f, call[0], call[1]).then(function (next) { if (next) next(); }).catch(fail);
  }

  /* ---------------- network and sign-in ---------------- */
  // Where NotesMCP can be reached from; the panel loads and saves itself.
  function paintNetwork() {
    pane.innerHTML = head("Network", "Where NotesMCP can be reached from.") + '<div id="reach-panel"></div>';
    NM.reach.mount($("reach-panel"), { first: false }).catch(fail);
  }
  function fetchAccess() {
    return Promise.all([NM.server.settings.security(), NM.server.settings.signInPassword(), NM.server.settings.signInCodes()]);
  }
  var GATES = [
    ["signed-in", "Everyone", "Every page asks for your password, on this computer too. Programs here still reach the API and MCP without a key."],
    ["this-computer", "Only other computers", "Pages open without signing in here. Settings always ask, and other computers always need a key or a sign-in."]
  ];
  // Everything about signing in: the password, the codes, who is asked, and signing browsers out.
  function paintSignIn(r) {
    var c = r[0];
    pane.innerHTML = head("Sign-in", "How you prove it is you, and who is asked.") + passwordForm(r[1]) +
      '<form id="codes-form" class="panel set-card" aria-labelledby="h-codes"></form>' +
      '<form id="access-form" class="panel set-card" data-save><div class="set-pad">' +
      '<fieldset class="set-fieldset"><legend><h3 class="h2">Who has to sign in?</h3></legend><div class="choices">' + choices("gate", GATES, c.require_master_key_for_dashboard ? "signed-in" : "this-computer") + "</div></fieldset>" +
      "<details><summary>Limit by website or address</summary>" +
      field("Websites allowed to use the API (one per line)", '<textarea class="field s-1b6873a" name="origins" rows="3">' + NM.esc(c.allowed_origins.join("\n")) + "</textarea>", "Technical name: CORS origins. Leave empty to allow only pages served by NotesMCP itself.") +
      field("Only these computers (one per line)", '<textarea class="field s-1b6873a" name="ips" rows="3">' + NM.esc(c.allowed_ips.join("\n")) + "</textarea>", "Technical name: IP addresses or CIDR ranges. Leave empty to allow every address.") +
      '<label class="s-f74eb22"><input type="checkbox" name="proxy"' + (c.trust_proxy_headers ? " checked" : "") + "> I run NotesMCP behind a proxy on this computer</label>" +
      '<span class="meta">Technical name: trust X-Forwarded-For. Turn it on only if a proxy you control forwards the real visitor address.</span></details></div>' + NM.saveFoot + "</form>" +
      '<section class="panel set-card">' + row("Signed-in browsers", "Lost a device? API keys keep working.", '<button type="button" class="btn danger" data-sign-out-all aria-haspopup="dialog">Sign out every browser…</button>') + "</section>";
    paintCodes($("codes-form"), r[2]);
  }

  /* ---------------- keys ---------------- */
  function confirmRevoke(label, prefix) {
    var dlg = $("revoke-dialog");
    dlg.innerHTML = '<h2 class="h2 u-dialog-title" id="revoke-dialog-h">Revoke ' + NM.esc(label) + "'s key?</h2>" +
      '<p class="meta u-my-8-12">Its next call fails straight away. Anything still using <span class="mono">' + NM.esc(prefix) + '</span> stops until it gets a new key. This cannot be undone.</p>' +
      '<label class="s-fae00db"><span>Type <b>' + NM.esc(label) + '</b> to confirm</span><input class="field" id="revoke-type" autocomplete="off"></label>' +
      '<div class="dialog-actions"><button type="button" class="btn quiet" data-revoke-cancel>Cancel</button><button type="button" class="btn danger" data-revoke-go data-prefix="' + NM.esc(prefix) + '" data-label="' + NM.esc(label) + '" disabled>Revoke key</button></div>';
    $("revoke-type").addEventListener("input", function () { dlg.querySelector("[data-revoke-go]").disabled = this.value.trim() !== label; });
    dlg.showModal();
    $("revoke-type").focus();
  }
  // Ending every signed-in browser also ends this one, so it asks first (the same dialog as Revoke).
  function confirmSignOutAll() {
    var dlg = $("revoke-dialog");
    dlg.innerHTML = '<h2 class="h2 u-dialog-title" id="revoke-dialog-h">Sign out every browser, this one included?</h2>' +
      '<p class="meta u-my-8-12">Each one, and every phone that signed in with the password, has to sign in again. Other API keys, such as a phone paired with the QR code, keep working.</p>' +
      '<div class="dialog-actions"><button type="button" class="btn quiet" data-revoke-cancel>Cancel</button><button type="button" class="btn danger" data-sign-out-go>Sign out every browser</button></div>';
    dlg.showModal();
    dlg.querySelector("[data-revoke-cancel]").focus();
  }
  var KIND_CHOICES = [
    ["agent", "An AI tool", "Claude or another agent. Its changes are applied and shown for you to Keep or Revert."],
    ["person", "An app I use myself", "Like your phone. Its changes apply directly and count as yours."]
  ];
  // Scopes in the words of what a key may do; the table shows the same words.
  var SCOPE_CHOICES = [
    ["read", "Read only", "Finds and reads notes and tasks. Changes nothing."],
    ["write", "Read and change", "Also adds, edits and completes items."],
    ["admin", "Everything", "Also manages keys, sources and settings. It cannot be limited to projects."]
  ];
  function fetchKeys() {
    return Promise.all([NM.server.settings.apiKeys(), NM.server.projects.all(), NM.server.settings.connectedApps()]).then(function (r) {
      return Object.assign({}, r[0], { apps: r[2], projects: r[1].items.filter(function (p) { return !p.archived; }) });
    });
  }
  var keyData = null, showDead = false;
  function editLimits(prefix) {
    var key = keyData.items.filter(function (k) { return k.prefix === prefix; })[0];
    var app = keyData.apps.items.filter(function (a) { return a.key_prefix === prefix; })[0];
    if (app) key = Object.assign({ label: app.name }, app);
    if (!key) return;
    var dlg = $("limits-dialog");
    dlg.innerHTML = '<form id="limits-form" data-prefix="' + NM.esc(prefix) + '"><h2 class="h2 u-dialog-title" id="limits-dialog-h">What ' + NM.esc(key.label) + " can reach</h2>" + NM.keyLimits.fields(keyData, key, false) +
      '<p class="meta">' + (app ? "Its next call uses these limits." : "The key keeps its token; its next call uses these limits.") + '</p><div class="dialog-actions"><button type="button" class="btn quiet" data-limits-cancel>Cancel</button><button type="submit" class="btn primary">Save limits</button></div></form>';
    dlg.showModal();
  }
  var SCOPE_WORDS = SCOPE_CHOICES.reduce(function (m, c) { m[c[0]] = c[1]; return m; }, {});
  function openMint() {
    var dlg = $("mint-dialog");
    dlg.innerHTML = '<form id="mint-form" class="set-form"><h2 class="h2 u-dialog-title" id="mint-h">New key</h2>' +
      field("Name", '<input class="field" name="label" autocomplete="off" required placeholder="Claude on my laptop">') +
      '<fieldset class="set-fieldset" id="mint-kind"><legend class="u-weight-500">Who uses it?</legend><div class="choices">' + choices("kind", KIND_CHOICES, "agent") + "</div></fieldset>" +
      '<fieldset class="set-fieldset" id="mint-scope"><legend class="u-weight-500">What may it do?</legend><div class="choices">' + choices("scope", SCOPE_CHOICES, "write") + "</div></fieldset>" +
      '<details class="mint-limits" data-limits-more><summary>Limit to some projects or actions</summary>' + NM.keyLimits.fields(keyData, null, false) + "</details>" +
      field("Expires", '<select class="field" name="days"><option value="">Never</option><option value="30">In 30 days</option><option value="90">In 90 days</option><option value="365">In a year</option></select>') +
      '<p class="due-over" role="alert" data-form-err></p>' +
      '<div class="dialog-actions"><button type="button" class="btn quiet" data-mint-cancel>Cancel</button><button type="submit" class="btn primary">Create key</button></div></form>';
    dlg.showModal();
    dlg.querySelector("input[name=label]").focus();
  }
  /* How an app that signs in by itself connects: the address to give it, or why there is none yet. */
  function appsLead(apps) {
    return apps.address ? '<p class="app-address"><span>An app that can sign in by itself needs only this address:</span><span class="mono" data-app-address>' + NM.esc(apps.address) + '</span><button type="button" class="btn quiet" data-copy-address>Copy address</button></p>'
      : '<p class="meta">' + NM.esc(apps.off_reason) + ' <a class="link" href="/settings?tab=network">Network</a></p>';
  }
  function reachOf(a) { return a.projects_gone ? "No projects" : a.reach || "Every project"; }
  /* What sets one app apart from another of the same name. */
  function appSummary(a) {
    return [SCOPE_WORDS[a.scope] || a.scope, reachOf(a), "connected " + NM.ago(a.created_at)].join(" · ");
  }
  function appsTable(apps) {
    if (!apps.items.length) return "";
    return '<div class="set-top connected-apps"><div><h2 class="h2 set-title">Connected apps</h2><p class="meta">Apps you allowed to sign in. Keep or revert their changes in Review.</p></div></div>' +
      '<div class="panel u-scroll-x"><table class="grid stack-grid key-grid"><thead><tr><th>App</th><th>May do</th><th>Last used</th><th>Connected</th><th><span class="sr-only">Actions</span></th></tr></thead><tbody data-app-rows>' + apps.items.map(function (a) {
        var state = a.works ? "Signs in through " + a.return_to : a.projects_gone ? "Stopped: the projects it was limited to are gone. Edit its limits to let it back in." : "Stopped when the public address changed. Connect it again from the app.";
        return '<tr data-app="' + NM.esc(a.id) + '"><td><b>' + NM.esc(a.name) + '</b><div class="meta">' + NM.esc(state) + "</div>" + '<div class="meta" data-key-reach>' + NM.esc(reachOf(a)) + "</div></td><td>" + NM.esc(SCOPE_WORDS[a.scope] || a.scope) + "</td><td>" + NM.cellLabel("Last used") + (a.last_used_at ? NM.esc(NM.ago(a.last_used_at)) : '<span class="muted">Never</span>') + "</td><td>" + NM.cellLabel("Connected") + NM.esc(NM.ago(a.created_at)) +
          '</td><td><button type="button" class="btn quiet row-more" data-key-more aria-haspopup="menu" aria-label="Actions for ' + NM.esc(a.name) + '">' + NM.MORE_ICON + '</button><span hidden><button type="button" data-edit-limits="' + NM.esc(a.key_prefix) + '"></button><button type="button" data-app-disconnect="' + NM.esc(a.id) + '" data-label="' + NM.esc(a.name) + '"></button></span></td></tr>';
      }).join("") + "</tbody></table></div>";
  }
  function confirmDisconnect(name, id) {
    var app = keyData.apps.items.find(function (a) { return a.id === id; });
    var dlg = $("revoke-dialog");
    dlg.innerHTML = '<h2 class="h2 u-dialog-title" id="revoke-dialog-h">Disconnect ' + NM.esc(name) + '?</h2><p>' + NM.esc(appSummary(app)) + '</p><p class="meta u-my-8-12">It loses access at once. To use it again, connect it from the app and allow it here.</p>' +
      '<div class="dialog-actions"><button type="button" class="btn quiet" data-revoke-cancel>Cancel</button><button type="button" class="btn danger" data-app-disconnect-go="' + NM.esc(id) + '" data-label="' + NM.esc(name) + '">Disconnect</button></div>';
    dlg.showModal();
  }
  function paintKeys(d) {
    keyData = d;
    // A phone in use is listed under Phone; a revoked one stays with the other revoked keys.
    var items = d.items.filter(function (k) { return !k.phone || k.revoked_at || k.expired; });
    var html = head("API keys", 'One for each AI tool or app that connects from another computer. Your phones are under <a class="link" href="/settings?tab=phone">Phone</a>.', '<button type="button" class="btn primary" data-mint-open>New key</button>');
    html += appsLead(d.apps);
    if (d.apps.allowlist_note) html += '<p class="meta">' + NM.esc(d.apps.allowlist_note) + "</p>";
    if (d.fence_notice) html += '<p class="status-chip" id="fence-notice" role="status" title="' + NM.esc(d.fence_notice) + '"><span>' + NM.esc(d.fence_notice) + "</span></p>";
    if (minted) html += '<div class="panel s-ec21eec"><b>New key for ' + NM.esc(minted.label) + '</b><p class="muted">Copy it now. It is shown once.</p><textarea class="field mono key-token" rows="2" readonly aria-label="New API key">' + NM.esc(minted.token) + '</textarea><button type="button" class="btn u-mt-8" data-key-copy data-label="' + NM.esc(minted.label) + '">Copy key</button></div>';
    // Revoked and expired keys wait behind one button, so the keys that work are what the table shows.
    var dead = items.filter(function (k) { return k.revoked_at || k.expired; });
    var shown = showDead ? items : items.filter(function (k) { return !(k.revoked_at || k.expired); });
    var deadWord = dead.some(function (k) { return !k.revoked_at; }) ? "revoked and expired" : "revoked";
    var deadBtn = dead.length ? '<button type="button" class="btn quiet u-mt-8" data-show-dead aria-expanded="' + showDead + '">' + (showDead ? "Hide " + deadWord : "Show " + deadWord + " (" + dead.length + ")") + "</button>" : "";
    var rows = shown.map(function (k) {
      var dead = k.revoked_at || k.expired;
      var reach = k.reach;
      var more = dead ? "" : '<button type="button" class="btn quiet row-more" data-key-more aria-haspopup="menu" aria-label="Actions for ' + NM.esc(k.label) + '">' + NM.MORE_ICON + "</button><span hidden>" +
        (k.kind === "agent" ? '<button type="button" data-edit-limits="' + NM.esc(k.prefix) + '"></button>' : "") + '<button type="button" data-revoke="' + NM.esc(k.prefix) + '" data-label="' + NM.esc(k.label) + '"></button></span>';
      return '<tr data-key="' + NM.esc(k.prefix) + '"' + (dead ? ' class="s-7bdef09"' : "") + "><td><b>" + NM.esc(k.device_name || k.label) + '</b><div class="mono meta">' + NM.esc(k.prefix) + "</div>" + (reach ? '<div class="meta" data-key-reach>' + NM.esc(reach) + "</div>" : "") + "</td><td>" + NM.esc(SCOPE_WORDS[k.scope] || k.scope) + '<div class="meta">' + (k.kind === "person" ? "Your app" : "AI tool") + "</div></td><td>" + NM.cellLabel("Last used") + (k.last_used_at ? NM.esc(NM.ago(k.last_used_at)) : '<span class="muted">Never</span>') + "</td><td>" + NM.cellLabel("Expires") + (k.revoked_at ? "Revoked" : k.expires_at ? '<span title="' + NM.esc(NM.day(k.expires_at)) + '">' + NM.esc(NM.until(k.expires_at)) + "</span>" : "Never") + "</td><td>" + more + "</td></tr>";
    }).join("");
    var table = function (body) { return '<div class="panel u-scroll-x"><table class="grid stack-grid key-grid"><thead><tr><th>Key</th><th>May do</th><th>Last used</th><th>Expires</th><th><span class="sr-only">Actions</span></th></tr></thead><tbody data-key-rows>' + body + "</tbody></table></div>" + deadBtn; };
    var rest = shown.length ? "" : dead.length ? '<div class="empty">No keys in use.</div>' + deadBtn : '<div class="empty">No keys yet. Make one for each AI tool or app that connects from another computer.</div>';
    // A refresh keeps the rows that did not change: the pane is matched with the old rows in place, then the rows are.
    var old = pane.querySelector("tbody[data-key-rows]");
    var apps = appsTable(d.apps);
    if (!old || !shown.length) { pane.innerHTML = html + (shown.length ? table(rows) : rest) + apps; return; }
    var kept = Array.prototype.filter.call(old.children, function (r) { return !r.classList.contains("row-out"); }).map(function (r) { return r.outerHTML; }).join("");
    NM.reconcile(pane, html + table(kept) + apps);
    NM.reconcile(pane.querySelector("tbody[data-key-rows]"), rows);
  }

  /* ---------------- master key ---------------- */
  function fetchMaster() {
    return NM.server.settings.masterKey();
  }
  function paintMaster(m) {
    var file = '<span class="mono">' + NM.esc(m.path || "master.key") + "</span>";
    var top = head("Master key", "Encrypts your saved source sign-ins.");
    // The variable wins at every start, so the server refuses a rotation: the card is information only.
    if (m.source === "env") {
      pane.innerHTML = top + '<section class="panel set-card"><div class="set-pad"><p>Read from the <span class="mono">NOTESMCP_MASTER_KEY</span> setting where NotesMCP starts.</p><p class="meta">To change it, change that setting, restart, and enter your source credentials again.</p></div></section>';
      return;
    }
    var auto = m.source === "auto";
    pane.innerHTML = top + '<section class="panel set-card"><div class="set-pad"><h3 class="h2">' + (auto ? "Made by NotesMCP" : "Your own key") + '</h3><p class="meta">Kept in ' + file + ". Anyone who can read that file can open your saved sign-ins.</p>" +
      // On a phone the notice above is one line with no button of its own.
      (auto ? '<div class="phone-only"><button type="button" class="btn quiet" data-auto-key-hide>Hide this warning for a week</button></div>' : "") + "</div>" +
      '<div data-master-ask>' + row(auto ? "Use your own key" : "Change the key", "Signs every browser out, this one too.", '<button type="button" class="btn" data-master-open>Change key…</button>') + "</div>" +
      '<form id="master-form" hidden><div class="set-pad"><h3 class="h2">Change the master key</h3>' +
      secret("Current master key", "current", "off") + secret("New master key", "new_key", "new-password") + secret("Repeat the new key", "confirm", "new-password") +
      '<p class="meta">Every saved sign-in is encrypted again with the new key.</p><div class="hstack wrap"><button class="btn danger" type="submit">Change key and sign everyone out</button><button type="button" class="btn quiet" data-master-cancel>Cancel</button></div></div></form></section>';
  }
  function masterForm(open) {
    var f = $("master-form"), ask = pane.querySelector("[data-master-ask]");
    f.hidden = !open; ask.hidden = open;
    if (!open) { f.reset(); clearFieldErrors(f); ask.querySelector("button").focus(); return; }
    NM.fillIn(f);
    f.elements.current.focus();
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
    pane.innerHTML = head("Appearance") + '<section class="panel set-card">' +
      row("Theme", '<span id="theme-note">This browser only.</span>', '<div class="seg" id="theme-seg" role="group" aria-label="Theme">' +
        [["light", "Light"], ["dark", "Dark"], ["system", "System"]].map(function (t) { return '<button type="button" data-theme-set="' + t[0] + '" aria-pressed="' + (cur === t[0]) + '">' + t[1] + "</button>"; }).join("") + "</div>") +
      row("Palette", '<span id="palette-note" role="status">' + paletteNote(pal) + "</span>", '<div class="seg" id="palette-seg" role="group" aria-label="Palette">' +
        PALETTES.map(function (p) { return '<button type="button" data-palette-set="' + p[0] + '" aria-pressed="' + (pal === p[0]) + '"><i class="swatch swatch-' + p[0] + '" aria-hidden="true"></i>' + p[1] + "</button>"; }).join("") + "</div>") + "</section>" +
      '<section class="panel set-card" aria-labelledby="h-tabs"><div class="set-pad"><h3 class="h2" id="h-tabs">Phone bottom bar</h3><div id="tab-picker"></div></div></section>';
    NM.wireTabPicker(document.getElementById("tab-picker"));
    NM.ink.sync(pane, true);
  }
  function paletteNote(p) { return NM.esc(PALETTES.filter(function (c) { return c[0] === p; })[0][2]) + " Every device you sign in from."; }
  // Only the pressed state changes, so the highlight slides and the button you pressed keeps the focus.
  function press(attr, value) {
    pane.querySelectorAll("[" + attr + "]").forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute(attr) === value)); });
    NM.ink.sync(pane);
  }

  var ZONE_SOURCE = { setting: "set where NotesMCP starts", detected: "from this computer", fallback: "because this computer's zone could not be found" };
  function fetchData() {
    return Promise.all([NM.server.sources.syncRules(), NM.navCounts(), NM.server.settings.update(), NM.server.settings.database()]);
  }
  function paintData(both) {
    var r = both[0], nav = both[1], update = both[2], db = both[3];
    var keep = r.archive_retention_days ? "Archived local items are deleted for good after " + r.archive_retention_days + " days." : "Archived items are kept until you delete them.";
    pane.innerHTML = head("Data") + '<section class="panel set-card">' +
      row("Export", '<span id="export-lede">Everything you keep in NotesMCP, as one JSON file.</span>', '<a class="btn" id="export-link" href="' + NM.server.urls.export() + '" download>Download JSON</a>') +
      '<details class="set-more"><summary>What is included</summary><p class="meta">One JSON file with your items (archived ones too), projects, tags, dependencies, links, old titles, pins, priorities, assignees, project updates, saved views, plans, repeat rules, project targets, project stars, project people, attachment details, agent rules, record types with their version history, records and their links to items, and the comments kept on local items and records. The attached files themselves, change history and stored source payloads are not in it; for a copy of the database run <span class="mono">notesmcp --backup FILE</span> on the server and copy the attachments folder beside it.</p></details></section>' +
      // Read-only: each is set where NotesMCP starts, so the list states them and says where.
      '<section class="panel set-card" id="server-config" aria-labelledby="h-server-config"><div class="set-pad"><h3 class="h2" id="h-server-config">This server</h3><dl class="config-list">' +
      '<dt>Time zone</dt><dd id="zone-note">' + NM.esc(nav.timezone) + ", " + (ZONE_SOURCE[nav.timezone_source] || "") + ". Today, overdue and due today follow it.</dd>" +
      '<dt>Database</dt><dd id="db-note"><span class="mono">' + NM.esc(db.database) + "</span></dd>" +
      "<dt>Archive</dt><dd>" + NM.esc(keep) + "</dd></dl>" +
      '<details><summary>How to change these</summary><p class="meta">Set <span class="mono">NOTESMCP_TIMEZONE</span>, <span class="mono">NOTESMCP_DATABASE_URL</span> or <span class="mono">NOTESMCP_ARCHIVE_RETENTION_DAYS</span>, then restart.</p></details></div></section>' +
      NM.appUpdate.panels(update);
    NM.appUpdate.wire(pane, update, load);
  }
  function focusOn(sel) { var el = pane.querySelector(sel); if (el) el.focus(); }
  function remindersTab() {
    var R = NM.reminders, s = R.settings(), perm = R.permission();
    var html = head("Reminders", "Browser notifications for tasks with a time, while NotesMCP is open in a tab. The Android app sets its own.");
    // A blocked browser answers "no" without asking again, so neither Turn on nor a test can work.
    var note = perm === "unsupported" ? '<div class="set-note"><span><b>This browser cannot show notifications.</b> Open NotesMCP in another browser to get reminders.</span></div>' :
      perm === "denied" ? '<div class="set-note"><span><b>Your browser blocks notifications from this site.</b> Allow them in the site settings, then reload.</span><button type="button" class="btn" id="rem-reload">Reload</button></div>' : "";
    if (note) html += '<section class="panel set-card"><div class="set-pad" id="rem-state" role="status">' + note + "</div></section>";
    if (!note || s.on) html += '<section class="panel set-card">' + row("Reminders", '<span id="rem-state-line" role="status">' + (s.on ? "On" : "Off. Give a task a time when you add it, like <span class=\"mono\">Call Sam !14:00</span>.") + "</span>",
      s.on ? (note ? "" : '<button type="button" class="btn" id="rem-test">Send a test</button>') + '<button type="button" class="btn" id="rem-off" aria-label="Turn off reminders">Turn off</button>' : '<button type="button" class="btn primary" id="rem-on" aria-label="Turn on reminders">Turn on</button>') +
      (s.on ? row('<label for="rem-lead">Remind me</label>', "Saved as soon as you choose.", '<select class="field" id="rem-lead">' + R.LEADS.map(function (l) { return '<option value="' + l[0] + '"' + (s.lead === l[0] ? " selected" : "") + ">" + l[1] + "</option>"; }).join("") + "</select>") : "") + "</section>";
    pane.innerHTML = html;
    return Promise.resolve();
  }
  /* ---------------- agents: how many conversations run, how long an idle one stays ---------------- */
  function fetchAgentLimits() { return NM.server.agentConversations.limits(); }
  function paintAgentLimits(l) {
    pane.innerHTML = head("Agents", "Limits for every agent, here and in the Android app. Each conversation runs its own copy of the agent.") + '<form id="agent-limits-form" class="panel set-card" data-save>' +
      row('<label for="at-once">Conversations at once</label>', "For each agent, 1 to 10. Others wait their turn.", '<input class="field number-field" id="at-once" name="at_once" type="number" inputmode="numeric" min="1" max="10" required value="' + l.at_once + '">') +
      row('<label for="idle-minutes">Stop an idle conversation after</label>', "1 to 1440 minutes. It picks up where it left off on its next message.", '<input class="field number-field" id="idle-minutes" name="idle_minutes" type="number" inputmode="numeric" min="1" max="1440" required value="' + l.idle_minutes + '"><span class="meta">minutes</span>') +
      NM.saveFoot + "</form>";
  }
  var refresh = NM.page({
    host: function () { return $("err"); },
    load: function () { return FETCH[tab] ? FETCH[tab]() : Promise.resolve(); },
    render: function (r) { PAINT[tab](r); restoreDraft(); markTabs(); },
    failed: fail,
    when: function () { return (tab === "keys" || tab === "sources" || tab === "webhooks" || tab === "automations") && !busy(); },
    every: 30000,
  });
  var load = refresh.load;
  var FETCH = { agents: fetchAgentLimits, profile: fetchProfile, phone: NM.phoneTab.load, mcp: fetchMcp, sources: fetchSources, signin: fetchAccess, keys: fetchKeys, master: fetchMaster, data: fetchData, webhooks: NM.webhooksTab.load, automations: NM.automationsTab.load };
  var PAINT = { agents: paintAgentLimits, profile: paintProfile, phone: function (d) { NM.phoneTab.paint(pane, d); }, mcp: paintMcp, sources: paintSources, network: paintNetwork, signin: paintSignIn, keys: paintKeys, master: paintMaster, data: paintData, reminders: remindersTab, appearance: appearance, webhooks: function (d) { NM.webhooksTab.paint(pane, d, load); }, automations: function (d) { NM.automationsTab.paint(pane, d, load); } };
  function show(t, opened) {
    if (tab === "webhooks" && t !== "webhooks") NM.webhooksTab.leave();
    if (tab === "automations" && t !== "automations") NM.automationsTab.leave();
    if (tab === "phone" && t !== "phone") NM.phoneTab.leave();
    keepDraft();
    document.body.classList.remove("settings-list");
    var step = pane.firstChild && tab !== t && !vertical.matches ? 1 : 0; // on a phone a page opens over the list
    tab = t; clearMessages(); sourcesShown = null;
    document.querySelectorAll("#tabs .tab").forEach(function (b) {
      var on = b.getAttribute("data-tab") === t;
      if (vertical.matches) b.setAttribute("aria-selected", String(on));
      b.tabIndex = on ? 0 : -1; // roving tabindex: one Tab stop, arrow keys move between tabs
      if (on) pane.setAttribute("aria-labelledby", b.id);
    });
    // The URL names the tab, so a reload or a shared link opens it again.
    var url = new URL(location.href);
    url.searchParams.set("tab", t);
    if (t !== "sources") url.searchParams.delete("source");
    if (url.href !== location.href) history[opened ? "pushState" : "replaceState"](opened ? { settingsList: true } : history.state, "", url.pathname + url.search + url.hash);
    pane.innerHTML = '<div class="skeleton s-dc39b8f"></div>';
    if (!step) { NM.watchSkeleton(pane.firstChild); return load(); }
    return load().then(function () { if (tab === t) NM.swapIn(pane, step); });
  }
  /* Below two panes the tabs are a list of their own, each with what it is set to; a tab opens over it. */
  function showList() {
    keepDraft();
    if (tab === "webhooks") NM.webhooksTab.leave();
    if (tab === "automations") NM.automationsTab.leave();
    if (tab === "phone") NM.phoneTab.leave();
    pane.innerHTML = ""; clearMessages();
    var left = tab;
    tab = "";
    document.body.classList.add("settings-list");
    document.querySelectorAll("#tabs .tab").forEach(function (b) { b.tabIndex = 0; });
    markTabs(); listValues();
    if (left) document.getElementById("tab-" + left).focus({ preventScroll: true });
  }
  function listValues() {
    var S = NM.server.settings, count = function (n, none) { return n ? String(n) : none; };
    var put = function (t, text) { document.querySelector("#tab-" + t + " .tab-value").textContent = text; };
    put("appearance", { light: "Light", dark: "Dark", system: "System" }[NM.themeChoice()]);
    put("reminders", NM.reminders.settings().on ? "On" : "Off");
    // Each is a hint beside its row: one that cannot be read leaves the row without it, and its page says why.
    var fill = function (t, ask, words) { ask.then(function (r) { put(t, words(r)); }, function () { put(t, ""); }); };
    fill("sources", S.sources(), function (r) { return count(r.items.filter(function (s) { return s.fields.length && sourceState(s).label; }).length, "None"); });
    fill("webhooks", S.webhooks(), function (r) { return count(r.items.length, "None"); });
    fill("automations", NM.server.automations.list(), function (r) { return count(r.items.filter(function (a) { return a.enabled; }).length, "None on"); });
    fill("signin", S.signInPassword(), function (r) { return r.set ? "Password set" : "No password"; });
    fill("network", S.reach(), function (r) { return { local: "This computer", home: "Home network", internet: "The internet" }[r.mode]; });
    var allKeys = S.apiKeys();
    fill("phone", allKeys, function (r) { return count(NM.phoneTab.count(r.items), "None"); });
    fill("keys", allKeys, function (r) { return count(r.items.filter(function (k) { return !k.phone && !k.revoked_at && !k.expired; }).length, "None"); });
  }
  $("settings-back").addEventListener("click", function (e) {
    e.preventDefault();
    if (history.state && history.state.settingsList) { history.back(); return; }
    history.replaceState(history.state, "", "/settings");
    showList();
  });
  function byAddress() {
    var t = new URLSearchParams(location.search).get("tab");
    if (!PAINT[t] && !vertical.matches) showList(); else show(PAINT[t] ? t : "profile");
  }
  window.addEventListener("popstate", byAddress);

  // The tab that is open reloads through the wrapper, so an answer for a tab you have left never draws over the one you are on.
  function mcp() { return load(); }
  function sources() { sourcesShown = null; return load(); }
  function keys() { return load(); }

  // With room for two panes the tabs are a vertical list (the arrow keys are handled by NM's shared tablist keys).
  var vertical = NM.atLeast("panes");
  // Beside a page they are tabs, walked with the arrow keys; as a page of their own they are a list of buttons.
  function orient() {
    var list = $("tabs"), wide = vertical.matches;
    list.setAttribute("role", wide ? "tablist" : "navigation");
    if (wide) list.setAttribute("aria-orientation", "vertical"); else list.removeAttribute("aria-orientation");
    list.querySelectorAll(".tab").forEach(function (b) {
      if (wide) { b.setAttribute("role", "tab"); b.setAttribute("aria-selected", String(b.getAttribute("data-tab") === tab)); } else { b.removeAttribute("role"); b.removeAttribute("aria-selected"); }
    });
  }
  orient();
  // Turning a tablet or widening the window from the list opens the first page beside it.
  if (vertical.addEventListener) vertical.addEventListener("change", function () { orient(); if (vertical.matches && !tab) show("profile"); });

  // Limits are for agent keys below Everything; any other key reaches all its scope allows.
  document.addEventListener("change", function (e) {
    var form = (e.target.name === "kind" || e.target.name === "scope") && e.target.closest("#mint-form");
    if (!form) return;
    var more = form.querySelector("[data-limits-more]"), hide = form.elements.kind.value !== "agent" || form.elements.scope.value === "admin";
    if (more.hidden && !hide) NM.fillIn(more);
    more.hidden = hide;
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
    var rem = e.target.closest("#rem-on, #rem-off, #rem-test, #rem-reload");
    if (rem) {
      if (rem.id === "rem-reload") { location.reload(); return; }
      if (rem.id === "rem-off") { NM.reminders.disable(); remindersTab(); focusOn("#rem-on"); return; }
      if (rem.id === "rem-test") { new window.Notification("NotesMCP reminders are on", { body: "You will see this when a task is about to be due." }); return; }
      NM.reminders.enable(NM.reminders.settings().lead).then(function () { remindersTab(); focusOn("#rem-off"); });
      return;
    }
    var t = e.target.closest("[data-tab]");
    if (t) { show(t.getAttribute("data-tab"), !tab); return; }
    if (e.target.closest("[data-show-dead]")) { showDead = !showDead; paintKeys(keyData); pane.querySelector("[data-show-dead]").focus(); return; }
    var more = e.target.closest("[data-key-more]");
    if (more) { NM.rowMenu(more, "Key actions", (more.nextElementSibling.querySelector("[data-edit-limits]") ? [["edit-limits", "Edit limits"]] : []).concat([more.nextElementSibling.querySelector("[data-app-disconnect]") ? ["app-disconnect", "Disconnect…"] : ["revoke", "Revoke…"]])); return; }
    var lim = e.target.closest("[data-edit-limits]");
    if (lim) { editLimits(lim.getAttribute("data-edit-limits")); return; }
    if (keyData && NM.keyLimits.click(e, keyData.projects)) return;
    if (e.target.closest("[data-mint-open]")) { openMint(); return; }
    if (e.target.closest("[data-copy-address]")) { NM.copyText(keyData.apps.address, "Copied: " + keyData.apps.address); return; }
    var mdlg = $("mint-dialog");
    if (e.target.closest("[data-mint-cancel]") || e.target === mdlg) { mdlg.close(); return; }
    var ldlg = $("limits-dialog");
    if (e.target.closest("[data-limits-cancel]") || e.target === ldlg) { ldlg.close(); return; }
    var r = e.target.closest("[data-revoke]");
    if (r) { confirmRevoke(r.getAttribute("data-label"), r.getAttribute("data-revoke")); return; }
    var dis = e.target.closest("[data-app-disconnect]");
    if (dis) { confirmDisconnect(dis.getAttribute("data-label"), dis.getAttribute("data-app-disconnect")); return; }
    var dlg = $("revoke-dialog");
    if (e.target.closest("[data-revoke-cancel]") || e.target === dlg) { dlg.close(); return; }
    if (e.target.closest("[data-revoke-go]")) {
      var go = e.target.closest("[data-revoke-go]");
      go.disabled = true;
      NM.server.settings.revokeApiKey(go.getAttribute("data-prefix")).then(function () { dlg.close(); return keys(); }).then(function () { NM.toast("Revoked: " + go.getAttribute("data-label")); }).catch(function (err) { go.disabled = false; dlg.close(); fail(err); });
      return;
    }
    var end = e.target.closest("[data-app-disconnect-go]");
    if (end) {
      end.disabled = true;
      NM.server.settings.disconnectApp(end.getAttribute("data-app-disconnect-go")).then(function () { dlg.close(); return keys(); }).then(function () { NM.toast("Disconnected: " + end.getAttribute("data-label")); }).catch(function (err) { end.disabled = false; dlg.close(); fail(err); });
      return;
    }
    if (e.target.closest("[data-sign-out-all]")) { confirmSignOutAll(); return; }
    var out = e.target.closest("[data-sign-out-go]");
    if (out) {
      out.disabled = true;
      NM.server.settings.revokeSessions().then(function () { location.href = "/settings/login?next=/settings"; }).catch(function (err) { out.disabled = false; dlg.close(); fail(err); });
      return;
    }
    if (e.target.closest("[data-master-open]")) { masterForm(true); return; }
    if (e.target.closest("[data-master-cancel]")) { masterForm(false); return; }
    var mm = e.target.closest("[data-mcp-mode]");
    if (mm) { mcpMode = mm.getAttribute("data-mcp-mode"); showMcpConfig(); return; }
    if (e.target.closest("[data-mcp-copy]")) {
      var txt = $("mcp-json").textContent;
      NM.copyText(txt, "Copied.");
      return;
    }
    var th = e.target.closest("[data-theme-set]");
    if (th) { NM.setTheme(th.getAttribute("data-theme-set")); press("data-theme-set", NM.themeChoice()); return; }
    var pl = e.target.closest("[data-palette-set]");
    if (pl) {
      var was = document.documentElement.getAttribute("data-palette") || "graphite", v = pl.getAttribute("data-palette-set");
      var pick = function (p) { applyPalette(p); press("data-palette-set", p); $("palette-note").textContent = paletteNote(p); };
      pick(v);
      NM.server.settings.setAppearance(v).catch(function (err) {
        applyPalette(was);
        if (tab !== "appearance") { NM.showError(err); return; }
        pick(was);
        $("palette-note").textContent = "Not saved: " + err.message;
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
      if (!p) { p = document.createElement("p"); p.id = id; p.className = "due-over field-err"; p.setAttribute("role", "alert"); (el.closest("label, .set-field, .set-row") || el).after(p); }
      // The field is right above, so its technical name is left out and the reason reads as a sentence.
      var why = err.details.reason || err.message;
      p.textContent = why.charAt(0).toUpperCase() + why.slice(1) + (/[.!?]$/.test(why) ? "" : ".");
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
    if (!(f.hasAttribute("data-source") || ["me-form", "access-form", "mint-form", "limits-form", "password-form", "master-form", "codes-form", "agent-limits-form"].indexOf(f.id) >= 0)) return;
    e.preventDefault();
    clearMessages();
    clearFieldErrors(f);
    var fail = failIn(f);
    var S = NM.server.settings, el = f.elements;
    var save = function (word, call) { return working(f, word, call).catch(fail); };
    if (f.hasAttribute("data-source")) {
      var name = f.getAttribute("data-source"), sent = NM.sourceForm.read(f);
      if (sent.missing) { fail(sent.missing); return; }
      save("Testing…", function () { return S.connectSource(name, sent.values, sent.clear).then(function (r) { NM.toast(["Connected: " + NM.srcName(name) + " (" + r.latency_ms + " ms)."].concat(NM.saveNotes(r)).join(" ")); NM.refreshNav(); openSource = null; return sources(); }); });
    } else if (f.id === "me-form") {
      save("Saving…", function () { return S.setMe(el.name.value).then(function (r) { stored(f); if (!changed(el.name)) el.name.value = r.name; el.name.defaultValue = r.name; NM.toast(r.name ? "Saved: your name" : "Cleared: your name"); }); });
    } else if (f.id === "access-form") {
      var lines = function (v) { return v.split("\n").map(function (x) { return x.trim(); }).filter(Boolean); };
      save("Saving…", function () { return S.saveSecurity({ allowed_origins: lines(el.origins.value), allowed_ips: lines(el.ips.value), require_master_key_for_dashboard: el.gate.value === "signed-in", trust_proxy_headers: el.proxy.checked }).then(function () { stored(f); NM.toast("Saved: who has to sign in"); }); });
    } else if (f.id === "mint-form") {
      var days = el.days.value ? parseInt(el.days.value, 10) : null;
      var body = { label: el.label.value, scope: el.scope.value, kind: el.kind.value, expires_days: days };
      if (body.kind === "agent" && body.scope !== "admin") Object.assign(body, NM.keyLimits.read(f));
      save("Creating…", function () { return S.mintApiKey(body).then(function (m) {
        // Closing gives focus back to New key, so Copy takes it once the dialog has gone.
        var dlg = $("mint-dialog"), gone = new Promise(function (ok) { dlg.addEventListener("close", ok, { once: true }); });
        dlg.close();
        minted = m;
        return Promise.all([keys(), gone]);
      }).then(function () { minted = null; focusOn("[data-key-copy]"); }); });
    } else if (f.id === "limits-form") {
      save("Saving…", function () { return S.setKeyLimits(f.getAttribute("data-prefix"), NM.keyLimits.read(f)).then(function (k) { $("limits-dialog").close(); NM.toast("Limits saved: " + k.label); return keys(); }); });
    } else if (f.id === "codes-form") {
      codesStep(f, fail);
    } else if (f.id === "password-form") {
      save("Saving…", function () { return S.setSignInPassword({ current: el.current ? el.current.value : "", new_password: el.new_password.value, confirm: el.confirm.value }).then(function () { location.href = "/settings/login?next=/settings"; }); });
    } else if (f.id === "agent-limits-form") {
      save("Saving…", function () { return NM.server.agentConversations.setLimits({ at_once: parseInt(el.at_once.value, 10), idle_minutes: parseInt(el.idle_minutes.value, 10) }).then(function (l) {
        stored(f);
        NM.toast("Saved: " + l.at_once + " conversations at once, idle ones stop after " + l.idle_minutes + " min");
      }); });
    } else if (f.id === "master-form") {
      save("Changing…", function () { return S.changeMasterKey({ current: el.current.value, new_key: el.new_key.value, confirm: el.confirm.value }).then(function () { location.href = "/settings/login?next=/settings"; }); });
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

  // Settings opens on Profile, or on a phone on the list; a link may name any tab.
  tab = "";
  byAddress();
})();
