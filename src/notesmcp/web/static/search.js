/* Search page: query, results by kind, import from a connected source. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var host = $("list");
  var kind = host.getAttribute("data-kind");
  var fail = NM.showError;

  if (kind === "search") NM.noteSearchUsed();
  var found = null, searchIn = "all";
  // The server sends a snippet as plain text, matches in [brackets] and "…" where it was cut.
  function snippet(s) {
    return NM.esc(String(s || "")).replace(/\[([^\]]+)\]/g, "<mark>$1</mark>");
  }
  function marked(raw, snip) {
    var title = NM.plainTitle(raw);
    var m = /\[([^\]]+)\]/.exec(snip || "");
    if (!m || title.toLowerCase().indexOf(m[1].toLowerCase()) === -1) return NM.esc(title);
    var at = title.toLowerCase().indexOf(m[1].toLowerCase());
    return NM.esc(title.slice(0, at)) + "<mark>" + NM.esc(title.slice(at, at + m[1].length)) + "</mark>" + NM.esc(title.slice(at + m[1].length));
  }
  function bodySnippet(i) {
    var plain = String(i.snippet || "").replace(/[\[\]]/g, "").replace(/…/g, "").replace(/\s+/g, " ").trim();
    // A snippet that is only the start of the title repeats the line above it.
    return plain && NM.plainTitle(i.title).indexOf(plain) === -1 ? '<div class="meta search-snippet">' + snippet(i.snippet) + "</div>" : "";
  }
  /* Sources named under the search: all of them when there are two or more, else only one that is behind. */
  function freshness(list) {
    var several = list.length > 1;
    return list.filter(function (x) { return several || x.state !== "ok"; }).map(function (x) {
      var words = NM.sourceState(x), tone = words.shape === "done" || words.shape === "open" ? "ok" : words.shape === "waiting" ? "wait" : "bad";
      var age = x.last_sync_age_secs == null ? "" : x.state === "ok" ? " · synced " + NM.ago(new Date(Date.now() - x.last_sync_age_secs * 1000).toISOString()) : " · data from " + NM.ago(new Date(Date.now() - x.last_sync_age_secs * 1000).toISOString());
      return '<span class="meta s-4676fd4"><span aria-hidden="true" class="src-dot ' + tone + '"></span>' + NM.esc(NM.srcName(x.name)) + (words.note ? " · " + NM.esc(words.note) : "") + age + "</span>";
    }).join("");
  }
  function hitInfo(i) { return (found && found.statuses && found.statuses[i.id]) || null; }
  function hitRow(i) {
    var info = hitInfo(i), late = info && info.status === "overdue";
    var right = i.due_at ? '<span class="nums meta' + (late ? " due-over" : "") + '">' + NM.esc(NM.day(i.due_at)) + "</span>" : "";
    return '<div class="row s-7f1630a">' + NM.itemIcon(i, info) + '<div class="grow"><a class="title" href="/item/' + encodeURIComponent(i.id) + '">' + marked(i.title || "(untitled)", i.snippet) + "</a>" + bodySnippet(i) + '<div class="meta s-7a21c6a">' + [NM.refTag(i.ref), NM.srcTag(i.source)].filter(Boolean).join(" · ") + "</div></div>" + right + "</div>";
  }
  /* A group's heading counts every hit of its kind, as its tab does, the top result included. */
  function section(label, list, total, row) {
    return list.length ? '<h2 class="h2 s-99a5df3">' + label + ' <span class="meta">' + total + "</span></h2>" + list.map(row || hitRow).join("") : "";
  }
  /* A record has no snippet: mark the first searched word its title holds. */
  function markedWords(title, query) {
    var words = String(query || "").split(/\s+/).map(function (w) { return w.replace(/^[-"]+|["*]+$/g, ""); }).filter(function (w) { return w && !/^(OR|AND|NOT)$/.test(w); });
    for (var k = 0; k < words.length; k++) {
      var html = marked(title, "[" + words[k] + "]");
      if (html.indexOf("<mark>") >= 0) return html;
    }
    return NM.esc(NM.plainTitle(title));
  }
  function recordRow(r) {
    return '<div class="row s-7f1630a"><div class="grow"><a class="title" href="/record/' + encodeURIComponent(r.id) + '">' + markedWords(r.title, found && found.query) + '</a><div class="meta">' + NM.esc(NM.humanName(r.type)) + " \u00b7 " + NM.esc(r.project.name) + "</div></div></div>";
  }
  var searchSort = "best";
  function renderSearch() {
    var d = found, tasks = d.items.filter(function (i) { return i.is_task; }), notes = d.items.filter(function (i) { return !i.is_task; });
    // Records count by their total, not the page shown, so every figure agrees with the Records heading.
    var everything = d.items.length + d.records_total;
    // Tasks and Notes split the loaded page; with more pages to come they read "41+", like the heading.
    var more = d.next_cursor ? "+" : "";
    var chips = [["all", "Everything", everything + more], ["tasks", "Tasks", tasks.length + more], ["notes", "Notes", notes.length + more]];
    if (d.remote_hits.length) chips.push(["remote", "Not synced", d.remote_hits.length]);
    if (d.records.length) chips.push(["records", "Records", d.records_total]);
    var note = d.searched_sources.filter(function (x) { return x.state !== "ok"; });
    $("sub").textContent = everything + (d.next_cursor ? "+" : "") + " result" + (everything === 1 ? "" : "s") + (note.length ? " · " + note.map(function (x) { return NM.srcName(x.name) + " is " + x.state.replace("_", " "); }).join(", ") + ", so results may be incomplete" : "");
    var head = '<div class="s-a38e67e"><div class="tabs s-1169661" role="tablist" aria-label="Search in">' + chips.map(function (ch) {
      return '<button type="button" class="tab" role="tab" data-search-in="' + ch[0] + '" aria-selected="' + (searchIn === ch[0]) + '">' + ch[1] + '<span class="count">' + ch[2] + "</span></button>";
    }).join("") + '</div><label class="meta s-5b2be1d">Sort <select class="field" id="search-sort" aria-label="Sort"><option value="best"' + (searchSort === "best" ? " selected" : "") + '>Best match</option><option value="updated"' + (searchSort === "updated" ? " selected" : "") + '>Recently edited</option><option value="due"' + (searchSort === "due" ? " selected" : "") + '>Due date</option></select></label></div><div class="s-a2f6666" data-search-sources>' + freshness(d.searched_sources) + "</div>";
    // The server sorts (every page in the same order), so the list here is shown as it came.
    var shown = (searchIn === "records" ? [] : searchIn === "tasks" ? tasks : searchIn === "notes" ? notes : d.items).slice();
    var body = "";
    if (searchIn !== "remote" && shown.length && d.sort !== "best") {
      // Sorted by date, the order is the point: one plain list, with no Top result and no groups.
      NM.listContext.remember(shown.map(function (i) { return i.id; }));
      body += '<div class="search-plain">' + shown.map(hitRow).join("") + "</div>";
    } else if (searchIn !== "remote" && shown.length) {
      var top = shown[0], rest = shown.slice(1);
      body += '<div class="panel s-5ebb1a6"><div class="meta">Top result</div><div class="s-8a84800"><div><span class="s-3aab4a2">' + NM.itemIcon(top, hitInfo(top)) + '</span><a class="title s-448b698" href="/item/' + encodeURIComponent(top.id) + '">' + marked(top.title || "(untitled)", top.snippet) + "</a>" + bodySnippet(top) + '<div class="meta s-96ad609">' + [NM.srcTag(top.source), top.due_at ? "due " + NM.esc(NM.day(top.due_at)) : ""].filter(Boolean).join(" · ") + '</div></div><a class="btn" href="/item/' + encodeURIComponent(top.id) + '">Open</a></div></div>';
      var t = rest.filter(function (i) { return i.is_task; }), n = rest.filter(function (i) { return !i.is_task; });
      // The item pages step through the results as listed here; records have their own pages and stay out.
      NM.listContext.remember([top].concat(t, n).map(function (i) { return i.id; }));
      body += section("Tasks", t, tasks.length) + section("Notes", n, notes.length);
    }
    if (searchIn !== "remote" && searchIn !== "records" && d.next_cursor) {
      body += '<div class="load-more"><button type="button" class="btn" id="more-hits">Show more</button><span class="meta"> ' + d.items.length + " shown</span></div>";
    }
    if ((searchIn === "all" || searchIn === "records") && d.records.length) {
      body += '<section data-section="records">' + section("Records", d.records, d.records_total, recordRow) + (d.records_cursor
        ? '<div class="load-more"><button type="button" class="btn" id="more-records">Show more records</button><span class="meta"> ' + d.records.length + " of " + d.records_total + " shown</span></div>"
        : "") + "</section>";
    }
    if ((searchIn === "all" || searchIn === "remote") && d.remote_hits.length) {
      body += '<div class="panel s-ecdd34b"><div class="s-20fee6b"><h2 class="h2">Not synced yet</h2><span class="meta">Found by searching the source directly</span></div><p class="meta s-54eb290">These match but are not in NotesMCP because they sit in something you do not sync.</p>' + d.remote_hits.map(function (h, k) {
        return '<div class="row s-4157fbe"><div class="grow"><a class="title" href="' + NM.href(h.url) + '" target="_blank" rel="noopener noreferrer">' + NM.title(h.title, "(untitled)") + '</a><div class="meta">' + NM.esc(h.source) + " · " + NM.esc(h.external_id || "") + '</div></div><button type="button" class="btn" data-import="' + k + '">Import</button></div>';
      }).join("") + "</div>";
    }
    var none = "No matches for “" + NM.esc(found.query) + "”.";
    if (found.did_you_mean) none += ' <p class="u-mt-8">Did you mean <a class="link" href="/search?q=' + encodeURIComponent(found.did_you_mean) + '" data-suggest="' + NM.esc(found.did_you_mean) + '">' + NM.esc(found.did_you_mean) + "</a>? " + found.did_you_mean_count + " result" + (found.did_you_mean_count === 1 ? "" : "s") + ".</p>";
    if (found.hidden_matches) none += ' <p class="meta u-mt-8">' + hiddenLine(found.hidden_matches) + "</p>";
    if (NM.quickAdd.offers(found.query)) none += '<p class="u-mt-8"><button type="button" class="btn" data-create-from-search>Create task “' + NM.esc(found.query.trim()) + "”</button></p>";
    host.innerHTML = head + (body || '<div class="panel"><div class="empty s-6be0d8b">' + none + "</div></div>");
  }
  /* Search hides what every list hides; an empty answer still says such matches exist (the server stops at 100). */
  function hiddenLine(n) {
    return n === 1 ? "1 match is hidden: it is archived, in an archived project, or snoozed."
      : n + (n >= 100 ? "+" : "") + " matches are hidden: they are archived, in an archived project, or snoozed.";
  }
  /* Only the newest query may draw: an older, slower answer must not replace the results of the one you typed last. */
  var newest = 0, PAGE = 50;
  /* A changed sort keeps the tab and dims the list in place while the server answers; a new query starts over. */
  function doSearch(q, resorting) {
    var mine = ++newest;
    $("q").removeAttribute("aria-invalid"); $("q-hint").textContent = "";
    if (!q.trim()) { found = null; host.innerHTML = '<div class="panel"><div class="empty">Type a query.</div></div>'; return Promise.resolve(); }
    if (resorting && found) markSearching(true);
    else { host.innerHTML = '<div class="u-pad-16"><div class="skeleton rows" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i></div></div>'; NM.watchSkeleton(host.querySelector(".skeleton")); }
    var sort = searchSort;
    return Promise.all([
      NM.server.queries.search(q, PAGE, "auto", true, { sort: sort }),
      NM.server.records.search(q, 10)
    ]).then(function (both) {
      if (mine !== newest) return;
      markSearching(false);
      var d = both[0];
      d.records = both[1].items; d.records_total = both[1].total; d.records_cursor = both[1].next_cursor;
      d.query = q; d.sort = sort; found = d;
      if (!resorting) searchIn = "all";
      renderSearch();
      withStatuses(d, d.items);
    }).catch(function (e) {
      if (mine !== newest) return;
      markSearching(false);
      host.innerHTML = "";
      if (e.status === 422) { var box = $("q"); box.setAttribute("aria-invalid", "true"); $("q-hint").textContent = e.message; $("sub").textContent = ""; }
      else NM.loadFailed(host, e, function () { doSearch(q, resorting); }, "results");
    });
  }

    $("search-form").addEventListener("submit", function (e) {
      e.preventDefault();
      history.replaceState(null, "", "/search?q=" + encodeURIComponent($("q").value));
      doSearch($("q").value);
    });
  function markSearching(on) {
    host.classList.toggle("is-searching", on);
    host.setAttribute("aria-busy", on ? "true" : "false");
  }
  /* A late answer applies only to the results it was asked for, and only while no newer search has started:
     a newer query keeps `found` until its own answer arrives. */
  function stillShown(d, gen) { return found === d && gen === newest; }
  /* Redraw without losing the hit the keyboard is on: the same link takes focus again. */
  function renderKeepingFocus() {
    var el = document.activeElement, href = el && host.contains(el) && el.matches("a.title") ? el.getAttribute("href") : null;
    renderSearch();
    var again = href && host.querySelector('a.title[href="' + CSS.escape(href) + '"]');
    if (again && again !== document.activeElement) again.focus();
  }
  /* Task rows show their status once it is known; asked for each page as it arrives. */
  function withStatuses(d, items) {
    var ids = items.filter(function (i) { return i.is_task; }).map(function (i) { return i.id; }), gen = newest;
    if (!ids.length) return;
    NM.statuses(ids).then(function (infos) {
      if (!stillShown(d, gen)) return;
      d.statuses = Object.assign({}, d.statuses || {}, infos);
      renderKeepingFocus();
    });
  }
  /* The next 50 hits, in the same order, join the list; a newer search in the meantime keeps its own. */
  function moreHits(d, btn) {
    var gen = newest;
    btn.disabled = true;
    return NM.withBusy(btn, NM.server.queries.search(d.query, PAGE, "off", true, { sort: d.sort, cursor: d.next_cursor })).then(function (page) {
      if (!stillShown(d, gen)) return;
      var seen = {};
      d.items.forEach(function (i) { seen[i.id] = true; });
      var fresh = page.items.filter(function (i) { return !seen[i.id]; });
      d.items = d.items.concat(fresh); d.next_cursor = page.next_cursor;
      renderSearch();
      withStatuses(d, fresh);
      // Keyboard users land on the first new row, not back at the top.
      var first = fresh[0] && host.querySelector('a.title[href="/item/' + encodeURIComponent(fresh[0].id) + '"]');
      if (first) first.focus();
    }).catch(function (e) { if (!stillShown(d, gen)) return; btn.disabled = false; fail(e); });
  }
  /* The next page of records joins the list; a newer search in the meantime keeps its own. */
  function moreRecords(d, btn) {
    var gen = newest;
    btn.disabled = true;
    return NM.server.records.search(d.query, 10, d.records_cursor).then(function (page) {
      if (!stillShown(d, gen)) return;
      d.records = d.records.concat(page.items); d.records_cursor = page.next_cursor;
      renderSearch();
    }).catch(function (e) { if (!stillShown(d, gen)) return; btn.disabled = false; fail(e); });
  }

  document.addEventListener("click", function (e) {
    var more = e.target.closest("#more-records");
    if (more && found) { moreRecords(found, more); return; }
    var moreItems = e.target.closest("#more-hits");
    if (moreItems && found) { moreHits(found, moreItems); return; }
    var make = e.target.closest("[data-create-from-search]");
    if (make && found) {
      make.disabled = true;
      NM.quickAdd.session().submit(found.query, {}).then(function (item) { if (item) NM.quickAdd.announce(item); })
        .catch(function (err) { make.disabled = false; NM.reportError(err); });
      return;
    }
    var sug = e.target.closest("[data-suggest]");
    if (sug) { e.preventDefault(); $("q").value = sug.getAttribute("data-suggest"); history.replaceState(null, "", "/search?q=" + encodeURIComponent($("q").value)); doSearch($("q").value); return; }
    var sin = e.target.closest("[data-search-in]");
    if (sin && found) { searchIn = sin.getAttribute("data-search-in"); renderSearch(); return; }
    var imp = e.target.closest("[data-import]");
    if (imp && found) {
      var h = found.remote_hits[parseInt(imp.getAttribute("data-import"), 10)];
      imp.disabled = true;
      NM.server.queries.importRemote({ source: h.source, external_id: h.external_id }).then(function () { NM.toast("Imported: " + NM.plainTitle(h.title)); return doSearch($("q").value); }).catch(function (err) { imp.disabled = false; NM.toast(err.message); });
      return;
    }
  });
  document.addEventListener("change", function (e) {
    if (e.target.id === "search-sort") { searchSort = e.target.value; doSearch($("q").value, true); return; }
  });

  var load = function () { return doSearch($("q").value); };
  load();
})();
