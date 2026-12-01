/* Search page: query, results by kind, import from a connected source. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var host = $("list");
  var kind = host.getAttribute("data-kind");
  var fail = NM.showError;

  var found = null, searchIn = "all";
  // A snippet is cut from the raw markdown: drop link targets "(https://...)", table rules and pipes, bold marks.
  function unlinked(s) {
    return String(s || "").replace(/\((?:https?|mailto):[^)\s]*\)/g, "").replace(/(\|\s*:?-{3,}:?\s*)+\|?/g, " ").replace(/\|/g, " ").replace(/\*\*|__|`/g, "").replace(/\s+/g, " ");
  }
  function snippet(s) {
    return NM.esc(unlinked(s)).replace(/\[([^\]]+)\]/g, "<mark>$1</mark>");
  }
  function marked(raw, snip) {
    var title = NM.plainTitle(raw);
    var m = /\[([^\]]+)\]/.exec(snip || "");
    if (!m || title.toLowerCase().indexOf(m[1].toLowerCase()) === -1) return NM.esc(title);
    var at = title.toLowerCase().indexOf(m[1].toLowerCase());
    return NM.esc(title.slice(0, at)) + "<mark>" + NM.esc(title.slice(at, at + m[1].length)) + "</mark>" + NM.esc(title.slice(at + m[1].length));
  }
  function bodySnippet(i) {
    var plain = unlinked(i.snippet).replace(/[\[\]]/g, "").replace(/…/g, "").replace(/\s+/g, " ").trim();
    // A snippet that is only the start of the title repeats the line above it.
    return plain && NM.plainTitle(i.title).indexOf(plain) === -1 ? '<div class="meta" style="white-space:normal;margin-top:2px">' + snippet(i.snippet) + "</div>" : "";
  }
  function freshness(list) {
    return list.map(function (x) {
      var tone = x.state === "ok" ? "var(--positive)" : x.state === "stale" ? "var(--wait)" : "var(--signal)";
      var age = x.last_sync_age_secs == null ? "" : x.state === "ok" ? " · synced " + NM.ago(new Date(Date.now() - x.last_sync_age_secs * 1000).toISOString()) : " · data from " + NM.ago(new Date(Date.now() - x.last_sync_age_secs * 1000).toISOString());
      return '<span class="meta" style="display:inline-flex;gap:6px;align-items:center"><span aria-hidden="true" style="width:8px;height:8px;border-radius:999px;background:' + tone + '"></span>' + NM.esc(NM.srcName(x.name)) + (x.state === "ok" ? "" : " · " + NM.esc(x.state)) + age + "</span>";
    }).join("");
  }
  function hitInfo(i) { return (found && found.statuses && found.statuses[i.id]) || null; }
  function hitRow(i) {
    var info = hitInfo(i), late = info && info.status === "overdue";
    var right = i.due_at ? '<span class="nums meta' + (late ? " due-over" : "") + '">' + NM.esc(NM.day(i.due_at)) + "</span>" : i.is_task ? '<span class="nums meta">No date</span>' : "";
    return '<div class="row" style="padding:12px 4px;align-items:flex-start;border-bottom:1px solid var(--line)">' + NM.itemIcon(i, info) + '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(i.id) + '">' + marked(i.title || "(untitled)", i.snippet) + "</a>" + bodySnippet(i) + '<div class="meta" style="margin-top:2px">' + NM.srcTag(i.source, "") + "</div></div>" + right + "</div>";
  }
  function section(label, list) {
    return list.length ? '<h2 class="h2" style="margin:24px 0 4px">' + label + ' <span class="meta">' + list.length + "</span></h2>" + list.map(hitRow).join("") : "";
  }
  var searchSort = "best";
  function renderSearch() {
    var d = found, tasks = d.items.filter(function (i) { return i.is_task; }), notes = d.items.filter(function (i) { return !i.is_task; });
    var chips = [["all", "Everything", d.items.length], ["tasks", "Tasks", tasks.length], ["notes", "Notes", notes.length]];
    if (d.remote_hits.length) chips.push(["remote", "Not synced", d.remote_hits.length]);
    var note = d.searched_sources.filter(function (x) { return x.state !== "ok"; });
    $("sub").textContent = d.items.length + (d.truncated ? "+" : "") + " result" + (d.items.length === 1 ? "" : "s") + (note.length ? " · " + note.map(function (x) { return NM.srcName(x.name) + " is " + x.state; }).join(", ") + ", so results may be incomplete" : "");
    var head = '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:10px"><div class="tabs" role="tablist" aria-label="Search in" style="margin:0">' + chips.map(function (ch) {
      return '<button type="button" class="tab" role="tab" data-search-in="' + ch[0] + '" aria-selected="' + (searchIn === ch[0]) + '">' + ch[1] + '<span class="count">' + ch[2] + "</span></button>";
    }).join("") + '</div><label class="meta" style="margin-left:auto;display:flex;gap:8px;align-items:center">Sort <select class="field" id="search-sort" aria-label="Sort"><option value="best"' + (searchSort === "best" ? " selected" : "") + '>Best match</option><option value="edited"' + (searchSort === "edited" ? " selected" : "") + '>Recently edited</option><option value="due"' + (searchSort === "due" ? " selected" : "") + '>Due date</option></select></label></div><div style="display:flex;gap:16px;flex-wrap:wrap;margin-bottom:16px">' + freshness(d.searched_sources) + "</div>";
    var shown = (searchIn === "tasks" ? tasks : searchIn === "notes" ? notes : d.items).slice();
    if (searchSort === "edited") shown.sort(function (a, b) { return String(b.updated_at || "") < String(a.updated_at || "") ? -1 : 1; });
    else if (searchSort === "due") shown.sort(function (a, b) { return String(a.due_at || "9999") < String(b.due_at || "9999") ? -1 : 1; });
    var body = "";
    if (searchIn !== "remote" && shown.length) {
      var top = shown[0], rest = shown.slice(1);
      body += '<div class="panel" style="padding:16px 20px;margin-bottom:8px"><div class="meta">Top result</div><div style="display:flex;justify-content:space-between;gap:12px;align-items:flex-start"><div><span style="display:inline-flex;vertical-align:middle;margin-right:8px">' + NM.itemIcon(top, hitInfo(top)) + '</span><a class="title" style="font-size:20px;line-height:28px;font-weight:600" href="/item/' + encodeURIComponent(top.id) + '">' + marked(top.title || "(untitled)", top.snippet) + "</a>" + bodySnippet(top) + '<div class="meta" style="margin-top:4px">' + [NM.srcTag(top.source, ""), top.due_at ? "due " + NM.esc(NM.day(top.due_at)) : ""].filter(Boolean).join(" · ") + '</div></div><a class="btn" href="/item/' + encodeURIComponent(top.id) + '">Open</a></div></div>';
      var t = rest.filter(function (i) { return i.is_task; }), n = rest.filter(function (i) { return !i.is_task; });
      body += section("Tasks", t) + section("Notes", n);
    }
    if ((searchIn === "all" || searchIn === "remote") && d.remote_hits.length) {
      body += '<div class="panel" style="padding:16px 20px;margin-top:24px;border-style:dashed"><div style="display:flex;justify-content:space-between;gap:12px"><h2 class="h2">Not synced yet</h2><span class="meta">Found by searching the source directly</span></div><p class="meta" style="margin:4px 0 8px">These match but are not in NotesMCP because they sit in something you do not sync.</p>' + d.remote_hits.map(function (h, k) {
        return '<div class="row" style="padding:10px 0;align-items:center"><div class="grow"><a class="title" href="' + NM.esc(h.url || "#") + '" target="_blank" rel="noopener noreferrer">' + NM.title(h.title, "(untitled)") + '</a><div class="meta">' + NM.esc(h.source) + " · " + NM.esc(h.external_id || "") + '</div></div><button type="button" class="btn" data-import="' + k + '">Import</button></div>';
      }).join("") + "</div>";
    }
    var none = "No matches for “" + NM.esc(found.query) + "”.";
    if (found.did_you_mean) none += ' <p class="u-mt-8">Did you mean <a class="link" href="/search?q=' + encodeURIComponent(found.did_you_mean) + '" data-suggest="' + NM.esc(found.did_you_mean) + '">' + NM.esc(found.did_you_mean) + "</a>? " + found.did_you_mean_count + " result" + (found.did_you_mean_count === 1 ? "" : "s") + ".</p>";
    host.innerHTML = head + (body || '<div class="panel"><div class="empty" style="text-align:left">' + none + "</div></div>");
  }
  function doSearch(q) {
    $("err").textContent = "";
    $("q").removeAttribute("aria-invalid"); $("q-hint").textContent = "";
    if (!q.trim()) { found = null; host.innerHTML = '<div class="panel"><div class="empty">Type a query.</div></div>'; return Promise.resolve(); }
    host.innerHTML = '<div class="u-pad-16"><div class="skeleton" style="width:45%"></div></div>';
    return NM.api("/api/v1/queries/search?text=" + encodeURIComponent(q) + "&limit=50&remote=auto&compact=true", { method: "POST", body: {} }).then(function (d) {
      d.query = q; found = d; searchIn = "all"; renderSearch();
      var ids = d.items.filter(function (i) { return i.is_task; }).map(function (i) { return i.id; });
      if (ids.length) NM.statuses(ids).then(function (infos) { if (found === d) { d.statuses = infos; renderSearch(); } });
    }).catch(function (e) {
      host.innerHTML = "";
      if (e.status === 422) { var box = $("q"); box.setAttribute("aria-invalid", "true"); $("q-hint").textContent = e.message; $("sub").textContent = ""; }
      else fail(e);
    });
  }

    $("search-form").addEventListener("submit", function (e) {
      e.preventDefault();
      history.replaceState(null, "", "/search?q=" + encodeURIComponent($("q").value));
      doSearch($("q").value);
    });
  document.addEventListener("click", function (e) {
    var sug = e.target.closest("[data-suggest]");
    if (sug) { e.preventDefault(); $("q").value = sug.getAttribute("data-suggest"); history.replaceState(null, "", "/search?q=" + encodeURIComponent($("q").value)); doSearch($("q").value); return; }
    var sin = e.target.closest("[data-search-in]");
    if (sin && found) { searchIn = sin.getAttribute("data-search-in"); renderSearch(); return; }
    var imp = e.target.closest("[data-import]");
    if (imp && found) {
      var h = found.remote_hits[parseInt(imp.getAttribute("data-import"), 10)];
      imp.disabled = true;
      NM.api("/api/v1/queries/import-remote", { body: { source: h.source, external_id: h.external_id } }).then(function () { NM.toast("Imported: " + NM.plainTitle(h.title)); return doSearch($("q").value); }).catch(function (err) { imp.disabled = false; NM.toast(err.message); });
      return;
    }
  });
  document.addEventListener("change", function (e) {
    if (e.target.id === "search-sort") { searchSort = e.target.value; renderSearch(); return; }
  });

  var load = function () { return doSearch($("q").value); };
  load();
})();
