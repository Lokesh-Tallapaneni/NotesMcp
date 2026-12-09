/* NotesMCP v3 shared client: API helper, status shapes, toast with undo, sidebar counts, new-item
   dialog, theme and mobile menu. Pages fetch their own data through NM.server (api.js) and re-render in place. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});

  NM.esc = function (s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  };

  /* Cut to ``max`` characters counted by code point, so an emoji is never split in half. */
  NM.clip = function (text, max) {
    var chars = Array.from(String(text == null ? "" : text));
    return chars.length > max ? chars.slice(0, max - 1).join("") + "…" : chars.join("");
  };

  /* What a credential save still needs you to know: the provider's warnings, then each field an
     environment variable overrides. Plain text, one sentence each. */
  NM.saveNotes = function (r) {
    var notes = ((r && r.warnings) || []).slice();
    ((r && r.env_overrides) || []).forEach(function (o) {
      notes.push(o.field + " comes from " + o.env_var + ", which wins over the value saved here.");
    });
    if (r && r.cleared && r.cleared.length) notes.push("Removed: " + r.cleared.join(", ") + ".");
    return notes;
  };
  /* A link from a source's data: only an absolute http(s) address, else "" (no javascript: or data:). */
  NM.safeUrl = function (url) {
    var s = String(url == null ? "" : url).trim();
    return /^https?:\/\/[^\s]/i.test(s) && !/[\u0000-\u001f]/.test(s) ? s : "";
  };
  /* An href or src value ready for markup: a path on this server or a safe web link, else "#". */
  NM.href = function (url) {
    var s = String(url == null ? "" : url).trim();
    var local = /^\/(?!\/)/.test(s) && !/[\u0000-\u001f\s]/.test(s);
    return NM.esc(local || NM.safeUrl(s) ? s : "#");
  };

  /* One CSV cell. Text a spreadsheet would run as a formula (= + - @ tab CR) is kept as text. */
  NM.csvCell = function (v) {
    var s = v == null ? "" : String(v);
    if (typeof v === "string" && /^[=+\-@\t\r]/.test(s)) s = "'" + s;
    return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  };
  NM.csv = function (rows) {
    return rows.map(function (r) { return r.map(NM.csvCell).join(","); }).join("\n") + "\n";
  };
  NM.downloadCsv = function (rows, name) {
    var a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([NM.csv(rows)], { type: "text/csv" }));
    a.download = name; a.click(); URL.revokeObjectURL(a.href);
  };

  /* The one error for "the request never reached the server" (offline, dropped, refused). */
  NM.networkError = function () {
    var e = new Error("Can't reach the server. Check your connection and try again.");
    e.status = 0;
    e.code = "offline";
    return e;
  };

  /* A request that gets no answer: "Still working..." after API_TIMING.slow, abort after API_TIMING.abort
     (0 disables the limit, e.g. a large upload). Both are plain properties so tests can shorten them. */
  NM.API_TIMING = { slow: 10000, abort: 30000 };
  NM.timeoutError = function () {
    var e = new Error("The server is taking too long to answer. Try again.");
    e.status = 0;
    e.code = "timeout";
    return e;
  };
  var slowCount = 0;
  function showSlow(on) {
    slowCount = Math.max(0, slowCount + (on ? 1 : -1));
    var el = document.getElementById("nm-slow");
    if (slowCount && !el) {
      el = document.createElement("div");
      el.id = "nm-slow";
      el.className = "slow-note";
      el.setAttribute("role", "status");
      el.textContent = "Still working…";
      document.body.appendChild(el);
    } else if (!slowCount && el && el.parentNode) {
      el.parentNode.removeChild(el);
    }
  }
  NM.watchRequest = function (limit) {
    var ctl = typeof AbortController !== "undefined" ? new AbortController() : null;
    var slowTimer = null, abortTimer = null, slow = false, expired = false, finished = false;
    if (limit !== 0) {
      slowTimer = setTimeout(function () { slow = true; showSlow(true); }, Math.min(NM.API_TIMING.slow, limit || NM.API_TIMING.slow));
      abortTimer = setTimeout(function () { expired = true; if (ctl) ctl.abort(); }, limit);
    }
    return {
      signal: ctl ? ctl.signal : undefined,
      timedOut: function () { return expired; },
      done: function () {
        if (finished) return;
        finished = true;
        clearTimeout(slowTimer);
        clearTimeout(abortTimer);
        if (slow) showSlow(false);
      },
    };
  };

  /* Failures worth offering Retry for: nothing arrived, rate limited, or the server stumbled. */
  NM.isRetryable = function (err) { return !!err && (err.status === 0 || err.status === 429 || err.status >= 500); };

  /* The rule for a failed one-click action: a toast, with Retry when trying again can help.
     (Forms show their error inline, next to the field.) */
  /* The block a list shows when it could not load: what failed, why, and a Retry that runs ``retry``. */
  NM.loadFailedHtml = function (err, what) {
    return '<div class="empty due-over load-failed" role="alert">Could not load' + (what ? " " + NM.esc(what) : "") + ": " +
      NM.esc(err && err.message ? err.message : String(err)) + ' <button type="button" class="btn" data-load-retry>Retry</button></div>';
  };
  NM.loadFailed = function (host, err, retry, what) {
    host.innerHTML = NM.loadFailedHtml(err, what);
    var block = host.querySelector(".load-failed");
    if (block) block.__nmRetry = retry;
  };
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-load-retry]");
    var block = b && b.closest(".load-failed");
    if (block && block.__nmRetry) block.__nmRetry();
  });

  /* An error beside the page's own controls: into #err, and out of #ok. */
  NM.showError = function (err) {
    var ok = document.getElementById("ok"), box = document.getElementById("err");
    if (ok) ok.textContent = "";
    if (box) box.textContent = (err && err.message) || String(err);
  };

  NM.reportError = function (err, retry) {
    NM.toast(err && err.message ? err.message : "Something went wrong.", retry && NM.isRetryable(err) ? retry : null, "Retry");
  };

  /* Headers every request carries. The same-origin marker lets a cookie-signed-in browser make changes (a
     cross-site form cannot send it). */
  NM.requestHeaders = function () {
    var headers = { Accept: "application/json", "X-Requested-With": "NotesMCP" };
    var csrf = document.querySelector('meta[name="csrf"]');
    if (csrf && csrf.content) headers["x-csrf-token"] = csrf.content;
    return headers;
  };

  NM.api = function (path, opts) {
    opts = opts || {};
    var init = { method: opts.method || "GET", headers: NM.requestHeaders() };
    if (opts.body !== undefined) {
      init.method = opts.method || "POST";
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.body);
    }
    if (init.method !== "GET" && typeof navigator !== "undefined" && navigator.onLine === false) return Promise.reject(NM.networkError());
    // The server may announce this very change before its answer reaches us, so the quiet window starts now.
    if (init.method !== "GET") NM.noteOwnWrite();
    var limit = opts.timeoutMs === undefined ? NM.API_TIMING.abort : opts.timeoutMs;
    var guard = NM.watchRequest(limit);
    init.signal = guard.signal;
    return fetch(path, init).catch(function () { guard.done(); throw guard.timedOut() ? NM.timeoutError() : NM.networkError(); }).then(function (r) {
      guard.done();
      if (init.method !== "GET" && r.ok) NM.noteOwnWrite();
      return r.text().then(function (t) {
        // opts.text: the body as it is (an attachment shown as text), not parsed as JSON.
        if (opts.text && r.ok) return t;
        var data = null;
        try { data = t ? JSON.parse(t) : null; } catch (_) { data = undefined; }
        if (!r.ok || data === undefined) {
          if (r.status === 401 && NM.needsKey(data)) NM.signIn();
          var e = new Error(NM.errorText(r.status, data));
          e.status = r.status;
          e.code = data && data.code;
          e.details = data && data.details;
          throw e;
        }
        // opts.withStatus: when the status is part of the answer (a create that found an existing row says 200, not 201).
        return opts.withStatus ? { status: r.status, data: data } : data;
      });
    }, function (e) { guard.done(); throw e; });
  };

  /* A list read page by page. ``fetchPage(token)`` resolves {items, next, total?}; token null is the
     first page and ``next`` null means there is no more. ``load`` re-reads as many rows as were shown,
     so a refresh does not drop rows the person already loaded; ``more`` appends the next page. */
  NM.pager = function (fetchPage) {
    var p = { items: [], next: null, total: null };
    function take(page, append) {
      p.items = append ? p.items.concat(page.items) : page.items;
      p.next = page.next || null;
      p.total = page.total == null ? null : page.total;
      return p;
    }
    function grow(want) {
      if (!p.next || p.items.length >= want) return Promise.resolve(p);
      return fetchPage(p.next).then(function (page) { take(page, true); return grow(want); });
    }
    p.load = function () {
      var want = p.items.length;
      return fetchPage(null).then(function (page) { take(page, false); return grow(want); });
    };
    p.more = function () {
      return p.next ? fetchPage(p.next).then(function (page) { return take(page, true); }) : Promise.resolve(p);
    };
    /* "Showing the first N of M" and a Load more button while rows are left; "" when all are shown. */
    p.footer = function () {
      if (!p.next) return "";
      var n = p.items.length;
      return '<div class="more-bar" role="status"><span class="meta">Showing the first ' + n + (p.total != null ? " of " + p.total : "") + '</span><button type="button" class="btn" data-load-more>Load more</button></div>';
    };
    return p;
  };
  /* Pages of /queries/find-items for ``query`` (no limit or cursor in it), following next_cursor.
     With ``keep``, rows it rejects are skipped and reading goes on until a page's worth is kept. */
  NM.findItemsPager = function (query, pageSize, keep) {
    var size = pageSize || 200;
    function read(cursor, got) {
      return NM.server.queries.findItems(query + "&limit=" + size + (cursor ? "&cursor=" + encodeURIComponent(cursor) : "")).then(function (d) {
        if (d.statuses) NM.seedStatuses(d.statuses);
        var rows = got.concat(keep ? d.items.filter(keep) : d.items), next = d.next_cursor || null;
        return next && rows.length < size ? read(next, rows) : { items: rows, next: next, total: d.total == null ? null : d.total };
      });
    }
    return NM.pager(function (cursor) { return read(cursor, []); });
  };
  /* One handler for every page: a Load more button asks ``pager`` for its next page, then ``redraw``. */
  NM.wireLoadMore = function (pager, redraw, fail) {
    document.addEventListener("click", function (e) {
      var b = e.target.closest && e.target.closest("[data-load-more]");
      if (!b) return;
      b.disabled = true;
      pager.more().then(redraw).catch(function (err) { b.disabled = false; (fail || function (x) { NM.toast(x.message); })(err); });
    });
  };

  /* The server's time zone (nav/counts.timezone; absent means UTC), read once per page. Days such as
     "today" and a task's due day are the server's, so every page and the phone agree on them. */
  var zone = null;
  NM.serverZone = function () {
    if (zone) return zone;
    var meta = document.querySelector('meta[name="server-zone"]');
    // The shell renders it, so a page starts its own requests at once; only a page without the shell asks.
    if (meta && meta.content) { zone = Promise.resolve(meta.content); return zone; }
    zone = NM.navCounts().then(function (d) { return d.timezone || "UTC"; }, function (e) { zone = null; throw e; });
    return zone;
  };
  /* "YYYY-MM-DD" of the instant ``date`` on the calendar of ``tz``. */
  var dayFormats = {};
  NM.ymdIn = function (tz, date) {
    var parts = {};
    var format = dayFormats[tz] || (dayFormats[tz] = new Intl.DateTimeFormat("en-US", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }));
    format.formatToParts(date).forEach(function (x) { parts[x.type] = x.value; });
    return parts.year + "-" + parts.month + "-" + parts.day;
  };

  /* Synchronous helpers on the server's calendar. The shell renders the zone into a meta tag. */
  NM.zoneId = function () {
    var meta = document.querySelector('meta[name="server-zone"]');
    return (meta && meta.content) || Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  };
  NM.dayKey = function (date) { return NM.ymdIn(NM.zoneId(), date); };
  NM.todayKey = function () { return NM.dayKey(new Date()); };
  function keyDate(key) { var p = key.split("-"); return new Date(Date.UTC(+p[0], +p[1] - 1, +p[2])); }
  NM.addDays = function (key, n) { var d = keyDate(key); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
  NM.daysBetween = function (fromKey, toKey) { return Math.round((keyDate(toKey) - keyDate(fromKey)) / 86400000); };
  NM.weekdayOf = function (key) { return keyDate(key).getUTCDay(); };
  /* The last ``count`` days, oldest first, ending ``endAgo`` days before today. */
  NM.recentDays = function (count, endAgo) {
    var today = NM.todayKey(), out = [];
    for (var i = count - 1; i >= 0; i--) out.push(NM.addDays(today, -(i + (endAgo || 0))));
    return out;
  };
  /* "HH:MM" of an instant on the server's clock. */
  NM.clockIn = function (date) {
    return new Intl.DateTimeFormat("en-GB", { timeZone: NM.zoneId(), hour: "2-digit", minute: "2-digit", hour12: false }).format(date);
  };

  NM.needsKey = function (data) {
    var code = data && data.code;
    return code === "missing_api_key" || code === "invalid_api_key" || code === "no_api_keys" || code === "session_required";
  };

  /* A server that asks for a key cannot be used from a plain browser tab until you sign in with the master key. */
  NM.signIn = function () {
    var to = "/settings/login?next=" + encodeURIComponent(window.location.pathname + window.location.search);
    if (hasUnsaved()) {
      // Never leave an open edit on our own: the draft is kept in this tab and the person chooses.
      NM.toast("Your session ended. Your unsaved text is kept in this tab; sign in to save it.", function () { window.location.assign(to); }, "Sign in");
      return;
    }
    try {
      var last = Number(sessionStorage.getItem("nm-signin-at") || 0);
      if (Date.now() - last < 15000) return; // just sent here: show the message instead of looping
      sessionStorage.setItem("nm-signin-at", String(Date.now()));
    } catch (_) {}
    // Say what happened first; the button goes at once, otherwise we go after a moment.
    NM.toast("Session ended · Sign in", function () { window.location.assign(to); }, "Sign in");
    setTimeout(function () { window.location.assign(to); }, 1800);
  };

  /* Unsaved edits: a page that edits text sets NM.unsaved to a function answering whether it has
     some. Leaving the page then asks first, and NM.signIn does not navigate away on its own. */
  NM.unsaved = null;
  function hasUnsaved() { return !!(NM.unsaved && NM.unsaved()); }
  window.addEventListener("beforeunload", function (e) {
    if (!hasUnsaved()) return;
    e.preventDefault();
    e.returnValue = "";
  });
  /* Drafts kept in this tab's sessionStorage, keyed by item id, so a reload or a sign-in brings them
     back. Storage can be unavailable (private mode, quota); then there is simply no draft. */
  NM.draft = {
    get: function (id) {
      try { var v = sessionStorage.getItem("nm-draft:" + id); return v ? JSON.parse(v) : null; } catch (_) { return null; }
    },
    set: function (id, value) { try { sessionStorage.setItem("nm-draft:" + id, JSON.stringify(value)); } catch (_) { /* no storage: no draft */ } },
    clear: function (id) { try { sessionStorage.removeItem("nm-draft:" + id); } catch (_) { /* no storage: no draft */ } },
  };

  /* The list a detail page was opened from. Each list saves the ids it shows (in this tab) when it
     paints, so the item and record pages can step to the previous and next one. A page reached
     another way (a link elsewhere, the palette, a typed address) finds no list and draws no arrows. */
  var LIST_KEY = "nm-list", LIST_CAP = 2000;
  function readList() {
    try { var v = sessionStorage.getItem(LIST_KEY); return v ? JSON.parse(v) : null; } catch (_) { return null; }
  }
  function saveList(list) { try { sessionStorage.setItem(LIST_KEY, JSON.stringify(list)); } catch (_) { /* no storage: no arrows */ } }
  function pathOf(url) { var m = /^[a-z]+:\/\/[^/]+(\/[^?#]*)/i.exec(url || ""); return m ? m[1] : ""; }
  NM.listContext = {
    /* ``more`` reads the next page: {call: "tasks.view", arg: {...}, cursor} names NM.server.tasks.view. */
    remember: function (ids, total, more) {
      var loc = window.location;
      saveList({
        path: loc.pathname, url: loc.pathname + loc.search, ids: ids.slice(0, LIST_CAP),
        total: Math.max(total || 0, ids.length), more: ids.length < LIST_CAP && more && more.cursor ? more : null,
      });
    },
    /* Where ``id`` sits in the list this page came from, or null when it did not come from one. */
    around: function (id) {
      var list = readList(), i = list ? list.ids.indexOf(id) : -1;
      if (i < 0) return null;
      var from = pathOf(document.referrer), step = /^\/(?:item|record)\/([^/]+)$/.exec(from);
      if (from !== list.path && !(step && list.ids.indexOf(decodeURIComponent(step[1])) >= 0)) return null;
      var last = i === list.ids.length - 1;
      return {
        prev: i > 0 ? list.ids[i - 1] : null, next: last ? null : list.ids[i + 1], more: last && !!list.more,
        index: i + 1, total: list.total, listUrl: list.url,
      };
    },
    /* Reads the list's next page into the saved ids; answers whether any were added. */
    loadMore: function () {
      var list = readList(), more = list && list.more, call = more ? more.call.split(".") : [];
      var read = more && NM.server && NM.server[call[0]] && NM.server[call[0]][call[1]];
      if (!read) return Promise.resolve(false);
      return read(Object.assign({}, more.arg, { cursor: more.cursor })).then(function (page) {
        var had = list.ids.length, seen = {};
        list.ids.forEach(function (x) { seen[x] = true; });
        page.items.forEach(function (row) { if (!seen[row.id] && list.ids.length < LIST_CAP) { seen[row.id] = true; list.ids.push(row.id); } });
        list.more = page.next_cursor && list.ids.length < LIST_CAP ? Object.assign({}, more, { cursor: page.next_cursor }) : null;
        list.total = Math.max(page.total || 0, list.total, list.ids.length);
        saveList(list);
        return list.ids.length > had;
      });
    },
  };

  /* "Back to list ‹ 4 of 37 ›" on a detail page, with [ ] (or K J) to step; hidden without a list. */
  NM.listPager = function (host, id, urlOf) {
    var at = NM.listContext.around(id);
    host.hidden = !at;
    if (!at) { host.innerHTML = ""; return; }
    var forward = !!(at.next || at.more);
    host.innerHTML = '<a class="link" href="' + NM.esc(at.listUrl) + '">Back to list</a>' +
      '<button type="button" class="btn quiet" data-list-step="-1" aria-label="Previous"' + (at.prev ? "" : " disabled") + ">‹</button>" +
      '<span class="meta" aria-live="polite">' + at.index + " of " + at.total + "</span>" +
      '<button type="button" class="btn quiet" data-list-step="1" aria-label="Next"' + (forward ? "" : " disabled") + ">›</button>";
    function go(step) {
      if (step < 0) { if (at.prev) window.location.assign(urlOf(at.prev)); return; }
      if (at.next) { window.location.assign(urlOf(at.next)); return; }
      if (!at.more) return;
      var button = host.querySelector('[data-list-step="1"]');
      NM.withBusy(button, NM.listContext.loadMore()).then(function () {
        at = NM.listContext.around(id) || at;
        if (at.next) window.location.assign(urlOf(at.next));
        else NM.listPager(host, id, urlOf);
      }, function (e) { NM.reportError(e); });
    }
    host.onclick = function (e) {
      var b = e.target.closest && e.target.closest("[data-list-step]");
      if (b && !b.disabled) go(+b.getAttribute("data-list-step"));
    };
    if (host.getAttribute("data-keys")) return;
    host.setAttribute("data-keys", "1");
    document.addEventListener("keydown", function (e) {
      if (host.hidden || e.ctrlKey || e.metaKey || e.altKey || NM.isTyping(e)) return;
      var step = { "[": -1, k: -1, "]": 1, j: 1 }[e.key];
      if (!step) return;
      e.preventDefault();
      go(step);
    });
  };

  /* One vocabulary for reviewing an agent's change. The change is already applied (mode "Apply, let me
     check"), so the choices are Keep or Undo; the old "waiting" wording is gone. */
  NM.REVIEW = {
    mode: "Apply, let me check",
    modeNote: "Agents' changes are applied right away. Keep each one, or Undo it.",
    state: "Applied · Keep or Undo",
    keep: "Keep",
    undo: "Undo",
    kept: "Kept",
    undone: "Undone",
    /* The toast after Keep or Undo on one change: "Kept: Pay rent". */
    named: function (word, title) { return title ? word + ": " + NM.plainTitle(title) : word; },
    pending: function (n) { return n + " agent change" + (n === 1 ? " is" : "s are") + " applied and need" + (n === 1 ? "s" : "") + " your Keep or Undo."; },
  };

  /* "body: must be <= 262144 bytes (got 300000)" as a sentence a person can act on. */
  var LIMITED = { body: "The notes are", title: "The title is", name: "The name is", comment: "The comment is" };
  NM.tooLong = function (field, limit, got) {
    return (LIMITED[field] || "That is") + " too long: up to " + NM.bytes(limit) + " are allowed, and this is " + NM.bytes(got) + ". Shorten it and try again.";
  };

  /* A button that is working: after 300 ms it shows a busy mark (a quick action never flickers). The promise
     passes through unchanged. */
  NM.withBusy = function (el, promise) {
    if (!el) return promise;
    var timer = setTimeout(function () { el.setAttribute("aria-busy", "true"); }, 300);
    var clear = function () { clearTimeout(timer); el.removeAttribute("aria-busy"); };
    promise.then(clear, clear);
    return promise;
  };

  /* One inline "Saved" beside the control, instead of a toast that repeats what is already visible. */
  var savedTimers = {};
  NM.savedNote = function (el, text) {
    if (!el) return;
    var key = el.id || "saved";
    if (!(key in savedTimers)) savedTimers[key] = { before: el.textContent };
    clearTimeout(savedTimers[key].timer);
    el.textContent = text || "Saved";
    savedTimers[key].timer = setTimeout(function () { el.textContent = savedTimers[key].before; delete savedTimers[key]; }, 2500);
  };

  /* POST JSON with upload progress and a Cancel: { promise, cancel }. onProgress gets 0..1. */
  NM.upload = function (path, body, onProgress) {
    var xhr = new XMLHttpRequest(), cancelled = false;
    var promise = new Promise(function (resolve, reject) {
      if (typeof navigator !== "undefined" && navigator.onLine === false) { reject(NM.networkError()); return; }
      xhr.open("POST", path);
      var headers = NM.requestHeaders();
      Object.keys(headers).forEach(function (k) { xhr.setRequestHeader(k, headers[k]); });
      xhr.setRequestHeader("Content-Type", "application/json");
      xhr.upload.onprogress = function (e) { if (onProgress && e.lengthComputable) onProgress(e.loaded / e.total); };
      xhr.onerror = function () { reject(NM.networkError()); };
      xhr.onabort = function () { var e = new Error("Upload cancelled"); e.code = "cancelled"; reject(e); };
      xhr.onload = function () {
        var data = null;
        try { data = xhr.responseText ? JSON.parse(xhr.responseText) : null; } catch (_) { data = undefined; }
        if (xhr.status < 200 || xhr.status >= 300 || data === undefined) {
          if (xhr.status === 401 && NM.needsKey(data)) NM.signIn();
          var e = new Error(NM.errorText(xhr.status, data));
          e.status = xhr.status;
          e.code = data && data.code;
          e.details = data && data.details;
          reject(e);
          return;
        }
        resolve(data);
      };
      xhr.send(JSON.stringify(body));
    });
    return { promise: promise, cancel: function () { cancelled = true; xhr.abort(); }, wasCancelled: function () { return cancelled; } };
  };

  /* Providers and source states from the shell's source-catalog meta; without it a source is its raw name. */
  var catalogRead = null;
  NM.catalog = function () {
    if (catalogRead) return catalogRead;
    var meta = document.querySelector('meta[name="source-catalog"]'), parsed = null, providers = {};
    try { parsed = meta && meta.content ? JSON.parse(meta.content) : null; } catch (e) { parsed = null; }
    ((parsed && parsed.providers) || []).forEach(function (p) { if (p && p.name) providers[p.name] = p; });
    return (catalogRead = { providers: providers, states: parsed && Array.isArray(parsed.states) ? parsed.states : null });
  };
  NM.provider = function (name) { return NM.catalog().providers[name] || null; };
  /* May ``item`` offer the control ``key``: its own server-computed ``can``, else its provider's in the catalog;
     when neither says, the control is offered and the server decides. */
  NM.can = function (item, key) {
    var p = item ? NM.provider(item.source) : null, can = item && item.can && key in item.can ? item.can : p && p.can;
    return can && key in can ? !!can[key] : true;
  };

  /* The sentences both apps say for the shared situations (claudedocs/wording/errors.json; a test keeps
     this copy and the Android strings identical to it). {scope} and {seconds} are filled in by the caller. */
  NM.ERROR_TEXT = {
      "server_error": "The server had a problem. Try again in a moment.",
      "unauthorized": "The server no longer accepts your key. Open Settings and sign in with a new one.",
      "forbidden_scope": "This key is not allowed to do that. It needs {scope} access; sign in with a key that has it.",
      "not_found": "This no longer exists. It may have been deleted somewhere else; refresh to see the latest.",
      "conflict": "This changed somewhere else. Your edit was not saved; the latest version is shown.",
      "read_only": "This item belongs to a connected source and can't be changed from here. Change it in that source.",
      "rate_limited": "Too many requests. Try again in {seconds} s.",
      "already_reviewed": "This change was already reviewed.",
      "cycle": "That would make the items wait on each other. Remove one of the waits first.",
      "offline": "You're offline. This needs a connection.",
      "view_only_key": "This key can only view. Sign in with a key that can write to change things.",
      "rate_limited_soon": "Too many requests. Wait a moment and try again."
  };
  function said(id, fill) {
    return NM.ERROR_TEXT[id].replace(/\{(\w+)\}/g, function (_m, k) { return fill && fill[k] != null ? fill[k] : "{" + k + "}"; });
  }

  /* Plain wording for a failed request: the server's own words when it gave some, else a sentence by status. */
  NM.errorText = function (status, data) {
    if (NM.needsKey(data)) {
      return "This page needs a valid API key, or to be opened on the server's own computer. Sign in with the master key at /settings/login to use it from this browser.";
    }
    var code = data && data.code;
    if (code === "already_reviewed") return said("already_reviewed");
    if (code === "cycle_detected") return said("cycle");
    if (code === "read_only") return said("read_only");
    if ((code === "conflict" || status === 409) && !(data && data.message)) return said("conflict");
    var details = (data && data.details) || {};
    if (code === "source_not_configured") return "Connect " + (details.source ? NM.srcName(details.source) : "that source") + " to do this. Open Settings, then Connect.";
    if (code === "insufficient_scope") return said("forbidden_scope", { scope: details.needed || "the right" });
    if (code === "csrf_failed") return "This page is out of date. Reload it and try again.";
    if (code === "rate_limited" && details.retry_after) return said("rate_limited", { seconds: details.retry_after });
    var own = data && (data.message || (typeof data.detail === "string" ? data.detail : ""));
    var tooLong = /^(\w+): must be <= (\d+) bytes \(got (\d+)\)/.exec(own || "");
    if (tooLong) return NM.tooLong(tooLong[1], Number(tooLong[2]), Number(tooLong[3]));
    if (own) return own;
    if (data === undefined && status >= 200 && status < 300) return "The server sent an answer this page could not read.";
    if (status === 401) return said("unauthorized");
    if (status === 403) return said("forbidden_scope", { scope: "the right" });
    if (status === 404) return said("not_found");
    if (status === 429) return said("rate_limited_soon");
    if (status >= 500) return said("server_error");
    return "Something went wrong (code " + status + ").";
  };

  NM.uniqueKey = function () {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return Date.now().toString(36) + "-" + Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2);
  };

  /* Run ``call(id)`` for every id with at most ``limit`` (default 4) in flight, so a large selection
     does not trip the rate limit. Resolves {ok: [ids], failed: [{id, error}]}; never rejects. */
  NM.eachLimited = function (ids, call, limit) {
    var out = { ok: [], failed: [] }, next = 0;
    function worker() {
      if (next >= ids.length) return Promise.resolve();
      var id = ids[next++];
      return Promise.resolve().then(function () { return call(id); })
        .then(function () { out.ok.push(id); }, function (error) { out.failed.push({ id: id, error: error }); })
        .then(worker);
    }
    var workers = [];
    for (var i = 0; i < Math.min(limit || 4, ids.length); i++) workers.push(worker());
    return Promise.all(workers).then(function () { return out; });
  };

  /* What a refused write tried to do, by op ("refused:<op>:<scope>" in the change log). */
  NM.TRIED = { mark_done: "complete", mark_undone: "reopen", archive_item: "archive", restore_item: "restore", snooze: "snooze", update_item: "edit", add_attachment: "attach a file to" };

  /* True while a key press belongs to a field or an open dialog, so page shortcuts must leave it alone. */
  NM.isTyping = function (e) {
    var t = e && e.target;
    if (document.querySelector("dialog[open]")) return true;
    if (!t) return false;
    if (t.isContentEditable || t.tagName === "TEXTAREA" || t.tagName === "SELECT") return true;
    return t.tagName === "INPUT" && t.type !== "checkbox" && t.type !== "radio" && t.type !== "button";
  };

  /* A file size for people: "512 B", "12 KB", "3.4 MB"; "" when unknown. */
  NM.bytes = function (n) {
    if (n == null) return "";
    return n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : n >= 1024 ? Math.round(n / 1024) + " KB" : n + " B";
  };

  /* Totals and the one sentence for created versus done, shared by Today and Insights. */
  NM.flowSummary = function (createdPerDay, donePerDay) {
    var created = 0, done = 0;
    Object.keys(createdPerDay).forEach(function (k) { created += createdPerDay[k]; });
    Object.keys(donePerDay).forEach(function (k) { done += donePerDay[k]; });
    var text = (created > done ? "More is coming in than going out: " : "") + created + " created and " + done + " done.";
    return { created: created, done: done, text: text };
  };

  NM.overdueLabel = function (days) {
    return days === 1 ? "1 day overdue" : days + " days overdue";
  };

  var SHAPES = {
    open: '<circle cx="9" cy="9" r="6.5" fill="none" stroke="currentColor" stroke-width="1.6"/>',
    waiting:
      '<circle cx="9" cy="9" r="6.5" fill="none" stroke="currentColor" stroke-width="1.6"/><circle cx="9" cy="9" r="2.2" fill="currentColor"/>',
    overdue:
      '<path d="M9 1.5 16.5 9 9 16.5 1.5 9z" fill="currentColor"/><path class="s-707f1d0" d="M9 5v5" stroke-width="1.8" stroke-linecap="round"/><circle class="s-7957486" cx="9" cy="12.4" r="1"/>',
    done:
      '<circle cx="9" cy="9" r="8" fill="currentColor"/><path class="s-707f1d0" d="m5.4 9.2 2.4 2.4 4.8-5" fill="none" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
    placeholder:
      '<circle cx="9" cy="9" r="6.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-dasharray="2.5 2.5"/>',
  };
  var LABELS = { open: "Open", waiting: "Waiting", overdue: "Overdue", done: "Done", placeholder: "Not visible" };
  /* A project's health word, its colour class and the status dot it shares; the list and the project page use the same three. */
  NM.HEALTH = { off_track: ["Off track", "due-over", "overdue"], at_risk: ["At risk", "due-wait", "waiting"], on_track: ["On track", "", "done"] };

  NM.status = function (s) {
    s = SHAPES[s] ? s : "open";
    return (
      '<svg class="st st-' + s + '" viewBox="0 0 18 18" role="img" aria-label="' + LABELS[s] + '">' + SHAPES[s] + "</svg>"
    );
  };

  NM.srcName = function (name) { var p = NM.provider(name); return p && p.title ? p.title : name; };
  /* The one table of source-state words (label: Sources page, note: sidebar, why: item page, attention: banner).
     A state this table or the catalog's "states" lacks reads as itself, never as healthy. */
  var STATE_WORDS = {
    ok: { label: "Healthy", note: "", why: "", attention: "", shape: "done" },
    stale: { label: "Stale", note: "stale", why: "has not synced recently", attention: " data is old.", shape: "waiting" },
    failing: { label: "Sync failing", note: "sync failing", why: "sync is failing", attention: " stopped syncing.", shape: "overdue" },
    never_synced: { label: "Not synced yet", note: "not synced yet", why: "has not synced yet", attention: " has not synced yet.", shape: "waiting" },
    not_configured: { label: "Needs setup", note: "needs setup", why: "is not connected", attention: " was added but never set up.", shape: "placeholder" }
  };
  NM.sourceState = function (s) {
    var state = String((s && s.state) || ""), listed = NM.catalog().states;
    var words = Object.prototype.hasOwnProperty.call(STATE_WORDS, state) && (!listed || listed.indexOf(state) !== -1) ? STATE_WORDS[state] : null;
    if (words && state === "ok" && !(s && s.is_remote)) return { label: "Local", note: "", why: "", attention: "", shape: "open", known: true };
    if (words) return { label: words.label, note: words.note, why: words.why, attention: words.attention, shape: words.shape, known: true };
    var said = state.replace(/_/g, " ").trim() || "unknown";
    return { label: said.charAt(0).toUpperCase() + said.slice(1), note: said, why: "is " + said, attention: " is " + said + ".", shape: "waiting", known: false };
  };
  NM.noteIcon = function () {
    return '<svg class="st st-note" viewBox="0 0 18 18" role="img" aria-label="Note"><path d="M4.5 1.8h6L14 5.3v10.9H4.5z M10.5 1.8v3.5H14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>';
  };
  NM.itemIcon = function (item, info) {
    if (!item.is_task) return NM.noteIcon();
    return NM.status(info ? info.status : item.done ? "done" : "open");
  };
  var statusCache = {}, STATUS_TTL = 20000, STATUS_BATCH = 100;
  /* find-items?with_status=true returns the statuses with the items: keep them where NM.statuses looks. */
  NM.seedStatuses = function (found) {
    var at = Date.now();
    Object.keys(found).forEach(function (id) { statusCache[id] = { at: at, value: found[id] }; });
  };
  /* The statuses of ``ids`` when every one is already known and fresh, else null (then ask with NM.statuses). */
  NM.statusesNow = function (ids) {
    var now = Date.now(), out = {};
    for (var i = 0; i < ids.length; i++) {
      var c = statusCache[ids[i]];
      if (!c || !c.value || now - c.at > STATUS_TTL) return null;
      out[ids[i]] = c.value;
    }
    return out;
  };
  NM.statuses = function (ids) {
    var now = Date.now(), need = ids.filter(function (id) { var c = statusCache[id]; return !c || now - c.at > STATUS_TTL; });
    var batches = [];
    for (var i = 0; i < need.length; i += STATUS_BATCH) batches.push(need.slice(i, i + STATUS_BATCH));
    return Promise.all(batches.map(function (batch) {
      return NM.server.tasks.statuses(batch).then(function (found) {
        batch.forEach(function (id) { statusCache[id] = { at: Date.now(), value: found[id] || null }; });
      });
    })).then(function () {
      var out = {};
      ids.forEach(function (id) { var c = statusCache[id]; if (c && c.value) out[id] = c.value; });
      return out;
    });
  };
  NM.plainText = function (markdown, max) { return NM.plainPreview(markdown, max || Infinity); };

  /* Projects in tree order: parents before children, siblings by name. Each entry has its depth
     and its full path ("Payments › API › Q1"), so projects with the same name can be told apart.
     A project whose parent is missing from the list is a root. */
  NM.projectTree = function (projects) {
    var byId = {}, kids = {}, out = [];
    projects.forEach(function (p) { byId[p.id] = p; });
    projects.forEach(function (p) {
      var parent = p.parent_id && byId[p.parent_id] && p.parent_id !== p.id ? p.parent_id : "";
      (kids[parent] = kids[parent] || []).push(p);
    });
    var byName = function (a, b) { return a.name.localeCompare(b.name); };
    var seen = {};
    (function walk(parentId, depth, path) {
      (kids[parentId] || []).sort(byName).forEach(function (p) {
        if (seen[p.id]) return;
        seen[p.id] = true;
        var full = path ? path + " › " + p.name : p.name;
        out.push({ project: p, depth: depth, path: full, parentPath: path });
        walk(p.id, depth + 1, full);
      });
    })("", 0, "");
    projects.forEach(function (p) { if (!seen[p.id]) out.push({ project: p, depth: 0, path: p.name, parentPath: "" }); });
    return out;
  };
  /* <option>s for a project picker, labelled by full path. */
  NM.projectOptions = function (projects, selected) {
    return NM.projectTree(projects).map(function (e) {
      return '<option value="' + NM.esc(e.project.id) + '"' + (e.project.id === selected ? " selected" : "") + ">" + NM.esc(e.path) + "</option>";
    }).join("");
  };

  /* What a file is, in a word a person reads ("PNG image", "PDF", "CSV"); unknown is "File". */
  function extension(name) {
    var m = /\.([A-Za-z0-9]{1,8})$/.exec(String(name || ""));
    return m ? m[1].toLowerCase() : "";
  }
  NM.fileKind = function (name, mime) {
    mime = String(mime || "");
    if (mime === "application/pdf") return "PDF";
    if (mime.indexOf("image/") === 0) return mime.slice(6).toUpperCase() + " image";
    var ext = extension(name);
    return ext ? ext.toUpperCase() : "File";
  };
  var TEXT_FILES = ["txt", "md", "markdown", "csv", "tsv", "json", "log", "xml", "html", "htm", "svg", "yml", "yaml", "toml", "ini", "cfg", "conf", "js", "ts", "py", "rb", "go", "rs", "java", "kt", "c", "h", "cpp", "cs", "css", "sh", "ps1", "sql", "env", "diff", "patch"];
  /* Files the attachment viewer shows as plain text (never as markup). */
  NM.isTextFile = function (name) { return TEXT_FILES.indexOf(extension(name)) !== -1; };

  var MONTHS = (NM.MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]);
  var DAYS = (NM.DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]);
  NM.day = function (iso) {
    var when = typeof iso === "string" ? new Date(iso) : null;
    if (!when || isNaN(when.getTime())) return "";
    var key = NM.dayKey(when);
    var diff = NM.daysBetween(NM.todayKey(), key);
    if (diff === 0) return "Today";
    if (diff === 1) return "Tomorrow";
    if (diff === -1) return "Yesterday";
    return DAYS[NM.weekdayOf(key)] + " " + parseInt(key.slice(8), 10) + " " + MONTHS[parseInt(key.slice(5, 7), 10) - 1];
  };
  var FIELD_LABELS = { due_at: "Due date", snoozed_until: "Snoozed until", done_at: "Completed", is_task: "Type", done: "Done", archived: "Archived", project_id: "Project", parent_id: "Parent", title: "Title", body: "Notes", tags: "Tags", assignee: "Assignee" };
  NM.fieldLabel = function (key) {
    return FIELD_LABELS[key] || key.charAt(0).toUpperCase() + key.slice(1).replace(/_/g, " ");
  };
  NM.fieldValue = function (key, value, names) {
    if (value === null || value === undefined || value === "") return "none";
    if (key === "is_task") return value ? "Task" : "Note";
    if (value === true) return "yes";
    if (value === false) return "no";
    if (key === "project_id" || key === "parent_id") return (names && names[value]) || "set";
    if (Array.isArray(value)) return value.length ? value.map(function (x) { return "#" + x; }).join(" ") : "none";
    var text = String(value);
    if (/^\d{4}-\d{2}-\d{2}T/.test(text)) return NM.day(text);
    return NM.clip(text, 80);
  };
  /* How long ago, from an age in seconds: "12 min ago", "3 h ago"; ``bare`` drops " ago". */
  NM.agoSecs = function (secs, bare) {
    var s = Math.max(0, secs), tail = bare ? "" : " ago";
    if (s < 60) return bare ? "now" : "just now";
    if (s < 3600) return Math.floor(s / 60) + " min" + tail;
    return (s < 86400 ? Math.floor(s / 3600) + " h" : Math.floor(s / 86400) + " d") + tail;
  };
  NM.ago = function (iso) { var at = iso ? new Date(iso).getTime() : NaN; return isNaN(at) ? "" : NM.agoSecs((Date.now() - at) / 1000); };
  /* The time until a moment, for an expiry: "in 29 days", or "expired". */
  NM.until = function (iso) {
    if (!iso) return "";
    var s = (new Date(iso).getTime() - Date.now()) / 1000;
    if (s <= 0) return "expired";
    if (s < 3600) return "in " + Math.max(1, Math.floor(s / 60)) + " min";
    if (s < 86400) return "in " + Math.floor(s / 3600) + " h";
    var d = Math.floor(s / 86400);
    return "in " + d + (d === 1 ? " day" : " days");
  };
  /* Changes by one agent close together (within two minutes) form one run, newest first. */
  NM.RUN_GAP_MS = 120000;
  NM.groupRuns = function (changes) {
    var runs = [];
    changes.forEach(function (c) {
      var last = runs[runs.length - 1];
      var near = last && last.actor === c.actor && Math.abs(new Date(last.oldest).getTime() - new Date(c.at).getTime()) <= NM.RUN_GAP_MS;
      if (near) { last.changes.push(c); last.oldest = c.at; } else runs.push({ actor: c.actor, newest: c.at, oldest: c.at, changes: [c] });
    });
    return runs;
  };
  /* A note's first words as plain text: no task markers, bullets, headings, link brackets or fences. */
  NM.plainPreview = function (body, max) {
    var t = String(body || "")
      .replace(/```[\s\S]*?(```|$)/g, " ")
      .replace(/^\s{0,3}(?:[-*+]|\d+[.)])\s+\[[ xX]\]\s+/gm, "")
      .replace(/^\s{0,3}(?:[-*+]|\d+[.)])\s+/gm, "")
      .replace(/^\s{0,3}(?:#{1,6}\s+|>\s?)/gm, "")
      .replace(/!?\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g, function (_, a, b) { return b || a; })
      .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/[`*]+|~~/g, "")
      .replace(/\s+/g, " ")
      .replace(/\s+([.,;:!?])/g, "$1")
      .trim();
    return t.length > (max || 110) ? t.slice(0, (max || 110) - 1).trimEnd() + "…" : t;
  };
  /* One name for who did something: an agent keeps its label, the owner is always "You".
   * "NotesMCP" is kept for the server's own housekeeping (purging, importing). */
  var HOUSEKEEPING = { purge_item: 1, import_remote: 1 };
  NM.actorName = function (c) {
    // actor_kind comes from the key or session that made the change (person, agent or system).
    if (c.actor_kind === "agent" || (!c.actor_kind && c.is_agent)) return c.actor;
    if (c.actor_kind === "system") return "NotesMCP";
    if (c.actor_kind === "source") return c.actor;
    if (c.actor_kind === "person") return "You";
    return c.actor === "system" && HOUSEKEEPING[c.op] ? "NotesMCP" : "You";
  };
  /* The two-letter badge beside a change: AI for an agent, NM for the server, YO for you, the
   * provider's first letters for a change a sync brought in. */
  NM.actorBadge = function (c) {
    var name = NM.actorName(c), agent = c.actor_kind === "agent" || (!c.actor_kind && c.is_agent);
    var code = agent ? "AI" : c.actor_kind === "source" ? NM.esc(String(c.actor || "").slice(0, 2).toUpperCase()) : name === "NotesMCP" ? "NM" : "YO";
    return '<span class="who' + (agent ? " agent" : "") + '" aria-hidden="true">' + code + "</span>";
  };
  NM.authorChip = function (a) {
    return a && a.is_agent ? '<span class="pill author-chip" title="Created by an AI tool">AI · ' + NM.esc(a.actor) + "</span>" : "";
  };
  NM.srcCode = function (name) {
    var p = NM.provider(name);
    return p && p.short_code ? p.short_code : String(name || "").slice(0, 2).toUpperCase();
  };
  /* Which sources exist: rendered into <body data-sources> by the server, so the first paint already
     knows; refreshNav keeps it current. With only one, a chip says nothing, so it is left out. */
  NM.sourceNames = (function () {
    var raw = document.body && document.body.getAttribute ? document.body.getAttribute("data-sources") : null;
    return raw == null ? null : raw.split(",").filter(Boolean);
  })();
  NM.srcTag = function (name, ref) {
    // Until the list is known (first visit) no chip is drawn, so rows are not redrawn when it arrives.
    if (!NM.sourceNames || NM.sourceNames.length < 2) return "";
    // Some providers' ids are internal numbers or uuids, not references a person uses.
    var p = NM.provider(name);
    if (p && p.hide_ref) ref = "";
    var short = ref && String(ref).length <= 12 ? " " + NM.esc(ref) : "";
    var title = NM.esc(NM.srcName(name));
    return '<span class="src-tag" role="img" aria-label="' + title + '" data-tip="' + title + '">' + title + "</span>" + (short ? '<span class="mono muted">' + short + "</span>" : "");
  };

  /* A title as it reads in a row: link and emphasis markup dropped, the words kept, escaped. Unlike
     plainText it keeps a leading "#" or "1." because those are part of a title, not block markup. */
  NM.plainTitle = function (title) {
    return String(title == null ? "" : title)
      .replace(/!?\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g, function (_m, a, b) { return b || a; })
      .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/\*\*|__|~~|`/g, "")
      .replace(/\s+/g, " ")
      .trim();
  };
  NM.title = function (title, fallback) {
    return NM.esc(NM.plainTitle(title) || fallback || "");
  };

  /* At most ``max`` tags, then "+n" for the rest; "" when there are none. */
  NM.tagLine = function (tags, max) {
    tags = tags || [];
    var limit = max == null ? 2 : max;
    var shown = tags.slice(0, limit).map(function (x) { return '<span class="tag">#' + NM.esc(x) + "</span>"; });
    if (tags.length > limit) shown.push('<span class="tag" aria-label="' + (tags.length - limit) + ' more tags">+' + (tags.length - limit) + "</span>");
    return shown.join(" ");
  };

  /* What a change did to an item, as a verb ("edited", "completed"), for every op the log records. */
  NM.VERBS = { add_item: "created", update_item: "edited", set_body: "rewrote the notes of", mark_done: "completed", mark_undone: "reopened", archive_item: "archived", snooze: "snoozed", set_due: "changed the due date of", set_project: "moved", add_tags: "tagged", remove_tags: "untagged", add_dependency: "added a dependency to", add_comment: "commented on", restore_item: "restored", unsnooze: "unsnoozed", rename_tag: "renamed a tag", merge_tag: "merged a tag", delete_tag: "deleted a tag", remove_dependency: "removed a dependency from", pin_item: "pinned", unpin_item: "unpinned", set_priority: "changed the priority of", set_plan: "planned", set_repeat: "changed the repeat of", set_remote_repeat: "changed the repeat of" };
  NM.verb = function (op) { return NM.VERBS[op] || String(op || "").replace(/_/g, " "); };

  /* A recorded change ({field: [before, after]}) as sentences: "Due changed to Fri 27 Nov", "Marked done".
     Never a field name or a raw timestamp. ``names`` maps project and parent ids to their names. */
  function dayWords(iso) {
    var d = NM.day(iso);
    return /^(Today|Tomorrow|Yesterday)$/.test(d) ? d.toLowerCase() : d;
  }
  function listOf(v) { return Array.isArray(v) ? v : v ? [v] : []; }
  var empty = NM.isEmpty = function (v) { return v === null || v === undefined || v === "" || (Array.isArray(v) && !v.length); };
  /* The one checkbox a body edit flipped, when that is all it changed: { text, checked }, else null. */
  var TASK_LINE = /^((?:\s*>)*\s*(?:[-*+]|\d+[.)])\s+\[)([ xX])\](.*)$/;
  function tickedLine(before, after) {
    if (typeof before !== "string" || typeof after !== "string") return null;
    var b = before.split("\n"), a = after.split("\n");
    var at = b.map(function (line, i) { return line === a[i] ? -1 : i; }).filter(function (i) { return i >= 0; });
    var was = b.length === a.length && at.length === 1 && TASK_LINE.exec(b[at[0]]), now = was && TASK_LINE.exec(a[at[0]]);
    return now && was[1] === now[1] && was[3] === now[3] ? { text: now[3].trim(), checked: now[2] !== " " } : null;
  }

  var DIFF = {
    __created__: function () { return ["Created"]; },
    due_at: function (b, a) {
      if (empty(a)) return ["Due date removed"];
      var day = dayWords(a);
      return [day ? (empty(b) ? "Due set to " : "Due changed to ") + day : "Due date changed"];
    },
    snoozed_until: function (b, a) { var day = dayWords(a); return [empty(a) ? "Woken from snooze" : day ? "Snoozed until " + day : "Snoozed"]; },
    done: function (b, a) { return [a ? "Marked done" : "Reopened"]; },
    done_at: function (b, a) { return [empty(a) ? "Reopened" : "Marked done"]; },
    archived: function (b, a) { return [a ? "Archived" : "Restored"]; },
    body: function (b, a) {
      var tick = tickedLine(b, a);
      return [tick ? (tick.checked ? "Ticked “" : "Unticked “") + NM.clip(NM.plainTitle(tick.text), 80) + "”" : "Edited the note"];
    },
    title: function (b, a) { return ["Renamed to “" + NM.clip(NM.plainTitle(a), 80) + "”"]; },
    priority: function (b, a) { return [empty(a) ? "Priority removed" : "Priority set to " + String(a).charAt(0).toUpperCase() + String(a).slice(1)]; },
    is_task: function (b, a) { return [a ? "Turned into a task" : "Turned into a note"]; },
    pinned: function (b, a) { return [a ? "Pinned" : "Unpinned"]; },
    repeat: function (b, a) { return [empty(a) ? "No longer repeats" : "Set to repeat"]; },
    plan: function (b, a) { return [empty(a) ? "Plan removed" : "Planned for " + dayWords(a.day) + (a.evening ? " evening" : "")]; },
    assignee: function (b, a) { return [empty(a) ? "Unassigned" : "Assigned to " + a]; },
    tags: function (b, a) {
      var before = listOf(b), after = listOf(a), out = [];
      var added = after.filter(function (t) { return before.indexOf(t) === -1; }), gone = before.filter(function (t) { return after.indexOf(t) === -1; });
      if (added.length) out.push("Tagged " + added.map(function (t) { return "#" + t; }).join(" "));
      if (gone.length) out.push("Untagged " + gone.map(function (t) { return "#" + t; }).join(" "));
      return out.length ? out : ["Tags changed"];
    },
  };
  DIFF.due = DIFF.due_at;
  NM.diff = function (diff, names) {
    if (!diff) return [];
    if (diff.__created__) return DIFF.__created__();
    var keys = Object.keys(diff);
    // "done" and "done_at" change together: one sentence for both.
    if (diff.done && diff.done_at) keys = keys.filter(function (k) { return k !== "done_at"; });
    var out = [];
    keys.forEach(function (k) {
      var pair = Array.isArray(diff[k]) ? diff[k] : [null, diff[k]], b = pair[0], a = pair[1];
      if (DIFF[k]) { out = out.concat(DIFF[k](b, a)); return; }
      if (k === "project_id") { out.push(empty(a) ? "Removed from its project" : "Moved to " + ((names && names[a]) || "a project")); return; }
      if (k === "parent_id") { out.push(empty(a) ? "No longer under another item" : "Moved under " + ((names && names[a]) || "another item")); return; }
      out.push(empty(a) ? NM.fieldLabel(k) + " cleared" : NM.fieldLabel(k) + " changed to " + NM.fieldValue(k, a, names));
    });
    return out;
  };

  /* What a nav badge means, for a screen reader ("3 to sort"); "" when there is nothing. */
  var COUNT_WORDS = { unsorted: ["to sort", "to sort"], review: ["change to review", "changes to review"], today: ["needs action", "need action"] };
  NM.countLabel = function (key, n) {
    if (!(n > 0)) return "";
    var w = COUNT_WORDS[key] || ["", ""];
    return (n + " " + (n === 1 ? w[0] : w[1])).trim();
  };

  /* Runs of more than ``limit`` (default 3) neighbours with the same key collapse into one group, so
     six "created" lines read as one; shorter runs stay as single entries. Returns [{key, items}]. */
  NM.groupRepeats = function (list, keyOf, limit) {
    var max = limit == null ? 3 : limit, out = [], run = [];
    function flush() {
      if (run.length > max) out.push({ key: keyOf(run[0]), items: run });
      else run.forEach(function (x) { out.push({ key: keyOf(x), items: [x] }); });
      run = [];
    }
    list.forEach(function (x) {
      if (run.length && keyOf(run[0]) !== keyOf(x)) flush();
      run.push(x);
    });
    flush();
    return out;
  };

  /* Items opened lately, newest first, kept in this browser (at most 6): the palette shows them before typing. */
  NM.RECENT_KEY = "nm-recent-items";
  NM.recentItems = function (storage) {
    function read() { try { return JSON.parse(storage.getItem(NM.RECENT_KEY) || "[]"); } catch (_) { return []; } }
    return {
      list: read,
      add: function (item) {
        if (!item || !item.id) return;
        var next = [{ id: item.id, title: NM.plainTitle(item.title), is_task: !!item.is_task }].concat(read().filter(function (x) { return x.id !== item.id; })).slice(0, 6);
        try { storage.setItem(NM.RECENT_KEY, JSON.stringify(next)); } catch (_) { /* nothing to keep it in */ }
      },
    };
  };

  /* The toast after a capture: where the item went and its title. */
  NM.addedText = function (item, projectName) {
    var where = item.project_id && projectName ? projectName : !item.is_task ? "Notes" : !item.due_at && !item.project_id ? "Inbox" : "";
    return (where ? "Added to " + where : "Added") + ": " + NM.plainTitle(item.title);
  };

  /* Toasts stack, so a second message never takes away the first one's Undo. ``label`` names the
     action button (default "Undo"). At most TOAST_MAX stay; the oldest goes first. */
  var toastStack, TOAST_MAX = 3;
  /* One timing spec for every toast: seconds on screen (longer when there is an action to reach), the exit
     fade, and the most that stay at once. Android uses the same numbers (decision in its DECISIONS.md). */
  NM.TOAST_TIMING = { plain: 4000, action: 8000, exit: 120 };

  /* While toasts show, the page gets that much room under its content (--toast-clearance), so the last
     row can always be scrolled clear of them. */
  function reserveToastRoom() {
    var room = toastStack && toastStack.children.length ? toastStack.offsetHeight + 32 : 0;
    document.documentElement.style.setProperty("--toast-clearance", room + "px");
  }

  /* A toast: the message, an optional action (default "Undo"), and a close button. It stays while the pointer,
     keyboard focus or a touch is on it. An identical message that is still showing is grouped ("x ×3"), and the
     action then runs for every one of them. Esc closes the newest. A screen reader hears it through the live
     region the moment it is added; it cannot be detected, so nothing relies on the timer alone: the close button
     and Esc are always there and the timer pauses on focus. */
  /* An Undo that fails says why; a rejected promise from the click would otherwise vanish. */
  function runUndo(fn) {
    try {
      var done = fn();
      if (done && typeof done.then === "function") done.then(null, function (err) { NM.reportError(err, null); });
    } catch (err) { NM.reportError(err, null); }
  }
  NM.toast = function (msg, undo, label) {
    if (!toastStack) {
      toastStack = document.createElement("div");
      toastStack.className = "toast-stack";
      toastStack.setAttribute("role", "status");
      toastStack.setAttribute("aria-live", "polite");
      document.body.appendChild(toastStack);
    }
    var kids = toastStack.children, newest = kids[kids.length - 1];
    if (newest && newest.nmMsg === msg && newest.nmLabel === (label || "Undo") && !newest.nmLeaving) {
      newest.nmCount += 1;
      if (undo) newest.nmUndos.push(undo);
      newest.nmText.textContent = msg + " ×" + newest.nmCount;
      newest.nmArm();
      reserveToastRoom();
      return;
    }
    var el = document.createElement("div"), timer = null;
    el.className = "toast";
    el.nmMsg = msg; el.nmLabel = label || "Undo"; el.nmCount = 1; el.nmUndos = undo ? [undo] : [];
    el.nmText = el.appendChild(document.createElement("span"));
    el.nmText.textContent = msg;
    function remove() {
      clearTimeout(timer);
      if (el.nmLeaving) return;
      el.nmLeaving = true;
      el.classList.remove("show");
      el.classList.add("leaving");
      setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); reserveToastRoom(); }, NM.TOAST_TIMING.exit);
    }
    el.nmRemove = remove;
    if (undo) {
      var b = document.createElement("button");
      b.className = "btn";
      b.textContent = el.nmLabel;
      b.addEventListener("click", function () { var all = el.nmUndos.slice(); remove(); all.forEach(runUndo); });
      el.appendChild(b);
    }
    var x = document.createElement("button");
    x.className = "toast-x";
    x.type = "button";
    x.setAttribute("aria-label", "Dismiss");
    x.textContent = "×";
    x.addEventListener("click", remove);
    el.appendChild(x);
    toastStack.appendChild(el);
    void el.offsetWidth; // start from the hidden state so the entry animates
    while (toastStack.children.length > TOAST_MAX) toastStack.removeChild(toastStack.firstChild);
    el.classList.add("show");
    reserveToastRoom();
    function arm() { clearTimeout(timer); timer = setTimeout(remove, undo ? NM.TOAST_TIMING.action : NM.TOAST_TIMING.plain); }
    el.nmArm = arm;
    function hold() { clearTimeout(timer); }
    el.onmouseenter = el.onfocusin = el.ontouchstart = hold;
    el.onmouseleave = el.onfocusout = el.ontouchend = arm;
    arm();
  };

  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || !toastStack || document.querySelector("dialog[open]")) return;
    var kids = toastStack.children;
    for (var i = kids.length - 1; i >= 0; i--) {
      if (!kids[i].nmLeaving && kids[i].nmRemove) { kids[i].nmRemove(); return; }
    }
  });

  /* Debounced live refresh: on tab focus and on a timer, never faster than every 20 s. */
  NM.live = function (fn, everyMs, background) {
    var last = 0, quiet = 0;
    function tick(force, timer) {
      if (document.hidden && !force) return;
      // The live stream announces item changes, so the timer only backs it up: every fifth tick.
      if (timer && NM.live.streaming && ++quiet % NM.LIVE_BACKUP_EVERY) return;
      if (!force && Date.now() - last < 20000) return;
      last = Date.now();
      fn();
    }
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) tick(false);
    });
    setInterval(function () {
      tick(false, true);
    }, everyMs || 45000);
    last = Date.now();
    var refresh = function () {
      tick(true);
    };
    // A refresher that is not a list (the navigation counts) must not make "N new changes" appear.
    (background ? NM.live.background : NM.live.refreshers).push(refresh);
    return refresh;
  };
  /* A page that lists things. Two forms:
       NM.page(load, everyMs)   refresh ``load`` on the timer, on server changes and on "nm:changed".
       NM.page({host, load, render, what, every, onError, failed, when})
                                also owns what every list page repeated: only the newest answer paints, a failed
                                load fills ``host()`` with the message and a Retry (or calls ``failed(err, retry)`` for a page with its own
                                error display), and ``render`` gets the data.
     Both return the refresh function; the object form also exposes ``.load(...args)`` for the page's own calls. */
  /* Pages already read stay: a refresh follows next_cursor until it holds ``want`` rows. Each cursor comes
     from the page before it, so the pages are read one after another; the caller sizes the first page to
     what was shown, so a refresh is usually one request. */
  NM.readPages = function (want, d, pageFor) {
    if (!d.next_cursor || d.items.length >= want) return Promise.resolve(d);
    return pageFor(d.next_cursor).then(function (p) {
      d.items = d.items.concat(p.items); d.next_cursor = p.next_cursor; d.total = p.total;
      return NM.readPages(want, d, pageFor);
    });
  };

  NM.page = function (load, everyMs) {
    if (typeof load !== "function") return pageWith(load);
    var refresh = NM.live(load, everyMs || 60000);
    document.addEventListener("nm:changed", refresh);
    return refresh;
  };
  function pageWith(opts) {
    var newest = 0;
    function run() {
      var mine = ++newest, args = arguments;
      return Promise.resolve().then(function () { return opts.load.apply(null, args); }).then(function (data) {
        if (mine === newest) return opts.render(data);
      }).catch(function (err) {
        if (mine !== newest) return;
        if (opts.onError) opts.onError(err);
        var retry = function () { run(); };
        if (opts.failed) opts.failed(err, retry); else NM.loadFailed(opts.host(), err, retry, opts.what);
      });
    }
    // ``when`` holds back the automatic refreshes (timer, server change) while the person is mid-edit.
    var refresh = NM.page(function () { if (!opts.when || opts.when()) return run(); }, opts.every);
    refresh.load = run;
    return refresh;
  }
  NM.live.background = [];
  NM.live.streaming = false;
  NM.LIVE_BACKUP_EVERY = 5;
  NM.live.refreshAll = function () {
    NM.live.refreshers.concat(NM.live.background).forEach(function (fn) { fn(); });
  };

  /* --- lists that update by id ----------------------------------------------------------------- */
  /* Replace a list's content with ``html`` without redrawing what did not change: rows are matched by their
     key (data-key, data-id, or the id on their first action button), identical rows are left alone (focus and
     scroll stay), new rows fade in, rows that are gone fade out, the rest are moved into place. The first
     paint of a list, and lists without keys, are plain replacements. */
  NM.ROW_EXIT_MS = 120;
  NM.ROW_ANIM_MAX = 8;
  /* A picture the server could not fetch (off, unreachable, not an image) becomes a link to the original. */
  document.addEventListener("error", function (e) {
    var img = e.target, link = img && img.tagName === "IMG" && img.closest ? img.closest("a.remote-image") : null;
    if (!link) return;
    link.className = "ext-image";
    link.textContent = "Image: " + (img.getAttribute("alt") || link.getAttribute("href"));
  }, true);
  function rowKey(node) {
    var own = node.getAttribute("data-key") || node.getAttribute("data-id");
    if (own) return own;
    var inner = node.querySelector("[data-key],[data-id],[data-accept],[data-done],[data-restore]");
    return inner ? (inner.getAttribute("data-key") || inner.getAttribute("data-id") || inner.getAttribute("data-accept") || inner.getAttribute("data-done") || inner.getAttribute("data-restore")) : null;
  }
  NM.reconcile = function (host, html) {
    var tpl = document.createElement("template");
    tpl.innerHTML = html;
    var fresh = Array.prototype.slice.call(tpl.content.children);
    var current = Array.prototype.slice.call(host.children).filter(function (n) { return !n.classList.contains("row-out"); });
    var byKey = {};
    current.forEach(function (n) { var k = rowKey(n); if (k) byKey[k] = n; });
    var animate = Object.keys(byKey).length > 0 && fresh.some(function (n) { return rowKey(n); });
    // A change that replaces a screenful (a new search, filter or grouping) swaps in one pass: fading the
    // old rows out while the new ones are inserted would leave both in the page and make it jump.
    var freshKeys = {};
    fresh.forEach(function (n) { var k = rowKey(n); if (k) freshKeys[k] = true; });
    var leaving = Object.keys(byKey).filter(function (k) { return !freshKeys[k]; }).length;
    if (!animate || leaving > NM.ROW_ANIM_MAX) { host.innerHTML = html; return; }
    var kept = {}, cursor = null;
    // An unchanged heading or footer is reused, not replaced: replacing it would move every row after it,
    // and a moved row loses keyboard focus.
    var spare = current.filter(function (n) { return !rowKey(n); }), reused = [];
    fresh.forEach(function (next) {
      var k = rowKey(next), existing = k ? byKey[k] : null, node = next;
      if (!k) {
        var at = spare.findIndex(function (n) { return n.isEqualNode(next); });
        if (at !== -1) { node = spare.splice(at, 1)[0]; reused.push(node); }
      }
      if (existing) {
        kept[k] = true;
        if (existing.isEqualNode(next)) node = existing;
        else existing.parentNode.replaceChild(next, existing);
      } else if (k) {
        next.classList.add("row-in");
      }
      var ref = cursor ? cursor.nextSibling : host.firstChild;
      if (node !== ref) host.insertBefore(node, ref);
      cursor = node;
    });
    current.forEach(function (n) {
      var k = rowKey(n);
      if (k && kept[k]) return;
      if (!k && reused.indexOf(n) !== -1) return;
      if (!k || !n.parentNode) { if (n.parentNode) n.parentNode.removeChild(n); return; }
      // A leaving row is no longer a row of the list: it keeps only its look for the fade.
      n.removeAttribute("data-id");
      n.removeAttribute("data-key");
      n.setAttribute("aria-hidden", "true");
      n.classList.add("row-out");
      setTimeout(function () { if (n.parentNode) n.parentNode.removeChild(n); }, NM.ROW_EXIT_MS);
    });
  };

  /* J and K move focus between the rows of a list page: the first control inside the next or previous row.
     ``rows()`` returns the current row elements. Pages with their own cursor (Tasks, Inbox, Review) do not use this. */
  NM.listKeys = function (rows) {
    document.addEventListener("keydown", function (e) {
      if ((e.key !== "j" && e.key !== "k") || e.metaKey || e.ctrlKey || e.altKey || NM.isTyping(e)) return;
      var list = rows();
      if (!list.length) return;
      var at = list.findIndex(function (r) { return r === document.activeElement || r.contains(document.activeElement); });
      var next = list[Math.max(0, Math.min(list.length - 1, at === -1 ? 0 : at + (e.key === "j" ? 1 : -1)))];
      var target = next.matches("a,button,input,[tabindex]") ? next : next.querySelector("a,button,input");
      if (!target) return;
      e.preventDefault();
      target.focus();
      if (next.scrollIntoView) next.scrollIntoView({ block: "nearest" });
    });
  };

  /* --- sidebar: counts and source states ------------------------------------------------- */
  function setCount(key, n) {
    document.querySelectorAll('[data-count="' + key + '"]').forEach(function (el) {
      el.textContent = n > 0 ? n : "";
    });
    document.querySelectorAll('[data-count-label="' + key + '"]').forEach(function (el) {
      el.textContent = NM.countLabel(key, n);
    });
  }
  function renderSources(list) {
    var host = document.getElementById("side-sources");
    if (!host) return;
    host.innerHTML = list
      .map(function (s) {
        var words = NM.sourceState(s), shape = words.shape;
        var note = words.note || (s.last_sync_age_secs != null ? NM.agoSecs(s.last_sync_age_secs, true) : s.is_remote ? "" : "live");
        return (
          '<a class="src-row ' + NM.esc(s.state) + '" href="/sources">' + NM.status(shape) +
          '<span class="src-name">' + NM.esc(NM.srcName(s.name)) + '</span><span class="src-note">' + NM.esc(note) + "</span></a>"
        );
      })
      .join("");
  }
  /* The sidebar counts, asked once while a request is already on its way: the sidebar and a page that shows the
     same numbers (Welcome, an item, Settings) share it. */
  var countsInFlight = null;
  NM.navCounts = function () {
    if (!countsInFlight) {
      countsInFlight = NM.server.nav.counts();
      var done = function () { countsInFlight = null; };
      countsInFlight.then(done, done);
    }
    return countsInFlight;
  };
  NM.refreshNav = function () {
    return NM.navCounts()
      .then(function (d) {
        setCount("unsorted", d.unsorted);
        setCount("review", d.review);
        setCount("today", d.today);
        var dot = document.getElementById("src-dot");
        if (dot) dot.hidden = !d.sources_attention;
        NM.sourceNames = d.sources.map(function (s) { return s.name; });
        renderSources(d.sources);
      })
      .catch(function () {
        var s = document.getElementById("side-sources");
        if (s && !s.children.length) s.innerHTML = '<p class="meta s-594705a">Could not load sources.</p>';
      });
  };

  /* --- one shortcut label per platform: Cmd on a Mac, Ctrl elsewhere ------------------------- */
  NM.isMac = function (nav) {
    nav = nav || (typeof navigator !== "undefined" ? navigator : {});
    var hints = [nav.userAgentData && nav.userAgentData.platform, nav.platform, nav.userAgent];
    return hints.some(function (hint) { return /mac|iphone|ipad|ipod/i.test(hint || ""); });
  };
  /* "⌘K" on a Mac, "Ctrl K" everywhere else. */
  NM.keyLabel = function (key, nav) { return NM.isMac(nav) ? "⌘" + key : "Ctrl " + key; };
})();
