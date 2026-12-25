/* A source's sign-in, shared by Settings › Sources, Sources and Connect a source: the credential form
   (drawn and read here only), and disconnecting, one dialog that asks first, says the items already
   pulled in stay, and deletes them only when asked, naming how many. */
(function () {
  "use strict";
  var STATE = { env: "set by environment", saved: "saved" };
  NM.sourceForm = {
    /* The inputs of one source's credential form, from the server's field list. A value set in the
       environment is shown but not editable; a saved one is kept when its box stays blank, and an
       optional saved one can be marked for removal (sent with the next save). */
    fieldsHtml: function (source) {
      return source.fields.map(function (f) {
        var keep = f.state === "unset" ? "" : "leave blank to keep (" + STATE[f.state] + ")";
        var remove = !f.required && f.state === "saved" ? ' <button type="button" class="btn quiet" data-clear="' + NM.esc(f.key) + '" aria-pressed="false">Remove</button>' : "";
        // An empty box already says "not set", so only a saved or environment value is named.
        var help = [f.help ? NM.esc(f.help) : "", STATE[f.state] || ""].filter(Boolean).join(" · ");
        return '<label class="s-110d163"><span class="u-weight-500">' + NM.esc(f.label) + (f.required ? "" : ' <span class="set-optional">(optional)</span>') + "</span>" +
          '<input class="field" name="' + NM.esc(f.key) + '" type="' + (f.kind === "secret" ? "password" : "text") + '" placeholder="' + NM.esc(keep) + '" autocomplete="off"' +
          (f.required ? ' aria-required="true"' : "") + (f.state === "env" ? " disabled" : "") + ' data-label="' + NM.esc(f.label) + '" data-state="' + f.state + '">' + remove +
          (help ? '<span class="meta">' + help + "</span>" : "") + "</label>";
      }).join("");
    },
    /* What the form sends: the boxes filled in, and the optional saved values marked for removal;
       ``missing`` names the first required box with nothing saved and nothing typed (forms are
       novalidate, so this is the one check, worded the same on every page). */
    read: function (form) {
      var values = {};
      Array.prototype.forEach.call(form.elements, function (el) { if (el.name && el.value && !el.disabled) values[el.name] = el.value; });
      var clear = Array.prototype.map.call(form.querySelectorAll('[data-clear][aria-pressed="true"]'), function (b) { return b.getAttribute("data-clear"); });
      var gap = Array.prototype.filter.call(form.elements, function (el) { return el.getAttribute("aria-required") && el.getAttribute("data-state") === "unset" && !el.value.trim(); })[0];
      var missing = gap ? { message: gap.getAttribute("data-label") + " is required.", details: { field: gap.name } } : null;
      return { values: values, clear: clear, missing: missing };
    },
  };
  // Remove marks a saved value for removal (or keeps it again); the form's save sends it.
  document.addEventListener("click", function (e) {
    var clear = e.target.closest && e.target.closest("[data-clear]");
    if (!clear || !clear.form) return;
    e.preventDefault();
    var on = clear.getAttribute("aria-pressed") !== "true", input = clear.form.elements[clear.getAttribute("data-clear")];
    clear.setAttribute("aria-pressed", on ? "true" : "false");
    clear.textContent = on ? "Keep" : "Remove";
    input.disabled = on;
    if (on) input.value = "";
    input.placeholder = on ? "removed when you save" : "leave blank to keep (saved)";
  });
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
