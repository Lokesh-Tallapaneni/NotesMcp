/* Project page: one fetch to /api/project-view/<id>; the id comes from the URL. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var pid = location.pathname.split("/").filter(Boolean)[1];
  var HEALTH = { overdue: ["Off track", "due-over"], waiting: ["Blocked work", "due-wait"], ok: ["On track", ""] };

  function tile(label, value, sub, cls) {
    return '<div style="padding:14px 18px;border-right:1px solid var(--line)"><div class="meta">' + label + '</div><div class="nums ' + (cls || "") + '" style="font-size:28px;line-height:36px;font-weight:600">' + value + (sub ? ' <span class="meta" style="font-size:13px;font-weight:400">' + sub + "</span>" : "") + "</div></div>";
  }
  function line(t, detail) {
    return '<div class="row" style="min-height:48px">' + NM.status(t.status) + '<div class="grow"><a class="title" href="/item/' + t.id + '">' + NM.esc(t.title) + '</a><div class="meta">' + detail + "</div></div></div>";
  }
  function render(d) {
    var c = d.counts, health = c.overdue ? "overdue" : c.waiting ? "waiting" : "ok";
    document.title = d.project.name + " · NotesMCP";
    $("title").innerHTML = NM.esc(d.project.name) + ' <span class="pill ' + HEALTH[health][1] + '" style="font-size:13px;vertical-align:middle">' + HEALTH[health][0] + "</span>";
    $("sub").textContent = c.total + " task" + (c.total === 1 ? "" : "s") + (d.project.archived ? " · archived" : "");
    $("tiles").innerHTML = tile("Done", c.done, "of " + c.total) + tile("Overdue", c.overdue, "", c.overdue ? "due-over" : "") + tile("Waiting", c.waiting, "", c.waiting ? "due-wait" : "") + tile("Open", c.total - c.done, "");
    $("tasks-n").textContent = d.tasks.length + " open";
    $("tasks").innerHTML = d.tasks.length ? d.tasks.map(function (t) {
      var due = t.status === "overdue" ? '<span class="due-over">' + t.days_overdue + " days overdue</span>" : t.due_at ? "Due " + NM.esc(NM.day(t.due_at)) : "No date";
      return line(t, due + (t.waiting_on ? " · waits on " + t.waiting_on : ""));
    }).join("") : '<div class="empty">Nothing open in this project.</div>';
    $("blocking").innerHTML = d.blocking.length ? d.blocking.map(function (t) { return line(t, "holds up " + t.holds_up); }).join("") : '<div class="empty">Nothing is blocking anything here.</div>';
    $("next").innerHTML = d.next_due.length ? d.next_due.map(function (t) { return '<div class="row" style="min-height:36px"><a class="title grow" href="/item/' + t.id + '">' + NM.esc(t.title) + '</a><span class="meta">' + NM.esc(NM.day(t.due_at)) + "</span></div>"; }).join("") : '<div class="empty">No dated tasks.</div>';
    $("notes").innerHTML = d.notes.length ? d.notes.map(function (n) { return '<div class="row" style="min-height:36px"><a class="title grow" href="/notes?note=' + n.id + '">' + NM.esc(n.title || "(untitled)") + "</a></div>"; }).join("") : '<div class="empty">No notes in this project.</div>';
  }
  function load() {
    return NM.api("/api/project-view/" + encodeURIComponent(pid)).then(function (d) { $("error").hidden = true; render(d); }).catch(function (e) {
      $("error").hidden = false; $("error").textContent = e.message; $("sub").textContent = "";
    });
  }
  load();
  var refresh = NM.live(load, 60000);
  document.addEventListener("nm:changed", refresh);
})();
