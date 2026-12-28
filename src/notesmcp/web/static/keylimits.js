/* The limits of an agent key: projects (each read, or read and change) and, optionally, action groups.
   Shared by Settings › API keys (New key, Limits) and Connect an AI tool. ``d`` is { projects, group_choices }. */
(function () {
  "use strict";
  /* A picked project missing from the list stays picked: the first of the others must not take its place. */
  function kept(projects, pick) {
    if (!pick || projects.some(function (p) { return p.id === pick.project_id; })) return "";
    return '<option value="' + NM.esc(pick.project_id) + '" selected>' + NM.esc(pick.path) + " (archived)</option>";
  }
  function row(projects, pick) {
    var write = !pick || pick.access === "write";
    return '<div class="hstack wrap" data-limit-row><select class="field" data-limit-project aria-label="Project">' + kept(projects, pick) + NM.projectOptions(projects, pick ? pick.project_id : "") + "</select>" +
      '<div class="seg" role="group" aria-label="Access"><button type="button" data-access="read" aria-pressed="' + !write + '">Read</button><button type="button" data-access="write" aria-pressed="' + write + '">Read and change</button></div>' +
      '<button type="button" class="btn quiet" data-limit-remove aria-label="Remove this project">Remove</button></div>';
  }
  /* No project rows reach every project; leaving "Only some actions" off allows every action. */
  function fields(d, key, legend) {
    var held = key && key.action_groups ? key.action_groups.reduce(function (m, g) { m[g.key] = g.state !== "none"; return m; }, {}) : null;
    return '<fieldset class="key-limits" data-limits><legend class="' + (legend ? "s-22f4c29" : "sr-only") + '">Limit what it reaches (optional)</legend>' +
      '<p class="meta">With no projects listed, it reaches every project. Anything outside the projects you list looks missing to it.</p>' +
      '<div data-limit-rows>' + (key ? key.projects.map(function (p) { return row(d.projects, p); }).join("") : "") + "</div>" +
      (d.projects.length ? '<button type="button" class="btn" data-limit-add>Add a project</button>' : '<p class="meta">Create a project first to limit a key to it.</p>') +
      '<label class="hstack"><input type="checkbox" data-limit-actions' + (held ? " checked" : "") + "> Only some actions</label>" +
      '<div data-limit-groups' + (held ? "" : " hidden") + ">" + d.group_choices.map(function (g) {
        var read = g.key === "read";
        return '<label class="hstack"><input type="checkbox" value="' + NM.esc(g.key) + '"' + (read || (held && held[g.key]) ? " checked" : "") + (read ? " disabled" : "") + "> " + NM.esc(g.label) + (read ? ' <span class="meta">(always on)</span>' : "") + "</label>";
      }).join("") + "</div></fieldset>";
  }
  function read(root) {
    var projects = Array.prototype.map.call(root.querySelectorAll("[data-limit-row]"), function (r) {
      return { project_id: r.querySelector("[data-limit-project]").value, access: r.querySelector('[data-access][aria-pressed="true"]').getAttribute("data-access") };
    });
    var only = root.querySelector("[data-limit-actions]").checked;
    var groups = only ? Array.prototype.map.call(root.querySelectorAll("[data-limit-groups] input:checked:not(:disabled)"), function (i) { return i.value; }) : null;
    return { projects: projects, action_groups: groups };
  }
  /* A press inside a limits fieldset; true when it was one. */
  function click(e, projects) {
    var fs = e.target.closest("fieldset[data-limits]");
    if (!fs) return false;
    if (e.target.closest("[data-limit-add]")) { fs.querySelector("[data-limit-rows]").insertAdjacentHTML("beforeend", row(projects, null)); fs.querySelector("[data-limit-row]:last-child select").focus(); return true; }
    if (e.target.closest("[data-limit-remove]")) { e.target.closest("[data-limit-row]").remove(); return true; }
    var acc = e.target.closest("[data-access]");
    if (acc) { acc.parentNode.querySelectorAll("[data-access]").forEach(function (b) { b.setAttribute("aria-pressed", b === acc ? "true" : "false"); }); return true; }
    if (e.target.matches("[data-limit-actions]")) { fs.querySelector("[data-limit-groups]").hidden = !e.target.checked; return true; }
    return false;
  }
  /* One sentence on what the limits allow, or "" when there are none. */
  function describe(d, limits) {
    var paths = {};
    NM.projectTree(d.projects).forEach(function (e) { paths[e.project.id] = e.path; });
    var labels = {};
    d.group_choices.forEach(function (g) { labels[g.key] = g.label; });
    var parts = [];
    if (limits.projects.length) parts.push("Reaches only " + limits.projects.map(function (p) { return (paths[p.project_id] || "a project") + (p.access === "write" ? " (read and change)" : " (read)"); }).join(", ") + ".");
    if (limits.action_groups) parts.push("Actions: " + ["read"].concat(limits.action_groups).map(function (k) { return labels[k] || k; }).join(", ") + ".");
    return parts.join(" ");
  }
  NM.keyLimits = { fields: fields, read: read, click: click, describe: describe };
})();
