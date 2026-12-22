/* Disconnecting a source, shared by Sources and Settings › Sources: one dialog that asks first, says the
   items already pulled in stay, and deletes them only when asked, naming how many. */
(function () {
  "use strict";
  function dialog() {
    var d = document.getElementById("disconnect-dialog");
    if (d) return d;
    d = document.createElement("dialog");
    d.id = "disconnect-dialog";
    d.className = "panel dialog-box";
    d.setAttribute("aria-labelledby", "disconnect-h");
    d.style.setProperty("--dialog-w", "460px");
    document.body.appendChild(d);
    return d;
  }
  function items(n) { return n + (n === 1 ? " item" : " items"); }
  /* Asks, then disconnects ``source`` ({name, items}); resolves with the server's answer, or null when cancelled. */
  NM.disconnectSource = function (source) {
    var d = dialog(), name = NM.srcName(source.name), n = source.items || 0;
    d.innerHTML = '<h2 class="h2 u-dialog-title" id="disconnect-h">Disconnect ' + NM.esc(name) + "?</h2>" +
      '<p class="meta s-2da9f59">NotesMCP stops syncing ' + NM.esc(name) + " and forgets its sign-in. " +
      (n ? "The " + items(n) + " already here stay, and nothing changes in " + NM.esc(name) + "." : "Nothing changes in " + NM.esc(name) + ".") + "</p>" +
      (n ? '<label class="hstack u-mt-12"><input type="checkbox" data-disconnect-purge> Also delete these ' + items(n) + " from NotesMCP</label>" +
        '<p class="meta" data-purge-note hidden>Deleted items cannot be brought back here; connect again to pull them in again.</p>' : "") +
      '<p class="due-over" role="alert" data-disconnect-err></p>' +
      '<div class="s-6e51eb0"><button type="button" class="btn quiet" data-disconnect-cancel>Cancel</button><button type="button" class="btn danger" data-disconnect-go>Disconnect</button></div>';
    // One dialog element serves every call: each call owns it until it finishes, and an answer that arrives
    // after it was cancelled (another source's dialog may be open by then) leaves the dialog alone.
    var owner = {};
    d.nmOwner = owner;
    return new Promise(function (resolve) {
      var go = d.querySelector("[data-disconnect-go]"), purge = d.querySelector("[data-disconnect-purge]");
      function mine() { return d.nmOwner === owner; }
      function finish(value) {
        d.removeEventListener("close", onClose);
        if (mine()) { d.nmOwner = null; if (d.open) d.close(); }
        resolve(value);
      }
      function onClose() { finish(null); }
      d.addEventListener("close", onClose);
      if (purge) purge.addEventListener("change", function () {
        go.textContent = purge.checked ? "Disconnect and delete " + items(n) : "Disconnect";
        d.querySelector("[data-purge-note]").hidden = !purge.checked;
      });
      d.querySelector("[data-disconnect-cancel]").addEventListener("click", function () { finish(null); });
      go.addEventListener("click", function () {
        go.disabled = true;
        var deleting = !!(purge && purge.checked);
        NM.server.settings.disconnectSource(source.name, deleting).then(function (r) {
          // A sign-in set in the environment wins over a saved one, so the source stays connected: say where.
          var env = (r.env_overrides || []).map(function (o) { return o.env_var; });
          NM.toast(env.length ? name + " is still connected by " + env.join(", ") + " in the environment; remove it there to disconnect."
            : "Disconnected: " + name + (r.items_purged ? " · " + items(r.items_purged) + " deleted" : ""));
          NM.refreshNav();
          finish(r);
        }).catch(function (err) {
          if (!mine()) { NM.reportError({ message: "Could not disconnect " + name + ": " + err.message, status: err.status }, null); return; }
          go.disabled = false; d.querySelector("[data-disconnect-err]").textContent = err.message;
        });
      });
      d.showModal();
      d.querySelector("[data-disconnect-cancel]").focus();
    });
  };
})();
