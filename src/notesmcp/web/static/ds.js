/* NotesMCP v3 shared client: API helper, status shapes, toast with undo, sidebar counts, new-item
   dialog, theme and mobile menu. Pages fetch their own data from /api/v1/* and re-render in place. */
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

  /* A link from a source's data: only an absolute http(s) address, else "" (no javascript: or data:). */
  NM.safeUrl = function (url) {
    var s = String(url == null ? "" : url).trim();
    return /^https?:\/\/[^\s]/i.test(s) && !/[\u0000-\u001f]/.test(s) ? s : "";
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
          throw e;
        }
        return data;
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
      var url = "/api/v1/queries/find-items?" + query + "&limit=" + size + (cursor ? "&cursor=" + encodeURIComponent(cursor) : "");
      return NM.api(url).then(function (d) {
        if (d.statuses) NM.seedStatuses(d.statuses);
        var rows = got.concat(keep ? d.items.filter(keep) : d.items), next = d.has_more ? d.next_cursor : null;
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
    zone = NM.api("/api/v1/nav/counts").then(function (d) { return d.timezone || "UTC"; }, function (e) { zone = null; throw e; });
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
  /* The instant that is ``hour``:``minute`` on the day ``key`` by the server's clock. */
  NM.atInZone = function (key, hour, minute) {
    var zoneId = NM.zoneId(), wall = Date.parse(key + "T00:00:00Z") + (hour * 60 + (minute || 0)) * 60000;
    var guess = wall;
    for (var i = 0; i < 2; i++) {
      var p = {};
      new Intl.DateTimeFormat("en-US", { timeZone: zoneId, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })
        .formatToParts(new Date(guess)).forEach(function (x) { p[x.type] = x.value; });
      var shown = Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute);
      guess += wall - shown;
    }
    return new Date(guess);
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
          reject(e);
          return;
        }
        resolve(data);
      };
      xhr.send(JSON.stringify(body));
    });
    return { promise: promise, cancel: function () { cancelled = true; xhr.abort(); }, wasCancelled: function () { return cancelled; } };
  };

  /* The one table of sources: display name and the two-letter code shown in a row. */
  var SOURCES = {
    azure: ["Azure DevOps", "AZ"], github: ["GitHub", "GH"], todoist: ["Todoist", "TD"], notion: ["Notion", "NT"],
    dropbox: ["Dropbox", "DB"], s3: ["Amazon S3", "S3"], gdrive: ["Google Drive", "GD"], local: ["Local notes", "MD"]
  };
  NM.SOURCE_NAMES = {};
  Object.keys(SOURCES).forEach(function (k) { if (k !== "local") NM.SOURCE_NAMES[k] = SOURCES[k][0]; });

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
    if (data && data.code === "source_not_configured") {
      var named = /source '([^']+)'/.exec(data.message || "");
      return "Connect " + (named ? (NM.SOURCE_NAMES[named[1]] || named[1]) : "that source") + " to do this. Open Settings, then Connect.";
    }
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

  NM.overdueLabel = function (days) {
    return days === 1 ? "1 day overdue" : days + " days overdue";
  };

  var SHAPES = {
    open: '<circle cx="9" cy="9" r="6.5" fill="none" stroke="currentColor" stroke-width="1.6"/>',
    waiting:
      '<circle cx="9" cy="9" r="6.5" fill="none" stroke="currentColor" stroke-width="1.6"/><circle cx="9" cy="9" r="2.2" fill="currentColor"/>',
    overdue:
      '<path d="M9 1.5 16.5 9 9 16.5 1.5 9z" fill="currentColor"/><path d="M9 5v5" style="stroke:var(--surface,#fff)" stroke-width="1.8" stroke-linecap="round"/><circle cx="9" cy="12.4" r="1" style="fill:var(--surface,#fff)"/>',
    done:
      '<circle cx="9" cy="9" r="8" fill="currentColor"/><path d="m5.4 9.2 2.4 2.4 4.8-5" fill="none" style="stroke:var(--surface,#fff)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
    placeholder:
      '<circle cx="9" cy="9" r="6.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-dasharray="2.5 2.5"/>',
  };
  var LABELS = { open: "Open", waiting: "Waiting", overdue: "Overdue", done: "Done", placeholder: "Not visible" };
  NM.status = function (s) {
    s = SHAPES[s] ? s : "open";
    return (
      '<svg class="st st-' + s + '" viewBox="0 0 18 18" role="img" aria-label="' + LABELS[s] + '">' + SHAPES[s] + "</svg>"
    );
  };

  NM.srcName = function (name) { return SOURCES[name] ? SOURCES[name][0] : name; };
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
      return NM.api("/api/v1/tasks/statuses?ids=" + encodeURIComponent(batch.join(","))).then(function (found) {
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

  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  NM.day = function (iso) {
    if (!iso) return "";
    var key = NM.dayKey(new Date(iso));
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
  var fitted = [];
  NM.fitChart = function (host, draw) {
    host.__draw = draw;
    if (fitted.indexOf(host) === -1) fitted.push(host);
    paintChart(host);
  };
  function paintChart(host) {
    var probe = 600;
    host.innerHTML = host.__draw(probe);
    var svg = host.querySelector("svg");
    var width = svg ? Math.round(svg.getBoundingClientRect().width) : 0;
    if (width > 0 && Math.abs(width - probe) > 2) host.innerHTML = host.__draw(Math.max(240, width));
  }
  var chartTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(chartTimer);
    chartTimer = setTimeout(function () {
      fitted = fitted.filter(function (h) { return document.contains(h); });
      fitted.forEach(paintChart);
    }, 120);
  });
  NM.ago = function (iso) {
    if (!iso) return "";
    var s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 60) return "just now";
    if (s < 3600) return Math.floor(s / 60) + " min ago";
    if (s < 86400) return Math.floor(s / 3600) + " h ago";
    return Math.floor(s / 86400) + " d ago";
  };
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
    if (c.actor_kind === "agent" || (!c.actor_kind && c.is_agent)) return c.actor_label || c.actor;
    if (c.actor_kind === "system") return "NotesMCP";
    if (c.actor_kind === "person") return "You";
    return c.actor === "system" && HOUSEKEEPING[c.op] ? "NotesMCP" : "You";
  };
  /* The two-letter badge beside a change: AI for an agent, NM for the server, YO for you. */
  NM.actorBadge = function (c) {
    var name = NM.actorName(c), agent = c.actor_kind === "agent" || (!c.actor_kind && c.is_agent);
    return '<span class="who' + (agent ? " agent" : "") + '" aria-hidden="true">' + (agent ? "AI" : name === "NotesMCP" ? "NM" : "YO") + "</span>";
  };
  NM.authorChip = function (a) {
    return a && a.is_agent ? '<span class="pill author-chip" title="Created by an AI tool">AI · ' + NM.esc(a.actor) + "</span>" : "";
  };
  NM.srcCode = function (name) {
    return SOURCES[name] ? SOURCES[name][1] : String(name || "").slice(0, 2).toUpperCase();
  };
  /* Which sources exist: rendered into <body data-sources> by the server, so the first paint already
     knows; refreshNav keeps it current. With only one, a chip says nothing, so it is left out. */
  NM.sourceNames = (function () {
    var raw = document.body && document.body.getAttribute ? document.body.getAttribute("data-sources") : null;
    return raw == null ? null : raw.split(",").filter(Boolean);
  })();
  /* Todoist and Notion ids are internal numbers or uuids, not references a person uses. */
  var HIDE_REF = { todoist: 1, notion: 1 };
  NM.srcTag = function (name, ref) {
    // Until the list is known (first visit) no chip is drawn, so rows are not redrawn when it arrives.
    if (!NM.sourceNames || NM.sourceNames.length < 2) return "";
    if (HIDE_REF[name]) ref = "";
    var short = ref && String(ref).length <= 12 ? " " + NM.esc(ref) : "";
    return '<span class="src-tag" role="img" aria-label="' + NM.esc(name) + '" data-tip="' + NM.esc(name) + '">' + NM.esc(NM.srcName(name)) + "</span>" + (short ? '<span class="mono muted">' + short + "</span>" : "");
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
  NM.VERBS = { add_item: "created", update_item: "edited", set_body: "rewrote the notes of", mark_done: "completed", mark_undone: "reopened", archive_item: "archived", snooze: "snoozed", set_due: "changed the due date of", set_project: "moved", add_tags: "tagged", remove_tags: "untagged", add_dependency: "added a dependency to", add_comment: "commented on", restore_item: "restored", unsnooze: "unsnoozed", rename_tag: "renamed a tag", merge_tag: "merged a tag", delete_tag: "deleted a tag", remove_dependency: "removed a dependency from" };
  NM.verb = function (op) { return NM.VERBS[op] || String(op || "").replace(/_/g, " "); };

  /* A recorded change ({field: [before, after]}) as sentences: "Due changed to Fri 27 Nov", "Marked done".
     Never a field name or a raw timestamp. ``names`` maps project and parent ids to their names. */
  function dayWords(iso) {
    var d = NM.day(iso);
    return /^(Today|Tomorrow|Yesterday)$/.test(d) ? d.toLowerCase() : d;
  }
  function listOf(v) { return Array.isArray(v) ? v : v ? [v] : []; }
  function empty(v) { return v === null || v === undefined || v === "" || (Array.isArray(v) && !v.length); }
  var DIFF = {
    __created__: function () { return ["Created"]; },
    due_at: function (b, a) { return [empty(a) ? "Due date removed" : (empty(b) ? "Due set to " : "Due changed to ") + dayWords(a)]; },
    snoozed_until: function (b, a) { return [empty(a) ? "Woken from snooze" : "Snoozed until " + dayWords(a)]; },
    done: function (b, a) { return [a ? "Marked done" : "Reopened"]; },
    done_at: function (b, a) { return [empty(a) ? "Reopened" : "Marked done"]; },
    archived: function (b, a) { return [a ? "Archived" : "Restored"]; },
    body: function () { return ["Edited the note"]; },
    title: function (b, a) { return ["Renamed to “" + NM.clip(NM.plainTitle(a), 80) + "”"]; },
    priority: function (b, a) { return [empty(a) ? "Priority removed" : "Priority set to " + String(a).charAt(0).toUpperCase() + String(a).slice(1)]; },
    is_task: function (b, a) { return [a ? "Turned into a task" : "Turned into a note"]; },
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
  var COUNT_WORDS = { unsorted: ["to sort", "to sort"], review: ["change to review", "changes to review"], today: ["due today", "due today"] };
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
      b.addEventListener("click", function () { var all = el.nmUndos.slice(); remove(); all.forEach(function (fn) { fn(); }); });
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

  /* --- "Updated" notice: once per release, per browser ----------------------------------------- */
  NM.WHATS_NEW_KEY = "nm-seen-release";
  NM.whatsNew = function (about, storage) {
    var seen = null;
    try { seen = storage.getItem(NM.WHATS_NEW_KEY); } catch (_) { return false; }
    if (!about || !about.release || !about.notes || !about.notes.length) return false;
    // A first visit just records the release: nothing was "updated" for a new person.
    if (seen === null) { try { storage.setItem(NM.WHATS_NEW_KEY, about.release); } catch (_) { /* nothing to keep it in */ } return false; }
    return seen !== about.release;
  };
  /* False when the shell's release is the one this browser already saw: nothing to fetch or show. */
  NM.whatsNewNeedsFetch = function (release, storage) {
    var seen = null;
    try { seen = storage.getItem(NM.WHATS_NEW_KEY); } catch (_) { return true; }
    return !release || seen !== release;
  };
  function wireWhatsNew() {
    var box = document.getElementById("whats-new");
    if (!box) return;
    var meta = document.querySelector('meta[name="release"]');
    try { if (meta && !NM.whatsNewNeedsFetch(meta.content, window.localStorage)) return; } catch (_) { /* ask the server */ }
    NM.api("/api/v1/nav/about").then(function (about) {
      if (!NM.whatsNew(about, window.localStorage)) return;
      box.querySelector("[data-whats-release]").textContent = about.release;
      box.querySelector("[data-whats-list]").innerHTML = about.notes.map(function (n) { return "<li>" + NM.esc(n) + "</li>"; }).join("");
      box.hidden = false;
      box.querySelector("[data-whats-toggle]").addEventListener("click", function () {
        var list = box.querySelector("[data-whats-list]"), open = list.hidden;
        list.hidden = !open;
        this.setAttribute("aria-expanded", String(open));
      });
      box.querySelector("[data-whats-dismiss]").addEventListener("click", function () {
        try { window.localStorage.setItem(NM.WHATS_NEW_KEY, about.release); } catch (_) { /* nothing to keep it in */ }
        box.hidden = true;
      });
    }).catch(function () { /* the notice is a courtesy; a failure is silent */ });
  }

  /* --- live changes: "2 new changes · Show" instead of a list that rearranges itself ------------ */
  /* The server pushes one event per recorded change (/api/v1/events). A page that lists things registers its
     refresh through NM.live; a change made by this tab itself (a write finished moments ago) is not news. */
  NM.OWN_WRITE_QUIET_MS = 2500;
  NM.live.refreshers = [];
  var pendingChanges = 0, lastWriteAt = 0;
  NM.noteOwnWrite = function () { lastWriteAt = Date.now(); };
  /* A change is news when its item is on this page, when the page has no row for it yet (a new or restored
     item), or when it is a summary of many. ``info`` is the event: {item_id, op, count}. ``count`` is how many
     changes one event stands for: a bulk operation sends one event, not one per item. */
  var ARRIVALS = /^(add_item|restore_item|duplicate_item|import|bulk)/;
  function isNewsHere(info) {
    if (!info || !info.item_id || ARRIVALS.test(info.op || "")) return true;
    var rows = document.querySelectorAll("[data-key],[data-id]");
    if (!rows.length) return true;
    var id = String(info.item_id).replace(/"/g, "");
    return !!document.querySelector('[data-key="' + id + '"],[data-id="' + id + '"]');
  }
  NM.onServerChange = function (count, info) {
    if (Date.now() - lastWriteAt < NM.OWN_WRITE_QUIET_MS) return;
    if (!NM.live.refreshers.length) return;
    if (!isNewsHere(info)) return;
    if (!(count > 0) && info && info.count > 0) count = info.count;
    pendingChanges += count > 0 ? count : 1;
    paintChangeNote();
  };
  function paintChangeNote() {
    var el = document.getElementById("live-note");
    if (!el) return;
    el.hidden = pendingChanges === 0;
    if (!pendingChanges) return;
    el.querySelector("[data-live-text]").textContent = pendingChanges + " new change" + (pendingChanges === 1 ? "" : "s");
  }
  NM.showChanges = function () {
    pendingChanges = 0;
    paintChangeNote();
    NM.live.refreshAll();
  };
  NM.pendingChanges = function () { return pendingChanges; };
  /* One live connection serves every tab. A browser allows only 6 open connections per server on HTTP/1.1, so a
     stream per tab left the 7th tab hanging. The tab holding the "nm-live-leader" lock owns the single
     EventSource and relays what it hears to the other tabs over a BroadcastChannel; when that tab closes, the
     lock passes to the next tab, which catches up quietly. A browser without these two APIs keeps a stream per tab. */
  function wireChanges() {
    var el = document.getElementById("live-note");
    if (el) el.querySelector("[data-live-show]").addEventListener("click", NM.showChanges);
    if (typeof EventSource === "undefined") return;
    function catchUp() { NM.live.refreshAll(); }
    var source = null, release = null, channel = null, gone = false;
    function stream(announce) {
      var s = new EventSource("/api/v1/events"), dropped = false;
      source = s;
      s.addEventListener("item_changed", function (e) {
        var info = null;
        try { info = JSON.parse(e.data); } catch (_) { /* a plain event is one change */ }
        NM.onServerChange(undefined, info);
        announce("item_changed|" + (info ? JSON.stringify(info) : ""));
      });
      s.onerror = function () { dropped = true; NM.live.streaming = false; };
      // Coming back after a gap: anything could have changed, so catch up quietly.
      s.onopen = function () { NM.live.streaming = true; if (dropped) { dropped = false; catchUp(); announce("catch_up"); } };
    }
    function start() {
      gone = false;
      if (typeof BroadcastChannel === "undefined" || !navigator.locks) { stream(function () {}); return; }
      channel = channel || new BroadcastChannel("nm-live");
      channel.onmessage = function (e) {
        if (String(e.data).indexOf("item_changed") === 0) {
          var info = null;
          try { info = JSON.parse(String(e.data).slice(String(e.data).indexOf("|") + 1)); } catch (_) { /* one change */ }
          NM.onServerChange(undefined, info);
        }
        else if (e.data === "catch_up") catchUp();
      };
      var askedAt = Date.now();
      navigator.locks.request("nm-live-leader", function () {
        if (gone) return undefined; // left the page while waiting for the lock
        // Leader: held until this page is left. A wait means the previous leader left, so events may have been missed.
        if (Date.now() - askedAt > 500) { catchUp(); channel.postMessage("catch_up"); }
        stream(function (message) { channel.postMessage(message); });
        return new Promise(function (resolve) { release = resolve; });
      });
    }
    /* Leaving the page must free its stream at once: a page the browser keeps frozen (back/forward cache) would
       otherwise hold a socket for a minute, and six of them left every new page waiting behind the 6-connection limit. */
    function stop() {
      gone = true;
      if (source) { source.close(); source = null; }
      if (release) { release(); release = null; }
    }
    window.addEventListener("pagehide", stop);
    window.addEventListener("pageshow", function (e) { if (e.persisted) start(); });
    start();
  }

  /* --- popover menus: one placement rule and one keyboard and focus rule ----------------------- */
  /* Keep the menu inside the window: 8 px from every edge, even in a window shorter than the menu. */
  NM.placeMenu = function (menu, left, top) {
    menu.style.left = Math.max(8, Math.min(window.innerWidth - menu.offsetWidth - 8, left)) + "px";
    menu.style.top = Math.max(8, Math.min(window.innerHeight - menu.offsetHeight - 8, top)) + "px";
  };
  /* Show a filled menu: place it, focus its first button, close on an outside click or Escape and give focus
     back to ``opts.anchor``; the arrow keys move between its buttons. Returns ``stop(restoreFocus)``. */
  NM.popover = function (menu, opts) {
    document.body.appendChild(menu);
    var at = opts.at(menu);
    NM.placeMenu(menu, at.left, at.top);
    var items = Array.prototype.slice.call(menu.querySelectorAll("button"));
    if (items.length) items[0].focus();
    function stop(restore) {
      document.removeEventListener("mousedown", away, true);
      document.removeEventListener("keydown", keys, true);
      menu.remove();
      if (restore && opts.anchor && opts.anchor.focus) opts.anchor.focus();
    }
    function away(e) { if (!menu.contains(e.target)) stop(true); }
    function keys(e) {
      var k = items.indexOf(document.activeElement);
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); stop(true); }
      else if (e.key === "ArrowDown" && items.length) { e.preventDefault(); items[(k + 1) % items.length].focus(); }
      else if (e.key === "ArrowUp" && items.length) { e.preventDefault(); items[(k - 1 + items.length) % items.length].focus(); }
    }
    document.addEventListener("mousedown", away, true);
    document.addEventListener("keydown", keys, true);
    return stop;
  };

  /* --- snooze menu: one place that decides when "later" is ----------------------------------- */
  NM.snoozeChoices = function (now) {
    now = now || new Date();
    var out = [], today = NM.dayKey(now);
    var later = NM.atInZone(today, 17, 0);
    if (later - now > 30 * 60000) out.push({ label: "Later today", detail: "17:00", until: later });
    var tomorrow = NM.addDays(today, 1);
    out.push({ label: "Tomorrow", detail: DAYS[NM.weekdayOf(tomorrow)] + " 08:30", until: NM.atInZone(tomorrow, 8, 30) });
    var monday = NM.addDays(today, (8 - NM.weekdayOf(today)) % 7 || 7);
    out.push({ label: "Next week", detail: DAYS[NM.weekdayOf(monday)] + " " + parseInt(monday.slice(8), 10) + " " + MONTHS[parseInt(monday.slice(5, 7), 10) - 1], until: NM.atInZone(monday, 8, 30) });
    return out;
  };
  NM.snoozeLabel = function (until) { return NM.day(until.toISOString()) + " " + NM.clockIn(until); };
  /* Open the menu under ``anchor``; resolves with {until: Date} or null when dismissed. */
  NM.pickSnooze = function (anchor) {
    return new Promise(function (resolve) {
      var old = document.getElementById("snooze-menu");
      if (old) old.remove();
      var menu = document.createElement("div");
      menu.id = "snooze-menu"; menu.className = "menu"; menu.setAttribute("role", "menu"); menu.setAttribute("aria-label", "Snooze until");
      menu.innerHTML = '<div class="menu-head">Snooze until</div>' + NM.snoozeChoices().map(function (c, i) {
        return '<button type="button" role="menuitem" class="menu-item" data-i="' + i + '"><span>' + c.label + '</span><span class="meta">' + c.detail + "</span></button>";
      }).join("") + '<div class="menu-sep"></div><label class="menu-item"><span>Pick a date…</span><input type="date" id="snooze-date" aria-label="Pick a date" min="' + NM.todayKey() + '"></label>';
      document.body.appendChild(menu);
      var r = anchor.getBoundingClientRect();
      NM.placeMenu(menu, r.left, r.bottom + 6);
      var choices = NM.snoozeChoices();
      function done(v) { document.removeEventListener("mousedown", away, true); document.removeEventListener("keydown", keys, true); menu.remove(); if (anchor.focus) anchor.focus(); resolve(v); }
      function away(e) { if (!menu.contains(e.target)) done(null); }
      function keys(e) {
        var items = Array.prototype.slice.call(menu.querySelectorAll("button.menu-item"));
        var i = items.indexOf(document.activeElement);
        if (e.key === "Escape") { e.preventDefault(); done(null); }
        else if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length].focus(); }
        else if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
      }
      menu.addEventListener("click", function (e) {
        var b = e.target.closest("button.menu-item");
        if (b) done({ until: choices[parseInt(b.getAttribute("data-i"), 10)].until });
      });
      menu.querySelector("#snooze-date").addEventListener("change", function () {
        if (!this.value) return;
        done({ until: NM.atInZone(this.value, 8, 30) });
      });
      document.addEventListener("mousedown", away, true);
      document.addEventListener("keydown", keys, true);
      menu.querySelector("button.menu-item").focus();
    });
  };

  /* --- date picker: type "next thu" or pick from the calendar ------------------------------ */
  var LONG_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  function ymd(d) { return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); }
  function fromYmd(s) { var p = s.split("-"); return new Date(+p[0], +p[1] - 1, +p[2]); }
  /* opts: {value: "YYYY-MM-DD" | "", writesTo: "Azure DevOps" | ""}; resolves {date} | {clear: true} | null. */
  NM.pickDate = function (anchor, opts) {
    opts = opts || {};
    return new Promise(function (resolve) {
      var old = document.getElementById("date-menu");
      if (old) old.remove();
      var selected = opts.value || "";
      var view = fromYmd(selected || NM.todayKey());
      view = new Date(view.getFullYear(), view.getMonth(), 1);
      var typed = null, timer = null, seq = 0;
      var box = document.createElement("div");
      box.id = "date-menu"; box.className = "menu date-menu"; box.setAttribute("role", "dialog"); box.setAttribute("aria-label", "Due date");
      document.body.appendChild(box);
      function place() {
        var r = anchor.getBoundingClientRect();
        box.style.top = Math.max(8, Math.min(window.innerHeight - box.offsetHeight - 8, r.bottom + 6)) + "px";
        box.style.left = Math.max(8, Math.min(window.innerWidth - box.offsetWidth - 8, r.left)) + "px";
      }
      function done(v) { document.removeEventListener("mousedown", away, true); document.removeEventListener("keydown", keys, true); box.remove(); if (anchor.focus) anchor.focus(); resolve(v); }
      function away(e) { if (!box.contains(e.target)) done(null); }
      function keys(e) { if (e.key === "Escape") { e.preventDefault(); done(null); } }
      function calendar() {
        var first = new Date(view.getFullYear(), view.getMonth(), 1);
        var start = new Date(first); start.setDate(1 - ((first.getDay() + 6) % 7));
        var today = NM.todayKey(), cells = "";
        ["M", "T", "W", "T", "F", "S", "S"].forEach(function (d) { cells += '<span class="dp-dow" aria-hidden="true">' + d + "</span>"; });
        for (var i = 0; i < 42; i++) {
          var d = new Date(start); d.setDate(start.getDate() + i);
          var key = ymd(d), out = d.getMonth() !== view.getMonth();
          cells += '<button type="button" class="dp-day' + (out ? " out" : "") + (key === today ? " today" : "") + '" data-day="' + key + '" aria-pressed="' + (key === selected) + '" aria-label="' + d.getDate() + " " + LONG_MONTHS[d.getMonth()] + '">' + d.getDate() + "</button>";
        }
        return '<div class="dp-head"><b>' + LONG_MONTHS[view.getMonth()] + " " + view.getFullYear() + '</b><span><button type="button" class="btn quiet" data-dp-step="-1" aria-label="Previous month">\u2039</button><button type="button" class="btn quiet" data-dp-step="1" aria-label="Next month">\u203a</button></span></div><div class="dp-grid">' + cells + "</div>";
      }
      function paint(keepInput) {
        var val = keepInput ? box.querySelector("#dp-text").value : "";
        box.innerHTML = '<input class="field" id="dp-text" placeholder="Type a date, e.g. next thu" aria-label="Type a date" autocomplete="off"><div class="dp-preview meta" id="dp-preview" role="status"></div>' + calendar() +
          '<div class="dp-foot"><button type="button" class="btn quiet" data-dp-clear>No date</button><span class="meta">' + (opts.writesTo ? "Writes to " + NM.esc(opts.writesTo) : "") + "</span></div>";
        var input = box.querySelector("#dp-text");
        input.value = val;
        input.addEventListener("input", function () {
          clearTimeout(timer);
          var mine = ++seq, text = input.value;
          timer = setTimeout(function () {
            if (!text.trim()) { typed = null; box.querySelector("#dp-preview").textContent = ""; return; }
            NM.api("/api/v1/dates/parse?text=" + encodeURIComponent(text)).then(function (r) {
              if (mine !== seq) return;
              typed = r.ok ? r : null;
              box.querySelector("#dp-preview").innerHTML = r.ok ? NM.esc(NM.day(r.iso)) + ' <span class="meta">in ' + r.days_from_today + (r.days_from_today === 1 ? " day" : " days") + "</span>" : '<span class="due-over">' + NM.esc(r.reason) + "</span>";
            });
          }, 200);
        });
        input.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); if (typed) done({ date: typed.date }); } });
        place();
      }
      box.addEventListener("click", function (e) {
        var day = e.target.closest("[data-day]");
        if (day) { done({ date: day.getAttribute("data-day") }); return; }
        var step = e.target.closest("[data-dp-step]");
        if (step) { view = new Date(view.getFullYear(), view.getMonth() + parseInt(step.getAttribute("data-dp-step"), 10), 1); paint(true); return; }
        if (e.target.closest("[data-dp-clear]")) done({ clear: true });
      });
      document.addEventListener("mousedown", away, true);
      document.addEventListener("keydown", keys, true);
      paint(false);
      box.querySelector("#dp-text").focus();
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
  var SRC_NOTE = { ok: "", stale: "stale", failing: "sync failing", setup: "needs setup" };
  function renderSources(list) {
    var host = document.getElementById("side-sources");
    if (!host) return;
    host.innerHTML = list
      .map(function (s) {
        var shape = s.state === "failing" ? "overdue" : s.state === "setup" ? "placeholder" : s.state === "stale" ? "waiting" : s.remote ? "done" : "open";
        var note = SRC_NOTE[s.state] || (s.age_secs != null ? Math.max(1, Math.round(s.age_secs / 60)) + " min" : s.remote ? "" : "live");
        return (
          '<a class="src-row ' + NM.esc(s.state) + '" href="/sources">' + NM.status(shape) +
          '<span class="src-name">' + NM.esc(NM.srcName(s.name)) + '</span><span class="src-note">' + NM.esc(note) + "</span></a>"
        );
      })
      .join("");
  }
  NM.refreshNav = function () {
    return NM.api("/api/v1/nav/counts")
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
        if (s && !s.children.length) s.innerHTML = '<p class="meta" style="padding:0 12px">Could not load sources.</p>';
      });
  };

  /* --- quick add: read dates and #tags as you type; click a highlight to undo it ---------------- */
  /* The date phrases a capture box lifts out of a title: the same table as the server's
     CAPTURE_DATE_PHRASE (core/dates.py) and claudedocs/round4-contract.md section 4. The phrase
     is sent to /api/v1/dates/parse, which decides the day. Longer forms come first. */
  var MONTH = "(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)";
  var DAY_NUMBER = "(?:[12]\\d|3[01]|0?[1-9])(?:st|nd|rd|th)?";
  var WEEKDAY = "(?:mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:r(?:s(?:day)?)?)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)";
  NM.DATE_PHRASE = "(?:today|tomorrow|(?:next|this)\\s+" + WEEKDAY + "|in\\s+\\d{1,3}\\s+(?:days?|weeks?)|" +
    MONTH + "\\s+" + DAY_NUMBER + "(?:,?\\s+\\d{4})?|" + DAY_NUMBER + "\\s+(?:of\\s+)?" + MONTH + "(?:,?\\s+\\d{4})?|" + WEEKDAY + ")";
  var DATE_WORD = new RegExp("(?:^|\\s)(" + NM.DATE_PHRASE + ")(?=\\s|$)", "i");
  var PRIORITY_WORD = /(?:^|\s)!(urgent|high|medium|low)(?=\s|$)/i;
  NM.REPEATS = [["days:1", "Daily"], ["weekdays:1", "Every weekday"], ["weeks:1", "Weekly"], ["weeks:2", "Every other week"], ["months:1", "Monthly"], ["years:1", "Yearly"]];
  NM.PLANS = [["none", "Not planned"], ["today", "Today"], ["evening", "This evening"], ["tomorrow", "Tomorrow"]];
  NM.PRIORITIES = [["urgent", "Urgent"], ["high", "High"], ["medium", "Medium"], ["low", "Low"]];
  NM.priorityChip = function (level) {
    return level ? '<span class="prio prio-' + level + '">' + level.charAt(0).toUpperCase() + level.slice(1) + "</span>" : "";
  };
  /* "every day", "every 2 weeks", "every other month", "every weekday": a repeat phrase in the capture text. */
  var REPEAT_PHRASE = /(?:^|\s)(every\s+(?:other\s+(?:day|week|month|year)|\d+\s+(?:days|weeks|months|years)|(?:day|week|weekday|month|year)))(?=\s|$)/i;
  /* "!14:00", "!2pm", "!9:30am": the time of day for the due date (today, or the next time it comes round). */
  var TIME_TOKEN = /(?:^|\s)!((?:1[0-2]|0?[1-9])(?::[0-5]\d)?\s?(?:am|pm)|(?:[01]?\d|2[0-3]):[0-5]\d)(?=\s|$)/i;
  NM.parseCapture = function (raw, ignored) {
    ignored = ignored || [];
    var tags = [], title = raw, dateWord = null, priority = null, repeat = null, timeWord = null;
    (raw.match(/#[\w-]+/g) || []).forEach(function (t) {
      var name = t.slice(1).toLowerCase();
      if (ignored.indexOf("#" + name) === -1 && tags.indexOf(name) === -1) tags.push(name);
    });
    tags.forEach(function (t) { title = title.replace(new RegExp("\\s*#" + t + "(?![\\w-])", "i"), ""); });
    var pm = title.match(PRIORITY_WORD);
    if (pm && ignored.indexOf("!" + pm[1].toLowerCase()) === -1) { priority = pm[1].toLowerCase(); title = title.replace(PRIORITY_WORD, " "); }
    var tm = title.match(TIME_TOKEN);
    if (tm && ignored.indexOf("!" + tm[1].toLowerCase()) === -1) { timeWord = tm[1].toLowerCase().replace(/\s+/g, ""); title = title.replace(TIME_TOKEN, " "); }
    var rm = title.match(REPEAT_PHRASE);
    if (rm && ignored.indexOf(rm[1].toLowerCase()) === -1) { repeat = rm[1].toLowerCase().replace(/\s+/g, " "); title = title.replace(REPEAT_PHRASE, " "); }
    var m = title.match(DATE_WORD);
    if (m && ignored.indexOf(m[1].toLowerCase()) === -1) { dateWord = m[1].toLowerCase(); title = title.replace(DATE_WORD, " "); }
    return { title: title.replace(/\s+/g, " ").trim(), tags: tags, dateWord: dateWord, priority: priority, repeat: repeat, timeWord: timeWord };
  };
  NM.dateFor = function (word, timeWord) {
    function ask(text) { return NM.api("/api/v1/dates/parse?text=" + encodeURIComponent(text)).then(function (r) { return r.ok ? r : null; }); }
    if (!timeWord) return ask(word);
    // A time with no day means today, or tomorrow when that time has already passed.
    return ask((word || "today") + " " + timeWord).then(function (r) {
      if (r && !word && new Date(r.iso).getTime() < Date.now()) return ask("tomorrow " + timeWord);
      return r;
    });
  };

  /* Live feedback for a capture box: chips for the date, time, tags, priority and repeat read from the text.
   * Clicking a chip keeps that part as plain text (it is remembered in ignored()). */
  NM.captureChips = function (input, chipsEl) {
    var ignored = [], seq = 0;
    function chip(token, label, aria, what) {
      return '<button type="button" class="chip" data-ignore="' + NM.esc(token) + '" aria-label="Undo ' + aria + " " + NM.esc(what === undefined ? token : what) + '">' + label + " ×</button>";
    }
    function paint() {
      var mine = ++seq, p = NM.parseCapture(input.value, ignored);
      var chips = [];
      if (p.repeat) chips.push(chip(p.repeat, "Repeats " + NM.esc(p.repeat), "repeat"));
      if (p.priority) chips.push(chip("!" + p.priority, "Priority " + p.priority, "priority", p.priority));
      p.tags.forEach(function (t) { chips.push(chip("#" + t, "Tag " + NM.esc(t), "tag", t)); });
      if (!p.dateWord && !p.timeWord) { chipsEl.innerHTML = chips.join(" "); chipsEl.hidden = !chips.length; return; }
      var undo = p.timeWord && !p.dateWord ? "!" + p.timeWord : p.dateWord;
      NM.dateFor(p.dateWord, p.timeWord).then(function (r) {
        if (mine !== seq) return;
        if (r) {
          var at = p.timeWord ? " " + new Date(r.iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "";
          chips.unshift(chip(undo, "Due " + NM.esc(NM.day(r.iso)) + NM.esc(at), "date"));
        }
        chipsEl.innerHTML = chips.join(" "); chipsEl.hidden = !chips.length;
      });
    }
    input.addEventListener("input", paint);
    chipsEl.addEventListener("click", function (e) {
      var b = e.target.closest("[data-ignore]");
      if (!b) return;
      ignored.push(b.getAttribute("data-ignore"));
      paint();
      input.focus();
    });
    return {
      ignored: function () { return ignored; },
      reset: function () { ignored = []; seq++; chipsEl.innerHTML = ""; chipsEl.hidden = true; },
    };
  };

  /* --- new item dialog -------------------------------------------------------------------- */
  function wireNewItem() {
    var dlg = document.getElementById("new-item");
    if (!dlg || typeof dlg.showModal !== "function") return;
    var form = dlg.querySelector("form");
    var err = dlg.querySelector("[data-err]");
    var chipsEl = document.getElementById("ni-chips");
    var chips = NM.captureChips(form.elements.title, chipsEl);
    // One shared session per opening: a double click or a retry after a lost answer returns the first item.
    var qa = NM.quickAdd.session();
    // On a project's page a new item starts in that project; anywhere else in none.
    var here = (/^\/projects\/([0-9A-Z]{26})/.exec(location.pathname) || [])[1] || "";
    var projectsLoaded = null;
    function fillProjects() {
      var pick = form.elements.project;
      if (!pick) return;
      projectsLoaded = projectsLoaded || NM.api("/api/v1/projects/list", { body: { limit: 500 } }).then(function (r) { return r.projects; });
      projectsLoaded.then(function (list) {
        pick.innerHTML = '<option value="">No project</option>' + NM.projectOptions(list, here);
      }).catch(function () { projectsLoaded = null; });
    }
    function open() {
      err.textContent = "";
      form.reset();
      chips.reset();
      qa = NM.quickAdd.session();
      NM.quickAdd.busyUi(form, form.elements.title, false);
      fillProjects();
      dlg.showModal();
      form.elements.title.focus();
    }
    // One listener for the page, so a button drawn after load (an empty-state "New task") works too.
    document.addEventListener("click", function (e) {
      var b = e.target.closest && e.target.closest("[data-new-item]");
      if (b) open(e);
    });
    dlg.querySelector("[data-cancel]").addEventListener("click", function () {
      dlg.close();
    });
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      if (qa.busy()) return;
      var title = form.elements.title.value.trim();
      if (!title) {
        err.textContent = "Give it a title.";
        return;
      }
      err.textContent = "";
      NM.quickAdd.busyUi(form, form.elements.title, true);
      var pick = form.elements.project, projectId = pick ? pick.value : "";
      var projectName = projectId ? pick.options[pick.selectedIndex].textContent : "";
      qa.submit(title, { ignored: chips.ignored(), body: form.elements.body.value, isTask: form.elements.kind.value === "task", projectId: projectId || null })
        .then(function (item) {
          dlg.close();
          NM.toast(NM.addedText(item, projectName), function () {
            NM.itemActions.run("archive", [item.id]).then(NM.refreshNav);
          });
          NM.refreshNav();
          document.dispatchEvent(new CustomEvent("nm:changed"));
        })
        .catch(function (e2) {
          err.textContent = e2.message;
        })
        .then(function () { NM.quickAdd.busyUi(form, form.elements.title, false); });
    });
    document.addEventListener("keydown", function (e) {
      if (!NM.isTyping(e) && !e.metaKey && !e.ctrlKey && !e.altKey && e.key === "c") {
        e.preventDefault();
        open();
      }
    });
  }

  /* --- one shortcut label per platform: Cmd on a Mac, Ctrl elsewhere ------------------------- */
  NM.isMac = function (nav) {
    nav = nav || (typeof navigator !== "undefined" ? navigator : {});
    var hints = [nav.userAgentData && nav.userAgentData.platform, nav.platform, nav.userAgent];
    return hints.some(function (hint) { return /mac|iphone|ipad|ipod/i.test(hint || ""); });
  };
  /* "⌘K" on a Mac, "Ctrl K" everywhere else. */
  NM.keyLabel = function (key, nav) { return NM.isMac(nav) ? "⌘" + key : "Ctrl " + key; };
  NM.labelShortcuts = function (root) {
    Array.prototype.forEach.call((root || document).querySelectorAll("[data-mod]"), function (el) {
      el.textContent = NM.keyLabel(el.getAttribute("data-mod"));
    });
  };
  document.addEventListener("click", function (e) {
    var open = e.target.closest("[data-open-palette]");
    if (!open) return;
    e.preventDefault();
    var jump = document.getElementById("search-jump");
    if (jump) jump.click();
  });

  /* --- command palette (⌘K / Ctrl+K and the sidebar button) ----------------------------- */
  function wirePalette() {
    var dlg = document.getElementById("palette");
    if (!dlg || typeof dlg.showModal !== "function") return;
    var input = document.getElementById("palette-input");
    var list = document.getElementById("palette-list");
    var preview = document.getElementById("palette-preview");
    var items = [], active = 0, timer = null, seq = 0, views = {}, infos = {};
    var ctx = { ids: [] }, ctxView = null, mode = null;
    var GROUPS = { recent: "Recent", more: "More", action: "Actions", choice: "Choose", top: "Top result", item: "Items", note: "Notes", run: "Search", scope: "Go to", project: "Projects", tag: "Tags", source: "Sources", command: "Commands", person: "People" };
    function ordered(list) {
      var order = ["action", "choice", "recent", "run", "top", "item", "note", "more", "scope", "project", "tag", "source", "person", "command"];
      return list.slice().sort(function (a, b) { return order.indexOf(a.group || a.kind) - order.indexOf(b.group || b.kind); });
    }
    function showPreview(it) {
      var has = !!(it && it.id);
      dlg.classList.toggle("has-preview", has);
      preview.hidden = !has;
      if (!has) return;
      var v = views[it.id];
      if (!v) {
        preview.innerHTML = '<div class="skeleton" style="width:60%"></div>';
        NM.api("/api/v1/items/" + it.id + "/view").then(function (d) {
          views[it.id] = d;
          if (items[active] && items[active].id === it.id) showPreview(it);
        }).catch(function () { preview.innerHTML = '<p class="muted">No preview.</p>'; });
        return;
      }
      var due = v.status === "overdue" ? '<span class="pill due-over">' + NM.overdueLabel(v.days_overdue) + "</span>" : v.item.due_at ? '<span class="pill">Due ' + NM.esc(NM.day(v.item.due_at)) + "</span>" : "";
      var body = NM.plainText(v.item.body, 180);
      preview.innerHTML = '<div class="meta">Preview</div><div style="display:flex;gap:8px;align-items:center;margin:6px 0">' + (v.item.is_task ? NM.status(v.status) : "") + '<b style="font-size:16px">' + NM.title(v.item.title) + "</b></div>" + due + (body ? '<p style="margin:10px 0">' + NM.esc(body) + "</p>" : "") +
        '<dl class="meta" style="display:grid;grid-template-columns:auto 1fr;gap:6px 12px;margin:10px 0 0"><dt>Source</dt><dd style="margin:0;text-align:right">' + NM.esc(NM.srcName(v.source)) + "</dd>" + (v.project_name ? "<dt>Project</dt><dd style=\"margin:0;text-align:right\">" + NM.esc(v.project_name) + "</dd>" : "") + (v.tag_names.length ? "<dt>Tags</dt><dd style=\"margin:0;text-align:right\">" + v.tag_names.map(function (t) { return "#" + NM.esc(t); }).join(" ") + "</dd>" : "") + "</dl>";
    }
    function paint() {
      if (!items.length) { list.innerHTML = '<li class="empty">No matches.</li>'; showPreview(null); return; }
      var last = null;
      list.innerHTML = items.map(function (it, i) {
        var head = "";
        var grp = it.group || it.kind;
        if (grp !== last) { last = grp; head = '<li role="presentation" class="pal-group">' + (GROUPS[grp] || grp) + "</li>"; }
        var icon = it.kind === "item" ? NM.status(infos[it.id] ? infos[it.id].status : "open") : it.kind === "note" ? NM.noteIcon() : "";
        var sub = it.kind === "item" || it.kind === "note" ? NM.srcName(it.sub || "") : it.sub || "";
        return head + '<li role="option" class="pal-row" id="pal-opt-' + i + '" data-i="' + i + '" aria-selected="' + (i === active) + '">' + icon + '<span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + (it.kind === "item" || it.kind === "note" ? NM.title(it.label) : NM.esc(it.label)) + '</span><span class="meta">' + NM.esc(sub) + "</span></li>";
      }).join("");
      var cur = list.querySelector('[aria-selected="true"]');
      if (cur && cur.scrollIntoView) cur.scrollIntoView({ block: "nearest" });
      // Tells a screen reader which option is highlighted while focus stays in the box.
      if (cur) input.setAttribute("aria-activedescendant", cur.id); else input.removeAttribute("aria-activedescendant");
      showPreview(items[active]);
    }
    /* An arrow key moves the highlight between two rows; the list itself is not rebuilt. */
    function moveActive(next) {
      var prior = list.querySelector('[aria-selected="true"]');
      active = next;
      var cur = list.querySelector('.pal-row[data-i="' + active + '"]');
      if (!cur) { paint(); return; }
      if (prior) prior.setAttribute("aria-selected", "false");
      cur.setAttribute("aria-selected", "true");
      if (cur.scrollIntoView) cur.scrollIntoView({ block: "nearest" });
      input.setAttribute("aria-activedescendant", cur.id);
      showPreview(items[active]);
    }
    function query() {
      var mine = ++seq;
      if (mode) {
        mode.choices(input.value).then(function (choices) {
          if (mine !== seq) return;
          items = choices.map(function (c) { return { kind: "choice", group: "choice", label: c.label, sub: c.sub, value: c.value, href: "#" }; });
          active = 0; paint();
        }).catch(function () { items = []; paint(); });
        return;
      }
      NM.api("/api/v1/palette?q=" + encodeURIComponent(input.value)).then(function (d) {
        if (mine !== seq) return;
        var found = d.items, firstHit = -1;
        if (input.value.trim() && !/^[>@#]/.test(input.value.trim())) {
          for (var k = 0; k < found.length; k++) { if (found[k].kind === "item" || found[k].kind === "note") { firstHit = k; break; } }
          if (firstHit !== -1) found[firstHit] = Object.assign({}, found[firstHit], { top: true });
        }
        var acts = NM.paletteActions ? NM.paletteActions.entries(ctx, ctxView, input.value) : [];
        // Before anything is typed: the items opened lately, then the screens the server lists.
        if (!input.value.trim()) acts = acts.concat(NM.recentItems(window.localStorage).list().map(function (r) { return { kind: r.is_task ? "item" : "note", group: "recent", id: r.id, label: r.title, sub: "", href: "/item/" + encodeURIComponent(r.id) }; }));
        items = ordered(acts.concat(found.map(function (x) { return x.top ? Object.assign({}, x, { kind: x.kind, group: "top" }) : x; }))); active = 0; paint();
        var ids = items.filter(function (x) { return x.kind === "item" && x.id; }).map(function (x) { return x.id; });
        if (ids.length) NM.statuses(ids).then(function (found2) { if (mine === seq) { infos = found2; paint(); } });
      }).catch(function () { items = []; paint(); });
    }
    function open() {
      input.value = ""; mode = null; input.placeholder = PLACEHOLDER;
      ctx = NM.paletteActions ? NM.paletteActions.context() : { ids: [] }; ctxView = null;
      // With one item in scope, its view decides whether to offer Complete or Reopen, Pin or Unpin.
      if (ctx.ids.length === 1) {
        var asked = ctx.ids[0];
        Promise.all([NM.api("/api/v1/items/" + asked + "/view"), NM.api("/api/v1/pins")]).then(function (r) {
          if (ctx.ids[0] !== asked) return;
          ctxView = Object.assign({}, r[0], { pinned: r[1].ids.indexOf(asked) !== -1 });
          ctx.title = r[0].item.title;
          if (!mode) query();
        }).catch(function () { /* the actions still show, without the state-specific wording */ });
      }
      dlg.showModal(); query(); input.focus();
    }
    var ui = { close: function () { dlg.close(); }, mode: function (spec) { mode = spec; input.value = ""; input.placeholder = spec.placeholder; input.focus(); query(); } };
    /* Opens the palette straight into one action (the item page's "Set" buttons use it). */
    NM.runPaletteAction = function (id) { open(); NM.paletteActions.run(id, ctx, ui); };
    function runCommand(id) {
      dlg.close();
      if (id === "new-item") { var b = document.querySelector("[data-new-item]"); if (b) b.click(); }
      else if (id === "shortcuts") { var km = document.getElementById("keymap"); if (km && km.showModal) km.showModal(); }
      else if (id === "create-key") location.href = "/settings?tab=keys";
      else if (id === "sync-all") NM.api("/api/v1/sources/sync-all/wait", { body: {} }).then(function (r) { var n = Object.keys(r.results).length; NM.toast(n ? "Synced " + n + (n === 1 ? " source" : " sources") : "Nothing to sync"); NM.refreshNav(); }).catch(function (err) { NM.toast(err.message); });
    }
    function go(i, newTab) {
      if (!items[i]) return;
      if (items[i].kind === "choice") { if (mode) mode.apply(items[i].value); return; }
      if (items[i].paletteAction) { NM.paletteActions.run(items[i].paletteAction, ctx, ui); return; }
      if (items[i].action) { runCommand(items[i].action); return; }
      if (newTab) window.open(items[i].href, "_blank", "noopener");
      else location.href = items[i].href;
    }
    var PLACEHOLDER = input.getAttribute("placeholder") || "";
    var btn = document.getElementById("search-jump");
    if (btn) btn.addEventListener("click", function (e) { e.preventDefault(); open(); });
    document.addEventListener("keydown", function (e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); if (dlg.open) dlg.close(); else open(); }
    });
    input.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(query, 120); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { e.preventDefault(); moveActive(Math.min(items.length - 1, active + 1)); }
      else if (e.key === "ArrowUp") { e.preventDefault(); moveActive(Math.max(0, active - 1)); }
      else if (e.key === "Enter") { e.preventDefault(); go(active, e.ctrlKey || e.metaKey); }
      else if (e.key === "Backspace" && mode && !input.value) { mode = null; input.placeholder = PLACEHOLDER; query(); }
    });
    list.addEventListener("click", function (e) { var li = e.target.closest("[data-i]"); if (li) go(parseInt(li.getAttribute("data-i"), 10)); });
    dlg.addEventListener("click", function (e) { if (e.target === dlg) dlg.close(); });
  }

  /* --- hover card: preview a linked item without leaving the page ------------------------------ */
  function wireHoverCard() {
    var cache = {}, timer = null, card = null, over = false, current = null;
    function hide() { clearTimeout(timer); if (card) { card.remove(); card = null; } current = null; }
    function linkOf(t) { return t.closest && t.closest('.body a[href^="/item/"]:not(.unresolved)'); }
    function render(a, v) {
      if (current !== a) return;
      var i = v.item, r = v.relationships || {}, bits = [];
      if (v.project_name) bits.push(NM.esc(v.project_name));
      bits.push(NM.srcTag(v.source, v.external_id || ""));
      var due = v.status === "overdue" ? '<span class="due-over">' + NM.overdueLabel(v.days_overdue) + "</span>" : i.due_at ? "Due " + NM.esc(NM.day(i.due_at)) : "";
      var waits = (r.waits_on || []).length ? '<div style="color:var(--wait)">Waits on ' + r.waits_on.slice(0, 3).map(function (n) { return NM.title(n.title); }).join(", ") + "</div>" : "";
      if (!card) { card = document.createElement("div"); card.className = "menu hover-card"; card.setAttribute("role", "tooltip"); card.id = "hover-card"; document.body.appendChild(card); card.addEventListener("mouseenter", function () { over = true; }); card.addEventListener("mouseleave", function () { over = false; hide(); }); }
      card.innerHTML = '<div style="display:flex;gap:8px;align-items:center">' + (i.is_task ? NM.status(v.status) : "") + "<b>" + NM.title(i.title) + '</b></div><div class="meta" style="margin:4px 0">' + bits.join(" · ") + "</div>" + waits + (due ? '<div class="meta">' + due + "</div>" : "");
      var rect = a.getBoundingClientRect();
      card.style.left = Math.max(8, Math.min(window.innerWidth - card.offsetWidth - 8, rect.left)) + "px";
      card.style.top = Math.min(window.innerHeight - card.offsetHeight - 8, rect.bottom + 6) + "px";
    }
    function show(a) {
      current = a;
      var id = a.getAttribute("href").split("/")[2];
      if (cache[id]) { render(a, cache[id]); return; }
      NM.api("/api/v1/items/" + id + "/view").then(function (v) { cache[id] = v; render(a, v); }).catch(function () { hide(); });
    }
    document.addEventListener("mouseover", function (e) {
      var a = linkOf(e.target);
      if (!a || a === current) return;
      hide(); current = a;
      timer = setTimeout(function () { show(a); }, 400);
    });
    document.addEventListener("mouseout", function (e) {
      var a = linkOf(e.target);
      if (!a) return;
      clearTimeout(timer);
      setTimeout(function () { if (!over) hide(); }, 120);
    });
    document.addEventListener("keydown", function (e) {
      var a = linkOf(document.activeElement);
      if (e.key === " " && a) { e.preventDefault(); show(a); }
      else if (e.key === "Escape" && card) hide();
    });
    document.addEventListener("focusout", function () { if (!over) hide(); });
  }

  /* --- keyboard map: ? lists every shortcut ---------------------------------------------- */
  function wireKeymap() {
    var dlg = document.getElementById("keymap");
    if (!dlg || typeof dlg.showModal !== "function") return;
    document.addEventListener("keydown", function (e) {
      if (e.key === "?" && !NM.isTyping(e) && !e.metaKey && !e.ctrlKey && !e.altKey) {
        e.preventDefault();
        dlg.showModal();
      }
    });
    dlg.addEventListener("click", function (e) { if (e.target === dlg || e.target.closest("[data-close-keymap]")) dlg.close(); });
  }

  /* --- write controls while offline: disabled, with the reason, and restored exactly ------- */
  NM.WRITE_SELECTOR = "[data-act],[data-do],[data-bulk],[data-write],button[type=submit]";
  var OFFLINE_WHY = "You're offline. Editing is paused until you are back.";
  var pausedObserver = null;
  function pauseControls(root) {
    if (!root.querySelectorAll) return;
    var found = Array.prototype.slice.call(root.querySelectorAll(NM.WRITE_SELECTOR));
    if (root.matches && root.matches(NM.WRITE_SELECTOR)) found.push(root);
    found.forEach(function (el) {
      if (el.disabled || el.hasAttribute("data-offline-off")) return; // disabled for another reason: leave it
      el.disabled = true;
      el.setAttribute("data-offline-off", "");
      el.setAttribute("aria-disabled", "true");
      el.setAttribute("data-title-before", el.getAttribute("title") || "");
      el.setAttribute("title", OFFLINE_WHY);
    });
  }
  NM.setWritesPaused = function (paused) {
    if (paused) {
      pauseControls(document);
      if (!pausedObserver && typeof MutationObserver !== "undefined") {
        // Only what was added needs pausing; the rest of the page was paused already.
        pausedObserver = new MutationObserver(function (records) {
          records.forEach(function (r) {
            Array.prototype.forEach.call(r.addedNodes, function (n) { if (n.nodeType === 1) pauseControls(n); });
          });
        });
        pausedObserver.observe(document.body, { childList: true, subtree: true });
      }
      return;
    }
    if (pausedObserver) { pausedObserver.disconnect(); pausedObserver = null; }
    Array.prototype.forEach.call(document.querySelectorAll("[data-offline-off]"), function (el) {
      el.disabled = false;
      el.removeAttribute("data-offline-off");
      el.removeAttribute("aria-disabled");
      var before = el.getAttribute("data-title-before");
      if (before) el.setAttribute("title", before); else el.removeAttribute("title");
      el.removeAttribute("data-title-before");
    });
  };

  /* --- offline banner: say what happened, what still works, and offer a retry ------------- */
  function wireOffline() {
    var bar = document.getElementById("offline");
    if (!bar) return;
    var loaded = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    function show(offline) {
      bar.hidden = !offline;
      document.getElementById("offline-since").textContent = offline ? "Showing what was loaded at " + loaded + ". " : "";
    }
    window.addEventListener("offline", function () { show(true); NM.setWritesPaused(true); });
    window.addEventListener("online", function () { show(false); NM.setWritesPaused(false); document.dispatchEvent(new CustomEvent("nm:changed")); });
    document.getElementById("offline-retry").addEventListener("click", function () {
      if (navigator.onLine) { show(false); NM.setWritesPaused(false); document.dispatchEvent(new CustomEvent("nm:changed")); }
    });
    if (!navigator.onLine) { show(true); NM.setWritesPaused(true); }
  }

  /* --- theme + mobile menu ---------------------------------------------------------------- */
  function wireChrome() {
    var side = document.getElementById("side");
    var scrim = document.getElementById("scrim");
    var menu = document.getElementById("tab-menu");
    var narrow = window.matchMedia ? window.matchMedia("(max-width: 860px)") : { matches: false };
    // A closed off-canvas menu is not reachable: it would otherwise add many invisible Tab stops.
    function syncInert() {
      if (side) side.inert = narrow.matches && !side.classList.contains("open");
    }
    function toggle(open) {
      side.classList.toggle("open", open);
      scrim.classList.toggle("open", open);
      menu.setAttribute("aria-expanded", open ? "true" : "false");
      syncInert();
      if (open) {
        var first = side.querySelector("a, button");
        if (first) first.focus();
      } else if (document.activeElement && side.contains(document.activeElement)) {
        menu.focus();
      }
    }
    syncInert();
    if (narrow.addEventListener) narrow.addEventListener("change", syncInert);
    if (menu) {
      menu.addEventListener("click", function () {
        toggle(!side.classList.contains("open"));
      });
      scrim.addEventListener("click", function () {
        toggle(false);
      });
      document.addEventListener("keydown", function (e) {
        if (e.key === "Escape") toggle(false);
      });
    }
    var t = document.getElementById("theme-toggle");
    if (t) {
      t.addEventListener("click", function () {
        var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
        document.documentElement.setAttribute("data-theme", next);
        try {
          localStorage.setItem("nm-theme", next);
        } catch (e) {}
      });
    }
    wirePalette();
  }

  /* --- motion (claudedocs/motion-audit.md): tokens live in CSS; this file only decides when ---------- */
  NM.reduceMotion = function () {
    return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  };

  /* A tab strip or segmented control gets one persistent element that slides to the chosen button:
     an underline for ".tabs", a thumb for ".seg". The strip may be rebuilt with innerHTML (Tasks does),
     so the last geometry is kept on the host and a new element starts from it. Only transform moves
     (the thumb also eases its width, out of flow, so nothing around it reflows). */
  NM.ink = (function () {
    function geometry(host, on) {
      var seg = host.classList.contains("seg");
      return seg
        ? { x: on.offsetLeft, y: on.offsetTop, w: on.offsetWidth, h: on.offsetHeight }
        : { x: on.offsetLeft + 8, y: on.offsetTop + on.offsetHeight - 1, w: Math.max(on.offsetWidth - 16, 1), h: 2 };
    }
    function apply(el, seg, g) {
      el.style.transform = "translate(" + g.x + "px," + g.y + "px)" + (seg ? "" : " scaleX(" + g.w + ")");
      if (seg) { el.style.width = g.w + "px"; el.style.height = g.h + "px"; }
    }
    function place(host, instant) {
      var seg = host.classList.contains("seg");
      var cls = seg ? "seg-thumb" : "tab-ink";
      var on = host.querySelector(seg ? '[aria-pressed="true"]' : '[aria-selected="true"]');
      var el = host.querySelector(":scope > ." + cls);
      if (!on || !on.offsetWidth) { if (el) el.remove(); host.classList.remove("has-ink"); host.__ink = null; return; }
      var target = geometry(host, on), prev = host.__ink;
      if (!el) {
        el = document.createElement("span");
        el.className = cls;
        el.setAttribute("aria-hidden", "true");
        host.insertBefore(el, host.firstChild);
        el.style.transition = "none";
        apply(el, seg, prev || target);
        host.classList.add("has-ink");
        void el.offsetWidth;
      }
      var animate = !instant && prev && !NM.reduceMotion();
      el.style.transition = animate ? "" : "none";
      apply(el, seg, target);
      host.__ink = target;
    }
    function sync(root, instant) {
      var hosts = [];
      if (root.matches && root.matches(".tabs.ink, .seg")) hosts.push(root);
      Array.prototype.push.apply(hosts, root.querySelectorAll(".tabs.ink, .seg"));
      hosts.forEach(function (h) { place(h, instant); });
    }
    var queued = new Set();
    function later(host) {
      if (!queued.size) requestAnimationFrame(function () { queued.forEach(function (h) { place(h, false); }); queued.clear(); });
      queued.add(host);
    }
    document.addEventListener("DOMContentLoaded", function () {
      sync(document, true);
      new MutationObserver(function (records) {
        records.forEach(function (r) {
          var host = r.target.closest && r.target.closest(".tabs.ink, .seg");
          if (host) later(host);
        });
      }).observe(document.body, { subtree: true, attributes: true, attributeFilter: ["aria-selected", "aria-pressed"] });
      var settle;
      window.addEventListener("resize", function () { clearTimeout(settle); settle = setTimeout(function () { sync(document, true); }, 100); });
      if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { sync(document, true); });
    });
    return { sync: sync };
  })();

  /* A list that changes because the user picked another tab enters from that tab's side. Never used
     for reloads or typing in a filter: those must not move the page. */
  NM.swapIn = function (el, direction) {
    if (!el || NM.reduceMotion()) return;
    el.classList.remove("swap-l", "swap-r");
    void el.offsetWidth;
    el.classList.add(direction < 0 ? "swap-l" : "swap-r");
    clearTimeout(el.__swap);
    el.__swap = setTimeout(function () { el.classList.remove("swap-l", "swap-r"); }, 260);
  };

  /* Every <dialog> leaves with a short exit instead of vanishing, through the one place they all call:
     close(). Escape takes the same path. A dialog marked data-instant (the command palette, used many
     times a day) opens and closes at once. A timer finishes the close if the animation event never fires,
     and showModal() during an exit simply cancels it. */
  (function dialogExit() {
    var proto = window.HTMLDialogElement && window.HTMLDialogElement.prototype;
    if (!proto || proto.__nmExit) return;
    proto.__nmExit = true;
    var nativeClose = proto.close, nativeShow = proto.showModal;
    function finish(dlg, value) {
      clearTimeout(dlg.__exit);
      dlg.__exit = null;
      dlg.classList.remove("closing");
      if (dlg.open) nativeClose.call(dlg, value);
    }
    proto.close = function (value) {
      var dlg = this;
      if (!dlg.open || dlg.hasAttribute("data-instant") || NM.reduceMotion()) { dlg.classList.remove("closing"); return nativeClose.call(dlg, value); }
      if (dlg.__exit) return;
      dlg.classList.add("closing");
      dlg.__exit = setTimeout(function () { finish(dlg, value); }, 160);
      dlg.addEventListener("animationend", function done(e) {
        if (e.target !== dlg) return;
        dlg.removeEventListener("animationend", done);
        if (dlg.__exit) finish(dlg, value);
      });
    };
    proto.showModal = function () {
      if (this.open && this.classList.contains("closing")) {
        clearTimeout(this.__exit);
        this.__exit = null;
        this.classList.remove("closing");
        return undefined;
      }
      return nativeShow.apply(this, arguments);
    };
    document.addEventListener("cancel", function (e) {
      if (e.target instanceof window.HTMLDialogElement && !e.target.hasAttribute("data-instant") && !NM.reduceMotion()) { e.preventDefault(); e.target.close(); }
    }, true);
  })();

  /* A page restored from the back/forward cache shows what it showed when it was left: refresh it. */
  window.addEventListener("pageshow", function (e) {
    if (e.persisted && NM.live && NM.live.refreshAll) NM.live.refreshAll();
  });

  document.addEventListener("DOMContentLoaded", function () {
    wireChrome();
    wireOffline();
    wireChanges();
    wireWhatsNew();
    NM.labelShortcuts();
    var account = document.getElementById("account");
    if (account && /(?:^|; )nm_signed_in=1/.test(document.cookie)) account.hidden = false;
    wireKeymap();
    wireHoverCard();
    wireNewItem();
    NM.refreshNav();
    NM.live(NM.refreshNav, 60000, true);
  });
})();
