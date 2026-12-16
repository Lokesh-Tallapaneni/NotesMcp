/* Agents page › Chats: the chat list and one open chat with the agents (direct, pair and group chats).
   Two columns from 840 px (NM.atLeast("panes")); below that the list and the chat are separate views with a back arrow.
   The wording helpers are on NM.agentChats so the node harness can check them. */
(function () {
  "use strict";
  var NM = window.NM;
  var STATUS = {
    waiting_for_approval: "Waiting for your approval", not_sent: "Not sent", queued: "Queued", waiting: "Waiting",
    sent: "Sent", read: "Read", answered: "Answered", stopped: "Stopped by you", failed: "Failed"
  };
  // Several recipients: one phrase per status, in this order, naming who ("Read by Planner · queued for Builder").
  var PHRASE = [
    ["failed", "failed for"], ["stopped", "stopped for"], ["waiting_for_approval", "waiting for approval to"], ["not_sent", "not sent to"],
    ["waiting", "waiting for"], ["queued", "queued for"], ["sent", "sent to"], ["read", "read by"], ["answered", "answered by"]
  ];
  var MARK = { sent: "✓", read: "✓✓", answered: "✓✓", queued: "◷", waiting: "◷", failed: "!", stopped: "■", not_sent: "✕", waiting_for_approval: "◷" };
  // Why a message waits when the chat is not in Approve each (the server holds it past MAX_HOPS).
  var HOP_LIMIT = "These agents keep answering each other";
  // Messages between agents, in the same words as the New chat dialog and Android.
  var MODE_WORDS = {
    approve: ["Approve each", "You see each message one agent sends another before it is sent."],
    auto: ["Auto", "Agents' messages to each other go straight through; after 20 in a row the chat pauses."]
  };
  var AT_BOTTOM = 48;
  var STEP_MARK = { done: "✓", running: "⟳", failed: "✕" };
  var STEP_WORD = { done: "done", running: "running", failed: "failed" };
  // Whether the last visit had chats, so the panel takes its place before the list loads.
  var SEEN_KEY = "nm.agentChats.any";
  function remember(any) { try { localStorage.setItem(SEEN_KEY, any ? "1" : "0"); } catch (e) { /* private mode: the panel appears on load */ } }
  function seenBefore() { try { return localStorage.getItem(SEEN_KEY) === "1"; } catch (e) { return false; } }

  /* Whether ``body`` holds ``tag`` ("@Name") as a whole agent tag, read as the server's parse_mentions
     reads one: any case, at the start or after a space or bracket, and no letter, digit or _ after it. */
  function hasTag(body, tag) {
    var text = String(body == null ? "" : body).toLowerCase(), want = String(tag).toLowerCase();
    for (var at = text.indexOf(want); want && at !== -1; at = text.indexOf(want, at + 1)) {
      var before = at ? text.charAt(at - 1) : "", after = text.charAt(at + want.length);
      if ((!before || /[\s(\[]/.test(before)) && !/[\p{L}\p{N}_]/u.test(after)) return true;
    }
    return false;
  }
  function cap(s) { return s ? s.charAt(0).toUpperCase() + s.slice(1) : s; }
  function statusLine(recipients) {
    if (!recipients.length) return "";
    if (recipients.length === 1) {
      var r = recipients[0];
      return STATUS[r.status] + (r.reason ? ": " + r.reason : "");
    }
    var parts = PHRASE.map(function (p) {
      var names = recipients.filter(function (r) { return r.status === p[0]; }).map(function (r) { return r.name; });
      return names.length ? p[1] + " " + names.join(", ") : "";
    }).filter(Boolean);
    return cap(parts.join(" · "));
  }
  // After this long a message nobody has taken says so, beside the reason its status gives.
  var NO_ANSWER_MS = 5 * 60 * 1000;
  var UNTAKEN = { sent: true, queued: true, waiting: true };
  function noAnswer(post, now) {
    var waited = now - Date.parse(post.created_at);
    if (!(waited >= NO_ANSWER_MS) || !post.recipients.some(function (r) { return UNTAKEN[r.status]; })) return "";
    var minutes = Math.floor(waited / 60000), hours = Math.floor(minutes / 60);
    return " · no answer for " + (hours ? hours + " h" + (minutes % 60 ? " " + (minutes % 60) + " min" : "") : minutes + " min");
  }
  function worstStatus(recipients) {
    for (var i = 0; i < PHRASE.length; i++) {
      var s = PHRASE[i][0];
      if (recipients.some(function (r) { return r.status === s; })) return s;
    }
    return "";
  }
  /* The last part of an agent's folder ("TestC"), so chats about one project read together. */
  function folderName(path) {
    var parts = String(path || "").split(/[\\/]+/).filter(Boolean);
    return parts.length ? parts[parts.length - 1] : "";
  }
  /* What a member waits for stands in for the last message while it lasts, as "typing…" does. */
  function waitingLine(chat) {
    var m = chat.members.filter(function (x) { return x.waiting_for; })[0];
    if (!m) return "";
    return chat.kind === "direct" ? m.waiting_for : m.name + ": " + m.waiting_for;
  }
  function previewText(chat) {
    var waiting = waitingLine(chat);
    if (waiting) return waiting;
    if (!chat.preview) return chat.kind === "direct" ? "No messages yet" : "";
    return (chat.preview_author && chat.kind !== "direct" ? chat.preview_author + ": " : chat.preview_author === "You" ? "You: " : "") + NM.plainTitle(chat.preview);
  }
  function switchQuestion(n) { return "Also send the " + n + " waiting message" + (n === 1 ? "" : "s") + "?"; }
  function waitingText(n) { return n ? n + " to approve" : ""; }
  function clock(iso) {
    var d = new Date(iso);
    return isNaN(d.getTime()) ? "" : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  function when(iso) {
    if (!iso) return "";
    var day = NM.day(iso);
    return day === "Today" ? clock(iso) : day;
  }
  var CHIP_COLOURS = 6;
  /* An agent's chip colour (1-6): from its prefix, so it stays the same in every chat; a member that
     would share a colour with an earlier one in the chat takes the next free one. Android does the same. */
  function chipColours(members) {
    var out = {}, used = {};
    members.forEach(function (m) {
      var n = 0;
      for (var i = 0; i < m.prefix.length; i++) n = (n + m.prefix.charCodeAt(i)) % CHIP_COLOURS;
      for (var tries = 0; used[n] && tries < CHIP_COLOURS; tries++) n = (n + 1) % CHIP_COLOURS;
      used[n] = true;
      out[m.prefix] = n + 1;
    });
    return out;
  }
  function nameChip(name, prefix, colours) {
    return '<span class="ac-name ac-c' + (colours[prefix] || 0) + '">' + NM.esc(name) + "</span>";
  }
  function between(post, names, colours) {
    var to = post.recipients.map(function (r) { return nameChip(r.name, r.prefix, colours); });
    var from = nameChip(post.author, post.author_prefix, colours);
    return names[post.author_prefix] ? from + " → " + to.join(", ") : from;
  }
  /* A post's server-rendered markdown with the chat's @names marked. */
  function bodyHtml(rendered, members) {
    var html = rendered;
    members.slice().sort(function (a, b) { return b.name.length - a.name.length; }).forEach(function (m) {
      var at = "@" + NM.esc(m.name);
      html = html.split(at).join('<span class="ac-at">' + at + "</span>");
    });
    return html.split("@all").join('<span class="ac-at">@all</span>');
  }
  /* The job the person gave an agent, else what it says it does; long ones are cut by CSS and read
     in full from the title, which says whose words they are. */
  function roleHtml(m) {
    var text = m.role || m.about;
    if (!text) return "";
    var title = m.role ? m.role : "In its own words: " + m.about;
    return ' <span class="ac-role" title="' + NM.esc(title) + '">' + NM.esc(text) + "</span>";
  }
  function stepHtml(s) {
    return '<li class="ac-step ac-step-' + NM.esc(s.outcome) + '"><span class="ac-step-mark" aria-hidden="true">' + (STEP_MARK[s.outcome] || "·") + "</span>" +
      NM.esc(s.label) + '<span class="sr-only"> (' + (STEP_WORD[s.outcome] || NM.esc(s.outcome)) + ")</span></li>";
  }
  function stepCount(n) { return n === 1 ? "1 step" : n + " steps"; }
  function stepsLine(p) {
    var running = p.order.filter(function (id) { return p.steps[id].outcome === "running"; }).length;
    return p.order.length + (p.order.length === 1 ? " step" : " steps") + (running ? ", " + running + " running" : "");
  }

  function mount(root, opts) {
    if (!root) return null;
    var listHost = root.querySelector(".ac-list"), chatHost = root.querySelector(".ac-chat");
    var newDialog = document.getElementById("agent-chat-dialog");
    var sessions = NM.agentSessions.controls(document.getElementById("agent-session-dialog"), function () {
      if (opts && opts.onAgentsChanged) opts.onAgentsChanged();
      else loadList();
      if (openId) loadView();
    });
    var editingQueued = null, editingBody = "", sending = Promise.resolve();
    var lists = null, openId = null, paintedId = null, view = null, progress = {}, paintedAnswering = false, replyTo = null, picked = {}, unseen = 0, ticker = null, pending = {};
    // The Archived shelf the person opened stays open when the list redraws.
    var archivedOpen = false;

    function members() { return view ? view.chat.members : []; }
    function nameMap() {
      var out = {};
      members().forEach(function (m) { out[m.prefix] = m.name; });
      return out;
    }
    function allChats() { return lists ? lists.recent.concat(lists.older) : []; }
    function soon(key, fn) { clearTimeout(pending[key]); pending[key] = setTimeout(fn, 150); }

    /* ---------------- the chat list ---------------- */
    function loadList() {
      return NM.server.agentChats.chats().then(function (d) { lists = d; paintList(); }, function (err) {
        if (err.status === 403) { root.hidden = true; return; }
        root.hidden = false;
        listHost.innerHTML = '<p class="status-chip" role="status"><span>Chats did not load: ' + NM.esc(err.message) + "</span></p>";
      });
    }
    function dot(chat) {
      var m = chat.kind === "direct" ? chat.members[0] : null;
      var state = m && m.state ? m.state : chat.kind === "direct" ? "elsewhere" : "group";
      return '<span class="as-dot as-' + NM.esc(state) + '" aria-hidden="true">' + (state === "failed" ? "✕" : chat.kind === "direct" ? "" : chat.kind === "pair" ? "⇄" : "#") + "</span>";
    }
    function rowHtml(chat) {
      var badge = chat.waiting ? '<span class="ac-badge">' + NM.esc(waitingText(chat.waiting)) + "</span>" : "";
      var paused = chat.paused ? '<span class="meta"> · paused</span>' : "";
      var paths = chat.members.map(function (m) { return m.workdir; }).filter(Boolean).filter(function (w, i, all) { return all.indexOf(w) === i; }).sort().join(", ");
      // The state and the full folder in words: a dot's colour says nothing alone, and a phone has no hover.
      var where = [rowState(chat), paths].filter(Boolean).join(" · ");
      // Unread is a bold title and a dot, never a count: count badges mean "needs you" (approvals).
      var unread = chat.unread ? '<span class="ac-unread" aria-hidden="true"></span><span class="sr-only">Unread, </span>' : "";
      return '<button type="button" class="ac-row' + (chat.unread ? " unread" : "") + '" data-chat="' + NM.esc(chat.id) + '"' + (chat.id === openId ? ' aria-current="true"' : "") + ">" + dot(chat) +
        '<span class="ac-row-text"><span class="ac-row-top">' + unread + '<span class="ac-row-title">' + NM.esc(chat.title) + "</span>" + paused +
        '<span class="meta ac-row-when">' + NM.esc(when(chat.last_activity_at)) + "</span></span>" +
        '<span class="ac-row-bottom"><span class="meta ac-row-preview">' + NM.esc(previewText(chat)) + "</span>" + badge + "</span>" +
        (where ? '<span class="meta ac-row-where" title="' + NM.esc(where) + '">' + NM.esc(where) + "</span>" : "") + "</span></button>";
    }
    function rowState(chat) {
      if (chat.kind === "direct") return chat.members[0].state_text || "Runs outside this server";
      var managed = chat.members.filter(function (m) { return m.state; });
      if (!managed.length) return "";
      var running = managed.filter(function (m) { return m.state === "idle" || m.state === "working"; }).length;
      return running + " of " + managed.length + " running";
    }
    function canManage() { return !!(sessions.data() && sessions.data().can_manage); }
    function any() { return !!lists && (lists.recent.length + lists.older.length + lists.archived.length) > 0; }
    /* The list's frame: head, search box, rows. Built once, so a refresh never drops what is typed. */
    function listShell() {
      if (listHost.querySelector("[data-ac-body]")) return;
      listHost.innerHTML = "<div data-ac-head></div>" +
        '<div class="ac-search"><input type="search" class="field" data-ac-search aria-label="Search chats" placeholder="Search chats" autocomplete="off">' +
        '<button type="button" class="ac-search-scope" data-ac-unscope hidden></button></div><div data-ac-body></div>';
    }
    function paintList() {
      var can = canManage();
      var head = '<div class="ac-list-head"><h2 class="h2" id="h-chats">Chats</h2><span class="hstack">' +
        (can ? '<button type="button" class="btn quiet" data-ac-new-agent>New agent</button>' : "") +
        '<button type="button" class="btn" data-ac-new-chat>New chat</button></span></div>';
      var recent = lists.recent.map(rowHtml).join("");
      var olderOpen = lists.older.some(function (c) { return c.id === openId; }) ? " open" : "";
      var older = lists.older.length ? '<details class="ac-older"' + olderOpen + '><summary class="meta">Older chats (' + lists.older.length + ")</summary>" + lists.older.map(rowHtml).join("") + "</details>" : "";
      var archived = lists.archived.length ? '<details class="ac-older" data-ac-archived' + (archivedOpen ? " open" : "") + '><summary class="meta">Archived (' + lists.archived.length + ")</summary>" + lists.archived.map(archivedRow).join("") + "</details>" : "";
      // With no agent there is nothing to chat with: no panel (the page's empty state offers New agent).
      remember(any());
      root.hidden = !any();
      if (!any()) { listHost.innerHTML = ""; return; }
      listShell();
      listHost.querySelector("[data-ac-head]").innerHTML = head + queueHtml();
      if (!searching()) listHost.querySelector("[data-ac-body]").innerHTML = '<nav class="ac-rows" aria-label="Chats">' + recent + older + archived + "</nav>";
      // The chat a link names wins over the newest one.
      var first = start || (lists.recent[0] || lists.older[0] || {}).id;
      if (!openId && first && NM.atLeast("panes").matches) open(first, { replace: true });
    }

    /* ---------------- search: across chats, or in one ---------------- */
    var search = { q: "", chat: null, seq: 0 };
    function searching() { return search.q.length >= 2; }
    function runSearch() {
      var body = listHost.querySelector("[data-ac-body]");
      if (!body) return;
      // Every run, even one that only puts the list back, retires the answers still on their way.
      var mine = ++search.seq;
      if (!searching()) { body.removeAttribute("aria-busy"); paintList(); return; }
      // The old rows dim in place while the server answers, so the list never jumps.
      body.setAttribute("aria-busy", "true");
      NM.server.agentChats.search(search.q, search.chat && search.chat.id).then(function (d) {
        if (mine !== search.seq || !searching()) return;
        body.removeAttribute("aria-busy");
        body.innerHTML = d.items.length
          ? '<nav class="ac-rows" aria-label="Search results">' + d.items.map(hitHtml).join("") + "</nav>"
          : '<p class="empty">No messages match “' + NM.esc(search.q) + "”" + (search.chat ? " in " + NM.esc(search.chat.title) : "") + ".</p>";
      }, function (err) {
        if (mine !== search.seq) return;
        body.removeAttribute("aria-busy");
        body.innerHTML = '<p class="status-chip" role="status"><span>Search did not run: ' + NM.esc(err.message) + "</span></p>";
      });
    }
    function hitHtml(h) {
      return '<button type="button" class="ac-row" data-ac-hit="' + NM.esc(h.post_id) + '" data-ac-hit-chat="' + NM.esc(h.chat_id) + '"><span class="ac-row-text">' +
        '<span class="ac-row-top"><span class="ac-row-title">' + NM.esc(h.chat_title) + "</span>" + (h.archived ? '<span class="meta"> · archived</span>' : "") +
        '<span class="meta ac-row-when">' + NM.esc(when(h.created_at)) + "</span></span>" +
        '<span class="ac-row-bottom"><span class="meta ac-hit-text"><b>' + NM.esc(h.author) + ":</b> " + markMatches(h.snippet, search.q) + "</span></span></span></button>";
    }
    /* ``text`` escaped, with each case-insensitive match of ``q`` in a <mark>. */
    function markMatches(text, q) {
      var lower = text.toLowerCase(), want = q.toLowerCase(), out = "", at = 0, i;
      while (want && (i = lower.indexOf(want, at)) !== -1) {
        out += NM.esc(text.slice(at, i)) + "<mark>" + NM.esc(text.slice(i, i + want.length)) + "</mark>";
        at = i + want.length;
      }
      return out + NM.esc(text.slice(at));
    }
    function setScope(chat) {
      search.chat = chat;
      search.seq++;
      var chip = listHost.querySelector("[data-ac-unscope]");
      if (!chip) return;
      chip.hidden = !chat;
      chip.innerHTML = chat ? "In " + NM.esc(chat.title) + ' <span aria-hidden="true">×</span>' : "";
      chip.setAttribute("aria-label", chat ? "Search every chat, not only " + chat.title : "");
    }
    function clearSearch() {
      var box = listHost.querySelector("[data-ac-search]");
      if (box) box.value = "";
      search.q = ""; search.seq++;
      setScope(null);
      runSearch();
    }
    /* Shows a hit's post in its open chat: one request reaches back to it, however far that is. */
    function reveal(postId) {
      if (document.getElementById("post-" + postId)) { jump(postId); return; }
      var id = openId;
      if (!view) return;
      NM.server.agentChats.view(id, { through: postId }).then(function (v) {
        if (id !== openId) return;
        view = v; repaint(view); jump(postId);
      }, function (err) {
        // Only the server's "not found" means the message is gone; anything else says what failed.
        NM.toast(err.status === 404 ? "That message is no longer in the chat" : err.message);
      });
    }
    function loadEarlier() {
      var id = openId;
      return NM.server.agentChats.view(id, { before: view.posts[0].id }).then(function (older) {
        if (id !== openId) return;
        var log = chatHost.querySelector(".ac-log"), fromEnd = log.scrollHeight - log.scrollTop;
        view.posts = older.posts.concat(view.posts); view.next_cursor = older.next_cursor;
        repaint(view); log.scrollTop = log.scrollHeight - fromEnd;
      });
    }
    listHost.addEventListener("input", function (e) {
      if (!e.target.hasAttribute("data-ac-search")) return;
      search.q = e.target.value.trim();
      search.seq++;
      soon("search", runSearch);
    });
    listHost.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && e.target.hasAttribute("data-ac-search") && (e.target.value || search.chat)) { e.preventDefault(); clearSearch(); }
    });

    /* ---------------- one chat ---------------- */
    function open(id, o) {
      // Opening the chat already shown keeps it as it is, with whatever is being typed.
      if (openId === id && paintedId === id) { root.setAttribute("data-view", "chat"); markRead(); return Promise.resolve(); }
      if (openId !== id) { replyTo = null; unseen = 0; progress = {}; paintedAnswering = false; view = null; paintedId = null; chatHost.innerHTML = '<div class="empty">Loading…</div>'; }
      openId = id;
      // The chat a link named is opened once; after that the list picks as it always does.
      start = null;
      root.setAttribute("data-view", "chat");
      var url = "/agents?chat=" + encodeURIComponent(id);
      if (!(o && o.fromHistory)) history[o && o.replace ? "replaceState" : "pushState"]({ chat: id }, "", url);
      listHost.querySelectorAll("[data-chat]").forEach(function (r) {
        var here = r.getAttribute("data-chat") === id;
        r.toggleAttribute("aria-current", here);
        if (here && r.closest(".ac-older")) r.closest(".ac-older").open = true;
      });
      return loadView(true);
    }
    function back() {
      openId = null; view = null; paintedId = null;
      root.setAttribute("data-view", "list");
      history.pushState({}, "", "/agents");
      paintList();
    }
    function loadView(first) {
      var id = openId, asked = Date.now();
      return NM.server.agentChats.view(id).then(function (v) {
        if (id !== openId) return;
        var before = view;
        view = v;
        settleProgress(v.progress, asked);
        if (paintedId !== id) paintChat(); else repaint(before, first);
        markRead();
      }, function (err) {
        if (id !== openId) return;
        paintedId = null;
        chatHost.innerHTML = '<div class="empty">This chat did not load: ' + NM.esc(err.message) + ' <button type="button" class="btn quiet" data-ac-retry>Retry</button></div>';
      });
    }
    /* What the person is looking at is read. A chat in a hidden tab, or behind the list on a phone,
       waits until it shows; a mark the server did not take is tried again the next time. */
    var marking = null;
    function markRead() {
      if (!view || !view.chat.unread || marking === view.chat.id) return;
      if (document.visibilityState !== "visible" || !chatHost.getClientRects().length) return;
      var chat = view.chat;
      marking = chat.id;
      NM.server.agentChats.read(chat.id).then(function () {
        marking = null;
        chat.unread = false;
        soon("list", loadList);
      }, function (err) { marking = null; NM.showError(err); });
    }
    document.addEventListener("visibilitychange", markRead);
    /* The folder's name; a tap copies the whole path, since a phone has no hover to show it. */
    function folderButton(path, extra) {
      return '<button type="button" class="' + extra + 'ac-folder" data-ac-copy-path="' + NM.esc(path) + '" title="' + NM.esc(path) +
        '" aria-label="Copy folder path ' + NM.esc(path) + '">' + NM.esc(folderName(path)) + "</button>";
    }
    function headHtml() {
      var c = view.chat, agent = c.kind === "direct" ? sessions.byId(c.members[0].agent_id) : null;
      var colours = chipColours(c.members);
      var dots = c.kind === "direct" ? "" : '<span class="ac-members">' + c.members.map(function (m) {
        // The state in words too: a dot's colour alone does not say whether the agent runs.
        return '<span class="ac-member ac-c' + colours[m.prefix] + '">' + '<span class="as-dot as-' + NM.esc(m.state || "elsewhere") + '" aria-hidden="true"></span>' +
          '<span class="ac-name">' + NM.esc(m.name) + "</span>" + roleHtml(m) +
          (m.workdir ? " " + folderButton(m.workdir, "meta ") : "") +
          ' <span class="meta">' + NM.esc(m.state_text || "Runs outside this server") + "</span></span>";
      }).join("") + "</span>";
      var where = c.kind === "direct" && c.members[0].workdir ? " · " + folderButton(c.members[0].workdir, "") : "";
      // Out of quota: another provider can carry on now (the handoff memo takes the chat along).
      if (agent && agent.state === "limited" && canSwitchRuntime()) where += ' · <button type="button" class="link" data-ac-switch-runtime>Switch runtime</button>';
      var role = c.kind === "direct" && roleHtml(c.members[0]) ? roleHtml(c.members[0]) + " · " : "";
      var line = agent ? '<div class="meta">' + role + '<span data-ac-state>' + NM.esc(NM.agentSessions.stateLine(agent, Date.now())) + "</span>" + where + "</div>" : c.kind === "direct" ? '<div class="meta">' + role + NM.esc(c.members[0].state_text || "Runs outside this server") + "</div>" : "";
      var words = MODE_WORDS[c.mode] || MODE_WORDS.approve;
      var mode = c.kind === "direct" ? "" : '<button type="button" class="status-chip ac-mode-chip" data-ac-mode-menu aria-haspopup="menu" title="' + NM.esc(words[1]) + '"><span>Messages between agents: ' + words[0] + "</span></button>";
      var main = agent ? NM.agentSessions.mainAction(agent) : null;
      var actions = (c.paused ? '<button type="button" class="btn primary" data-ac-resume>Resume</button>' : "") +
        (main ? '<button type="button" class="btn" data-ac-act="' + main + '">' + NM.agentSessions.label(main) + "</button>" : "") +
        '<button type="button" class="btn quiet icon" data-ac-more aria-haspopup="menu" aria-label="More actions for ' + NM.esc(c.title) + '">' + NM.MORE_ICON + "</button>";
      var pausedNote = c.paused ? '<p class="status-chip ac-paused" role="status"><span>' + (c.paused_by_you
        ? "Paused by you. The agents take no messages in this chat until you resume."
        : "Paused after replies in a row. Messages between the agents wait until you resume.") + "</span></p>" : "";
      return '<button type="button" class="btn quiet icon ac-back" data-ac-back aria-label="All chats">‹</button>' +
        '<div class="ac-title"><h2 class="h2">' + NM.esc(c.title) + "</h2>" + line + dots + "</div>" +
        '<div class="hstack ac-head-actions">' + mode + actions + "</div>" + pausedNote;
    }
    function paintChat() {
      chatHost.innerHTML = '<header class="ac-head"></header>' +
        '<div class="ac-log" role="log" aria-label="Messages" tabindex="0"></div>' +
        '<button type="button" class="ac-pill" data-ac-pill hidden></button>' +
        '<div class="ac-answering" hidden></div>' +
        '<div class="ac-queued" hidden></div>' +
        '<form class="ac-compose" autocomplete="off"><div class="ac-replying" hidden></div>' +
        '<div class="ac-compose-row"><textarea class="field ac-box" rows="1" aria-label="Message" placeholder=""></textarea>' +
        '<button type="submit" class="btn primary">Send</button></div><div class="ac-tools" hidden></div><p class="due-over ac-err" role="alert"></p></form>';
      paintedId = openId;
      picked = {};
      var box = chatHost.querySelector(".ac-box");
      NM.bodyEditor.attach(box, {
        people: mentionPeople, mentionText: function (p) { return "@" + p.name + " "; },
        // A picked agent is sent by id too, so a rename before Send cannot turn it into "everyone".
        onMention: function (p) { if (p.id !== "all") picked[p.id] = "@" + p.name; },
        // A named note's text goes to the agent with the message; an empty new one would send nothing.
        links: { head: "Send a note or task", create: false },
      });
      repaint(null, true);
      box.focus({ preventScroll: true });
    }
    function mentionPeople() {
      var list = members().map(function (m) { return { name: m.name, id: m.prefix, detail: m.state_text || "Runs outside this server" }; });
      if (members().length > 1) list.push({ name: "all", id: "all", detail: "Everyone in this chat" });
      return Promise.resolve({ items: list });
    }
    function paintHead() {
      chatHost.querySelector(".ac-head").innerHTML = headHtml();
      paintTools();
    }
    /* Under the message box of a chat with one agent of this server: its permissions and model, as
       in other agent apps, so a switch never leaves the conversation. */
    function directAgent() { return view && view.chat.kind === "direct" ? sessions.byId(view.chat.members[0].agent_id) : null; }
    function paintTools() {
      var row = chatHost.querySelector(".ac-tools");
      if (!row) return;
      var agent = canManage() ? directAgent() : null;
      var html = agent ? '<button type="button" class="status-chip ac-tool" data-ac-tool="mode" aria-haspopup="menu"' + (agent.permission_mode === "full" ? " data-risk" : "") + ' aria-label="Permissions: ' + NM.esc(NM.agentSessions.modeLabel(agent.permission_mode)) + '"><span>'  + NM.esc(NM.agentSessions.modeLabel(agent.permission_mode)) + "</span></button>" +
        (agent.models.length || agent.model ? '<button type="button" class="status-chip ac-tool" data-ac-tool="model" aria-haspopup="menu" aria-label="Model: ' + NM.esc(NM.agentSessions.modelName(agent)) + '"><span>'  + NM.esc(NM.agentSessions.modelName(agent)) + "</span></button>" : "") : "";
      if (row.innerHTML !== html) row.innerHTML = html;
      row.hidden = !html;
    }
    function repaint(before, toEnd) {
      paintHead();
      var log = chatHost.querySelector(".ac-log");
      var atEnd = toEnd || log.scrollHeight - log.scrollTop - log.clientHeight < AT_BOTTOM;
      var known = {};
      (before ? before.posts : []).forEach(function (p) { known[p.id] = true; });
      var added = before ? view.posts.filter(function (p) { return !known[p.id] && !p.mine; }).length : 0;
      var top = log.scrollTop;
      log.innerHTML = (view.next_cursor ? '<button type="button" class="btn quiet ac-older-posts" data-ac-older>Earlier messages</button>' : "") +
        (view.posts.length ? view.posts.map(postHtml).join("") : '<p class="meta ac-start">' + NM.esc(startText()) + "</p>") + progressHtml();
      NM.codeCopy(log);
      if (atEnd) log.scrollTop = log.scrollHeight;
      else { log.scrollTop = top; unseen += added; }
      paintPill();
      paintQueued();
      paintReply();
      tick();
    }
    function startText() {
      var c = view.chat;
      if (c.kind === "direct") return "Send " + c.title + " a message. It answers here.";
      return "Messages in this chat show here. Tag an agent with @ to ask only that one.";
    }
    function postHtml(p) {
      var names = nameMap(), mine = p.mine;
      var kind = p.notice ? "ac-notice" : mine ? "ac-mine" : p.recipients.length ? "ac-between" : "ac-agent";
      var colours = chipColours(members());
      var who = mine ? NM.esc(p.author) : kind === "ac-between" ? between(p, names, colours) : nameChip(p.author, p.author_prefix, colours);
      var head = p.notice ? "" : '<div class="ac-meta"><b>' + who + '</b> <time class="meta" datetime="' + NM.esc(p.created_at) + '">' + NM.esc(clock(p.created_at)) + "</time>" +
        (p.edited_by ? '<span class="meta"> · edited by you</span>' : "") +
        (p.after_restart ? '<span class="meta"> · answered after a restart</span>' : "") +
        (p.stopped ? '<span class="meta"> · stopped by you</span>' : "") + "</div>";
      var quote = p.reply_to ? quoteHtml(p.reply_to) : "";
      var card = "";
      if (p.held === "approval") {
        var why = p.hop_limit ? "Waiting for your approval: " + HOP_LIMIT.toLowerCase() : "Waiting for your approval";
        card = '<div class="ac-approve" role="group" aria-label="' + why + '"><span class="meta">' + why + "</span>" +
          '<button type="button" class="btn primary" data-ac-send="' + NM.esc(p.recipients[0].message_id) + '">Send</button>' +
          '<button type="button" class="btn" data-ac-edit="' + NM.esc(p.recipients[0].message_id) + '">Edit</button>' +
          '<button type="button" class="btn quiet" data-ac-decline="' + NM.esc(p.recipients[0].message_id) + '">Don\'t send</button></div>';
      } else if (p.held === "declined") card = '<div class="meta ac-declined">Not sent</div>';
      var status = mine && p.recipients.length ? statusHtml(p) : "";
      var took = p.took_s == null ? "" : '<span class="ac-took">Took ' + NM.agentSessions.elapsed(p.took_s) + "</span>";
      var steps = p.steps ? '<details class="ac-steps" data-ac-steps="' + NM.esc(p.id) + '"><summary class="meta">' + (took ? took + " · " : "") + stepCount(p.steps) + '</summary><ol class="ac-step-list"><li class="meta">Loading…</li></ol></details>'
        : took ? '<p class="meta ac-took-line">' + took + "</p>" : "";
      var reply = p.notice ? "" : '<button type="button" class="btn quiet ac-act" data-ac-reply="' + NM.esc(p.id) + '" aria-label="Reply to ' + NM.esc(p.author) + '">Reply</button>';
      if (kind === "ac-agent") reply += '<button type="button" class="btn quiet ac-act" data-ac-save="' + NM.esc(p.id) + '" aria-haspopup="menu" aria-label="Save answer from ' + NM.esc(p.author) + '">Save</button>';
      if (mine && worstStatus(p.recipients) === "failed") kind += " ac-failed";
      return '<article class="ac-post ' + kind + '" id="post-' + NM.esc(p.id) + '" data-post="' + NM.esc(p.id) + '">' + head + quote +
        '<div class="ac-body md">' + bodyHtml(p.rendered_body, members()) + "</div>" + steps + card + status + reply + "</article>";
    }
    function statusHtml(p) {
      var worst = worstStatus(p.recipients), mark = '<span aria-hidden="true">' + (MARK[worst] || "") + "</span> ";
      var line = p.recipients.length > 1
        ? '<button type="button" class="ac-status-more" aria-expanded="false" data-ac-detail>' + mark + NM.esc(statusLine(p.recipients)) + "</button>" +
          '<ul class="ac-status-list" hidden>' + p.recipients.map(function (r) {
            return '<li data-status="' + NM.esc(r.status) + '">' + NM.esc(r.name) + ": " + NM.esc(statusLine([r])) + "</li>";
          }).join("") + "</ul>"
        : mark + NM.esc(statusLine(p.recipients));
      return '<div class="meta ac-status" data-status="' + worst + '">' + line + '<span data-ac-no-answer="' + NM.esc(p.id) + '">' + NM.esc(noAnswer(p, Date.now())) + "</span>" + retryHtml(p) + "</div>";
    }
    /* "no answer for 12 min" grows while the chat is open; only its words change, so an open list stays open. */
    setInterval(function () {
      if (!view || document.hidden) return;
      chatHost.querySelectorAll("[data-ac-no-answer]").forEach(function (el) {
        var p = postOf(el.getAttribute("data-ac-no-answer")), text = p ? noAnswer(p, Date.now()) : "";
        if (el.textContent !== text) el.textContent = text;
      });
    }, 30000);
    function retryHtml(p) {
      return p.recipients.some(function (r) { return r.status === "failed" || r.status === "stopped"; }) ? ' <button type="button" class="btn quiet" data-ac-again="' + NM.esc(p.id) + '">Send again</button>' : "";
    }
    function postOf(messageId) {
      return view.posts.concat(view.queued).filter(function (p) {
        return p.id === messageId || p.recipients.some(function (r) { return r.message_id === messageId; });
      })[0];
    }
    function quoteHtml(messageId) {
      var p = postOf(messageId);
      if (!p) return '<div class="ac-quote meta">Replying to an earlier message</div>';
      return '<button type="button" class="ac-quote" data-ac-jump="' + NM.esc(p.id) + '"><b>' + NM.esc(p.author) + "</b> " + NM.esc(NM.plainTitle(p.body).slice(0, 140)) + "</button>";
    }

    /* ---------------- live progress of an answer ---------------- */
    /* Each progress event carries ``part``, one past the last; the view's snapshot holds everything up to its own part.
       An event at or below what is shown was already counted; one that skips a number means some were missed, so it
       waits while the view is read again. */
    function blank(turn, chat) { return { turn: turn, chat: chat, part: 0, text: "", html: "", lines: 0, thinking: "", steps: {}, order: [], more: 0, since: Date.now(), waiting: [], asking: null }; }
    function apply(p, ev) {
      if (ev.part <= p.part) return true;
      if (ev.part !== p.part + 1) return false;
      p.part = ev.part;
      p.text += ev.text || "";
      p.html += ev.html || "";
      p.lines = ev.stable_lines || p.lines;
      p.thinking += ev.thinking || "";
      (ev.steps || []).forEach(function (s) { if (!p.steps[s.id]) p.order.push(s.id); p.steps[s.id] = s; });
      p.more = ev.more_steps || 0;
      // Every event carries the tool call waiting for you, or none once it is answered.
      p.asking = ev.asking || null;
      return true;
    }
    function seed(s) {
      var known = progress[s.agent_id], same = known && known.turn === s.turn_id;
      if (same && known.part >= s.part) return;
      var p = blank(s.turn_id, s.chat_id);
      p.part = s.part; p.text = s.text; p.html = s.html; p.lines = s.stable_lines; p.thinking = s.thinking; p.more = s.more_steps; p.asking = s.asking || null;
      s.steps.forEach(function (st) { p.steps[st.id] = st; p.order.push(st.id); });
      if (same) {
        p.since = known.since;
        known.waiting.sort(function (a, b) { return a.part - b.part; }).forEach(function (ev) { if (!apply(p, ev)) p.waiting.push(ev); });
      }
      progress[s.agent_id] = p;
    }
    // The server's list is the truth: an answer it no longer lists has ended, unless it started after the view was asked for.
    function settleProgress(list, asked) {
      var listed = {};
      list.forEach(function (s) { listed[s.agent_id] = true; seed(s); });
      Object.keys(progress).forEach(function (agentId) {
        if (!listed[agentId] && progress[agentId].since < asked) delete progress[agentId];
      });
    }
    function onProgress(ev) {
      if (!ev || ev.chat !== openId) return;
      var p = progress[ev.agent];
      if (ev.done) { delete progress[ev.agent]; soon("view", loadView); paintProgress(); return; }
      if (!p || p.turn !== ev.turn) p = progress[ev.agent] = blank(ev.turn, ev.chat);
      if (!apply(p, ev)) { p.waiting.push(ev); soon("view", loadView); return; }
      paintProgress();
    }
    function agentChip(agentId) {
      var m = members().filter(function (x) { return x.agent_id === agentId; })[0];
      return m ? nameChip(m.name, m.prefix, chipColours(members())) : "The agent";
    }
    function progressHtml() {
      return Object.keys(progress).map(function (agentId) {
        var p = progress[agentId], secs = Math.round((Date.now() - p.since) / 1000);
        // While it runs the steps are open, so you see what it is doing; the answer folds them.
        var steps = p.order.length ? '<details class="ac-steps" open><summary class="meta">' + NM.esc(stepsLine(p)) + '</summary><ol class="ac-step-list">' +
          p.order.map(function (id) { return stepHtml(p.steps[id]); }).join("") + (p.more ? '<li class="meta">and ' + p.more + " more</li>" : "") + "</ol></details>" : "";
        var thinking = p.thinking ? '<details class="ac-thinking"><summary class="meta">Thinking (as shared by the agent)</summary><div class="ac-thought">' + NM.esc(p.thinking) + "</div></details>" : "";
        return '<article class="ac-post ac-agent ac-live" data-progress="' + NM.esc(agentId) + '" aria-busy="true"><div class="ac-meta"><b>' + agentChip(agentId) +
          '</b> <span class="meta" data-ac-elapsed>is answering… ' + NM.agentSessions.elapsed(secs) + "</span>" + stopHtml(agentId) + "</div>" + thinking + steps +
          '<div class="ac-body md">' + liveBody(p) + "</div>" + askHtml(agentId, p.asking) + "</article>";
      }).join("");
    }
    /* Permissions "Ask me": the tool call waits here for Allow or Deny; the agent does nothing meanwhile. */
    function askHtml(agentId, a) {
      if (!a) return "";
      var who = (members().filter(function (m) { return m.agent_id === agentId; })[0] || {}).name || "The agent";
      return '<div class="ac-ask" role="group" aria-label="' + NM.esc(who) + ' asks to use a tool"><p class="ac-ask-what"><b>' + NM.esc(who) + " asks to:</b> " + NM.esc(a.label) + "</p>" +
        (a.detail && a.detail !== a.label ? '<pre class="ac-ask-detail">' + NM.esc(a.detail) + "</pre>" : "") +
        '<div class="ac-ask-actions"><button type="button" class="btn" data-ac-ask="' + NM.esc(a.id) + '" data-ac-allow="false" data-ac-label="' + NM.esc(a.label) + '">Deny</button>' +
        '<button type="button" class="btn primary" data-ac-ask="' + NM.esc(a.id) + '" data-ac-allow="true" data-ac-label="' + NM.esc(a.label) + '">Allow</button></div></div>';
    }
    /* Finished blocks come rendered from the server; the block still being written stays plain text, so half a table never flickers. */
    function liveBody(p) {
      var tail = p.text.split("\n").slice(p.lines).join("\n");
      return bodyHtml(p.html, members()) + '<p class="ac-tail">' + NM.linkify(tail) + '<span class="ac-caret" aria-hidden="true"></span></p>';
    }
    // Only an agent this server runs can be stopped; its messages then show as failed, with Send again.
    function stopHtml(agentId) {
      return sessions.byId(agentId) ? '<span class="meta" aria-hidden="true"> · </span><button type="button" class="btn quiet ac-stop" data-ac-stop="' + NM.esc(agentId) + '">Stop this answer</button>' : "";
    }
    function paintProgress() {
      var log = chatHost.querySelector(".ac-log");
      if (!log || !view) return;
      var atEnd = log.scrollHeight - log.scrollTop - log.clientHeight < AT_BOTTOM;
      // Redrawing keeps each fold the way the person left it.
      var folds = {};
      function key(d) { return d.closest("[data-progress]").getAttribute("data-progress") + " " + d.className; }
      log.querySelectorAll("[data-progress] details").forEach(function (d) { folds[key(d)] = d.open; });
      // Another agent's progress redraws this too; a focused Allow or Deny keeps the focus.
      var focused = document.activeElement && document.activeElement.closest && document.activeElement.closest("[data-ac-ask]");
      var refocus = focused ? '[data-ac-ask="' + focused.getAttribute("data-ac-ask") + '"][data-ac-allow="' + focused.getAttribute("data-ac-allow") + '"]' : null;
      log.querySelectorAll("[data-progress]").forEach(function (el) { el.remove(); });
      log.insertAdjacentHTML("beforeend", progressHtml());
      var again = refocus && log.querySelector(refocus);
      if (again) again.focus();
      log.querySelectorAll("[data-progress] details").forEach(function (d) { if (key(d) in folds) d.open = folds[key(d)]; });
      NM.codeCopy(log);
      if (atEnd) log.scrollTop = log.scrollHeight;
      tick();
      // The strip's Stop and send now and the Stop all row follow who is answering here.
      if (answeringHere() !== paintedAnswering) { paintedAnswering = answeringHere(); paintQueued(); }
      paintAnswering();
    }
    function answeringHere() { return Object.keys(progress).length > 0; }
    /* Two or more agents answering here get one Stop all; a single answer has its own Stop in its bubble. */
    function paintAnswering() {
      var row = chatHost.querySelector(".ac-answering");
      if (!row) return;
      var names = members().filter(function (m) { return progress[m.agent_id]; }).map(function (m) { return m.name; });
      var key = names.length > 1 ? names.join("|") : "";
      if (row.getAttribute("data-names") === key) return;
      row.setAttribute("data-names", key);
      row.hidden = !key;
      row.innerHTML = key ? '<span class="meta">' + NM.esc(names.slice(0, -1).join(", ") + " and " + names[names.length - 1]) + " are answering</span>" +
        '<button type="button" class="btn quiet" data-ac-stop-all>Stop all</button>' : "";
    }
    function tick() {
      var agent = view && view.chat.kind === "direct" ? sessions.byId(view.chat.members[0].agent_id) : null;
      var any = Object.keys(progress).length > 0 || !!(agent && agent.state === "starting");
      if (any && !ticker) ticker = setInterval(function () {
        chatHost.querySelectorAll("[data-progress]").forEach(function (el) {
          var p = progress[el.getAttribute("data-progress")], span = el.querySelector("[data-ac-elapsed]");
          if (p && span) span.textContent = "is answering… " + NM.agentSessions.elapsed(Math.round((Date.now() - p.since) / 1000));
        });
        // The header's "Answering a message 0:42" counts too; only its text changes, so its buttons stay put.
        var head = chatHost.querySelector("[data-ac-state]"), agent = view && view.chat.kind === "direct" ? sessions.byId(view.chat.members[0].agent_id) : null;
        if (head && agent) head.textContent = NM.agentSessions.stateLine(agent, Date.now());
      }, 1000);
      if (!any && ticker) { clearInterval(ticker); ticker = null; }
    }

    /* ---------------- pill, queued strip, reply bar, composer ---------------- */
    function paintPill() {
      var pill = chatHost.querySelector("[data-ac-pill]");
      if (!pill) return;
      pill.hidden = !unseen;
      pill.textContent = unseen === 1 ? "1 new message" : unseen + " new messages";
    }
    /* Why the composer is off: every agent in the chat was removed, or none is left. */
    function nobodyText() {
      var gone = members();
      if (view.chat.kind === "direct" && gone.length) return gone[0].name + " was removed and can no longer get messages";
      return "No agents left in this chat";
    }
    // ``force`` redraws even while focus is in the strip (opening or closing an edit).
    function paintQueued(force) {
      var strip = chatHost.querySelector(".ac-queued"), box = chatHost.querySelector(".ac-box");
      var working = members().filter(function (m) { return m.state === "working"; })[0];
      var reachable = members().filter(function (m) { return m.state !== "removed"; });
      if (box) {
        box.placeholder = !reachable.length ? nobodyText() : working ? "Enter queues it while " + working.name + " works" : "Message " + (view.chat.kind === "direct" ? view.chat.title : "the chat") + " (@ to tag, [[ for a note)";
        box.disabled = !reachable.length;
        chatHost.querySelector(".ac-compose [type=submit]").disabled = !reachable.length;
      }
      // An edit open on a message the agent has since picked up closes; the message is in the chat now.
      if (editingQueued && !view.queued.some(function (q) { return q.recipients[0].message_id === editingQueued; })) {
        NM.toast("Already started on: " + NM.plainTitle(editingBody).slice(0, 60));
        editingQueued = null;
      }
      if (!force && editingQueued && strip.querySelector(".ac-q-form") && strip.contains(document.activeElement)) return;
      strip.hidden = !view.queued.length;
      if (!view.queued.length) { strip.innerHTML = ""; return; }
      var who = working ? working.name : "The agent";
      // Stop and send now only stops an answer written in this chat, so it shows only then.
      var now = answeringHere() ? '<button type="button" class="btn quiet" data-ac-send-now>Stop and send now</button>' : "";
      strip.innerHTML = '<div class="ac-queued-head"><span class="meta">Queued — ' + NM.esc(who) + " reads these after it finishes, together</span>" + now + "</div><ol>" + view.queued.map(function (q) {
        var id = q.recipients[0].message_id;
        if (id === editingQueued) {
          return '<li class="ac-queued-row"><form class="ac-q-form" data-ac-q-form="' + NM.esc(id) + '"><textarea class="field ac-edit-box" rows="2" aria-label="Queued message">' + NM.esc(q.body) + "</textarea>" +
            '<span class="hstack"><button type="button" class="btn quiet" data-ac-q-cancel>Cancel</button><button type="submit" class="btn primary">Save</button></span></form></li>';
        }
        return '<li class="ac-queued-row"><span class="ac-queued-body">' + NM.esc(q.body) + '</span><span class="hstack">' +
          '<button type="button" class="btn quiet" data-ac-q-edit="' + NM.esc(id) + '">Edit</button>' +
          '<button type="button" class="btn quiet" data-ac-q-remove="' + NM.esc(id) + '">Remove</button></span></li>';
      }).join("") + "</ol>";
    }
    function paintReply() {
      var bar = chatHost.querySelector(".ac-replying");
      if (!bar) return;
      var p = replyTo && postOf(replyTo);
      bar.hidden = !p;
      bar.innerHTML = p ? '<span class="meta">Replying to <b>' + NM.esc(p.author) + "</b>: " + NM.esc(NM.plainTitle(p.body).slice(0, 80)) + '</span><button type="button" class="btn quiet icon" data-ac-unreply aria-label="Cancel the reply">✕</button>' : "";
    }
    function send(form) {
      var box = form.querySelector(".ac-box"), err = form.querySelector(".ac-err");
      var body = box.value.trim(), quoted = replyTo, chatId = openId;
      if (!body) return;
      var kept = {};
      Object.keys(picked).forEach(function (id) { if (hasTag(body, picked[id])) kept[id] = picked[id]; });
      var tagged = Object.keys(kept);
      picked = {};
      // The box clears at once so the next message can be typed; sends go out in order.
      box.value = ""; replyTo = null; err.textContent = "";
      box.dispatchEvent(new Event("input", { bubbles: true }));
      paintReply();
      var key = "web-" + Date.now() + "-" + Math.random().toString(36).slice(2, 8);
      sending = sending.then(function () {
        var post = { body: body, reply_to: quoted, idempotency_key: key };
        if (tagged.length) post.mentions = tagged;
        return NM.server.agentChats.post(chatId, post);
      }).then(function () {
        if (chatId !== openId) return;
        return loadView().then(function () { var log = chatHost.querySelector(".ac-log"); if (log) log.scrollTop = log.scrollHeight; });
      }, function (e) {
        // Give the text back unless something new was typed meanwhile.
        // The picked agents go back with it, so the retry still reaches them after a rename.
        if (chatId === openId && !box.value) { box.value = body; replyTo = quoted; picked = kept; paintReply(); }
        err.textContent = e.message;
      });
    }
    function jump(id) {
      var el = document.getElementById("post-" + id);
      if (!el) return;
      var still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      el.scrollIntoView({ block: "center", behavior: still ? "auto" : "smooth" });
      el.classList.add("ac-flash");
      setTimeout(function () { el.classList.remove("ac-flash"); }, 1600);
    }

    /* ---------------- dialogs: new chat, edit a message ---------------- */
    function newChat() {
      // Only agents that can still get messages; a removed agent's chat stays readable but is not offered.
      var agents = allChats().filter(function (c) { return c.kind === "direct" && c.members[0].state !== "removed"; }).map(function (c) { return c.members[0]; });
      newDialog.innerHTML = '<form id="ac-new-form" class="as-form"><h2 class="h2 u-text-18">New chat</h2>' +
        '<p class="meta">A chat with several agents. Tag one with @ to ask only that one; the others still read along.</p>' +
        '<label class="s-fae00db"><span>Name</span><input class="field" name="name" required maxlength="80" autocomplete="off" placeholder="Launch plan"></label>' +
        '<fieldset class="as-field"><legend class="s-22f4c29">Agents</legend>' + (agents.length ? agents.map(function (m) {
          return '<label class="ac-pick"><input type="checkbox" name="members" value="' + NM.esc(m.prefix) + '"> ' + NM.esc(m.name) + "</label>";
        }).join("") : '<p class="meta">No agents yet.</p>') + "</fieldset>" +
        '<fieldset class="as-field"><legend class="s-22f4c29">Messages between agents</legend><div class="seg" role="group" aria-label="Messages between agents">' +
        '<button type="button" data-ac-new-mode="approve" aria-pressed="true">Approve each</button><button type="button" data-ac-new-mode="auto" aria-pressed="false">Auto</button></div>' +
        '<p class="meta" data-ac-new-note>You see each message one agent sends another before it is sent.</p></fieldset>' +
        '<p class="due-over" id="ac-new-err" role="alert"></p>' +
        '<div class="s-b82508e"><button type="button" class="btn quiet" data-ac-cancel>Cancel</button><button type="submit" class="btn primary">Start chat</button></div></form>';
      newDialog.showModal();
      newDialog.querySelector("[name=name]").focus();
    }
    /* field: { label, max, note } makes it one line (a role, a name) instead of a message box;
       field.choices ([{ value, label, disabled }]) makes it a select with text as the current value. */
    function editDialog(title, text, label, done, field) {
      var box = !field ? '<textarea class="field ac-edit-box" name="body" rows="6" aria-label="Message">' + NM.esc(text) + "</textarea>"
        : field.choices ? '<select class="field" name="body" aria-label="' + NM.esc(field.label) + '">' + field.choices.map(function (c) {
          return '<option value="' + NM.esc(c.value) + '"' + (c.value === text ? " selected" : "") + (c.disabled ? " disabled" : "") + ">" + NM.esc(c.label) + "</option>";
        }).join("") + "</select>"
        : '<input class="field" name="body" aria-label="' + NM.esc(field.label) + '" maxlength="' + field.max + '" autocomplete="off" value="' + NM.esc(text) + '">';
      if (field && field.note) box += '<p class="meta">' + NM.esc(field.note) + "</p>";
      newDialog.innerHTML = '<form id="ac-edit-form" class="as-form"><h2 class="h2 u-text-18">' + NM.esc(title) + "</h2>" + box +
        '<p class="due-over" id="ac-edit-err" role="alert"></p>' +
        '<div class="s-b82508e"><button type="button" class="btn quiet" data-ac-cancel>Cancel</button><button type="submit" class="btn primary">' + NM.esc(label) + "</button></div></form>";
      newDialog.nmDone = done;
      newDialog.showModal();
      newDialog.querySelector("[name=body]").focus();
    }
    function editRole(agent) {
      editDialog("Role for " + agent.name, agent.role || "", "Save role", function (role) {
        return NM.server.agentSessions.update(agent.id, { role: role }).then(function () {
          NM.toast((role ? "Role saved: " : "Role removed: ") + agent.name);
          return sessions.load();
        }).then(function () { loadList(); loadView(); });
      }, { label: "Role", max: 120, note: "Sent with every message, so it knows its job. Takes effect from its next answer." });
    }
    /* Only the person on this computer changes agents, and only when another runtime is installed. */
    function canSwitchRuntime() {
      var d = sessions.data();
      return !!(d && d.can_manage && (d.runtimes || []).filter(function (r) { return r.available; }).length > 1);
    }
    function changeRuntime(agent) {
      var runtimes = sessions.data().runtimes || [];
      var choices = runtimes.map(function (r) { return { value: r.runtime, label: r.label + (r.available ? "" : " (not installed)"), disabled: !r.available }; });
      editDialog("Runtime for " + agent.name, agent.runtime, "Switch runtime", function (runtime) {
        if (runtime === agent.runtime) return Promise.resolve();
        return NM.server.agentSessions.update(agent.id, { runtime: runtime }).then(function (v) {
          NM.toast("Runtime changed: " + agent.name + " now runs on " + v.runtime_label);
          return sessions.load();
        }).then(function () { loadList(); loadView(); });
      }, { label: "Runtime", choices: choices, note: "It starts a new session without the old one's memory: each chat's recent messages go with its first answer there. A model chosen for the old runtime is cleared." });
    }
    function askSendWaiting(c, switchTo) {
      var n = c.waiting;
      newDialog.innerHTML = '<h2 class="h2 u-text-18">' + NM.esc(switchQuestion(n)) + "</h2>" +
        '<p class="meta u-my-8-12">From now on, messages between the agents in ' + NM.esc(c.title) + " go straight through.</p>" +
        '<div class="s-b82508e"><button type="button" class="btn" data-ac-auto="keep">Keep them waiting</button>' +
        '<button type="button" class="btn primary" data-ac-auto="send">Send them</button></div>';
      newDialog.nmSwitch = switchTo;
      newDialog.showModal();
    }
    newDialog.addEventListener("click", function (e) {
      var btn = e.target.closest("button");
      if (!btn) return;
      if (btn.hasAttribute("data-ac-cancel")) { newDialog.close(); return; }
      if (btn.hasAttribute("data-ac-auto")) { newDialog.close(); newDialog.nmSwitch(btn.getAttribute("data-ac-auto") === "send"); return; }
      if (btn.hasAttribute("data-ac-full")) { newDialog.close(); newDialog.nmFull(); return; }
      if (btn.hasAttribute("data-ac-new-mode")) {
        var auto = btn.getAttribute("data-ac-new-mode") === "auto";
        newDialog.querySelectorAll("[data-ac-new-mode]").forEach(function (b) { b.setAttribute("aria-pressed", String(b === btn)); });
        newDialog.querySelector("[data-ac-new-note]").textContent = MODE_WORDS[auto ? "auto" : "approve"][1];
      }
    });
    newDialog.addEventListener("submit", function (e) {
      e.preventDefault();
      var form = e.target, go = form.querySelector("[type=submit]");
      if (form.id === "ac-edit-form" || form.id === "ac-decline-form") {
        go.disabled = true;
        newDialog.nmDone((form.elements.body || form.elements.reason).value.trim()).then(function () { newDialog.close(); }, function (err) { go.disabled = false; document.getElementById("ac-edit-err").textContent = err.message; });
        return;
      }
      var picked = Array.prototype.map.call(form.querySelectorAll("[name=members]:checked"), function (i) { return i.value; });
      var mode = form.querySelector("[data-ac-new-mode][aria-pressed=true]").getAttribute("data-ac-new-mode");
      var err = document.getElementById("ac-new-err");
      if (!picked.length) { err.textContent = "Pick at least one agent."; return; }
      go.disabled = true;
      NM.server.agentChats.create({ name: form.elements.name.value.trim(), members: picked, mode: mode }).then(function (chat) {
        newDialog.close();
        NM.toast("Started: " + chat.title);
        return loadList().then(function () { open(chat.id); });
      }).catch(function (x) { go.disabled = false; err.textContent = x.message; });
    });

    /* ---------------- clicks ---------------- */
    function did(btn, promise, toast, undo) {
      btn.disabled = true;
      return promise.then(function () { if (toast) NM.toast(toast, undo); return loadView(); }).catch(function (err) { btn.disabled = false; NM.showError(err); });
    }
    function heldPost(messageId) { return postOf(messageId); }
    function heldTo(p) { return p.recipients.map(function (r) { return r.name; }).join(", "); }
    function sentText(p, body) { return "Sent to " + heldTo(p) + ": " + NM.plainTitle(body).slice(0, 60); }
    /* Archive leaves the chat, as Gmail does; Undo brings it back where it was. */
    function archive(c) {
      return NM.server.agentChats.update(c.id, { archived: true }).then(function () {
        NM.toast("Archived: " + c.title, function () { return restore(c.id, c.title, true); });
        return loadList().then(function () { if (openId === c.id) back(); });
      }).catch(NM.showError);
    }
    /* ``button`` (if any) stays disabled while the restore runs and comes back if it fails. */
    function restore(id, title, quiet, button) {
      return NM.server.agentChats.update(id, { archived: false }).then(function () {
        if (!quiet) NM.toast("Restored: " + title);
        return loadList().then(function () { return open(id); });
      }).catch(function (err) {
        if (button) button.disabled = false;
        NM.showError(err);
      });
    }
    /* Every message waiting for the person, across chats, so a few agents never mean opening each chat. */
    function queueHtml() {
      var held = lists.held || [];
      if (!held.length) return "";
      var all = held.length > 1 ? '<button type="button" class="btn quiet" data-ac-send-all>Send all ' + held.length + "</button>" : "";
      return '<section class="ac-queue" aria-labelledby="h-ac-queue"><div class="ac-queue-head"><h3 class="meta" id="h-ac-queue">Waiting for you (' + held.length + ")</h3>" + all + "</div>" +
        held.map(function (h) {
          var id = NM.esc(h.message_id);
          var group = h.chat_id.indexOf("group:") === 0 ? " · " + NM.esc(h.chat_title) : "";
          return '<div class="ac-queue-item"><button type="button" class="ac-queue-where meta" data-ac-goto="' + NM.esc(h.chat_id) + '" title="Open ' + NM.esc(h.chat_title) + '">' +
            NM.esc(h.author) + " → " + NM.esc(h.to) + group + "</button>" +
            '<p class="ac-queue-body">' + NM.esc(NM.plainTitle(h.body)) + "</p>" +
            (h.hop_limit ? '<p class="meta">' + HOP_LIMIT + "</p>" : "") +
            '<span class="hstack"><button type="button" class="btn" data-ac-q-send="' + id + '">Send</button>' +
            '<button type="button" class="btn quiet" data-ac-q-decline="' + id + '">Don\'t send</button></span></div>';
        }).join("") + "</section>";
    }
    function heldItem(id) { return (lists.held || []).filter(function (h) { return h.message_id === id; })[0]; }
    function afterHeld() { loadList(); if (view) loadView(); }
    /* Don't send asks why, as an approval tool does: the reason reaches the agent, so it does not try the same again. */
    function declineDialog(id, author, to) {
      newDialog.innerHTML = '<form id="ac-decline-form" class="as-form"><h2 class="h2 u-text-18">' + NM.esc("Don't send " + author + "'s message to " + to + "?") + "</h2>" +
        '<label class="meta" for="ac-decline-reason">Tell ' + NM.esc(author) + " why (optional)</label>" +
        '<textarea class="field" id="ac-decline-reason" name="reason" rows="3" maxlength="500" aria-label="Reason"></textarea>' +
        '<p class="due-over" id="ac-edit-err" role="alert"></p>' +
        '<div class="s-b82508e"><button type="button" class="btn quiet" data-ac-cancel>Cancel</button><button type="submit" class="btn primary">Don\'t send</button></div></form>';
      newDialog.nmDone = function (reason) {
        return NM.server.agentChats.decline(id, reason).then(function () {
          NM.toast("Not sent: " + author + "'s message to " + to);
          afterHeld();
        });
      };
      newDialog.showModal();
      newDialog.querySelector("textarea").focus();
    }
    function archivedRow(c) {
      return '<div class="ac-archived-row"><span class="ac-row-title">' + NM.esc(c.title) + '</span><button type="button" class="btn quiet" data-ac-restore="' + NM.esc(c.id) + '" data-title="' + NM.esc(c.title) + '" aria-label="Restore ' + NM.esc(c.title) + '">Restore</button></div>';
    }
    /* An answer kept as a note or a task, so it can be found and tracked outside the chat. */
    var SAVED_TITLE_CHARS = 120;
    function saveMenu(anchor, p) {
      var menu = document.createElement("div"), box = anchor.getBoundingClientRect();
      menu.className = "menu"; menu.setAttribute("role", "menu"); menu.setAttribute("aria-label", "Save answer from " + p.author);
      menu.innerHTML = [["note", "As a note"], ["task", "As a task"]].map(function (a) {
        return '<button type="button" role="menuitem" class="menu-item" data-ac-pick="' + a[0] + '"><span>' + a[1] + "</span></button>";
      }).join("");
      var stop = NM.popover(menu, { anchor: anchor, at: function (m) { return { left: box.left, top: box.bottom + 4 }; } });
      menu.addEventListener("click", function (e) {
        var pick = e.target.closest("[data-ac-pick]");
        if (!pick) return;
        stop(true);
        var item = {
          title: NM.agentNotices.firstLine(p.body, SAVED_TITLE_CHARS) || "Answer from " + p.author,
          body: p.body + "\n\n---\n*Saved from a chat with " + p.author + " on " + p.created_at.slice(0, 10) + ".*",
          is_task: pick.getAttribute("data-ac-pick") === "task",
          idempotency_key: NM.uniqueKey(),
        };
        NM.server.items.create(item).then(function (it) {
          NM.toast(NM.addedText(it), function () { NM.itemActions.run("archive", [it.id]); });
          NM.refreshNav();
        }).catch(function (err) { NM.reportError(err); });
      });
    }
    function switchMode(btn, mode) {
      var c = view.chat;
      if (mode === c.mode) return;
      var switchTo = function (sendWaiting) {
        return did(btn, NM.server.agentChats.update(c.id, { mode: mode, send_waiting: sendWaiting }), MODE_WORDS[mode][0] + ": " + c.title).then(loadList);
      };
      if (mode === "auto" && c.waiting) askSendWaiting(c, switchTo);
      else switchTo(false);
    }
    // The chip opens the two choices, each with what it does; picking one runs the data-ac-mode switch.
    /* Choices each with what it does, the current one checked and focused. ``opts.note`` sits above
       them; ``opts.above`` opens it over a control at the foot of the page, aligned to its left. */
    function radioMenu(anchor, label, choices, onPick, opts) {
      var note = opts && opts.note, above = !!(opts && opts.above);
      var menu = document.createElement("div"), box = anchor.getBoundingClientRect();
      menu.className = "menu ac-mode-menu"; menu.setAttribute("role", "menu"); menu.setAttribute("aria-label", label);
      menu.innerHTML = (note ? '<p class="meta ac-menu-note">' + NM.esc(note) + "</p>" : "") + choices.map(function (ch, i) {
        return '<button type="button" role="menuitemradio" aria-checked="' + !!ch.checked + '" class="menu-item" data-ac-choice="' + i + '"><span><b>' + NM.esc(ch.title) + "</b>" + (ch.note ? '<span class="meta">' + NM.esc(ch.note) + "</span>" : "") + "</span></button>";
      }).join("");
      var stop = NM.popover(menu, { anchor: anchor, at: function (m) {
        return above ? { left: Math.max(8, Math.min(box.left, window.innerWidth - m.offsetWidth - 8)), top: Math.max(8, box.top - m.offsetHeight - 4) }
          : { left: Math.max(8, box.right - m.offsetWidth), top: box.bottom + 4 };
      } });
      menu.addEventListener("click", function (e) {
        var pick = e.target.closest("[data-ac-choice]");
        if (!pick) return;
        stop(true);
        onPick(choices[Number(pick.getAttribute("data-ac-choice"))].value);
      });
      var first = menu.querySelector('[aria-checked="true"]') || menu.querySelector(".menu-item");
      if (first) first.focus();
    }
    function modeMenu(anchor) {
      var c = view.chat;
      radioMenu(anchor, "Messages between agents", ["approve", "auto"].map(function (m) {
        return { value: m, title: MODE_WORDS[m][0], note: MODE_WORDS[m][1], checked: c.mode === m };
      }), function (mode) { switchMode(anchor, mode); });
    }
    function liveNote(agent) {
      return agent.switches_live || agent.state === "stopped" ? "" : "Changing it restarts " + agent.name + "; it keeps its session.";
    }
    function permissionsMenu(anchor) {
      var agent = directAgent();
      var modes = agent.modes && agent.modes.length ? agent.modes : NM.agentSessions.modes();
      radioMenu(anchor, "Permissions for " + agent.name, modes.map(function (m) {
        return { value: m, title: NM.agentSessions.modeLabel(m), note: NM.agentSessions.modeNote(m, agent), checked: agent.permission_mode === m };
      }), function (mode) {
        if (mode === agent.permission_mode) return;
        if (mode === "full") confirmFullAccess(agent, anchor);
        else changeAgent(anchor, agent, { permission_mode: mode }, "Permissions changed for " + agent.name + ": " + NM.agentSessions.modeLabel(mode));
      }, { above: true, note: liveNote(agent) });
    }
    function modelMenu(anchor) {
      var agent = directAgent();
      var choices = agent.models.map(function (m) { return { value: m.id, title: m.name, note: m.description, checked: agent.model === m.id }; });
      // The provider's own default, unless its list names one (Claude Code's "default").
      if (!agent.models.some(function (m) { return m.id === "default"; })) choices.unshift({ value: "", title: "Default model", note: "Whatever " + agent.runtime_label + " uses unless told otherwise.", checked: !agent.model });
      if (agent.model && !agent.models.some(function (m) { return m.id === agent.model; })) choices.push({ value: agent.model, title: agent.model, note: "Set in its settings.", checked: true });
      radioMenu(anchor, "Model for " + agent.name, choices, function (model) {
        if (model === (agent.model || "")) return;
        var name = NM.agentSessions.modelName({ model: model, models: agent.models });
        changeAgent(anchor, agent, { model: model }, "Model changed for " + agent.name + ": " + name);
      }, { above: true, note: liveNote(agent) || (agent.state === "stopped" ? "" : "From its next answer.") });
    }
    function changeAgent(btn, agent, body, words) {
      return did(btn, NM.server.agentSessions.update(agent.id, body), words).then(function () { return sessions.load(); }).then(paintHead);
    }
    /* Full access is the one mode that lets it run anything; it is asked once, naming the agent. */
    function confirmFullAccess(agent, anchor) {
      newDialog.innerHTML = '<h2 class="h2 u-text-18">Give ' + NM.esc(agent.name) + " full access?</h2>" +
        '<p class="meta u-my-8-12">' + NM.esc(NM.agentSessions.modeNote("full", agent)) + "</p>" +
        '<div class="s-b82508e"><button type="button" class="btn" data-ac-cancel>Keep ' + NM.esc(NM.agentSessions.modeLabel(agent.permission_mode)) + "</button>" +
        '<button type="button" class="btn primary" data-ac-full>Give full access</button></div>';
      newDialog.nmFull = function () { changeAgent(anchor, agent, { permission_mode: "full" }, "Permissions changed for " + agent.name + ": Full access"); };
      newDialog.showModal();
    }
    function chatMenu(anchor) {
      var c = view.chat, items = [];
      var agent = c.kind === "direct" ? sessions.byId(c.members[0].agent_id) : null;
      if (agent && agent.state !== "stopped") items.push(["restart", "Restart"]);
      if (agent && agent.attach_command) items.push(["attach", "Open in terminal"]);
      if (agent && sessions.data() && sessions.data().can_manage) items.push(["role", agent.role ? "Change role" : "Set role"]);
      if (agent && canSwitchRuntime()) items.push(["runtime", "Change runtime"]);
      // Agents answering each other can be held; a chat with one agent has its Stop instead.
      if (c.kind !== "direct" && !c.paused) items.push(["pause", "Pause"]);
      items.push(["search", "Search this chat"]);
      if (view.posts.length) items.push(["export", "Export as Markdown"]);
      if (c.kind === "group") items.push(["rename", "Rename"]);
      items.push([c.archived ? "restore" : "archive", c.archived ? "Restore" : "Archive"]);
      if (agent && sessions.data() && sessions.data().can_manage) items.push(["delete", "Delete agent"]);
      if (!items.length) { NM.toast("Nothing more to do here"); return; }
      var menu = document.createElement("div"), box = anchor.getBoundingClientRect();
      menu.className = "menu"; menu.setAttribute("role", "menu"); menu.setAttribute("aria-label", "Actions for " + c.title);
      menu.innerHTML = items.map(function (a) { return '<button type="button" role="menuitem" class="menu-item" data-ac-pick="' + a[0] + '"><span>' + NM.esc(a[1]) + "</span></button>"; }).join("");
      var stop = NM.popover(menu, { anchor: anchor, at: function (m) { return { left: box.right - m.offsetWidth, top: box.bottom + 4 }; } });
      menu.addEventListener("click", function (e) {
        var pick = e.target.closest("[data-ac-pick]");
        if (!pick) return;
        stop(false);
        var choice = pick.getAttribute("data-ac-pick");
        if (choice === "restart") sessions.act(null, "restart", agent.id);
        else if (choice === "attach") sessions.attach(agent.id);
        else if (choice === "delete") sessions.confirmDelete(agent.id);
        else if (choice === "role") editRole(agent);
        else if (choice === "runtime") changeRuntime(agent);
        else if (choice === "export") {
          var link = document.createElement("a");
          // A link, not a call: the browser downloads the file the server names.
          link.href = "/api/ui/agent-chats/" + encodeURIComponent(c.id) + "/export";
          link.download = "";
          document.body.appendChild(link);
          link.click();
          link.remove();
          NM.toast("Exported: " + c.title);
        } else if (choice === "search") {
          // On a phone the list holds the search box; the chat stays open behind it.
          root.setAttribute("data-view", "list");
          setScope({ id: c.id, title: c.title });
          var box = listHost.querySelector("[data-ac-search]");
          box.focus();
          if (searching()) runSearch();
        }
        else if (choice === "rename") editDialog("Rename " + c.title, c.title, "Rename", function (name) {
          return NM.server.agentChats.update(c.id, { name: name }).then(function () { NM.toast("Renamed: " + name); loadList(); loadView(); });
        }, { label: "Name", max: 80 });
        else if (choice === "pause") {
          NM.server.agentChats.update(c.id, { paused: true }).then(function () {
            NM.toast("Paused: " + c.title, function () { return NM.server.agentChats.update(c.id, { paused: false }).then(loadView); });
            loadList(); loadView();
          }).catch(NM.showError);
        }
        else if (choice === "archive") archive(c);
        else restore(c.id, c.title);
      });
    }
    root.addEventListener("click", function (e) {
      var btn = e.target.closest("button");
      if (!btn) return;
      if (btn.hasAttribute("data-chat")) { open(btn.getAttribute("data-chat")); return; }
      if (btn.hasAttribute("data-ac-hit")) {
        var post = btn.getAttribute("data-ac-hit");
        open(btn.getAttribute("data-ac-hit-chat")).then(function () { reveal(post); });
        return;
      }
      if (btn.hasAttribute("data-ac-unscope")) { setScope(null); runSearch(); listHost.querySelector("[data-ac-search]").focus(); return; }
      if (btn.hasAttribute("data-ac-restore")) { btn.disabled = true; restore(btn.getAttribute("data-ac-restore"), btn.getAttribute("data-title"), false, btn); return; }
      if (btn.hasAttribute("data-ac-new-chat")) { newChat(); return; }
      if (btn.hasAttribute("data-ac-new-agent")) { sessions.newAgent(); return; }
      if (btn.hasAttribute("data-ac-goto")) { open(btn.getAttribute("data-ac-goto")); return; }
      if (btn.hasAttribute("data-ac-q-send")) {
        var qh = heldItem(btn.getAttribute("data-ac-q-send"));
        btn.disabled = true;
        NM.server.agentChats.approve([qh.message_id]).then(function () {
          NM.toast("Sent to " + qh.to + ": " + NM.plainTitle(qh.body).slice(0, 60));
          afterHeld();
        }).catch(function (err) { btn.disabled = false; NM.showError(err); });
        return;
      }
      if (btn.hasAttribute("data-ac-q-decline")) { var dh = heldItem(btn.getAttribute("data-ac-q-decline")); declineDialog(dh.message_id, dh.author, dh.to); return; }
      if (btn.hasAttribute("data-ac-send-all")) {
        var ids = lists.held.map(function (h) { return h.message_id; });
        btn.disabled = true;
        NM.server.agentChats.approve(ids).then(function () {
          NM.toast("Sent " + ids.length + " waiting messages");
          afterHeld();
        }).catch(function (err) { btn.disabled = false; NM.showError(err); });
        return;
      }
      if (btn.hasAttribute("data-ac-retry")) { loadView(true); return; }
      if (btn.hasAttribute("data-ac-copy-path")) { var path = btn.getAttribute("data-ac-copy-path"); NM.copyText(path, "Copied: " + path); return; }
      if (!view) return;
      var c = view.chat;
      if (btn.hasAttribute("data-ac-back")) back();
      else if (btn.hasAttribute("data-ac-switch-runtime")) changeRuntime(sessions.byId(c.members[0].agent_id));
      else if (btn.hasAttribute("data-ac-pill")) { var log = chatHost.querySelector(".ac-log"); log.scrollTop = log.scrollHeight; unseen = 0; paintPill(); }
      else if (btn.hasAttribute("data-ac-jump")) jump(btn.getAttribute("data-ac-jump"));
      else if (btn.hasAttribute("data-ac-save")) saveMenu(btn, postOf(btn.getAttribute("data-ac-save")));
      else if (btn.hasAttribute("data-ac-reply")) { replyTo = btn.getAttribute("data-ac-reply"); paintReply(); chatHost.querySelector(".ac-box").focus(); }
      else if (btn.hasAttribute("data-ac-unreply")) { replyTo = null; paintReply(); }
      else if (btn.hasAttribute("data-ac-older")) {
        btn.disabled = true;
        loadEarlier().catch(function (err) { btn.disabled = false; NM.showError(err); });
      } else if (btn.hasAttribute("data-ac-resume")) did(btn, NM.server.agentChats.update(c.id, { paused: false }), "Resumed: " + c.title);
      else if (btn.hasAttribute("data-ac-act")) sessions.act(btn, btn.getAttribute("data-ac-act"), c.members[0].agent_id);
      else if (btn.hasAttribute("data-ac-more")) chatMenu(btn);
      else if (btn.hasAttribute("data-ac-mode-menu")) modeMenu(btn);
      else if (btn.hasAttribute("data-ac-ask")) {
        var allow = btn.getAttribute("data-ac-allow") === "true";
        btn.closest(".ac-ask").querySelectorAll("button").forEach(function (b) { b.disabled = true; });
        did(btn, NM.server.agentChats.answerAsk(c.id, btn.getAttribute("data-ac-ask"), allow), (allow ? "Allowed: " : "Denied: ") + btn.getAttribute("data-ac-label"));
      }
      else if (btn.getAttribute("data-ac-tool") === "mode") permissionsMenu(btn);
      else if (btn.getAttribute("data-ac-tool") === "model") modelMenu(btn);
      else if (btn.hasAttribute("data-ac-send")) {
        var id = btn.getAttribute("data-ac-send"), p = heldPost(id);
        did(btn, NM.server.agentChats.approve([id]), sentText(p, p.body)).then(loadList);
      } else if (btn.hasAttribute("data-ac-decline")) {
        var did2 = btn.getAttribute("data-ac-decline"), held = heldPost(did2);
        declineDialog(did2, held.author, heldTo(held));
      } else if (btn.hasAttribute("data-ac-edit")) {
        var eid = btn.getAttribute("data-ac-edit"), ep = heldPost(eid);
        editDialog("Edit before sending", ep.body, "Send", function (body) {
          return NM.server.agentChats.sendEdited(eid, body).then(function () { NM.toast(sentText(ep, body)); loadView(); loadList(); });
        });
      } else if (btn.hasAttribute("data-ac-q-edit")) {
        editingQueued = btn.getAttribute("data-ac-q-edit");
        editingBody = postOf(editingQueued).body;
        paintQueued(true);
        var area = chatHost.querySelector(".ac-q-form textarea");
        area.focus();
        area.setSelectionRange(area.value.length, area.value.length);
      } else if (btn.hasAttribute("data-ac-q-cancel")) { editingQueued = null; paintQueued(true); }
      else if (btn.hasAttribute("data-ac-detail")) {
        var list = btn.nextElementSibling, opened = btn.getAttribute("aria-expanded") === "true";
        btn.setAttribute("aria-expanded", String(!opened));
        list.hidden = opened;
      } else if (btn.hasAttribute("data-ac-stop")) sessions.act(btn, "stopAnswer", btn.getAttribute("data-ac-stop"), "Stopped the answer: ");
      else if (btn.hasAttribute("data-ac-stop-all")) {
        did(btn, NM.server.agentChats.stopAnswers(openId), "Stopped all answers in " + view.chat.title);
      } else if (btn.hasAttribute("data-ac-send-now")) {
        var first = view.queued[0];
        did(btn, NM.server.agentChats.sendNow(openId), "Stopped and sent now: " + NM.plainTitle(first ? first.body : "").slice(0, 60));
      } else if (btn.hasAttribute("data-ac-q-remove")) {
        // Undo puts it back in the chat it was removed from, even if another chat is open by then.
        var rid = btn.getAttribute("data-ac-q-remove"), rp = postOf(rid), fromChat = openId;
        did(btn, NM.server.agentChats.removeQueued(rid), "Removed from queue: " + NM.plainTitle(rp.body).slice(0, 60), function () {
          return NM.server.agentChats.post(fromChat, { body: rp.body, reply_to: rp.reply_to }).then(function () { if (fromChat === openId) return loadView(); });
        });
      } else if (btn.hasAttribute("data-ac-again")) {
        var ap = view.posts.filter(function (x) { return x.id === btn.getAttribute("data-ac-again"); })[0];
        did(btn, NM.server.agentChats.post(openId, { body: ap.body, reply_to: ap.reply_to }), "");
      }
    });
    function saveQueued(form) {
      var id = form.getAttribute("data-ac-q-form"), body = form.querySelector("textarea").value.trim();
      if (!body) return;
      form.querySelector("[type=submit]").disabled = true;
      NM.server.agentChats.editQueued(id, body).then(function () {
        editingQueued = null;
        NM.toast("Changed: " + NM.plainTitle(body).slice(0, 60));
        return loadView();
      }).catch(function (err) {
        editingQueued = null;
        // 409: the agent started on it, so it left the queue for the chat.
        if (err.status === 409) NM.toast("Already started on: " + NM.plainTitle(body).slice(0, 60));
        else NM.showError(err);
        return loadView();
      });
    }
    root.addEventListener("submit", function (e) {
      if (e.target.hasAttribute("data-ac-q-form")) { e.preventDefault(); saveQueued(e.target); return; }
      if (!e.target.classList.contains("ac-compose")) return;
      e.preventDefault();
      send(e.target);
    });
    root.addEventListener("keydown", function (e) {
      var box = e.target.closest && e.target.closest(".ac-box");
      // The @ list handles Enter, Tab and Escape first while it is open.
      if (!box || e.defaultPrevented) return;
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(box.form); }
      else if (e.key === "Escape" && replyTo) { replyTo = null; paintReply(); }
    });
    // An answer's stored steps load the first time its "n steps" line opens.
    root.addEventListener("toggle", function (e) {
      var box = e.target;
      if (box.hasAttribute && box.hasAttribute("data-ac-archived")) { archivedOpen = box.open; return; }
      if (!box.open || !box.hasAttribute || !box.hasAttribute("data-ac-steps") || box.dataset.loaded) return;
      box.dataset.loaded = "1";
      var list = box.querySelector("ol");
      NM.server.agentChats.steps(box.getAttribute("data-ac-steps")).then(function (r) {
        list.innerHTML = r.items.map(stepHtml).join("");
      }, function (err) { delete box.dataset.loaded; list.innerHTML = '<li class="due-over">' + NM.esc(err.message) + "</li>"; });
    }, true);
    root.addEventListener("input", function (e) {
      if (!e.target.classList.contains("ac-box")) return;
      e.target.style.height = "auto";
      e.target.style.height = Math.min(e.target.scrollHeight, 200) + "px";
    });
    root.addEventListener("scroll", function (e) {
      if (!e.target.classList || !e.target.classList.contains("ac-log")) return;
      var log = e.target;
      if (unseen && log.scrollHeight - log.scrollTop - log.clientHeight < AT_BOTTOM) { unseen = 0; paintPill(); }
    }, true);
    window.addEventListener("popstate", function (e) {
      var id = e.state && e.state.chat;
      if (id) open(id, { fromHistory: true });
      else { openId = null; view = null; paintedId = null; root.setAttribute("data-view", "list"); paintList(); }
    });
    window.addEventListener("pagehide", function () { if (ticker) { clearInterval(ticker); ticker = null; } });

    NM.onLive("agent_chat", function (ev) {
      soon("list", loadList);
      if (ev && ev.chat === openId) soon("view", loadView);
    });
    NM.onLive("agent_session", function () { sessions.load().then(function () { if (view) { paintHead(); tick(); } }); soon("list", loadList); });
    NM.onLive("agent_progress", onProgress);
    // After a gap in the live stream (sleep, a dropped connection, a restart) the chats are read again.
    NM.live.background.push(function () { soon("list", loadList); if (openId) soon("view", loadView); });

    var start = new URLSearchParams(location.search).get("chat");
    function load() {
      return sessions.load().catch(function () { return null; }).then(function () {
        return loadList().then(function () { if (start && !openId) open(start, { replace: true }); else if (openId) loadView(); });
      });
    }
    /* On a phone an open chat takes exactly the screen under the page header, however that header wraps,
       so the chat scrolls and the page does not. Whatever sits below it (the page's own bottom room) is kept. */
    function fitPhone() {
      root.style.removeProperty("--ac-h");
      if (NM.atLeast("panes").matches || root.getAttribute("data-view") !== "chat" || root.hidden) return;
      var top = root.getBoundingClientRect().top + window.scrollY;
      var below = document.documentElement.scrollHeight - (top + root.offsetHeight);
      root.style.setProperty("--ac-h", Math.max(window.innerHeight - top - below, 320) + "px");
    }
    new MutationObserver(fitPhone).observe(root, { attributes: true, attributeFilter: ["data-view", "hidden"] });
    window.addEventListener("resize", fitPhone);
    if (seenBefore()) { root.hidden = false; listHost.innerHTML = '<div class="empty">Loading…</div>'; }
    if (opts && opts.autoload !== false) load();
    return { load: load, any: any, seenBefore: seenBefore, canManage: canManage, newAgent: function () { sessions.newAgent(); } };
  }

  NM.agentChats = { hasTag: hasTag, switchQuestion: switchQuestion, statusLine: statusLine, noAnswer: noAnswer, previewText: previewText, waitingText: waitingText, worstStatus: worstStatus, mount: mount };
})();
