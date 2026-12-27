/* Agents page › Chats: the Agents | Groups | Runs lists, then one agent's or one group's conversations.
   The rows of Runs are drawn by agentruns.js.
   agentchats.js opens a conversation in its chat pane; this draws three parts of the list pane (the tabs
   or a page's header, the add button beside the search box, and the rows), keeps the search box's words
   right for what it searches, starts new conversations and keeps each running conversation's CPU and
   memory up to date from the live stream. */
(function () {
  "use strict";
  var NM = window.NM;
  var W = NM.agentChatWords;
  var TAB_KEY = "nm.agentDirectory.tab";
  // States in which a card says "n of m running" instead of the agent's state.
  var BUSY = { idle: true, working: true };

  var TABS = ["agents", "groups", "runs"];
  function storedTab() { try { var t = sessionStorage.getItem(TAB_KEY); return TABS.indexOf(t) < 0 ? "agents" : t; } catch (e) { return "agents"; } }
  function keepTab(t) { try { sessionStorage.setItem(TAB_KEY, t); } catch (e) { /* private mode: the tab resets on reload */ } }

  /* The readings of one live event, summed per agent and per conversation (a group's conversation runs
     one copy per member). */
  function sums(list) {
    var byAgent = {}, byChat = {};
    (list || []).forEach(function (a) {
      byAgent[a.agent] = { cpu_percent: a.cpu_percent, memory_bytes: a.memory_bytes };
      a.conversations.forEach(function (c) {
        var s = byChat[c.chat] || (byChat[c.chat] = { cpu_percent: 0, memory_bytes: 0 });
        s.cpu_percent += c.cpu_percent;
        s.memory_bytes += c.memory_bytes;
      });
    });
    return { agent: byAgent, chat: byChat };
  }

  /* Where a chat lives in these lists: its group's page, or its agent's (the first one this server runs,
     for a chat between two agents), or Runs for one an automation started; null for a chat on the Other
     chats shelf. */
  function homeOf(chat) {
    if (chat.automation) return { kind: "runs", id: "runs" };
    if (chat.kind === "group" && chat.group_id) return { kind: "group", id: chat.group_id };
    var run = chat.members.filter(function (m) { return m.agent_id && m.state !== "removed"; })[0];
    return run ? { kind: "agent", id: run.agent_id } : null;
  }

  /* The last two parts of a folder, so a header never shows a whole path (its title keeps all of it). */
  function shortPath(path) {
    var parts = String(path || "").split(/[\\/]+/).filter(Boolean);
    return parts.length > 2 ? "…/" + parts.slice(-2).join("/") : path || "";
  }

  /* hosts: top (tabs, or a page's header), add (the add button's slot), search (the search box), body (rows).
     hooks: rowHtml(chat, opts), archivedRow(chat), openChat(), openPane(), archivedOpen(), open(id), changed(),
     scopeChanged(), newAgent(), newGroup() */
  function create(hosts, hooks) {
    var tab = storedTab(), at = null;
    var agents = null, groups = null, runs = null, page = null, live = null;
    // Automations whose earlier runs you asked for: read whole on every refresh, so they stay listed.
    var allRuns = {};
    var dialog = document.createElement("dialog");
    dialog.className = "panel dialog-box";
    dialog.setAttribute("aria-labelledby", "dir-new-h");
    dialog.style.setProperty("--dialog-w", "460px");
    document.body.appendChild(dialog);

    // A list a chat change skipped (it was not on screen): read again when it is shown.
    var stale = { agents: false, groups: false, runs: false };
    // An answer older than the one on show is dropped: a slow read never brings back a run you skipped.
    var runsAsked = 0, runsShown = 0;
    function loadRuns() {
      var mine = ++runsAsked;
      return Promise.all([NM.server.agentRuns.list()].concat(Object.keys(allRuns).map(function (id) {
        return NM.server.agentRuns.list(id).catch(function (err) { if (err.status !== 404) throw err; delete allRuns[id]; return { groups: [] }; });
      }))).then(function (r) {
        var whole = {};
        r.slice(1).forEach(function (v) { v.groups.forEach(function (g) { whole[g.automation_id] = g; }); });
        r[0].groups = r[0].groups.map(function (g) { return whole[g.automation_id] || g; });
        if (mine < runsShown && runs) return runs;
        runsShown = mine;
        return r[0];
      });
    }
    function load() {
      stale = { agents: false, groups: false, runs: false };
      // The page asked for; an answer for one the person has since left is not shown.
      var target = at;
      var calls = [NM.server.agentConversations.agents(), NM.server.agentGroups.view(), loadRuns()];
      if (target) calls.push(target.kind === "agent" ? NM.server.agentConversations.agent(target.id) : NM.server.agentGroups.page(target.id));
      return Promise.all(calls).then(function (r) {
        agents = r[0]; groups = r[1]; runs = r[2];
        if (at === target) page = target ? r[3] : null;
        live = null;
      }, function (err) {
        // The agent or group was deleted while open: back to the list it was on.
        if (target && at === target && err.status === 404) { at = null; return load(); }
        if (at !== target) return;
        throw err;
      });
    }
    /* A chat changed: its marks show only on what is on screen, so read that and leave the other lists for later. */
    function refresh() {
      if (!agents || !groups) return load();
      if (at) {
        var where = at;
        stale = { agents: true, groups: true, runs: true };
        return (where.kind === "agent" ? NM.server.agentConversations.agent(where.id) : NM.server.agentGroups.page(where.id)).then(function (p) {
          if (at === where) { page = p; live = null; }
        }, function (err) { if (err.status === 404) { at = null; return load(); } throw err; });
      }
      var which = tab;
      TABS.forEach(function (t) { if (t !== which) stale[t] = true; });
      return readList(which);
    }
    function readList(which) {
      stale[which] = false;
      return (which === "groups" ? NM.server.agentGroups.view() : which === "runs" ? loadRuns() : NM.server.agentConversations.agents()).then(function (v) {
        if (which === "groups") groups = v; else if (which === "runs") runs = v; else agents = v;
        live = null;
      });
    }
    // Draws at once from what it has, then again once a list a chat change skipped is read.
    function catchUp() {
      if (at || !stale[tab]) return;
      var which = tab;
      readList(which).then(function () { if (!at && tab === which) paint(); }, function () { stale[which] = true; });
    }
    function usageOf(kind, id, fallback) {
      if (live) return live[kind][id] || null;
      return fallback || null;
    }
    function usageSpan(kind, id, fallback) {
      var u = usageOf(kind, id, fallback);
      return '<span class="ac-usage" data-usage="' + kind + ":" + NM.esc(id) + '">' + NM.esc(W.usageText(u)) + "</span>";
    }
    function dot(state, mark) {
      return '<span class="as-dot as-' + NM.esc(state) + '" aria-hidden="true">' + (state === "failed" ? "✕" : mark || "") + "</span>";
    }
    function badge(n, unread) {
      var need = W.waitingText(n);
      var b = need ? '<span class="ac-badge">' + NM.esc(need) + "</span>" : "";
      var u = unread ? '<span class="ac-unread" aria-hidden="true"></span><span class="sr-only">Unread, </span>' : "";
      return [u, b];
    }
    function sep(parts) { return parts.filter(Boolean).join(" · "); }
    /* A card is marked when the chat open beside the list lives under its agent or group. */
    function current(kind, id) {
      var chat = hooks.openChat(), home = chat && homeOf(chat);
      return home && home.kind === kind && home.id === id ? ' aria-current="true"' : "";
    }
    function cardLines(top, preview, about, figuresHtml) {
      return '<span class="ac-row-text"><span class="ac-row-top">' + top + "</span>" +
        (preview ? '<span class="ac-row-bottom"><span class="meta ac-row-preview">' + preview + "</span></span>" : "") +
        (about ? '<span class="meta ac-row-where">' + about + "</span>" : "") +
        '<span class="meta ac-row-where">' + figuresHtml + "</span></span>";
    }
    /* An agent: its latest message, what it does, then one line of figures: how many of its conversations
       run and what they use, or its state when it is not running and how many conversations it has. */
    function agentRow(a) {
      var m = a.agent, parts = badge(a.waiting, a.unread), running = a.running > 0;
      var figures = running
        ? NM.esc(a.running + " of " + a.conversations + " running") + usageSpan("agent", m.agent_id, a.usage)
        : NM.esc(sep([BUSY[m.state] ? "" : m.state_text, W.conversationsLine(a.conversations, 0)]));
      var top = parts[0] + '<span class="ac-row-title">' + NM.esc(m.name) + "</span>" + parts[1] +
        '<span class="meta ac-row-when">' + NM.esc(W.when(a.last_activity_at)) + "</span>";
      return '<button type="button" class="ac-row' + (a.unread ? " unread" : "") + '" data-dir-agent="' + NM.esc(m.agent_id) + '"' + current("agent", m.agent_id) + ">" + dot(m.state || "elsewhere") +
        cardLines(top, a.preview ? NM.esc(a.preview) : "", NM.esc(sep([m.role, a.runtime_label])), figures) + "</button>";
    }
    /* A group: its latest message (or nothing), then its members and conversations, each said once. */
    function groupRow(g) {
      var parts = badge(g.waiting, g.unread);
      var names = g.members.map(function (m) { return m.name; }).join(", ");
      var preview = g.preview ? NM.esc((g.preview_author ? g.preview_author + ": " : "") + g.preview) : "";
      var top = parts[0] + '<span class="ac-row-title">' + NM.esc(g.name) + "</span>" + parts[1] +
        '<span class="meta ac-row-when">' + NM.esc(W.when(g.last_activity_at)) + "</span>";
      return '<button type="button" class="ac-row' + (g.unread ? " unread" : "") + '" data-dir-group="' + NM.esc(g.id) + '"' + current("group", g.id) + ">" + dot("group", "#") +
        cardLines(top, preview, "", NM.esc(sep([names, W.conversationsLine(g.conversations, g.running)]))) + "</button>";
    }
    /* A conversation says only what is its own: its name, its last message, and while it runs its use. */
    function conversationRow(row) {
      var note = row.running ? "Running" : row.waiting_for_room ? W.WAITS_FOR_ROOM : "";
      var usage = row.running ? usageSpan("chat", row.chat.id, row.usage) : "";
      return hooks.rowHtml(row.chat, { title: row.title, own: true, note: note, noteHtml: usage });
    }
    function tabsHtml() {
      var t = function (key, label, n) {
        return '<button type="button" class="tab" role="tab" data-dir-tab="' + key + '" aria-selected="' + (tab === key) + '">' + label + " " + n + "</button>";
      };
      var count = function (n) { return '<span class="ac-tab-count">' + n + "</span>"; };
      // Runs that wait for you show from every tab; otherwise the week's runs, like the other counts.
      var week = runs.groups.reduce(function (n, g) { return n + g.runs_this_week; }, 0);
      var waits = runs.waiting ? '<span class="ac-badge">' + runs.waiting + '<span class="sr-only"> waiting for you</span></span>' : week ? count(week) : "";
      return '<div class="tabs ink ac-dir-tabs" role="tablist" aria-label="Agents, groups or runs">' +
        t("agents", "Agents", count(agents.agents.length)) + t("groups", "Groups", count(groups.groups.length)) + t("runs", "Runs", waits) + "</div>";
    }
    function runsHtml() { return NM.agentRuns.listHtml(runs, hooks.openPane()); }
    function tabHtml() { return tab === "groups" ? groupsHtml() : tab === "runs" ? runsHtml() : agentsHtml(); }
    function groupsHtml() {
      var rows = groups.groups.map(groupRow).join("");
      var archived = groups.archived.length ? '<details class="ac-older"><summary class="meta">Archived groups (' + groups.archived.length + ")</summary>" +
        groups.archived.map(function (g) { return '<div class="ac-archived-row"><span class="ac-row-title">' + NM.esc(g.name) + '</span><button type="button" class="btn quiet" data-dir-restore-group="' + NM.esc(g.id) + '" data-title="' + NM.esc(g.name) + '">Restore</button></div>'; }).join("") + "</details>" : "";
      var none = rows || archived ? "" : '<p class="meta ac-dir-empty">No groups yet. A group lets several agents work in one conversation.</p>';
      return '<nav class="ac-rows" aria-label="Groups">' + rows + archived + none + "</nav>";
    }
    function agentsHtml() {
      var total = agents.usage ? '<p class="meta ac-dir-total">All agents: ' + usageSpan("total", "all", agents.usage) + "</p>" : "";
      var others = agents.others || [], open = hooks.openChat();
      var mine = open && others.some(function (c) { return c.id === open.id; }) ? " open" : "";
      var shelf = others.length ? '<details class="ac-older"' + mine + '><summary class="meta">Other conversations (' + others.length + ")</summary>" +
        others.map(function (c) { return hooks.rowHtml(c); }).join("") + "</details>" : "";
      return '<nav class="ac-rows" aria-label="Agents">' + agents.agents.map(agentRow).join("") + shelf + "</nav>" + total;
    }
    function pageTopHtml() {
      var isAgent = at.kind === "agent";
      var head = isAgent ? page.agent.agent.name : page.group.name;
      var lines;
      if (isAgent) {
        var m = page.agent.agent;
        lines = [NM.esc(sep([m.state_text, m.role, page.agent.runtime_label])),
          (m.workdir ? '<button type="button" class="ac-folder" data-dir-copy="' + NM.esc(m.workdir) + '" title="' + NM.esc(m.workdir) + '">' + NM.esc(shortPath(m.workdir)) + "</button>" : "") +
            (page.agent.running ? usageSpan("agent", m.agent_id, page.agent.usage) : "")];
      } else {
        lines = [NM.esc(sep([page.group.members.map(function (x) { return x.name; }).join(", "), W.conversationsLine(page.conversations.length, 0)]))];
      }
      return '<div class="ac-dir-head"><button type="button" class="ac-dir-back" data-dir-back aria-label="Back to ' + (isAgent ? "agents" : "groups") + '"><span aria-hidden="true">‹</span></button>' +
        '<h2 class="h2 ac-dir-title">' + NM.esc(head) + "</h2></div>" +
        lines.filter(Boolean).map(function (l) { return '<p class="meta ac-dir-sub">' + l + "</p>"; }).join("");
    }
    function pageBodyHtml() {
      var rows = page.conversations.map(conversationRow).join("");
      var none = rows ? "" : '<p class="meta ac-dir-empty">No conversations yet.</p>';
      var archived = page.archived.length ? '<details class="ac-older" data-ac-archived' + (hooks.archivedOpen() ? " open" : "") + '><summary class="meta">Archived (' + page.archived.length + ")</summary>" + page.archived.map(hooks.archivedRow).join("") + "</details>" : "";
      return '<nav class="ac-rows" aria-label="Conversations">' + rows + none + archived + "</nav>";
    }
    /* The open chat, when nothing in the list marks it: one line at the foot that leads to it. */
    function openLineHtml() {
      var chat = hooks.openChat();
      if (!chat || !NM.atLeast("panes").matches) return "";
      if (hosts.body.querySelector('[aria-current="true"]')) return "";
      var home = homeOf(chat);
      var where = !home ? "In Other conversations" : home.kind === "group" ? "In Groups" : home.kind === "runs" ? "In Runs" : "In Agents";
      return '<button type="button" class="ac-row ac-open-line" data-dir-reveal>' +
        '<span class="ac-row-text"><span class="ac-row-top"><span class="ac-row-title">Open: ' + NM.esc(chat.title) + "</span></span>" +
        '<span class="meta ac-row-where">' + NM.esc(where) + "</span></span></button>";
    }
    function addHtml() {
      if (at) return page && !(at.kind === "group" && page.group.archived) ? '<button type="button" class="btn" data-dir-new>+ New conversation</button>' : "";
      if (tab === "runs") return "";
      return tab === "groups" ? '<button type="button" class="btn" data-dir-new-group>+ New group</button>'
        : hooks.canAddAgent() ? '<button type="button" class="btn" data-dir-new-agent>+ New agent</button>' : "";
    }
    function searchLabel() {
      if (at && page) return "Search " + (at.kind === "agent" ? page.agent.agent.name : page.group.name) + "'s conversations";
      return "Search " + tab;
    }
    /* direction: -1 or 1 slides the rows in from that side (a tab picked, a page opened or left);
       nothing for a reload, which must not move the list. */
    function paint(direction) {
      if (!agents || !groups || !runs) { hosts.body.innerHTML = '<div class="empty">Loading…</div>'; return; }
      var onPage = !!(at && page);
      hosts.top.innerHTML = onPage ? pageTopHtml() : tabsHtml();
      hosts.add.innerHTML = addHtml();
      var box = hosts.search;
      if (box && box.placeholder !== searchLabel()) { box.placeholder = searchLabel(); box.setAttribute("aria-label", searchLabel()); }
      hosts.body.innerHTML = onPage ? pageBodyHtml() : tabHtml();
      hosts.body.insertAdjacentHTML("beforeend", openLineHtml());
      var strip = hosts.top.querySelector(".tabs.ink");
      if (strip && NM.ink) NM.ink.sync(strip, true);
      if (direction) { NM.swapIn(hosts.body, direction); if (onPage) NM.swapIn(hosts.top, direction); }
    }
    /* A tab picked: the strip's indicator slides from the old tab, the rows enter from the new tab's side. */
    function pickTab(next) {
      var strip = hosts.top.querySelector(".tabs.ink"), direction = TABS.indexOf(next) > TABS.indexOf(tab) ? 1 : -1;
      tab = next;
      keepTab(tab);
      if (!strip) { paint(); return; }
      strip.querySelectorAll("[data-dir-tab]").forEach(function (b) { b.setAttribute("aria-selected", String(b.getAttribute("data-dir-tab") === tab)); });
      NM.ink.sync(strip);
      hosts.add.innerHTML = addHtml();
      hosts.search.placeholder = searchLabel();
      hosts.search.setAttribute("aria-label", searchLabel());
      hosts.body.innerHTML = tabHtml();
      hosts.body.insertAdjacentHTML("beforeend", openLineHtml());
      NM.swapIn(hosts.body, direction);
      catchUp();
    }
    var picks = 0;
    function go(next, direction) {
      var pick = ++picks;
      at = next; page = null;
      // The page left behind has no page data now: its own buttons wait for the next paint.
      hosts.add.querySelectorAll("button").forEach(function (b) { b.disabled = true; });
      // Only the latest pick paints (a slower answer for an earlier one is dropped), its 404 recovery
      // too; dimWhile keeps the latest pick's dim.
      return NM.dimWhile(hosts.body, load()).then(function () { if (pick === picks) paint(direction); }, function (err) { if (pick === picks) NM.showError(err); });
    }

    /* Leaves an agent's or group's page and shows ``next``, a tab. */
    function showTab(next) {
      if (!at && tab === next) { paint(); return; }
      var direction = !at && TABS.indexOf(next) > TABS.indexOf(tab) ? 1 : -1;
      at = null; page = null; tab = next; keepTab(tab);
      paint(direction);
      catchUp();
    }

    /* Shows the page that holds ``chat`` (the Open line, a search hit or a link asked for it). */
    function reveal(chat) {
      var target = homeOf(chat);
      if (!target || target.kind === "runs") {
        // A chat on the Other chats shelf: back to the cards, where the shelf opens to show it. A run: its list.
        showTab(target ? "runs" : "agents");
        return Promise.resolve();
      }
      if (at && at.kind === target.kind && at.id === target.id) { paint(); return Promise.resolve(); }
      tab = target.kind === "group" ? "groups" : "agents";
      keepTab(tab);
      return go(target, 1);
    }

    /* What the search box looks in: this tab, or this page's conversations. */
    function within() { return at ? at.kind + ":" + at.id : tab; }
    /* The agents, groups or conversations whose names match ``q``, listed above the messages that do. */
    function matchesHtml(q) {
      var want = q.toLowerCase();
      function has() { return Array.prototype.some.call(arguments, function (s) { return !!s && String(s).toLowerCase().indexOf(want) >= 0; }); }
      var rows, label;
      if (at && page) {
        rows = page.conversations.filter(function (r) { return has(r.title); }).map(conversationRow);
        label = "Conversations";
      } else if (tab === "groups") {
        rows = groups.groups.filter(function (g) { return has(g.name) || g.members.some(function (m) { return has(m.name); }); }).map(groupRow);
        label = "Groups";
      } else if (tab === "runs") {
        rows = NM.agentRuns.matches(runs, has, hooks.openPane());
        label = "Runs";
      } else {
        rows = agents.agents.filter(function (a) { return has(a.agent.name, a.agent.role, a.runtime_label); }).map(agentRow);
        label = "Agents";
      }
      return rows.length ? '<p class="meta ac-dir-label">' + label + " · " + rows.length + "</p>" + rows.join("") : "";
    }

    /* ---------------- new conversation ---------------- */
    function canRemember() {
      return at.kind === "agent" ? page.agent.can_remember : page.group.remembers.length > 0;
    }
    function startDialog() {
      // The server names the conversation it would copy (archived ones too); a group's members each copy their own.
      var source = at.kind === "agent" ? page.remember_from : null;
      var remember = canRemember() && (at.kind === "group" || !!source);
      var who = at.kind === "agent" ? page.agent.agent.name : page.group.name;
      var choice = function (key, label, note, on, disabled) {
        return '<label class="ac-pick"><input type="radio" name="start" value="' + key + '"' + (on ? " checked" : "") + (disabled ? " disabled" : "") + "> <span><b>" + NM.esc(label) + '</b><br><span class="meta">' + NM.esc(note) + "</span></span></label>";
      };
      var cannot = canRemember() ? "" : '<p class="meta">' + NM.esc(at.kind === "agent" ? page.agent.runtime_label + " cannot copy a conversation yet." : "None of these agents can copy a conversation yet.") + "</p>";
      var rememberLabel = source ? "Remembering “" + source + "”" : W.NEW_CONVERSATION.remember[0];
      dialog.innerHTML = '<form class="as-form" data-dir-form><h2 class="h2 u-dialog-title" id="dir-new-h">New conversation ' + (at.kind === "agent" ? "with " : "in ") + NM.esc(who) + "</h2>" +
        '<label class="s-fae00db"><span>Title</span><input class="field" name="title" maxlength="80" autocomplete="off" placeholder="Optional" aria-describedby="dir-title-hint">' +
        '<span class="meta" id="dir-title-hint">Without one it is named after your first message.</span></label>' +
        '<fieldset class="as-field"><legend class="s-22f4c29">Start</legend>' +
        choice("fresh", W.NEW_CONVERSATION.fresh[0], W.NEW_CONVERSATION.fresh[1], true, false) +
        choice("remember", rememberLabel, W.NEW_CONVERSATION.remember[1], false, !remember) + cannot + "</fieldset>" +
        '<p class="due-over" data-dir-err role="alert"></p>' +
        '<div class="dialog-actions"><button type="button" class="btn quiet" data-dir-cancel>Cancel</button><button type="submit" class="btn primary">Start conversation</button></div></form>';
      dialog.showModal();
      dialog.querySelector("[name=title]").focus();
    }
    dialog.addEventListener("click", function (e) {
      if (e.target.closest("[data-dir-cancel]")) dialog.close();
    });
    dialog.addEventListener("submit", function (e) {
      e.preventDefault();
      var form = e.target, button = form.querySelector("[type=submit]");
      var body = { start: form.querySelector("[name=start]:checked").value };
      var title = form.elements.title.value.trim();
      if (title) body.title = title;
      button.disabled = true;
      var call = at.kind === "agent" ? NM.server.agentConversations.start(at.id, body) : NM.server.agentGroups.startConversation(at.id, body);
      call.then(function (made) {
        dialog.close();
        var fresh = made.fresh.length ? " (" + made.fresh.join(", ") + " start fresh)" : "";
        NM.toast("Started: " + (title || "New conversation") + fresh);
        return load().then(function () {
          paint();
          // The new row arrives the way a row arrives anywhere else: a short fade in from above.
          var row = hosts.body.querySelector('[data-chat="' + CSS.escape(made.chat.id) + '"]');
          if (row && !NM.reduceMotion()) row.classList.add("row-in");
          hooks.changed();
          hooks.open(made.chat.id);
        });
      }).catch(function (err) {
        button.disabled = false;
        form.querySelector("[data-dir-err]").textContent = err.message;
      });
    });

    function onClick(e) {
      var t = e.target.closest("[data-dir-tab],[data-dir-agent],[data-dir-group],[data-dir-back],[data-dir-new],[data-dir-restore-group],[data-dir-reveal],[data-dir-copy],[data-dir-new-agent],[data-dir-new-group],[data-run-more]");
      if (!t) return;
      if (t.hasAttribute("data-dir-tab")) {
        var next = t.getAttribute("data-dir-tab");
        if (next === tab) return;
        pickTab(next);
        hooks.scopeChanged();
      } else if (t.hasAttribute("data-dir-agent")) {
        go({ kind: "agent", id: t.getAttribute("data-dir-agent") }, 1).then(hooks.scopeChanged);
      } else if (t.hasAttribute("data-dir-group")) {
        go({ kind: "group", id: t.getAttribute("data-dir-group") }, 1).then(hooks.scopeChanged);
      } else if (t.hasAttribute("data-dir-back")) {
        at = null; page = null;
        paint(-1);
        catchUp();
        hooks.scopeChanged();
      } else if (t.hasAttribute("data-dir-new")) {
        startDialog();
      } else if (t.hasAttribute("data-dir-reveal")) {
        var chat = hooks.openChat();
        if (chat) reveal(chat).then(hooks.scopeChanged);
      } else if (t.hasAttribute("data-dir-copy")) {
        var path = t.getAttribute("data-dir-copy");
        NM.copyText(path, "Copied: " + path);
      } else if (t.hasAttribute("data-dir-new-agent")) {
        hooks.newAgent();
      } else if (t.hasAttribute("data-dir-new-group")) {
        hooks.newGroup();
      } else if (t.hasAttribute("data-run-more")) {
        allRuns[t.getAttribute("data-run-more")] = true;
        t.disabled = true;
        readList("runs").then(function () { paint(); }, function (err) { t.disabled = false; NM.showError(err); });
      } else {
        var id = t.getAttribute("data-dir-restore-group"), name = t.getAttribute("data-title");
        t.disabled = true;
        NM.server.agentGroups.update(id, { archived: false }).then(function () {
          NM.toast("Restored: " + name);
          return load().then(function () { paint(); });
        }).catch(function (err) { t.disabled = false; NM.showError(err); });
      }
    }
    [hosts.top, hosts.add, hosts.body].forEach(function (h) { h.addEventListener("click", onClick); });

    /* A live reading: the numbers change in place, so nothing the person is pointing at moves. */
    function onUsage(ev) {
      live = sums(ev.agents);
      var total = { cpu_percent: 0, memory_bytes: 0 };
      (ev.agents || []).forEach(function (a) { total.cpu_percent += a.cpu_percent; total.memory_bytes += a.memory_bytes; });
      live.total = { all: ev.agents && ev.agents.length ? total : null };
      [hosts.top, hosts.body].forEach(function (h) {
        h.querySelectorAll("[data-usage]").forEach(function (el) {
          var key = el.getAttribute("data-usage"), cut = key.indexOf(":");
          el.textContent = W.usageText(live[key.slice(0, cut)][key.slice(cut + 1)]);
        });
      });
    }

    return {
      load: load, refresh: refresh, paint: paint, onUsage: onUsage, reveal: reveal, showTab: showTab, within: within, matchesHtml: matchesHtml, click: onClick,
      ready: function () { return !!agents; }
    };
  }

  NM.agentDirectory = { create: create, sums: sums, homeOf: homeOf, shortPath: shortPath };
})();
