/* Notes, Upcoming and Archive: one fetch each from the item APIs, filtered and rendered in place. */
(function () {
  "use strict";
  var NM = window.NM;
  var host = document.getElementById("list");
  var kind = host.getAttribute("data-kind");
  var state = { items: [], q: "" };

  var QUERY = {
    notes: "/api/find-items?is_task=false&limit=500&compact=true&order_by=updated",
    upcoming: "/api/find-items?is_task=true&done=false&has_due=true&due_after=" + encodeURIComponent(new Date(new Date().setHours(0, 0, 0, 0)).toISOString()) + "&limit=500&order_by=due&order=asc",
    archive: "/api/find-items?include_archived=true&limit=500&compact=true&order_by=updated",
  };
  var EMPTY = {
    notes: "No notes yet. Press C to write one.",
    upcoming: "Nothing scheduled. Tasks with a due date appear here.",
    archive: "Nothing archived.",
  };

  function matches(i) {
    var q = state.q.toLowerCase();
    return !q || (i.title + " " + i.tag_ids.join(" ")).toLowerCase().indexOf(q) !== -1;
  }

  function row(i) {
    var snippet = kind === "notes" && i.body ? '<div class="meta" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + NM.esc(i.body.replace(/\s+/g, " ").slice(0, 140)) + "</div>" : "";
    var right = "";
    if (kind === "archive") right = '<button class="btn" data-restore="' + i.id + '">Restore</button>';
    else if (kind === "upcoming") right = '<span class="nums">' + NM.esc(NM.day(i.due_at)) + "</span>";
    else right = '<span class="meta">' + NM.esc(NM.ago(i.updated_at)) + "</span>";
    var lead = kind === "notes" ? '<span class="st st-open" aria-hidden="true"></span>' : NM.status(i.done ? "done" : "open");
    return '<div class="row" style="padding:8px 14px">' + (kind === "notes" ? "" : lead) + '<div class="grow"><a class="title" href="/item/' + i.id + '">' + NM.esc(i.title || "(untitled)") + "</a>" + snippet + '<div class="meta">' + NM.srcTag(i.source, "") + "</div></div>" + right + "</div>";
  }

  function render() {
    var list = state.items.filter(function (i) { return kind !== "archive" || i.archived; }).filter(matches);
    document.getElementById("sub").textContent = list.length + (kind === "notes" ? " notes" : kind === "archive" ? " archived" : " scheduled");
    if (!list.length) { host.innerHTML = '<div class="empty">' + (state.q ? "No matches." : EMPTY[kind]) + "</div>"; return; }
    if (kind !== "upcoming") { host.innerHTML = list.map(row).join(""); return; }
    var groups = {}, order = [];
    list.forEach(function (i) { var k = NM.day(i.due_at); if (!groups[k]) { groups[k] = []; order.push(k); } groups[k].push(i); });
    host.innerHTML = order.map(function (k) { return '<div class="group-head"><span>' + NM.esc(k) + '</span><span class="muted">' + groups[k].length + "</span></div>" + groups[k].map(row).join(""); }).join("");
  }

  function load() {
    return NM.api(QUERY[kind]).then(function (d) { state.items = d.items; render(); }).catch(function (e) {
      host.innerHTML = '<div class="empty due-over" role="alert">Could not load: ' + NM.esc(e.message) + ' <button class="btn" id="retry">Retry</button></div>';
      var r = document.getElementById("retry"); if (r) r.addEventListener("click", load);
    });
  }

  document.addEventListener("input", function (e) { if (e.target.id === "filter") { state.q = e.target.value; render(); } });
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-restore]");
    if (!b) return;
    b.disabled = true;
    NM.api("/api/items/" + b.getAttribute("data-restore") + "/restore", { body: {} }).then(function () {
      NM.toast("Restored"); load(); NM.refreshNav();
    }).catch(function (err) { b.disabled = false; NM.toast(err.message); });
  });
  load();
  var refresh = NM.live(load, 60000);
  document.addEventListener("nm:changed", refresh);
})();
