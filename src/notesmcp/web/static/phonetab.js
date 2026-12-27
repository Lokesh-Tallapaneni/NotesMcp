/* Settings › Phone: one card to connect a phone and the phones that are connected. The card keeps one shape in
   every state (the square holds the one action or the code, the line under the tick says where things stand), so
   nothing on the page moves when a code is shown, a phone connects or one is disconnected. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var POLL_MS = 2000, NAME_POLLS = 3; // the app sends its name just after it first uses the key
  var pane = null, keys = [], reachable = true, code = null, asking = null, timer = 0, visit = 0, making = null;

  /* A code still being made when the tab was left has a key the list must show, so opening the tab waits for it. */
  function load() {
    return Promise.resolve(making).then(function () { return Promise.all([NM.server.settings.apiKeys(), NM.server.settings.phoneAddress()]); }).then(function (r) { return { keys: r[0].items, reachable: r[1].reachable }; });
  }
  function live(list) { return list.filter(function (k) { return k.phone && !k.revoked_at && !k.expired; }); }
  function nameOf(k) { return k.last_used_at ? k.device_name || "Phone" : "Code not used yet"; }
  function detailOf(k) {
    if (!k.last_used_at) return "Made " + NM.ago(k.created_at) + ". Whoever has it can still connect.";
    return "Last used " + NM.ago(k.last_used_at) + (k.scope === "admin" ? " · Can run agents" : "");
  }

  function paint(host, d) {
    pane = host; keys = live(d.keys); reachable = d.reachable; asking = null; code = null;
    visit++;
    clearTimeout(timer);
    pane.innerHTML = '<div class="set-top"><div><h2 class="h2 set-title" tabindex="-1">Phone</h2><p class="meta">Your notes and tasks in the NotesMCP app for Android.</p></div></div>' +
      '<section class="panel set-card" aria-labelledby="h-phone"><div class="phone-connect"><div class="phone-how"><h3 class="h2" id="h-phone">Connect a phone</h3>' +
      "<ol><li>On the phone, open the NotesMCP app.</li><li>Tap <b>Scan QR code</b>.</li><li>Point it at the code shown here.</li></ol></div>" +
      '<div class="phone-tile" id="phone-tile"></div>' +
      '<div class="phone-opts"><label class="hstack center"><input type="checkbox" id="phone-admin" aria-describedby="phone-admin-note"> Let this phone run agents</label><p class="meta phone-note" id="phone-admin-note">The app then always asks for your screen lock or an app PIN</p>' +
      '<p class="meta phone-status" id="phone-status" role="status"></p></div></div></section>' +
      '<section id="phone-list" aria-labelledby="h-phones"></section>';
    paintCard(); paintList();
  }
  /* ``said`` is news (a phone connected); without it the line says what the square is waiting for. */
  function paintCard(said) {
    var tile = $("phone-tile"), shown = !!code && reachable;
    tile.classList.toggle("has-code", shown);
    tile.innerHTML = !reachable ? '<a class="btn primary" href="/settings?tab=network">Open Network</a>'
      : shown ? '<div id="phone-qr">' + code.qr_svg + "</div>" : '<button type="button" class="btn primary" data-phone-code>Show QR code</button>';
    $("phone-admin").disabled = !reachable;
    $("phone-status").innerHTML = said ? NM.esc(said) : !reachable ? "A phone cannot reach NotesMCP yet: it is open on this computer only. Choose My home network."
      : shown ? 'Waiting for the phone to connect to <span class="mono">' + NM.esc(code.address) + '</span>. <button type="button" class="link" data-phone-copy>Copy link</button> or <button type="button" class="link" data-phone-hide>hide the code</button>.'
      : "Each phone gets a key of its own.";
  }
  function paintList() {
    var rows = keys.filter(function (k) { return !code || k.prefix !== code.key_prefix; });
    $("phone-list").innerHTML = !rows.length ? "" : '<h3 class="h2" id="h-phones">Connected phones</h3><div class="panel set-card">' + rows.map(function (k) {
      var ask = k.prefix === asking, used = !!k.last_used_at, verb = used ? "Disconnect" : "Remove", name = nameOf(k);
      var title = ask ? (used ? "Disconnect " + name + "?" : "Remove this code?") : name;
      var detail = ask ? (used ? "It can no longer read or change anything here." : "It can no longer be used to connect.") : detailOf(k);
      return '<div class="set-row" data-phone="' + NM.esc(k.prefix) + '"><div><b>' + NM.esc(title) + '</b><div class="meta">' + NM.esc(detail) + '</div></div><div class="set-ctl">' +
        (ask ? '<button type="button" class="btn danger" data-phone-drop>' + verb + '</button><button type="button" class="btn" data-phone-keep>Cancel</button>'
          : '<button type="button" class="btn" data-phone-ask aria-label="' + NM.esc(verb + (used ? " " + name : " unused code")) + '">' + verb + "</button>") + "</div></div>";
    }).join("") + "</div>";
  }
  /* The same rows again while the page watches: whoever is on a row's button stays on it. */
  function repaintList() {
    var at = document.activeElement, row = $("phone-list").contains(at) && at.closest("[data-phone]");
    var act = row && ["data-phone-ask", "data-phone-keep", "data-phone-drop"].filter(function (a) { return at.hasAttribute(a); })[0];
    var same = row && '[data-phone="' + CSS.escape(row.getAttribute("data-phone")) + '"] [' + act + "]";
    paintList();
    if (row) focusOn(pane.querySelector(same) ? same : ".set-title");
  }
  function focusOn(sel) { var el = pane.querySelector(sel); if (el) el.focus(); }
  function failed(err) { NM.toast((err && err.message) || String(err)); }

  function makeCode() {
    if (making) return;
    var mine = visit, admin = $("phone-admin"), wanted = admin.checked, button = pane.querySelector("[data-phone-code]");
    var back = button ? "[data-phone-code]" : "#phone-admin"; // both are disabled meanwhile, which drops the focus
    admin.disabled = true;
    if (button) button.disabled = true;
    clearTimeout(timer);
    making = NM.server.settings.connectPhone(wanted).then(function (r) {
      if (mine !== visit) return null;
      reachable = r.reachable; code = r.reachable ? Object.assign({ admin: wanted }, r) : null; asking = null;
      return refreshKeys(mine).then(function () { if (mine !== visit) return; paintCard(); repaintList(); focusOn(button && code ? "[data-phone-copy]" : back); if (code) watch(mine, 0); });
    }).catch(function (err) {
      if (mine !== visit) return;
      if (code) admin.checked = code.admin; // the code still shown keeps the permission it was made with
      paintCard(); focusOn(back); failed(err);
      if (code) watch(mine, 0);
    }).then(function () { making = null; });
  }
  function refreshKeys(mine) {
    return NM.server.settings.apiKeys().then(function (r) { if (mine === visit) keys = live(r.items); });
  }
  /* The page notices the phone: its key gets used, then named. */
  function watch(mine, unnamed) {
    clearTimeout(timer);
    timer = setTimeout(function () {
      if (mine !== visit || !code) return;
      if (document.hidden) { watch(mine, unnamed); return; }
      var waiting = code.key_prefix;
      refreshKeys(mine).then(function () {
        if (mine !== visit) return;
        if (!code || code.key_prefix !== waiting) { repaintList(); return; }
        var key = keys.filter(function (k) { return k.prefix === waiting; })[0];
        if (key && !key.last_used_at) { repaintList(); watch(mine, 0); return; }
        if (key && !key.device_name && unnamed < NAME_POLLS) { watch(mine, unnamed + 1); return; }
        var held = $("phone-tile").parentNode.contains(document.activeElement);
        code = null;
        paintCard(key ? nameOf(key) + " is connected." : "That code no longer works. Show a new one.");
        repaintList();
        if (held) focusOn("[data-phone-code]");
      }, function () { watch(mine, unnamed); }); // the server restarting or a lost connection: ask again
    }, POLL_MS);
  }
  function disconnect(prefix, button) {
    var mine = visit, key = keys.filter(function (k) { return k.prefix === prefix; })[0], used = !!(key && key.last_used_at);
    button.disabled = true;
    NM.server.settings.revokeApiKey(prefix).then(function () {
      if (mine === visit) { keys = keys.filter(function (k) { return k.prefix !== prefix; }); asking = null; paintList(); focusOn(".set-title"); }
      NM.toast(used ? "Disconnected: " + nameOf(key) : "Removed: unused code");
    }).catch(function (err) { button.disabled = false; failed(err); });
  }

  document.addEventListener("click", function (e) {
    if (!pane || !$("phone-tile")) return;
    var row = e.target.closest("[data-phone]"), prefix = row && row.getAttribute("data-phone");
    if (e.target.closest("[data-phone-code]")) { makeCode(); return; }
    if (e.target.closest("[data-phone-copy]")) { NM.copyText(code.link, "Link copied"); return; }
    if (e.target.closest("[data-phone-hide]")) { code = null; clearTimeout(timer); paintCard(); paintList(); focusOn("[data-phone-code]"); return; }
    if (e.target.closest("[data-phone-ask]")) { asking = prefix; paintList(); focusOn("[data-phone-keep]"); return; }
    if (e.target.closest("[data-phone-keep]")) { asking = null; paintList(); focusOn('[data-phone="' + CSS.escape(prefix) + '"] [data-phone-ask]'); return; }
    var drop = e.target.closest("[data-phone-drop]");
    if (drop) disconnect(prefix, drop);
  });
  // The code carries the permission, so changing it while a code is shown makes a new code.
  document.addEventListener("change", function (e) { if (e.target.id === "phone-admin" && code) makeCode(); });

  NM.phoneTab = {
    load: load,
    paint: paint,
    /* How many phones are connected, for the list of tabs on a phone. */
    count: function (list) { return live(list).filter(function (k) { return k.last_used_at; }).length; },
    /* A code is shown until the tab is left. */
    leave: function () { visit++; code = null; clearTimeout(timer); }
  };
})();
