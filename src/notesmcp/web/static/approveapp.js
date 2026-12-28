/* The page an app's owner answers: what it may do (the same limits as an API key), then Allow or Cancel. */
(function () {
  "use strict";
  var form = document.getElementById("approve-form");
  if (!form) return;
  var id = form.getAttribute("data-approval"), allow = form.querySelector("[type=submit]");
  var cancel = form.querySelector("[data-approve-cancel]"), error = form.querySelector("[data-form-err]");
  var data = null;
  var SCOPES = [
    ["read", "Read only", "Finds and reads notes and tasks. Changes nothing."],
    ["write", "Read and change", "Also adds, edits, completes, archives and deletes, and messages your agents. Changes apply at once, and Review lets you keep or revert them. A deleted file or record cannot be brought back."]
  ];
  function scopeChoice(c, picked, off) {
    return '<label class="choice"><input type="radio" name="scope" value="' + c[0] + '"' + (c[0] === picked ? " checked" : "") + (off ? " disabled" : "") + "><span><b>" + c[1] + '</b><span class="meta">' + (off ? "The app did not ask for this." : c[2]) + "</span></span></label>";
  }
  function paint() {
    var had = data.previous, scope = !data.may_write ? "read" : had ? had.scope : "write";
    var gone = had && had.projects_gone, limited = had && (had.projects.length || had.action_groups || gone);
    form.querySelector("[data-approve-fields]").innerHTML =
      '<fieldset class="set-fieldset"><legend class="u-weight-500">What may it do?</legend><div class="choices">' + SCOPES.map(function (c) { return scopeChoice(c, scope, c[0] === "write" && !data.may_write); }).join("") + '</div><p class="meta approve-reach">It reaches every project unless you limit it.</p></fieldset>' +
      '<details class="mint-limits"' + (limited ? " open" : "") + "><summary>Limit to some projects or actions</summary>" + (gone ? '<p>The projects it was limited to are gone. Add a project, or let it reach all of them.</p><label class="auth-check"><input type="checkbox" data-approve-all> Let it reach every project</label>' : "") + NM.keyLimits.fields(data, had, false) + "</details>" +
      '<label class="set-field"><span class="u-weight-500">Name in NotesMCP</span><input class="field" name="label" maxlength="80" autocomplete="off" required value="' + NM.esc(had ? had.label : form.getAttribute("data-app-name")) + '"></label>' +
      (had && had.connected ? '<p class="meta">This app is already connected. Allowing it again replaces that connection.</p>' : "");
    form.removeAttribute("aria-busy");
    allow.disabled = false;
    showAccess();
  }
  // Read only makes every project read, so the projects drop their own choice of access.
  function readOnly() { return form.elements.scope.value === "read"; }
  function showAccess() { form.toggleAttribute("data-read-only", readOnly()); }
  function limits() {
    var l = NM.keyLimits.read(form);
    if (readOnly()) l.projects.forEach(function (p) { p.access = "read"; });
    return l;
  }
  function busy(on) { allow.disabled = on || !data; cancel.disabled = on; }
  // An app that opens itself (cursor:) leaves this page on screen, so the page says it is over.
  function ending(allowed) {
    form.outerHTML = '<p role="status" data-approve-done>' + (allowed ? "Allowed. Go back to the app; you can close this page." : "Not connected. You can close this page.") + "</p>";
  }
  function answer(body) {
    busy(true);
    error.textContent = "";
    if (body.allow) allow.textContent = "Connecting…";
    // A form post may not end on another site (form-action), so the page asks and then goes there.
    NM.server.settings.answerApp(Object.assign({ form: id }, body)).then(function (r) { location.assign(r.location); setTimeout(ending, 2000, body.allow); })
      .catch(function (err) { error.textContent = err.message; allow.textContent = "Allow"; busy(false); });
  }
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    if (!data) return;
    var f = form.elements, chosen = limits();
    if (!readOnly() && chosen.action_groups && !chosen.action_groups.length) { error.textContent = "Tick at least one more action, or choose Read only."; return; }
    var all = form.querySelector("[data-approve-all]");
    if (all && !all.checked && !chosen.projects.length) { error.textContent = "Add a project, or tick Let it reach every project."; return; }
    answer(Object.assign({ allow: true, label: f.label.value, scope: f.scope.value }, chosen));
  });
  form.addEventListener("change", function (e) { if (e.target.name === "scope") showAccess(); });
  form.addEventListener("click", function (e) {
    if (data && NM.keyLimits.click(e, data.projects)) return;
    if (e.target.closest("[data-approve-cancel]")) answer({ allow: false });
  });
  Promise.all([NM.server.settings.appRequest(id), NM.server.projects.all()]).then(function (r) {
    data = Object.assign({}, r[0], { projects: r[1].items.filter(function (p) { return !p.archived; }) });
    paint();
  }).catch(function (err) { form.querySelector("[data-approve-fields]").innerHTML = ""; form.removeAttribute("aria-busy"); error.textContent = err.message; });
})();
