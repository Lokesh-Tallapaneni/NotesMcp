/* "What's new" notice and live change counting. Loaded after ds.js. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});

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
    NM.server.nav.about().then(function (about) {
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
  /* The server pushes one event per recorded change (the events stream). A page that lists things registers its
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
  /* Events that are not item changes (a managed agent's state, a chat change, a turn's progress, the agents' CPU and
     memory): a page asks for a type with
     NM.onLive(type, fn) and gets each event's data. The stream relays them to the other tabs like item changes. */
  var LIVE_TYPES = ["agent_session", "agent_chat", "agent_progress", "agent_usage", "agent_run", "record_changed"], liveHandlers = {};
  NM.onLive = function (type, fn) { (liveHandlers[type] = liveHandlers[type] || []).push(fn); };
  function heard(type, info) { (liveHandlers[type] || []).forEach(function (fn) { fn(info); }); }
  /* One live connection serves every tab. A browser allows only 6 open connections per server on HTTP/1.1, so a
     stream per tab left the 7th tab hanging. The tab holding the "nm-live-leader" lock owns the single
     EventSource and relays what it hears to the other tabs over a BroadcastChannel; when that tab closes, the
     lock passes to the next tab, which catches up quietly. A browser without these two APIs keeps a stream per tab. */
  /* Events were missed and cannot be replayed (the server sends one "resync" change): pages that are not lists, such as
     the agent chats, read what they show again without the "new changes" note. */
  function resynced(info) {
    if (info && info.op === "resync") NM.live.background.forEach(function (fn) { fn(); });
  }
  function wireChanges() {
    var el = document.getElementById("live-note");
    if (el) el.querySelector("[data-live-show]").addEventListener("click", NM.showChanges);
    if (typeof EventSource === "undefined") return;
    function catchUp() { NM.live.refreshAll(); }
    var source = null, release = null, channel = null, gone = false;
    function stream(announce) {
      var s = new EventSource(NM.server.urls.events()), dropped = false, caughtUp = false, skipThrough = 0;
      source = s;
      // After a reconnect the server replays what was missed (Last-Event-ID); a page that has just refetched skips those.
      s.addEventListener("connected", function (e) {
        var seq = 0;
        try { seq = Number(JSON.parse(e.data).seq) || 0; } catch (_) { /* an older server sends {} */ }
        if (caughtUp) skipThrough = seq;
        caughtUp = false;
      });
      s.addEventListener("item_changed", function (e) {
        var info = null;
        try { info = JSON.parse(e.data); } catch (_) { /* a plain event is one change */ }
        if (info && info.seq && info.seq <= skipThrough) return;
        NM.onServerChange(undefined, info);
        resynced(info);
        announce("item_changed|" + (info ? JSON.stringify(info) : ""));
      });
      LIVE_TYPES.forEach(function (type) {
        s.addEventListener(type, function (e) {
          var info = null;
          try { info = JSON.parse(e.data); } catch (_) { return; }
          heard(type, info);
          announce("live|" + type + "|" + e.data);
        });
      });
      s.onerror = function () { dropped = true; NM.live.streaming = false; };
      // Coming back after a gap: anything could have changed, so catch up quietly.
      s.onopen = function () { NM.live.streaming = true; if (dropped) { dropped = false; caughtUp = true; catchUp(); announce("catch_up"); } };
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
          resynced(info);
        }
        else if (String(e.data).indexOf("live|") === 0) {
          var rest = String(e.data).slice(5), bar = rest.indexOf("|");
          try { heard(rest.slice(0, bar), JSON.parse(rest.slice(bar + 1))); } catch (_) { /* not ours */ }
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
  NM.wireChanges = wireChanges;
  NM.wireWhatsNew = wireWhatsNew;
})();
