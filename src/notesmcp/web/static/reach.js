/* Where this NotesMCP can be reached from, start at sign-in, and connecting an AI tool.
   NM.reach.mount(el, {first}) draws it into Settings, Network (first=false) and into the steps that
   follow the first password (first=true: Network access, then AI tools, one at a time, each with
   one primary button that saves and moves on). NM.reach.mountAi(el) draws only the AI tools panel,
   for Settings › AI tools, from the same list of tools the server offers. */
(function () {
  "use strict";
  var MODES = [
    ["local", "This computer only", "Programs here need no key. Recommended unless you use NotesMCP from your phone or another computer."],
    ["home", "My home network", "Your phone and other computers on your Wi-Fi connect with a key. NotesMCP makes the phone's key now and shows a QR code. Traffic stays on your network, without HTTPS."],
    ["internet", "The internet", "Your notes become reachable from anywhere a key works. HTTPS and a key or a sign-in are always required."]
  ];
  var LABEL = { local: "This computer only", home: "My home network", internet: "The internet" };

  /* A tool that already uses a key keeps it (no new key piles up): say which key, and offer
     the choices as buttons. ``choices`` are {label, attrs, ask}: ``attrs`` are the data attributes the
     page's own handler acts on; a choice with ``ask`` (it turns the key in use off) asks first. */
  NM.keptKey = function (r, choices) {
    var used = r.kept.last_used_at ? ", last used " + NM.esc(NM.ago(r.kept.last_used_at)) : "";
    var asks = choices.filter(function (c) { return c.ask; })[0];
    return '<div class="kept-key" role="status"><p>Key in use: <span class="mono">' + NM.esc(r.kept.prefix) + "</span>" + used + '.</p><p class="meta">' + NM.esc(r.note) + "</p>" +
      '<div class="hstack wrap" data-kept-choices>' + choices.map(function (c) {
        return c.ask ? '<button type="button" class="btn" data-kept-ask>' + NM.esc(c.label) + "…</button>" : '<button type="button" class="btn" ' + c.attrs + ">" + NM.esc(c.label) + "</button>";
      }).join("") + "</div>" +
      (asks ? '<div class="kept-ask" data-kept-confirm hidden><p>' + NM.esc(asks.ask) + '</p><div class="hstack wrap"><button type="button" class="btn quiet" data-kept-cancel>Cancel</button><button type="button" class="btn danger" ' + asks.attrs + ">Replace key</button></div></div>" : "") + "</div>";
  };
  // A new key in place of the one shown (``data-replaces`` names it, so only that key is handed over).
  NM.keptKey.replaceAttrs = function (r, attrs) {
    return attrs + ' data-existing="replace" data-replaces="' + NM.esc(r.kept.prefix) + '"';
  };
  // An AI tool's one choice: a new key in place of the one in use (``attrs`` press the tool's button).
  NM.keptKey.replaceTool = function (r, attrs) {
    return { label: "Replace the key", attrs: NM.keptKey.replaceAttrs(r, attrs), ask: "Replace " + r.title + "'s key? The old key keeps working until " + r.title + " connects with the new setup text, then stops." };
  };
  document.addEventListener("click", function (e) {
    var ask = e.target.closest("[data-kept-ask], [data-kept-cancel]");
    if (!ask) return;
    var box = ask.closest(".kept-key"), asking = ask.hasAttribute("data-kept-ask");
    box.querySelector("[data-kept-choices]").hidden = asking;
    box.querySelector("[data-kept-confirm]").hidden = !asking;
    NM.fillIn(box.querySelector(asking ? "[data-kept-confirm]" : "[data-kept-choices]"));
    box.querySelector(asking ? "[data-kept-cancel]" : "[data-kept-ask]").focus();
  });

  function card(name, value, title, text, checked) {
    return '<label class="choice"><input type="radio" name="' + name + '" value="' + value + '"' + (checked ? " checked" : "") + "><span><b>" + NM.esc(title) + '</b><span class="meta">' + NM.esc(text) + "</span></span></label>";
  }

  function viaText(d, via) {
    return via === "domain" ? "NotesMCP gets a free certificate for it. Point the domain's DNS at your home address and forward ports 80 and 443 on your router to this computer. Saving downloads Caddy, which handles HTTPS, once."
      : "Point Cloudflare Tunnel, Tailscale Funnel or your reverse proxy at http://127.0.0.1:" + d.public_port + ", then paste the https address it gives you.";
  }
  function internetBlock(d) {
    var domainOk = d.internet_options.indexOf("domain") >= 0;
    var via = (domainOk && d.via) || (domainOk ? "domain" : "tunnel");
    var option = function (v, words) { return '<option value="' + v + '"' + (via === v ? " selected" : "") + ">" + words + "</option>"; };
    return '<div class="choice-sub" data-internet' + (d.mode === "internet" ? "" : " hidden") + ">" +
      '<div class="set-field"><label class="u-weight-500" for="reach-via">How it is reached</label><select class="field" id="reach-via" name="via" aria-describedby="reach-via-note">' + (domainOk ? option("domain", "My own domain") : "") + option("tunnel", "A tunnel I already use") + '</select><p class="meta" id="reach-via-note">' + NM.esc(viaText(d, via)) + "</p>" +
      (domainOk ? "" : '<p class="meta">An own domain needs ports 80 and 443, which this installation cannot open.</p>') + "</div>" +
      '<div class="set-field"><label class="u-weight-500" for="reach-url">Public address</label><input class="field" id="reach-url" name="public_url" type="url" inputmode="url" placeholder="https://notes.example.com" value="' + NM.esc(d.public_url || "") + '"></div>' +
      '<p class="due-over" role="alert" data-reach-error="public_url via"></p></div>';
  }

  function httpsBlock(d) {
    return d.https_problem && !d.restart_needed ? '<p class="due-over" role="alert" data-https-problem>' + NM.esc(d.https_problem) + "</p>" : "";
  }

  function restartBlock(d) {
    if (!d.restart_needed) return "";
    if (d.start_at_sign_in === null) return '<p class="meta" data-restart-note>Stop NotesMCP and start it again to use this.</p>';
    return '<div class="hstack wrap" data-restart-note><span class="meta">Restart NotesMCP to use this.</span><button type="button" class="btn" data-reach-restart>Restart now</button></div>';
  }

  function phoneBlock(r) {
    if (r.phone) {
      var p = r.phone;
      var others = p.other_addresses.length ? '<p class="meta">Other addresses of this computer: ' + p.other_addresses.map(function (a) { return '<span class="mono">' + NM.esc(a) + "</span>"; }).join(", ") + "</p>" : "";
      return '<div class="reach-phone"><div>' + p.qr_svg + '</div><div><p>In the NotesMCP app, open Connect and tap Scan. The phone connects to <span class="mono">' + NM.esc(p.address) + "</span>.</p>" + others +
        '<p class="meta">The key in this code is shown only now. Its changes apply directly, as yours.</p><button type="button" class="btn" data-reach-copy="' + NM.esc(p.link) + '">Copy link</button></div></div>';
    }
    return r.note ? '<p class="meta">' + NM.esc(r.note) + "</p>" : "";
  }

  function reachForm(d, first) {
    if (d.locked_by) {
      return '<p>' + NM.esc(LABEL[d.mode]) + '.</p><p class="meta">Set by <span class="mono">' + NM.esc(d.locked_by) + "</span> where NotesMCP starts. Change it there.</p>";
    }
    // In the first-run steps Continue saves, so the form has no Save button of its own.
    return "<form data-reach-form" + (first ? "" : " data-save") + '><div class="' + (first ? "" : "set-pad") + '"><fieldset class="set-fieldset"><legend class="sr-only">Where can NotesMCP be reached from?</legend><div class="choices">' +
      MODES.map(function (m) { return card("mode", m[0], m[1], m[2], d.mode === m[0]); }).join("") +
      internetBlock(d) + "</div></fieldset></div>" + (first ? "" : '<p class="set-pad" role="status" data-apps-note hidden></p>' + NM.saveFoot) + "</form>";
  }

  function aiBlock(clients, first) {
    // The first-run card already boxes its steps, so there the block has no card of its own.
    var h = first ? "h2" : "h3", box = first ? ['<section class="set-form ai-block"', "</section>"] : ['<section class="panel set-card"><div class="set-pad ai-block"', "</div></section>"];
    return box[0] + ' data-ai-place="here"><' + h + ' class="h2" tabindex="-1">Connect an AI tool</' + h + '>' +
      '<div class="hstack wrap"><div class="seg" role="group" aria-label="Where is the tool?"><button type="button" data-ai-where="here" aria-pressed="true">This computer</button><button type="button" data-ai-where="there" aria-pressed="false">Another computer</button></div><span class="meta" data-ai-help>' + AI_HELP.here + "</span></div>" +
      '<div data-ai-remote-only hidden><label class="hstack"><input type="checkbox" data-ai-direct> Apply its changes without review</label>' +
      // A key whose changes wait in Review may be limited; one acting as you may not (the server refuses).
      '<details class="mint-limits" data-ai-limits><summary>Limit to some projects or actions</summary><div data-ai-limits-body><p class="meta">Loading projects…</p></div></details></div>' +
      '<div class="hstack wrap ai-tools" role="group" aria-label="AI tool">' + clients.map(function (c) { return '<button type="button" class="btn" data-ai-tool="' + NM.esc(c.id) + '" aria-pressed="false">' + NM.esc(c.title) + "</button>"; }).join("") + "</div>" +
      '<div class="reach-out" aria-live="polite" data-ai-out></div>' + box[1];
  }
  var AI_HELP = { here: "No key needed: programs on this computer are trusted.", there: "Makes a key for the tool. Its changes wait in Review for you to keep or revert." };
  /* What the picked tool needs, right under it: its text here, or a button that makes its key for elsewhere. */
  function showTool(host, clients) {
    var on = host.querySelector('[data-ai-tool][aria-pressed="true"]'), out = host.querySelector("[data-ai-out]");
    if (!on) { out.innerHTML = ""; return; }
    var c = clients.filter(function (x) { return x.id === on.getAttribute("data-ai-tool"); })[0];
    if (host.querySelector("[data-ai-place]").getAttribute("data-ai-place") === "here") showAiText(host, c.title, c.where, c.local_text, "");
    else out.innerHTML = '<button type="button" class="btn" data-ai-remote="' + NM.esc(c.id) + '">Make a key for ' + NM.esc(c.title) + "</button>";
    NM.fillIn(out.firstChild);
  }

  /* A press inside the AI tools panel ``host``: the text for a tool here, or a key for one elsewhere. */
  function aiClick(host, clients, e) {
    if (limitsData && NM.keyLimits.click(e, limitsData.projects)) return true;
    var where = e.target.closest("[data-ai-where]"), tool = e.target.closest("[data-ai-tool]");
    if (where || tool) {
      var attr = where ? "data-ai-where" : "data-ai-tool";
      host.querySelectorAll("[" + attr + "]").forEach(function (b) { b.setAttribute("aria-pressed", String(b === (where || tool))); });
      if (where) {
        var place = where.getAttribute("data-ai-where");
        host.querySelector("[data-ai-place]").setAttribute("data-ai-place", place);
        host.querySelector("[data-ai-help]").textContent = AI_HELP[place];
        host.querySelector("[data-ai-remote-only]").hidden = place !== "there";
        if (NM.ink) NM.ink.sync(host); // the first-run steps load without the page shell
      }
      showTool(host, clients);
      return true;
    }
    var remote = e.target.closest("[data-ai-remote]");
    if (remote) {
      remote.disabled = true;
      var making = remote.matches("[data-ai-out] > *"), label = remote.textContent;
      if (making) remote.textContent = "Making a key…";
      var direct = host.querySelector("[data-ai-direct]").checked, id = remote.getAttribute("data-ai-remote");
      var limits = aiLimits(host, direct);
      NM.server.settings.connectAi(id, direct ? "person" : "agent", remote.getAttribute("data-existing"), remote.getAttribute("data-replaces"), limits).then(function (r) {
        if (r.kept) { host.querySelector("[data-ai-out]").innerHTML = NM.keptKey(r, [NM.keptKey.replaceTool(r, 'data-ai-remote="' + NM.esc(id) + '"')]); return; }
        var reach = limits ? NM.keyLimits.describe(limitsData, limits) : "";
        showAiText(host, r.title, r.where, r.text, (reach ? reach + " " : "") + r.note);
      }).catch(function (err) { NM.toast(err.message); }).then(function () { remote.disabled = false; if (making) remote.textContent = label; });
      return true;
    }
    if (e.target.closest("[data-ai-copy]")) { NM.copyText(host.querySelector("[data-ai-text]").textContent, "Copied"); return true; }
    return false;
  }
  function showAiText(host, title, where, text, note) {
    host.querySelector("[data-ai-out]").innerHTML = '<p><b>' + NM.esc(title) + "</b>: " + NM.esc(where) + '</p><pre class="panel mono reach-text" data-ai-text>' + NM.esc(text) + '</pre><div class="hstack wrap"><button type="button" class="btn" data-ai-copy>Copy</button>' + (note ? '<span class="meta">' + NM.esc(note) + "</span>" : "") + "</div>";
  }
  /* The limits to send: none for a key acting as you, and none until the disclosure was opened and filled. */
  var limitsData = null;
  function aiLimits(host, direct) {
    var body = host.querySelector("[data-ai-limits-body] fieldset[data-limits]");
    if (direct || !limitsData || !body || !host.querySelector("[data-ai-limits]").open) return null;
    var l = NM.keyLimits.read(body);
    return l.projects.length || l.action_groups ? l : null;
  }
  /* Opening the disclosure reads the projects once; a direct key hides it, since it cannot be limited. */
  function wireAiLimits(host, groups) {
    var more = host.querySelector("[data-ai-limits]");
    if (!more) return;
    more.addEventListener("toggle", function () {
      if (!more.open || limitsData) return;
      NM.server.projects.all().then(function (p) {
        limitsData = { projects: p.items.filter(function (x) { return !x.archived; }), group_choices: groups };
        more.querySelector("[data-ai-limits-body]").innerHTML = NM.keyLimits.fields(limitsData, null, false);
      }).catch(function (err) { more.querySelector("[data-ai-limits-body]").innerHTML = '<p class="due-over" role="alert">' + NM.esc(err.message) + "</p>"; });
    });
    host.querySelector("[data-ai-direct]").addEventListener("change", function (e) { more.hidden = e.target.checked; });
  }
  function mountAi(host) {
    return NM.server.settings.connectAiClients().then(function (r) {
      host.innerHTML = aiBlock(r.clients);
      NM.ink.sync(host, true);
      wireAiLimits(host, r.group_choices);
      host.addEventListener("click", function (e) { aiClick(host, r.clients, e); });
    });
  }

  function mount(el, opts) {
    var first = !!(opts && opts.first);
    var clients = [], groups = [];
    var data = null;
    var step = 2;  // first run: 2 is Network access, 3 is AI tools (1 was the password)
    var FAILED = {};

    function say(field, text) {
      el.querySelectorAll("[data-reach-error]").forEach(function (p) {
        p.textContent = p.getAttribute("data-reach-error").split(" ").indexOf(field) >= 0 ? text : "";
      });
    }

    function paint(d, result) {
      el.classList.add("reach-page");
      data = d;
      var restartError = new URLSearchParams(location.search).get("restart_error");
      var signIn = d.start_at_sign_in === null ? "" :
        '<section class="panel set-card"><div class="set-pad"><label class="hstack"><input type="checkbox" data-sign-in' + (d.start_at_sign_in || first ? " checked" : "") + '> Start NotesMCP when I sign in</label><p class="meta">It opens in the tray, so your AI tools and phone can reach it without opening a window.</p></div></section>';
      // The first-run steps sit in the setup card already, so there the choices are not boxed a second time.
      var said = (result ? phoneBlock(result) : "") + (d.firewall_note ? '<p class="meta">' + NM.esc(d.firewall_note) + "</p>" : "") + httpsBlock(d) + restartBlock(d);
      var form = reachForm(d, first), out = '<div class="reach-out' + (first ? "" : " set-pad") + '" aria-live="polite" data-reach-out' + (said ? "" : " hidden") + ">" + said + "</div>";
      var reach = first ? '<section class="set-form"><h2 class="h2" tabindex="-1">Where can NotesMCP be reached from?</h2>' + form + out + "</section>"
        : '<section class="panel set-card">' + (d.locked_by ? '<div class="set-pad">' + form + "</div>" : form) + out + "</section>";
      el.innerHTML = (restartError ? '<p class="due-over" role="alert">NotesMCP could not start with the new choice, so it went back to the one before: ' + NM.esc(restartError) + "</p>" : "") +
        (first ? '<div data-setup-step="2">' + reach + signIn + '<div class="setup-step-actions"><button type="button" class="btn primary" data-reach-next>Continue</button></div></div>' +
          '<div data-setup-step="3" hidden>' + aiBlock(clients, true) + '<div class="setup-step-actions"><button type="button" class="btn quiet" data-reach-back>Back</button><button type="button" class="btn primary" data-reach-done>Finish</button></div></div>' : reach + signIn);
      if (first) { wireAiLimits(el, groups); show(step, false); }
      else if (!d.locked_by) NM.server.settings.connectedApps().then(function (r) { apps = r; warnApps(); }).catch(function (err) { NM.toast(err.message); });
      el.dispatchEvent(new CustomEvent("nm:painted", { bubbles: true }));
    }

    // One step on screen; the counter above the card follows, and focus goes to the step's heading.
    // A move to another step enters from its side (Continue from the right, Back from the left).
    function show(n, focus) {
      var from = step;
      step = n;
      el.querySelectorAll("[data-setup-step]").forEach(function (box) { box.hidden = box.getAttribute("data-setup-step") !== String(n); });
      if (n !== from) NM.swapIn(el.querySelector('[data-setup-step="' + n + '"]'), n > from ? 1 : -1);
      document.querySelectorAll(".setup-steps li").forEach(function (li, i) {
        if (i + 1 === n) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
      });
      if (focus) el.querySelector('[data-setup-step="' + n + '"] .h2').focus();
    }

    // Connected apps hold tokens for one address, so another one signs them all out.
    var apps = null;
    function warnApps() {
      var form = el.querySelector("[data-reach-form]"), note = form && form.querySelector("[data-apps-note]");
      if (!note) return;
      var n = apps ? apps.items.filter(function (a) { return a.works; }).length : 0, to = unsaved(form) ? chosen(form) : null;
      note.hidden = !n || !to || (to.public_url || "").replace(/\/+$/, "") + "/mcp" === apps.address;
      if (!note.hidden) note.textContent = "Saving this disconnects " + n + " connected app" + (n === 1 ? "" : "s") + ". Each has to connect again.";
    }
    el.addEventListener("input", warnApps);

    function load() {
      return Promise.all([NM.server.settings.reach(), first ? NM.server.settings.connectAiClients() : null]).then(function (r) {
        if (r[1]) { clients = r[1].clients; groups = r[1].group_choices; }
        var waiting = !!el.querySelector(".skeleton");
        paint(r[0]);
        // The form replaces its loading skeleton with a fade (Settings' pane does the same through NM.watchSkeleton).
        if (waiting) NM.fillIn(el);
      });
    }

    el.addEventListener("change", function (e) {
      if (e.target.name === "mode") {
        var internet = el.querySelector("[data-internet]"), hide = e.target.value !== "internet";
        if (internet.hidden && !hide) NM.fillIn(internet);
        internet.hidden = hide;
      }
      if (e.target.name === "via") el.querySelector("#reach-via-note").textContent = viaText(data, e.target.value);
      if (e.target.matches("[data-sign-in]") && !first) {
        var on = e.target.checked;
        NM.server.settings.setStartAtSignIn(on).then(function () {
          NM.toast(on ? "NotesMCP starts when you sign in" : "NotesMCP no longer starts when you sign in");
        }).catch(function (err) { e.target.checked = !on; NM.toast(err.message); });
      }
    });

    function chosen(form) {
      var mode = form.querySelector("input[name=mode]:checked").value;
      var body = { mode: mode };
      if (mode === "internet") {
        body.via = form.querySelector("#reach-via").value;
        body.public_url = form.querySelector("#reach-url").value.trim();
      }
      return body;
    }

    // A choice on screen that is not the saved one; Done saves it rather than dropping it.
    function unsaved(form) {
      if (!form || !data) return false;
      var body = chosen(form);
      if (body.mode !== data.mode) return true;
      return body.mode === "internet" && (body.via !== data.via || body.public_url !== (data.public_url || ""));
    }

    // Saves the form's choice; resolves with the new state, or rejects after showing why at its field.
    function save(form) {
      var body = chosen(form);
      // Settings saves with the form's Save button; the first-run steps with Continue.
      var btn = form.querySelector("button[type=submit]") || el.querySelector("[data-reach-next]"), label = btn.textContent;
      if (form.nmBusy) return Promise.reject(new Error("Still saving."));
      form.nmBusy = btn.disabled = true; btn.textContent = body.via === "domain" ? "Setting up HTTPS…" : "Saving…"; say("", "");
      return NM.server.settings.setReach(body).then(function (r) {
        paint(r, r);
        NM.toast("Saved: " + LABEL[r.mode]);
        return r;
      }, function (err) {
        var field = err.details && err.details.field;
        if (field === "public_url" || field === "via") {
          say(field, err.message);
          var input = form.querySelector(field === "via" ? "#reach-via" : "#reach-url");
          if (input) input.focus();
        } else NM.toast(err.message);
        form.nmBusy = btn.disabled = false; btn.textContent = label;
        throw err;
      });
    }

    el.addEventListener("submit", function (e) {
      var form = e.target.closest("[data-reach-form]");
      if (!form) return;
      e.preventDefault();
      save(form).catch(function () {});
    });

    el.addEventListener("click", function (e) {
      var copy = e.target.closest("[data-reach-copy]");
      if (copy) { NM.copyText(copy.getAttribute("data-reach-copy"), "Link copied"); return; }
      var rs = e.target.closest("[data-reach-restart]");
      if (rs) {
        rs.disabled = true; rs.textContent = "Restarting…";
        NM.server.settings.restart().then(function () {
          return new Promise(function (ok) { setTimeout(ok, 1200); });
        }).then(function () { return NM.waitForServer(60); }).then(function () {
          location.replace("/settings?tab=network");
        }).catch(function (err) { rs.disabled = false; rs.textContent = "Restart now"; NM.toast(err.message); });
        return;
      }
      if (aiClick(el, clients, e)) return;
      if (e.target.closest("[data-reach-back]")) { show(2, true); return; }
      var next = e.target.closest("[data-reach-next]");
      if (next) {
        next.disabled = true;
        var form = el.querySelector("[data-reach-form]");
        // save() says why at the field or in a toast; a failed save stays on this step.
        var saved = unsaved(form) ? save(form).then(null, function () { return FAILED; }) : Promise.resolve(null);
        saved.then(function (r) {
          if (r === FAILED) { next.disabled = false; return; }
          // The phone's key is shown only now: stay so it can be scanned; Continue again moves on.
          if (r && r.phone) { el.querySelector("[data-reach-next]").disabled = false; return; }
          var box = el.querySelector("[data-sign-in]");
          return (box ? NM.server.settings.setStartAtSignIn(box.checked) : Promise.resolve()).then(function () {
            el.querySelector("[data-reach-next]").disabled = false;
            show(3, true);
          });
        }).catch(function (err) {
          el.querySelector("[data-reach-next]").disabled = false;
          NM.toast(err.message);
        });
        return;
      }
      if (e.target.closest("[data-reach-done]")) finish();
    });

    function finish() {
      var done = el.querySelector("[data-reach-done]");
      done.disabled = true;
      var restart = data && data.restart_needed && data.start_at_sign_in !== null;
      (restart ? NM.server.settings.restart().then(function () { return NM.waitForServer(60); }) : Promise.resolve())
        .then(function () { location.assign("/welcome"); }).catch(function (err) { done.disabled = false; NM.toast(err.message); });
    }

    return load();
  }

  NM.reach = { mount: mount, mountAi: mountAi };
  var steps = document.querySelector("[data-reach-first]");
  if (steps) {
    mount(steps, { first: true }).then(function () { steps.removeAttribute("aria-busy"); })
      .catch(function (err) { steps.removeAttribute("aria-busy"); NM.toast(err.message); });
  }
})();
