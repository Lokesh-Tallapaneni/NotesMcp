/* The sidebar, offline write pause, the offline banner, theme and mobile menu, motion, the status line, and the page boot. Loaded last of the shared scripts. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});

  /* --- the sidebar: counts, source states, busy projects and the pages in use ---------- */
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
  /* The busiest projects under the five views, each one click away; the one open is marked. */
  function renderProjects(list) {
    var host = document.getElementById("side-projects");
    if (!host) return;
    var here = location.pathname;
    host.innerHTML = list
      .map(function (p) {
        var href = "/projects/" + encodeURIComponent(p.id);
        return '<a class="nav-link nav-project" href="' + href + '"' + (here === href ? ' aria-current="page"' : "") +
          ' title="' + NM.esc(p.name) + '"><span class="nav-project-dot" aria-hidden="true"></span><span class="side-label">' + NM.esc(p.name) + "</span></a>";
      })
      .join("");
    host.querySelectorAll(".side-label").forEach(foldPath);
  }
  /* A path too long for its line folds its middle ("Data › … › Milestone 9"), so the project's own name stays; the
     link's title keeps the whole path. Same rule as the Android Menu. */
  function foldPath(label) {
    // A collapsed sidebar keeps the label for screen readers only (1 px wide): that one stays whole.
    if (label.clientWidth < 8) return;
    var parts = label.textContent.split(" \u203a ");
    for (var tail = parts.length - 2; tail >= 1 && label.scrollWidth > label.clientWidth; tail--) {
      label.textContent = [parts[0], "\u2026"].concat(parts.slice(parts.length - tail)).join(" \u203a ");
    }
  }
  /* Review, Agents and Records join the sidebar once they hold something; the open page always shows. */
  function showPagesInUse(inUse) {
    document.querySelectorAll("[data-in-use]").forEach(function (link) {
      link.hidden = inUse.indexOf(link.getAttribute("data-in-use")) < 0 && link.getAttribute("aria-current") !== "page";
    });
  }
  NM.refreshNav = function () {
    return NM.navCounts({ fresh: true })
      .then(function (d) {
        setCount("inbox", d.inbox);
        setCount("review", d.review);
        setCount("today", d.today);
        setCount("agents", d.agents);
        var dot = document.getElementById("src-dot");
        if (dot) dot.hidden = !d.sources_attention;
        // A provider that was never connected holds nothing; Sources is where it is set up.
        var connected = d.sources.filter(function (s) { return s.state !== "not_configured"; });
        NM.sourceNames = connected.map(function (s) { return s.name; });
        renderSources(connected);
        renderProjects(d.projects || []);
        showPagesInUse(d.pages_in_use || []);
      })
      .catch(function () {
        var s = document.getElementById("side-sources");
        if (s && !s.children.length) s.innerHTML = '<p class="meta s-594705a">Could not load sources.</p>';
      });
  };

  /* The page's one hidden status line. Lists, panes and the calendar are not live regions (a screen reader would
     read every row again on each render), so a page says what changed here: a count, a month, the read chips.
     Waits 400 ms so typing or a burst of renders says only the last, and never repeats itself. A ``fallback``
     line (the count line below) gives way to a fuller one the page sent in the same burst. */
  var lastStatus = "", statusTimer, statusLine = "", statusFull = false;
  NM.announce = function (text, fallback) {
    var line = String(text || "").replace(/\s+/g, " ").trim();
    if (fallback && statusFull) return;
    statusLine = line;
    statusFull = !fallback;
    clearTimeout(statusTimer);
    statusTimer = setTimeout(function () {
      var el = document.getElementById("sr-status");
      statusFull = false;
      if (!el || !statusLine || statusLine === lastStatus) return;
      lastStatus = statusLine;
      el.textContent = statusLine;
    }, 400);
  };
  /* Every page writes its count line (#sub) after a load, so that line is what the status says by default. */
  function announceCountLine() {
    var sub = document.getElementById("sub");
    if (!sub || typeof MutationObserver === "undefined") return;
    new MutationObserver(function () {
      if (sub.textContent.trim() !== "Loading…") NM.announce(sub.textContent, true);
    }).observe(sub, { childList: true, characterData: true, subtree: true });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", announceCountLine);
  else announceCountLine();

  /* Shortcut labels for this platform, and any "open the palette" link. */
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

  /* --- update chip: a verified download waits; installing closes NotesMCP and starts the new one */
  function wireUpdate() {
    var chip = document.getElementById("update-chip");
    if (!chip) return;
    var button = chip.querySelector("[data-update-install]");
    var text = chip.querySelector("[data-update-text]");
    button.addEventListener("click", function () {
      var version = chip.getAttribute("data-update-version");
      button.disabled = true;
      button.textContent = "Installing";
      NM.server.settings.installUpdate().then(function () {
        text.textContent = "Installing " + version;
        chip.title = "NotesMCP closes, installs " + version + " and opens again.";
        button.hidden = true;
        return new Promise(function (ok) { setTimeout(ok, 3000); });
      }).then(function () { return NM.waitForServer(240); }).then(function () {
        location.reload();
      }).catch(function (err) {
        button.disabled = false;
        button.hidden = false;
        button.textContent = "Install";
        text.textContent = "Update " + version + " ready";
        NM.toast(err.message);
      });
    });
  }

  /* --- offline banner: say what happened, what still works, and offer a retry ------------- */
  function wireOffline() {
    var bar = document.getElementById("offline");
    if (!bar) return;
    var loaded = NM.clockIn(new Date());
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
  // The theme is kept in this browser; with none saved it follows the computer, as the page head does on load.
  NM.themeChoice = function () {
    var saved = null;
    try { saved = localStorage.getItem("nm-theme"); } catch (e) {}
    return saved === "light" || saved === "dark" ? saved : "system";
  };
  NM.setTheme = function (choice) {
    try {
      if (choice === "system") localStorage.removeItem("nm-theme");
      else localStorage.setItem("nm-theme", choice);
    } catch (e) {}
    var theme = choice === "system" ? (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light") : choice;
    document.documentElement.setAttribute("data-theme", theme);
  };
  function wireChrome() {
    var side = document.getElementById("side");
    var scrim = document.getElementById("scrim");
    var menu = document.getElementById("tab-menu");
    var narrow = NM.below("rail");
    // A closed off-canvas menu is not reachable: it would otherwise add many invisible Tab stops.
    // An open phone menu is a modal sheet: everything else on the page is out of reach until it closes.
    function syncInert() {
      if (!side) return;
      var open = narrow.matches && side.classList.contains("open");
      side.inert = narrow.matches && !open;
      // The sheet's siblings at every level up to body, so nothing that holds the sheet turns inert itself. The
      // scrim stays live: it covers the rest of the screen, so a tap anywhere outside the sheet closes it.
      for (var keep = side; keep && keep !== document.body; keep = keep.parentElement) {
        Array.prototype.forEach.call(keep.parentElement.children, function (el) {
          if (el !== keep && el !== scrim && el.tagName !== "SCRIPT") el.inert = open;
        });
      }
      if (open) { side.setAttribute("role", "dialog"); side.setAttribute("aria-modal", "true"); side.setAttribute("aria-label", "Menu"); }
      else { side.removeAttribute("role"); side.removeAttribute("aria-modal"); side.removeAttribute("aria-label"); }
    }
    function toggle(open) {
      var wasOpen = side.classList.contains("open");
      side.classList.toggle("open", open);
      scrim.classList.toggle("open", open);
      menu.setAttribute("aria-expanded", open ? "true" : "false");
      syncInert();
      if (open) {
        // The phone Menu lists every page at once: More is a desktop fold, not another tap here.
        var more = side.querySelector(".nav-more");
        if (more) more.open = true;
        var first = side.querySelector("a, button");
        if (first) first.focus();
      } else if (wasOpen && (!document.activeElement || document.activeElement === document.body || side.contains(document.activeElement))) {
        // Closing gives focus back to Menu, also after a tap on the scrim, which leaves it on the page body.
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
        if (e.key === "Escape" && side.classList.contains("open")) { e.preventDefault(); toggle(false); }
      });
    }
    document.addEventListener("click", function (e) {
      if (!e.target.closest("[data-auto-key-hide]")) return;
      try { localStorage.setItem("nm-auto-key-hidden-until", String(Date.now() + 7 * 86400000)); } catch (x) {}
      document.documentElement.setAttribute("data-auto-key-hidden", "");
      var main = document.getElementById("main");
      if (main) main.focus();
    });
    var dark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)");
    if (dark && dark.addEventListener) dark.addEventListener("change", function () { if (NM.themeChoice() === "system") NM.setTheme("system"); });
    wireRailTips(side);
    NM.wirePalette();
  }
  /* On the rail (600 to 1199 px) a link's hidden label shows as a tip beside it, on hover or keyboard focus. */
  function wireRailTips(side) {
    if (!side) return;
    var rail = NM.atLeast("rail"), wide = NM.atLeast("wide");
    var tip = document.createElement("div");
    tip.id = "rail-tip"; tip.className = "rail-tip"; tip.setAttribute("aria-hidden", "true"); tip.hidden = true;
    document.body.appendChild(tip);
    function hide() { tip.hidden = true; }
    function show(e) {
      var control = e.target.closest ? e.target.closest("a, button, summary") : null;
      var label = control && side.contains(control) ? control.querySelector(".side-label") : null;
      if (!label || !rail.matches || wide.matches) { hide(); return; }
      var box = control.getBoundingClientRect();
      tip.textContent = label.textContent;
      tip.style.top = box.top + box.height / 2 + "px";
      tip.style.left = side.getBoundingClientRect().right + 6 + "px";
      tip.hidden = false;
    }
    side.addEventListener("pointerover", show);
    side.addEventListener("focusin", show);
    side.addEventListener("pointerleave", hide);
    side.addEventListener("focusout", hide);
    side.addEventListener("scroll", hide, { passive: true });
  }

  /* --- motion (claudedocs/motion-audit.md): NM.reduceMotion and NM.swapIn live in ds.js ---------- */

  /* A tab strip or segmented control gets one persistent element that slides to the chosen button:
     an underline for ".tabs", a thumb for ".seg" and for a vertical strip (aria-orientation, Settings on
     a wide screen), which slides up and down. The strip may be rebuilt with innerHTML (Tasks does),
     so the last geometry is kept on the host and a new element starts from it. Only transform moves: a
     thumb that changes width takes the new width at once and eases in from scaleX(old / new). It slides
     only when the chosen button changes, never when a count inside the strip changes its width. */
  NM.ink = (function () {
    function geometry(on, thumb) {
      return thumb
        ? { x: on.offsetLeft, y: on.offsetTop, w: on.offsetWidth, h: on.offsetHeight }
        : { x: on.offsetLeft + 8, y: on.offsetTop + on.offsetHeight - 1, w: Math.max(on.offsetWidth - 16, 1), h: 2 };
    }
    function apply(el, thumb, g, scale) {
      el.style.transform = "translate(" + g.x + "px," + g.y + "px) scaleX(" + (thumb ? scale || 1 : g.w) + ")";
      el.style.width = thumb ? g.w + "px" : "";
      el.style.height = thumb ? g.h + "px" : "";
    }
    function place(host, instant) {
      var seg = host.classList.contains("seg");
      var upright = !seg && host.getAttribute("aria-orientation") === "vertical";
      var thumb = seg || upright;
      var cls = seg ? "seg-thumb" : "tab-ink";
      var on = host.querySelector(seg ? '[aria-pressed="true"]' : '[aria-selected="true"]');
      var el = host.querySelector(":scope > ." + cls);
      if (!on || !on.offsetWidth) { if (el) el.remove(); host.classList.remove("has-ink"); host.__ink = null; return; }
      var target = geometry(on, thumb), prev = host.__ink;
      if (prev && prev.thumb !== thumb) prev = null;
      target.thumb = thumb;
      if (!el) {
        el = document.createElement("span");
        el.className = cls;
        el.setAttribute("aria-hidden", "true");
        host.insertBefore(el, host.firstChild);
        el.style.transition = "none";
        apply(el, thumb, prev || target);
        host.classList.add("has-ink");
        void el.offsetWidth;
      }
      if (!seg) el.classList.toggle("tab-ink-v", upright);
      var at = Array.prototype.indexOf.call(host.querySelectorAll(seg ? "button" : '[role="tab"]'), on);
      var animate = !instant && prev && host.__inkAt !== at && !NM.reduceMotion();
      host.__inkAt = at;
      if (animate && thumb && prev.w !== target.w) {
        el.style.transition = "none";
        apply(el, thumb, { x: prev.x, y: prev.y, w: target.w, h: target.h }, prev.w / target.w);
        void el.offsetWidth;
      }
      el.style.transition = animate ? "" : "none";
      apply(el, thumb, target);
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
      }).observe(document.body, { subtree: true, attributes: true, attributeFilter: ["aria-selected", "aria-pressed", "aria-orientation"] });
      var settle;
      window.addEventListener("resize", function () { clearTimeout(settle); settle = setTimeout(function () { sync(document, true); }, 100); });
      if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { sync(document, true); });
    });
    return { sync: sync };
  })();

  /* Every tab strip follows the ARIA tabs pattern: only the chosen tab is a Tab stop, and the arrow keys
     (Left or Up, Right or Down), Home and End choose another tab. A page that rebuilds its strip on the
     click gets focus back on the same tab of the new strip, found by the strip's label. */
  (function () {
    function rove(list) {
      var tabs = list.querySelectorAll('[role="tab"]');
      var on = list.querySelector('[role="tab"][aria-selected="true"]') || tabs[0];
      tabs.forEach(function (t) { t.tabIndex = t === on ? 0 : -1; });
      return on;
    }
    document.addEventListener("focusin", function (e) {
      var list = e.target && e.target.closest && e.target.closest('[role="tablist"]');
      if (!list || !e.target.matches('[role="tab"]') || (e.relatedTarget && list.contains(e.relatedTarget))) return;
      var on = rove(list);
      if (on && on !== e.target) on.focus();
    });
    document.addEventListener("keydown", function (e) {
      var list = e.target && e.target.closest && e.target.closest('[role="tablist"]');
      if (!list || !e.target.matches('[role="tab"]') || e.altKey || e.ctrlKey || e.metaKey) return;
      var step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
      if (!step && e.key !== "Home" && e.key !== "End") return;
      var tabs = Array.prototype.slice.call(list.querySelectorAll('[role="tab"]'));
      var next = e.key === "Home" ? 0 : e.key === "End" ? tabs.length - 1 : (tabs.indexOf(e.target) + step + tabs.length) % tabs.length;
      var label = list.getAttribute("aria-label");
      e.preventDefault();
      tabs[next].focus();
      tabs[next].click();
      if (!list.isConnected && label) {
        list = document.querySelector('[role="tablist"][aria-label="' + label + '"]');
        if (!list) return;
      }
      var target = list.querySelectorAll('[role="tab"]')[next];
      rove(list);
      if (target) target.focus();
    });
  })();

  /* Asks before something that is hard to take back: {title, body, ok, cancel}. Answers true for the ok
     button and false for Cancel or Escape. It opens over another dialog, which stays as it was. */
  var confirms = 0;
  NM.confirm = function (ask) {
    return new Promise(function (resolve) {
      var dlg = document.createElement("dialog"), yes = false, titleId = "confirm-title-" + ++confirms;
      dlg.id = "confirm-dialog";
      dlg.className = "panel dialog-box";
      dlg.setAttribute("aria-labelledby", titleId);
      dlg.style.setProperty("--dialog-w", "440px");
      dlg.innerHTML = '<h2 class="h2 u-dialog-title" id="' + titleId + '">' + NM.esc(ask.title) + "</h2>" + (ask.body ? '<p class="meta u-my-8-12">' + NM.esc(ask.body) + "</p>" : "") +
        '<div class="dialog-actions"><button type="button" class="btn" id="confirm-cancel">' + NM.esc(ask.cancel || "Cancel") + '</button><button type="button" class="btn ' + (ask.safe ? "primary" : "danger") + '" id="confirm-ok">' + NM.esc(ask.ok) + "</button></div>";
      dlg.addEventListener("click", function (e) {
        if (e.target.id === "confirm-ok") yes = true;
        if (yes || e.target.id === "confirm-cancel") dlg.close();
      });
      dlg.addEventListener("close", function () { dlg.remove(); resolve(yes); });
      document.body.appendChild(dlg);
      dlg.showModal();
      dlg.querySelector("#confirm-cancel").focus();
    });
  };

  /* The session ended under a dialog holding typed values: a toast is out of reach behind it, and leaving
     would drop them, so signing in happens in a tab of its own. */
  var askingSignIn = false;
  NM.signInBeside = function (to) {
    if (askingSignIn) return;
    askingSignIn = true;
    NM.confirm({ title: "Your session ended", body: "Sign in from a new tab, then come back here and save. What you typed stays in this one.", ok: "Sign in in a new tab", cancel: "Not now", safe: true }).then(function (yes) {
      askingSignIn = false;
      if (yes) window.open(to, "_blank", "noopener");
    });
  };

  /* A form in a dialog that holds typed values asks before Escape or a phone's back gesture closes it.
     Answers the function its Cancel button calls; left() runs once the dialog may close. */
  NM.askBeforeLeaving = function (dlg, dirty, left) {
    var leave = function () {
      var done = function () { if (left) left(); dlg.close(); };
      if (!dirty()) { done(); return; }
      NM.confirm({ title: "Discard your changes?", body: "What you changed here has not been saved.", ok: "Discard", cancel: "Keep editing" }).then(function (yes) { if (yes) done(); });
    };
    dlg.addEventListener("keydown", function (e) {
      if (e.key !== "Escape" || e.defaultPrevented || !dirty()) return;
      e.preventDefault();
      e.stopPropagation();
      leave();
    });
    // On window, so it runs before the shared exit that would close the dialog.
    window.addEventListener("cancel", function (e) {
      if (e.target !== dlg || !dirty()) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      leave();
    }, true);
    return leave;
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

  /* --- phone bar: up to four tabs, chosen by holding the bar or in Settings › Appearance ---- */
  var MAX_TABS = 4, HOLD_MS = 500;
  function barTabs() { return Array.prototype.slice.call(document.querySelectorAll(".tabbar [data-tab-key]")); }
  function chosenTabs() { return barTabs().filter(function (a) { return !a.hidden; }).map(function (a) { return a.getAttribute("data-tab-key"); }); }
  function showTabs(tabs) {
    barTabs().forEach(function (a) { a.hidden = tabs.indexOf(a.getAttribute("data-tab-key")) < 0; });
    // Review's badge rides on Menu only while Review is not a tab of its own.
    document.querySelectorAll("#tab-menu [data-count='review'], #tab-menu [data-count-label='review']").forEach(function (el) { el.hidden = tabs.indexOf("review") >= 0; });
    var here = document.querySelector('.tabbar a[aria-current="page"]'), menu = document.getElementById("tab-menu");
    if (here && menu) { if (here.hidden) menu.setAttribute("aria-current", "true"); else menu.removeAttribute("aria-current"); }
  }
  function paintTabPicker(host, note) {
    var on = chosenTabs();
    // The box you pressed keeps the focus when the boxes are drawn again.
    var at = host.contains(document.activeElement) ? document.activeElement.value : null;
    var full = on.length + " of " + MAX_TABS + " chosen" + (on.length >= MAX_TABS ? ". Clear one to pick another." : ". Menu holds the rest.");
    host.innerHTML = '<fieldset class="tab-pick"><legend class="meta">Pick up to four. Menu holds the rest.</legend><div class="tab-pick-bar" aria-hidden="true">' + barTabs().filter(function (a) { return on.indexOf(a.getAttribute("data-tab-key")) >= 0; }).map(function (a) { return "<span>" + NM.esc(a.querySelector("span").textContent) + "</span>"; }).join("") + "<span>Menu</span></div>" + barTabs().map(function (a) {
      var key = a.getAttribute("data-tab-key"), checked = on.indexOf(key) >= 0;
      var locked = checked ? on.length === 1 : on.length >= MAX_TABS;
      return '<label class="ac-pick"><input type="checkbox" value="' + key + '"' + (checked ? " checked" : "") + (locked ? " disabled" : "") + "> " + NM.esc(a.querySelector("span").textContent) + "</label>";
    }).join("") + '</fieldset><p class="meta" role="status" data-tabs-note>' + NM.esc(note || full) + "</p>";
    var box = at && host.querySelector('input[value="' + CSS.escape(at) + '"]');
    if (box) box.focus();
  }
  /* Saves go out one at a time; a failure shows the tabs the server last took, and only the newest
     change repaints, so the bar always ends up showing what is stored. */
  var tabSaves = Promise.resolve(), savedTabs = null, tabSeq = 0;
  function wireTabPicker(host) {
    paintTabPicker(host);
    host.addEventListener("change", function (e) {
      if (!e.target.matches("input[type=checkbox]")) return;
      if (savedTabs === null) savedTabs = chosenTabs();
      var next = Array.prototype.map.call(host.querySelectorAll("input:checked"), function (i) { return i.value; });
      var mine = ++tabSeq;
      showTabs(next);
      paintTabPicker(host, "Saved for every device you sign in from.");
      tabSaves = tabSaves.then(function () { return NM.server.settings.setPhoneTabs(next); }).then(function () {
        savedTabs = next;
        if (mine === tabSeq) showTabs(next);
      }, function (err) {
        if (mine !== tabSeq) return;
        showTabs(savedTabs);
        paintTabPicker(host, "Not saved: " + err.message);
      });
    });
  }
  function wireTabHold() {
    var bar = document.querySelector(".tabbar"), dlg = document.getElementById("tabs-dialog");
    if (!bar || !dlg || typeof dlg.showModal !== "function") return;
    var timer = 0, held = false, start = null;
    function open() { if (dlg.open) return; held = true; paintTabPicker(dlg.querySelector("[data-tab-picker]")); dlg.showModal(); }
    function cancel() { clearTimeout(timer); timer = 0; }
    bar.addEventListener("pointerdown", function (e) { held = false; start = [e.clientX, e.clientY]; cancel(); timer = setTimeout(open, HOLD_MS); });
    bar.addEventListener("pointermove", function (e) { if (timer && Math.hypot(e.clientX - start[0], e.clientY - start[1]) > 10) cancel(); });
    ["pointerup", "pointercancel", "pointerleave"].forEach(function (t) { bar.addEventListener(t, cancel); });
    // A touch hold also raises the browser's own menu; the bar's choice replaces it.
    bar.addEventListener("contextmenu", function (e) { e.preventDefault(); cancel(); open(); });
    bar.addEventListener("click", function (e) { if (held) { e.preventDefault(); e.stopPropagation(); held = false; } }, true);
    wireTabPicker(dlg.querySelector("[data-tab-picker]"));
    dlg.addEventListener("click", function (e) { if (e.target === dlg || e.target.closest("[data-close-tabs]")) dlg.close(); });
  }
  NM.wireTabPicker = wireTabPicker;

  document.addEventListener("DOMContentLoaded", function () {
    wireChrome();
    wireTabHold();
    wireOffline();
    wireUpdate();
    NM.wireChanges();
    NM.wireWhatsNew();
    NM.labelShortcuts();
    var account = document.getElementById("account");
    if (account && /(?:^|; )nm_signed_in=1/.test(document.cookie)) account.hidden = false;
    NM.wireKeymap();
    NM.wireHoverCard();
    NM.wireNewItem();
    NM.refreshNav();
    NM.live(NM.refreshNav, 60000, true);
  });
})();
