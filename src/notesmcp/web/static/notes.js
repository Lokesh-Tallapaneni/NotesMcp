/* Notes: a list on the left, the selected note read in place on the right; no page reloads. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var state = { items: [], q: "", sel: new URLSearchParams(location.search).get("note") };

  function startOfDay(d) { var x = new Date(d); x.setHours(0, 0, 0, 0); return x; }
  function bucket(iso) {
    var age = (startOfDay(new Date()) - startOfDay(iso)) / 86400000;
    return age < 7 ? "This week" : "Older";
  }
  function snippet(b) { return (b || "").replace(/[#>*`\[\]-]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 110); }

  function renderList() {
    var q = state.q.toLowerCase();
    var list = state.items.filter(function (i) { return !q || (i.title + " " + i.body).toLowerCase().indexOf(q) !== -1; });
    $("sub").textContent = state.items.length + " Markdown notes stored on this server";
    if (!list.length) { $("note-list").innerHTML = '<div class="empty">' + (q ? "No matches." : "No notes yet. Press C to write one.") + "</div>"; return; }
    var last = null;
    $("note-list").innerHTML = list.map(function (i) {
      var b = bucket(i.updated_at), head = "";
      if (b !== last) { last = b; head = '<div class="group-head"><span>' + b + "</span></div>"; }
      return head + '<button type="button" class="note-row" data-note="' + i.id + '" aria-current="' + (i.id === state.sel) + '"><b>' + NM.esc(i.title || "(untitled)") + '</b><span class="meta clamp">' + NM.esc(snippet(i.body)) + '</span><span class="meta">' + NM.esc(NM.ago(i.updated_at)) + "</span></button>";
    }).join("");
  }

  function links(label, arr) {
    return arr.length ? '<h3 class="meta" style="margin:16px 0 6px">' + label + " · " + arr.length + "</h3>" + arr.map(function (l) { return '<a class="pill" style="margin:0 6px 6px 0" href="/item/' + l.item_id + '">' + NM.esc(l.item_title || l.item_id) + "</a>"; }).join("") : "";
  }

  function open(id) {
    state.sel = id;
    history.replaceState(null, "", "/notes?note=" + id);
    renderList();
    $("note-pane").innerHTML = '<div class="skeleton" style="width:50%;margin:24px"></div>';
    return NM.api("/api/items/" + id + "/view").then(function (v) {
      var i = v.item, tags = v.tag_names.map(function (t) { return "#" + NM.esc(t); }).join(" ");
      $("note-pane").innerHTML = '<div class="note-bar"><span class="meta">' + NM.srcTag(v.source, "") + " · Markdown · edited " + NM.esc(NM.ago(i.updated_at)) + '</span><span class="meta">' + tags + '</span><a class="btn" href="/item/' + id + '">Open and edit</a></div><article class="doc"><h2 class="note-title">' + NM.esc(i.title) + '</h2><div class="body">' + (v.rendered_body || '<p class="muted">Empty note.</p>') + "</div>" + links("Linked from", v.links.incoming || []) + links("Links to", v.links.outgoing || []) + "</article>";
      $("note-pane").scrollTop = 0;
    }).catch(function (e) {
      $("note-pane").innerHTML = '<div class="empty due-over" role="alert">Could not open this note: ' + NM.esc(e.message) + "</div>";
    });
  }

  function load() {
    return NM.api("/api/find-items?is_task=false&limit=500&order_by=updated").then(function (d) {
      state.items = d.items;
      if (state.sel && !d.items.some(function (i) { return i.id === state.sel; })) state.sel = null;
      renderList();
      if (!state.sel && d.items.length && window.innerWidth > 900) return open(d.items[0].id);
      if (!state.sel) $("note-pane").innerHTML = '<div class="empty">Select a note to read it.</div>';
    }).catch(function (e) {
      $("note-list").innerHTML = '<div class="empty due-over" role="alert">Could not load: ' + NM.esc(e.message) + ' <button class="btn" id="retry">Retry</button></div>';
      var r = $("retry"); if (r) r.addEventListener("click", load);
    });
  }

  document.addEventListener("input", function (e) { if (e.target.id === "filter") { state.q = e.target.value; renderList(); } });
  document.addEventListener("click", function (e) {
    var n = e.target.closest("[data-note]");
    if (n) open(n.getAttribute("data-note"));
  });
  load();
  var refresh = NM.live(function () { return load().then(function () { if (state.sel) return open(state.sel); }); }, 60000);
  document.addEventListener("nm:changed", refresh);
})();
