/* NotesMCP v3 shared client: API helper, status shapes, toast with undo, sidebar counts, new-item
   dialog, theme and mobile menu. Pages fetch their own data from /api/* and re-render in place. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});

  NM.esc = function (s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  };

  NM.api = function (path, opts) {
    opts = opts || {};
    var init = { method: opts.method || "GET", headers: { Accept: "application/json" } };
    var csrf = document.querySelector('meta[name="csrf"]');
    if (csrf && csrf.content) init.headers["x-csrf-token"] = csrf.content;
    if (opts.body !== undefined) {
      init.method = opts.method || "POST";
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.body);
    }
    return fetch(path, init).then(function (r) {
      return r.text().then(function (t) {
        var data = t ? JSON.parse(t) : null;
        if (!r.ok) {
          var e = new Error((data && (data.message || data.detail)) || "HTTP " + r.status);
          e.status = r.status;
          e.code = data && data.code;
          throw e;
        }
        return data;
      });
    });
  };

  var SHAPES = {
    open: '<circle cx="9" cy="9" r="6.5" fill="none" stroke="currentColor" stroke-width="1.6"/>',
    waiting:
      '<circle cx="9" cy="9" r="6.5" fill="none" stroke="currentColor" stroke-width="1.6"/><circle cx="9" cy="9" r="2.2" fill="currentColor"/>',
    overdue:
      '<path d="M9 1.5 16.5 9 9 16.5 1.5 9z" fill="currentColor"/><path d="M9 5v5" stroke="#fff" stroke-width="1.8" stroke-linecap="round"/><circle cx="9" cy="12.4" r="1" fill="#fff"/>',
    done:
      '<circle cx="9" cy="9" r="8" fill="currentColor"/><path d="m5.4 9.2 2.4 2.4 4.8-5" fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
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

  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  NM.day = function (iso) {
    if (!iso) return "";
    var d = new Date(iso);
    var today = new Date();
    today.setHours(0, 0, 0, 0);
    var that = new Date(d);
    that.setHours(0, 0, 0, 0);
    var diff = Math.round((that - today) / 86400000);
    if (diff === 0) return "Today";
    if (diff === 1) return "Tomorrow";
    if (diff === -1) return "Yesterday";
    if (diff > 1 && diff < 7) return DAYS[d.getDay()];
    return DAYS[d.getDay()] + " " + d.getDate() + " " + MONTHS[d.getMonth()];
  };
  NM.ago = function (iso) {
    if (!iso) return "";
    var s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 60) return "just now";
    if (s < 3600) return Math.floor(s / 60) + " min ago";
    if (s < 86400) return Math.floor(s / 3600) + " h ago";
    return Math.floor(s / 86400) + " d ago";
  };
  NM.srcCode = function (name) {
    return { azure: "AZ", github: "GH", todoist: "TD", notion: "NT", local: "MD" }[name] || String(name || "").slice(0, 2).toUpperCase();
  };
  NM.srcTag = function (name, ref) {
    var short = ref && String(ref).length <= 12 ? " " + NM.esc(ref) : "";
    return '<span class="src-tag" title="' + NM.esc(name) + '">' + NM.srcCode(name) + "</span>" + (short ? '<span class="mono muted">' + short + "</span>" : "");
  };

  /* Toast with undo (6-8 s, as the design asks). */
  var toastEl, toastTimer;
  NM.toast = function (msg, undo) {
    if (!toastEl) {
      toastEl = document.createElement("div");
      toastEl.className = "toast";
      toastEl.setAttribute("role", "status");
      toastEl.setAttribute("aria-live", "polite");
      document.body.appendChild(toastEl);
    }
    toastEl.innerHTML = "<span></span>";
    toastEl.firstChild.textContent = msg;
    if (undo) {
      var b = document.createElement("button");
      b.className = "btn";
      b.textContent = "Undo";
      b.addEventListener("click", function () {
        toastEl.classList.remove("show");
        undo();
      });
      toastEl.appendChild(b);
    }
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      toastEl.classList.remove("show");
    }, undo ? 7000 : 3500);
  };

  /* Debounced live refresh: on tab focus and on a timer, never faster than every 20 s. */
  NM.live = function (fn, everyMs) {
    var last = 0;
    function tick(force) {
      if (document.hidden && !force) return;
      if (!force && Date.now() - last < 20000) return;
      last = Date.now();
      fn();
    }
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) tick(false);
    });
    setInterval(function () {
      tick(false);
    }, everyMs || 45000);
    last = Date.now();
    return function () {
      tick(true);
    };
  };

  /* --- sidebar: counts and source states ------------------------------------------------- */
  function setCount(key, n) {
    var el = document.querySelector('[data-count="' + key + '"]');
    if (el) el.textContent = n > 0 ? n : "";
  }
  var SRC_NAMES = { azure: "Azure DevOps", github: "GitHub", todoist: "Todoist", notion: "Notion", local: "Local notes" };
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
          "<span>" + NM.esc(SRC_NAMES[s.name] || s.name) + '</span><span class="src-note">' + NM.esc(note) + "</span></a>"
        );
      })
      .join("");
  }
  NM.refreshNav = function () {
    return NM.api("/api/nav-counts")
      .then(function (d) {
        setCount("inbox", d.inbox);
        setCount("tasks", d.tasks);
        setCount("notes", d.notes);
        setCount("today", d.today);
        var dot = document.getElementById("src-dot");
        if (dot) dot.hidden = !d.sources_attention;
        renderSources(d.sources);
      })
      .catch(function () {});
  };

  /* --- new item dialog -------------------------------------------------------------------- */
  function wireNewItem() {
    var dlg = document.getElementById("new-item");
    if (!dlg || typeof dlg.showModal !== "function") return;
    var form = dlg.querySelector("form");
    var err = dlg.querySelector("[data-err]");
    function open() {
      err.textContent = "";
      form.reset();
      dlg.showModal();
      form.elements.title.focus();
    }
    document.querySelectorAll("[data-new-item]").forEach(function (b) {
      b.addEventListener("click", open);
    });
    dlg.querySelector("[data-cancel]").addEventListener("click", function () {
      dlg.close();
    });
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var title = form.elements.title.value.trim();
      if (!title) {
        err.textContent = "Give it a title.";
        return;
      }
      NM.api("/api/items", { body: { title: title, body: form.elements.body.value, is_task: form.elements.kind.value === "task" } })
        .then(function (item) {
          dlg.close();
          NM.toast('Created "' + item.title + '"', function () {
            NM.api("/api/items/" + item.id + "/archive", { method: "POST", body: {} }).then(NM.refreshNav);
          });
          NM.refreshNav();
          document.dispatchEvent(new CustomEvent("nm:changed"));
        })
        .catch(function (e2) {
          err.textContent = e2.message;
        });
    });
    document.addEventListener("keydown", function (e) {
      var t = e.target;
      var typing = t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
      if (!typing && !e.metaKey && !e.ctrlKey && !e.altKey && e.key === "c") {
        e.preventDefault();
        open();
      }
    });
  }

  /* --- command palette (⌘K / Ctrl+K and the sidebar button) ----------------------------- */
  function wirePalette() {
    var dlg = document.getElementById("palette");
    if (!dlg || typeof dlg.showModal !== "function") return;
    var input = document.getElementById("palette-input");
    var list = document.getElementById("palette-list");
    var items = [], active = 0, timer = null, seq = 0;
    function paint() {
      list.innerHTML = items.length
        ? items.map(function (it, i) {
            return '<li role="option" data-i="' + i + '" aria-selected="' + (i === active) + '" style="padding:8px 10px;border-radius:6px;cursor:pointer;display:flex;gap:10px;' + (i === active ? "background:var(--selected)" : "") + '"><span class="meta" style="width:56px">' + NM.esc(it.kind) + '</span><span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + NM.esc(it.label) + '</span><span class="meta">' + NM.esc(it.sub || "") + "</span></li>";
          }).join("")
        : '<li class="empty">No matches.</li>';
    }
    function query() {
      var mine = ++seq;
      NM.api("/api/cmdk?q=" + encodeURIComponent(input.value)).then(function (d) {
        if (mine !== seq) return;
        items = d.items; active = 0; paint();
      }).catch(function () { items = []; paint(); });
    }
    function open() { input.value = ""; dlg.showModal(); query(); input.focus(); }
    function go(i) { if (items[i]) location.href = items[i].href; }
    var btn = document.getElementById("search-jump");
    if (btn) btn.addEventListener("click", function (e) { e.preventDefault(); open(); });
    document.addEventListener("keydown", function (e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); if (dlg.open) dlg.close(); else open(); }
    });
    input.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(query, 120); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { e.preventDefault(); active = Math.min(items.length - 1, active + 1); paint(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); active = Math.max(0, active - 1); paint(); }
      else if (e.key === "Enter") { e.preventDefault(); go(active); }
    });
    list.addEventListener("click", function (e) { var li = e.target.closest("[data-i]"); if (li) go(parseInt(li.getAttribute("data-i"), 10)); });
    dlg.addEventListener("click", function (e) { if (e.target === dlg) dlg.close(); });
  }

  /* --- theme + mobile menu ---------------------------------------------------------------- */
  function wireChrome() {
    var side = document.getElementById("side");
    var scrim = document.getElementById("scrim");
    var menu = document.getElementById("menu-btn");
    function toggle(open) {
      side.classList.toggle("open", open);
      scrim.classList.toggle("open", open);
      menu.setAttribute("aria-expanded", open ? "true" : "false");
    }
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

  document.addEventListener("DOMContentLoaded", function () {
    wireChrome();
    wireNewItem();
    NM.refreshNav();
    NM.live(NM.refreshNav, 60000);
  });
})();
