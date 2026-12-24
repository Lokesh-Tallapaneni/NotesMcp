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

  /* Grow a textarea with its text. Where CSS can (field-sizing) it does, without a layout per key. */
  NM.fieldSizing = !!(window.CSS && CSS.supports && CSS.supports("field-sizing", "content"));
  NM.fitText = function (el, max, extra) {
    if (NM.fieldSizing || !el) return;
    el.style.height = "auto";
    var h = el.scrollHeight + (extra || 0);
    el.style.height = (max ? Math.min(h, max) : h) + "px";
  };

  /* --- motion (claudedocs/motion-audit.md): tokens live in CSS; these decide when. Here, not in chrome.js,
     so pages without the shell (the first-run steps) use them too. */
  NM.reduceMotion = function () {
    return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  };
  /* A list that changes because the user picked another tab enters from that tab's side. Never used
     for reloads or typing in a filter: those must not move the page. */
  NM.swapIn = function (el, direction) {
    if (!el || NM.reduceMotion()) return;
    // The swap fades as it slides; a fill-in still running would override it.
    el.classList.remove("swap-l", "swap-r", "fill-in");
    void el.offsetWidth;
    el.classList.add(direction < 0 ? "swap-l" : "swap-r");
    clearTimeout(el.__swap);
    el.__swap = setTimeout(function () { el.classList.remove("swap-l", "swap-r"); }, 260);
  };
  /* Something that just appeared (a revealed panel, a list over its skeleton) fades in once. */
  NM.fillIn = function (el) {
    if (!el || NM.reduceMotion()) return;
    el.classList.remove("fill-in");
    void el.offsetWidth;
    el.classList.add("fill-in");
    clearTimeout(el.__fill);
    el.__fill = setTimeout(function () { el.classList.remove("fill-in"); }, 400);
  };

  /* Show or hide a selection bar; the page makes room for it through a class on <body>. */
  NM.showBulkbar = function (bar, shown) {
    bar.hidden = !shown;
    document.body.classList.toggle("has-bulkbar", !!shown);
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
  /* Plain text as escaped HTML with each web address a link that opens in a new tab; a trailing full stop,
     comma or closing bracket stays text. */
  NM.linkify = function (text) {
    return String(text == null ? "" : text).split(/(https?:\/\/[^\s<>"']+)/i).map(function (part, i) {
      if (i % 2 === 0) return NM.esc(part);
      var url = part.replace(/[.,;:!?)\]]+$/, ""), rest = part.slice(url.length);
      if (!NM.safeUrl(url)) return NM.esc(part);
      return '<a class="link" href="' + NM.esc(url) + '" target="_blank" rel="noopener noreferrer">' + NM.esc(url) + "</a>" + NM.esc(rest);
    }).join("");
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
    // The page head must not go on saying it is loading once the load has failed.
    var sub = document.getElementById("sub");
    if (sub && sub.textContent.trim() === "Loading…") sub.textContent = "";
    var block = host.querySelector(".load-failed");
    if (block) block.__nmRetry = retry;
  };
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-load-retry]");
    var block = b && b.closest(".load-failed");
    if (block && block.__nmRetry) block.__nmRetry();
  });

  /* An error beside the page's own controls: into #err, and out of #ok. */
  // A failed action is a toast, so no error line outlives the next action that works; forms keep their own.
  NM.showError = function (err) { NM.toast((err && err.message) || String(err)); };

  NM.reportError = function (err, retry) {
    NM.toast(err && err.message ? err.message : "Something went wrong", retry && NM.isRetryable(err) ? retry : null, "Retry");
  };

  /* Headers every request carries. The same-origin marker lets a cookie-signed-in browser make changes (a
     cross-site form cannot send it). */
  NM.requestHeaders = function () {
    var headers = { Accept: "application/json", "X-Requested-With": "NotesMCP" };
    var csrf = document.querySelector('meta[name="csrf"]');
    if (csrf && csrf.content) headers["x-csrf-token"] = csrf.content;
    return headers;
  };

  NM.noteOwnWrite = function () {};  // live.js replaces it; a page without the live stream has nothing to quiet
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
  /* Pages of /queries/find-items (or ``ask``, e.g. searchItems) for ``query`` (no limit or cursor in it),
     following next_cursor. With ``keep``, rejected rows are skipped until a page's worth is kept. */
  NM.findItemsPager = function (query, pageSize, keep, ask) {
    var size = pageSize || 200, fetch = ask || NM.server.queries.findItems;
    function read(cursor, got) {
      return fetch(query + "&limit=" + size + (cursor ? "&cursor=" + encodeURIComponent(cursor) : "")).then(function (d) {
        if (d.statuses) NM.seedStatuses(d.statuses); if (d.made_by) NM.madeBy = Object.assign(NM.madeBy || {}, d.made_by);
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
      NM.toast("Your session ended. Your unsaved text is kept in this tab; sign in to save it", function () { window.location.assign(to); }, "Sign in");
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
     check"), so the choices are Keep or Revert ("Undo" stays the toast's word for your own last action). */
  NM.REVIEW = {
    mode: "Apply, let me check",
    modeNote: "Agents' changes are applied right away. Keep each one, or Revert it.",
    keep: "Keep",
    undo: "Revert",
    kept: "Kept",
    undone: "Reverted",
    /* The toast after Keep or Revert on one change: "Kept: Pay rent". */
    named: function (word, title) { return title ? word + ": " + NM.plainTitle(title) : word; },
    pending: function (n) { return n + " agent change" + (n === 1 ? " is" : "s are") + " applied and need" + (n === 1 ? "s" : "") + " your Keep or Revert."; },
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

  /* The sentences both apps say for the shared situations (tests/data/wording/errors.json; a test keeps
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
  /* The three widths shared with Android: phone below rail (600), two panes from 840, the full sidebar from
     1200. CSS repeats them as numbers, a max-width as n - 0.02px (tests/web/test_breakpoints.py). */
  NM.BREAKPOINTS = { rail: 600, panes: 840, wide: 1200 };
  function breakpoint(name) {
    var px = NM.BREAKPOINTS[name];
    if (!px) throw new Error("Unknown breakpoint: " + name);
    return px;
  }
  NM.below = function (name) { var query = "(max-width: " + (breakpoint(name) - 0.02) + "px)"; return window.matchMedia(query); };
  NM.atLeast = function (name) { var query = "(min-width: " + breakpoint(name) + "px)"; return window.matchMedia(query); };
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
    var text = created + " created, " + done + " done";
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
      '<path d="M9 2.2 15.8 9 9 15.8 2.2 9z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><path d="M9 5.6v3.8" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><circle cx="9" cy="12" r="0.9" fill="currentColor"/>',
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

  /* The glyph inside a Complete button: a control, not a warning, so overdue (said by the due text) draws the open circle. */
  NM.completeGlyph = function (s) { return NM.status(s === "overdue" ? "open" : s); };

  NM.srcName = function (name) { var p = NM.provider(name); return p && p.title ? p.title : name; };
  /* The one table of source-state words (label: Sources page, note: sidebar, why: item page, attention: banner).
     A state this table or the catalog's "states" lacks reads as itself, never as healthy. */
  var STATE_WORDS = {
    ok: { label: "Healthy", note: "", why: "", attention: "", attentionMany: "", shape: "done" },
    stale: { label: "Stale", note: "stale", why: "has not synced recently", attention: " data is old.", attentionMany: " data is old.", shape: "waiting" },
    failing: { label: "Sync failing", note: "sync failing", why: "sync is failing", attention: " stopped syncing.", attentionMany: " stopped syncing.", shape: "overdue" },
    never_synced: { label: "Not synced yet", note: "not synced yet", why: "has not synced yet", attention: " has not synced yet.", attentionMany: " have not synced yet.", shape: "waiting" },
    not_configured: { label: "Needs setup", note: "needs setup", why: "is not connected", attention: " was added but never set up.", attentionMany: " were added but never set up.", shape: "placeholder" }
  };
  NM.sourceState = function (s) {
    var state = String((s && s.state) || ""), listed = NM.catalog().states;
    var words = Object.prototype.hasOwnProperty.call(STATE_WORDS, state) && (!listed || listed.indexOf(state) !== -1) ? STATE_WORDS[state] : null;
    if (words && state === "ok" && !(s && s.is_remote)) return { label: "Local", note: "", why: "", attention: "", shape: "open", known: true };
    if (words) return { label: words.label, note: words.note, why: words.why, attention: words.attention, shape: words.shape, known: true };
    var said = state.replace(/_/g, " ").trim() || "unknown";
    return { label: said.charAt(0).toUpperCase() + said.slice(1), note: said, why: "is " + said, attention: " is " + said + ".", shape: "waiting", known: false };
  };
  /* The banner over the Sources table: one sentence per reason, naming every source it holds
     ("A and B were added but never set up."), in the order the reasons first appear. */
  NM.sourcesAttention = function (sources) {
    var groups = [], by = {};
    sources.forEach(function (s) { var w = NM.sourceState(s), one = w.attention; if (!one) return; if (!by[one]) groups.push(by[one] = { one: one, many: w.known ? STATE_WORDS[s.state].attentionMany : one.replace(/^ is /, " are "), names: [] }); by[one].names.push(NM.srcName(s.name)); });
    return groups.map(function (g) { var n = g.names; return n.length === 1 ? n[0] + g.one : n.slice(0, -1).join(", ") + " and " + n[n.length - 1] + g.many; }).join(" ");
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
    return NM.dayOfKey(NM.dayKey(when));
  };
  /* A calendar day ("YYYY-MM-DD") in words: Today, Tomorrow, Yesterday or "Fri 19 Dec". */
  NM.dayOfKey = function (key) {
    var diff = NM.daysBetween(NM.todayKey(), key);
    if (diff === 0) return "Today";
    if (diff === 1) return "Tomorrow";
    if (diff === -1) return "Yesterday";
    return DAYS[NM.weekdayOf(key)] + " " + parseInt(key.slice(8), 10) + " " + MONTHS[parseInt(key.slice(5, 7), 10) - 1];
  };
  var FIELD_LABELS = { due_at: "Due date", snoozed_until: "Snoozed until", done_at: "Completed", is_task: "Type", done: "Done", archived: "Archived", project_id: "Project", parent_id: "Parent", title: "Title", body: "Notes", tags: "Tags", assignee: "Assignee" };
  /* A machine name ("review_deal") as words ("Review deal"): record types and fields. */
  NM.humanName = function (name) { var s = String(name == null ? "" : name).replace(/_/g, " "); return s.charAt(0).toUpperCase() + s.slice(1); };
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
  /* The two-letter badge beside a change: AI for an agent, NM for the server, the provider's first
   * letters for a change a sync brought in. Your own change gets an empty slot of the same width, so
   * the text stays in line and a change that was not yours is the one that stands out. */
  NM.actorBadge = function (c) {
    var name = NM.actorName(c), agent = c.actor_kind === "agent" || (!c.actor_kind && c.is_agent);
    if (!agent && name === "You") return '<span class="who self" aria-hidden="true"></span>';
    var code = agent ? "AI" : c.actor_kind === "source" ? NM.esc(String(c.actor || "").slice(0, 2).toUpperCase()) : "NM";
    return '<span class="who' + (agent ? " agent" : "") + '" aria-hidden="true">' + code + "</span>";
  };
  NM.authorChip = function (a) {
    return a && a.is_agent ? '<span class="pill author-chip" title="Created by an AI tool">AI · ' + NM.esc(a.actor) + "</span>" : "";
  };
  /* The sidebar's own icon for a page ("agents", "sources", "notes"), so a list can show it without a second copy. */
  NM.navIcon = function (page) {
    var svg = document.querySelector('#side .nav-link[href="/' + page + '"] svg');
    return svg ? svg.outerHTML : "";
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
  /* A row's source chip; given the item's address in its own app, the chip is a link that opens it there. */
  NM.srcTag = function (name, url) {
    // Until the list is known (first visit) no chip is drawn, so rows are not redrawn when it arrives.
    // With one connected source a chip shows only on a row from elsewhere (a disconnected source's items).
    if (!NM.sourceNames || (NM.sourceNames.length < 2 && NM.sourceNames.indexOf(name) !== -1)) return "";
    var title = NM.esc(NM.srcName(name)), href = NM.safeUrl(url);
    return href ? '<a class="src-tag" href="' + NM.esc(href) + '" target="_blank" rel="noopener noreferrer" draggable="false" aria-label="Open in ' + title + '" data-tip="Open in ' + title + '">' + title + "</a>" : '<span class="src-tag" role="img" aria-label="' + title + '" data-tip="' + title + '">' + title + "</span>";
  };
  /* An item's id as people quote it: "#123", or its source's own ("repo#42", "AB#1234"). */
  NM.refTag = function (ref) {
    return ref ? '<span class="item-ref mono" translate="no">' + NM.esc(ref) + "</span>" : "";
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
  NM.VERBS = { add_item: "created", update_item: "edited", set_body: "rewrote the notes of", mark_done: "completed", mark_undone: "reopened", archive_item: "archived", snooze: "snoozed", set_due: "changed the due date of", set_project: "moved", add_tags: "tagged", remove_tags: "untagged", add_dependency: "added a dependency to", add_comment: "commented on", restore_item: "restored", unsnooze: "unsnoozed", rename_tag: "renamed a tag", merge_tag: "merged a tag", delete_tag: "deleted a tag", remove_dependency: "removed a dependency from", set_parent: "changed the parent of", pin_item: "pinned", unpin_item: "unpinned", set_priority: "changed the priority of", set_plan: "planned", set_repeat: "changed the repeat of", set_remote_repeat: "changed the repeat of", sync: "changed", sync_create: "created", sync_update: "changed", sync_complete: "completed", sync_reopen: "reopened", sync_delete: "deleted" };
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

  /* The lines a text edit took out and put in, for a person deciding whether to keep it: lines both
     versions hold and blank lines are left off, and each side is cut to ``max`` lines with a count of the rest. */
  NM.changedLines = function (before, after, max) {
    var cap = max || 3;
    var linesOf = function (text) { return String(text || "").split("\n").map(function (l) { return l.trim(); }).filter(Boolean); };
    var b = linesOf(before), a = linesOf(after);
    var side = function (lines, other) {
      var held = new Map();
      other.forEach(function (l) { held.set(l, (held.get(l) || 0) + 1); });
      var said = lines.filter(function (l) { var n = held.get(l) || 0; if (n) held.set(l, n - 1); return !n; });
      return { lines: said.slice(0, cap).map(function (l) { return NM.clip(l, 200); }), more: Math.max(0, said.length - cap) };
    };
    return { removed: side(b, a), added: side(a, b) };
  };

  /* A change's sentences as one escaped line; "" where the verb already says it ("completed", "created"). */
  var SAID_BY_VERB = { add_item: 1, mark_done: 1, mark_undone: 1, archive_item: 1, restore_item: 1 };
  NM.diffLine = function (diff, op, names) { return SAID_BY_VERB[op] ? "" : NM.diff(diff, names).map(NM.esc).join(" · "); };

  /* What a nav badge means, for a screen reader ("3 to sort"); "" when there is nothing. */
  var COUNT_WORDS = { inbox: ["to sort", "to sort"], review: ["change to review", "changes to review"], today: ["needs action", "need action"], agents: ["to approve", "to approve"] };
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
     action then runs for every one of them, newest first, each after the one before has finished. Esc closes the newest. A screen reader hears it through the live
     region the moment it is added; it cannot be detected, so nothing relies on the timer alone: the close button
     and Esc are always there and the timer pauses on focus. */
  /* An Undo that fails says why; a rejected promise from the click would otherwise vanish. */
  function runUndo(fn) {
    try { return Promise.resolve(fn()).then(null, function (err) { NM.reportError(err, null); }); }
    catch (err) { NM.reportError(err, null); return Promise.resolve(); }
  }
  NM.toast = function (msg, undo, label) {
    // The shell renders the live region empty on load: one added with its first message is often not read out.
    if (!toastStack) toastStack = document.querySelector(".toast-stack");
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
      b.addEventListener("click", function () { var all = el.nmUndos.slice().reverse(); remove(); all.reduce(function (prev, fn) { return prev.then(function () { return runUndo(fn); }); }, Promise.resolve()); });
      el.appendChild(b);
      if (el.nmLabel === "Undo") el.nmUndo = b;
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
    // Past the cap the oldest still showing leaves the normal way; toasts already leaving do not count.
    var staying = Array.prototype.filter.call(toastStack.children, function (t) { return !t.nmLeaving; });
    for (var k = 0; k < staying.length - TOAST_MAX; k++) staying[k].nmRemove();
    el.classList.add("show");
    reserveToastRoom();
    // The timer never closes a toast that holds focus, or the pointer where there is one; it looks again a second later.
    var pointer = window.matchMedia && window.matchMedia("(hover: hover)").matches;
    function due() {
      if (el.matches(":focus-within") || (pointer && el.matches(":hover"))) { timer = setTimeout(due, 1000); return; }
      remove();
    }
    function arm() { clearTimeout(timer); timer = setTimeout(due, undo ? NM.TOAST_TIMING.action : NM.TOAST_TIMING.plain); }
    el.nmArm = arm;
    function hold() { clearTimeout(timer); }
    el.onmouseenter = el.onfocusin = el.ontouchstart = hold;
    el.onmouseleave = el.onfocusout = el.ontouchend = arm;
    arm();
  };
  /* A toast for the page about to open, when an action ends by leaving this one ("Deleted: …" then the list):
     kept in this tab's sessionStorage and shown once by the next page. It carries no Undo. */
  var NEXT_TOAST = "nm-toast-next";
  NM.toastNextPage = function (msg) {
    try { sessionStorage.setItem(NEXT_TOAST, msg); } catch (_) { /* no storage: the page change says enough */ }
  };
  (function showCarriedToast() {
    var msg = null;
    try { msg = sessionStorage.getItem(NEXT_TOAST); sessionStorage.removeItem(NEXT_TOAST); } catch (_) { return; }
    if (!msg) return;
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { NM.toast(msg); });
    else NM.toast(msg);
  })();

  // Z runs the newest toast's Undo while it shows, so the keyboard needs no trip to the corner of the screen.
  document.addEventListener("keydown", function (e) {
    if (e.key !== "z" || e.metaKey || e.ctrlKey || e.altKey || NM.isTyping(e) || !toastStack || document.querySelector("dialog[open]")) return;
    var kids = toastStack.children;
    for (var i = kids.length - 1; i >= 0; i--) {
      if (!kids[i].nmLeaving && kids[i].nmUndo) { e.preventDefault(); kids[i].nmUndo.click(); return; }
    }
  });
  // On window, so it runs after every page handler: an Esc that closed something (and said so) leaves the toast's Undo.
  window.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || e.defaultPrevented || !toastStack || document.querySelector("dialog[open]")) return;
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

  /* A picture the server could not fetch (off, unreachable, not an image) becomes a link to the original. */
  document.addEventListener("error", function (e) {
    var img = e.target, link = img && img.tagName === "IMG" && img.closest ? img.closest("a.remote-image") : null;
    if (!link) return;
    link.className = "ext-image";
    link.textContent = "Image: " + (img.getAttribute("alt") || link.getAttribute("href"));
  }, true);

  /* --- sidebar counts (drawn by chrome.js) ---------------------------------------------- */
  /* The sidebar counts, asked once per page: a request on its way is shared, and a page that shows the same numbers
     (Welcome, an item, Settings) reuses the last answer even when its own data came back after it. Only a refresh
     ({ fresh: true }, the sidebar after a change) asks the server again. */
  var countsInFlight = null, lastCounts = null;
  NM.navCounts = function (opts) {
    if (countsInFlight) return countsInFlight;
    if (lastCounts && !(opts && opts.fresh)) return lastCounts;
    var asked = NM.server.nav.counts();
    countsInFlight = asked;
    asked.then(function () { countsInFlight = null; lastCounts = asked; }, function () { countsInFlight = null; });
    return asked;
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
