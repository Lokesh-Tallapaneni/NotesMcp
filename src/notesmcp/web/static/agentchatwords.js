/* Agents page › Chats: the words and small markup the chat list and an open chat share (statuses, previews,
   name chips, steps). No page state: agentchats.js reads them from NM.agentChatWords, and the node harness checks them. */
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
    auto: ["Auto", "Agents' messages to each other go straight through; after 20 in a row the conversation pauses."]
  };
  var STEP_MARK = { done: "✓", running: "⟳", failed: "✕", stopped: "■" };
  var STEP_WORD = { done: "done", running: "running", failed: "failed", stopped: "stopped" };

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
    // A tool call waiting for your Allow or Deny comes first: the agent stands still until you answer.
    if (chat.asking) return chat.asking.author + " asks to: " + chat.asking.label;
    var waiting = waitingLine(chat);
    if (waiting) return waiting;
    if (!chat.preview) return chat.kind === "direct" ? "No messages yet" : "";
    return (chat.preview_author && chat.kind !== "direct" ? chat.preview_author + ": " : chat.preview_author === "You" ? "You: " : "") + NM.plainTitle(chat.preview);
  }
  function switchQuestion(n) { return "Also send the " + n + " waiting message" + (n === 1 ? "" : "s") + "?"; }
  function waitingText(n) { return n ? n + " to approve" : ""; }
  function clock(iso) {
    var d = new Date(iso);
    return isNaN(d.getTime()) ? "" : NM.clockIn(d);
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
  function stepHtml(s, inner) {
    return '<li class="ac-step ac-step-' + NM.esc(s.outcome) + (s.kind === "helper" ? " ac-helper" : "") + '"><span class="ac-step-mark" aria-hidden="true">' + (STEP_MARK[s.outcome] || "·") + "</span>" +
      NM.esc(s.label) + '<span class="sr-only"> (' + (STEP_WORD[s.outcome] || NM.esc(s.outcome)) + ")</span>" + (inner || "") + "</li>";
  }
  /* A turn's steps in order, each helper agent's own tool calls folded under it; while a helper
     runs its line says what it is doing now, so you can tell it is still working. ``opened`` holds
     the helpers whose steps you opened, kept open when the live answer is drawn again. */
  function stepsHtml(list, opened) {
    var helpers = {};
    list.forEach(function (s) { if (s.kind === "helper") helpers[s.id] = []; });
    list.forEach(function (s) { if (s.parent && helpers[s.parent]) helpers[s.parent].push(s); });
    return list.filter(function (s) { return !(s.parent && helpers[s.parent]); }).map(function (s) {
      var own = helpers[s.id];
      if (!own || !own.length) return stepHtml(s);
      var now = s.outcome === "running" ? ' <span class="meta">· ' + NM.esc(own[own.length - 1].label) + "</span>" : "";
      var open = opened && opened[s.id] ? " open" : "";
      return stepHtml(s, now + '<details class="ac-helper-steps" data-ac-helper="' + NM.esc(s.id) + '"' + open + '><summary class="meta">' + stepCount(own.length) + '</summary><ol class="ac-step-list">' +
        own.map(function (c) { return stepHtml(c); }).join("") + "</ol></details>");
    }).join("");
  }
  function stepCount(n) { return n === 1 ? "1 step" : n + " steps"; }
  function stepsLine(p) {
    var steps = p.order.map(function (id) { return p.steps[id]; });
    var helpers = steps.filter(function (s) { return s.kind === "helper" && s.outcome === "running"; }).length;
    var running = steps.filter(function (s) { return s.kind !== "helper" && !s.parent && s.outcome === "running"; }).length;
    var line = stepCount(steps.length);
    if (helpers) line += ", " + helpers + (helpers === 1 ? " helper working" : " helpers working");
    if (running) line += ", " + running + " running";
    return line;
  }

  /* A running copy's CPU and memory, as Android words them: "CPU 12% · 210 MB". CPU is of one core, so
     several busy processes read above 100%. Memory under 1 GB in MB, above it in GB with one decimal. */
  function usageText(u) {
    if (!u) return "";
    var mb = u.memory_bytes / (1024 * 1024);
    var memory = mb >= 1024 ? (mb / 1024).toFixed(1) + " GB" : Math.max(1, Math.round(mb)) + " MB";
    return "CPU " + Math.round(u.cpu_percent) + "% · " + memory;
  }
  // An agent's conversations in a row: "3 conversations · 1 running".
  function conversationsLine(total, running) {
    var line = total === 1 ? "1 conversation" : total + " conversations";
    return running ? line + " · " + running + " running" : line;
  }
  var WAITS_FOR_ROOM = "Waits for another conversation to finish";
  var NEW_CONVERSATION = {
    fresh: ["Fresh", "No memory of other conversations."],
    remember: ["Remembering the last one", "Starts with a copy of it; that conversation stays as it is."]
  };

  /* A refreshed newest page joined to the older posts already shown, so reading back survives a live refresh. When the
     newest page no longer reaches what is shown (more than a page arrived), the fresh page alone is right. */
  function keepEarlier(before, fresh) {
    if (!before || !before.posts.length || !fresh.posts.length) return fresh;
    var first = fresh.posts[0].id, at = before.posts.map(function (p) { return p.id; }).indexOf(first);
    if (at <= 0) return fresh;
    var joined = Object.assign({}, fresh);
    joined.posts = before.posts.slice(0, at).concat(fresh.posts);
    joined.next_cursor = before.next_cursor;
    return joined;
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
  /* The tool call an agent waits on, with Deny and Allow. */
  function askHtml(who, a) {
    if (!a) return "";
    return '<div class="ac-ask" role="group" aria-label="' + NM.esc(who) + ' asks to use a tool"><p class="ac-ask-what"><b>' + NM.esc(who) + " asks to:</b> " + NM.esc(a.label) + "</p>" +
      (a.detail && a.detail !== a.label ? '<pre class="ac-ask-detail">' + NM.esc(a.detail) + "</pre>" : "") +
      '<div class="ac-ask-actions"><button type="button" class="btn" data-ac-ask="' + NM.esc(a.id) + '" data-ac-allow="false" data-ac-label="' + NM.esc(a.label) + '">Deny</button>' +
      '<button type="button" class="btn primary" data-ac-ask="' + NM.esc(a.id) + '" data-ac-allow="true" data-ac-label="' + NM.esc(a.label) + '">Allow</button></div></div>';
  }

  /* A message the search found: its conversation, who wrote it, and the words around the match. */
  function hitHtml(h, q) {
    return '<button type="button" class="ac-row" data-ac-hit="' + NM.esc(h.post_id) + '" data-ac-hit-chat="' + NM.esc(h.chat_id) + '"><span class="ac-row-text">' +
      '<span class="ac-row-top"><span class="ac-row-title">' + NM.esc(h.chat_title) + "</span>" + (h.archived ? '<span class="meta"> · archived</span>' : "") +
      '<span class="meta ac-row-when">' + NM.esc(when(h.created_at)) + "</span></span>" +
      '<span class="ac-row-bottom"><span class="meta ac-hit-text"><b>' + NM.esc(h.author) + ":</b> " + markMatches(h.snippet, q) + "</span></span></span></button>";
  }

  NM.agentChatWords = {
    MARK: MARK, HOP_LIMIT: HOP_LIMIT, MODE_WORDS: MODE_WORDS, hasTag: hasTag, statusLine: statusLine, noAnswer: noAnswer,
    worstStatus: worstStatus, folderName: folderName, previewText: previewText, switchQuestion: switchQuestion,
    waitingText: waitingText, clock: clock, when: when, chipColours: chipColours, nameChip: nameChip, between: between,
    bodyHtml: bodyHtml, roleHtml: roleHtml, stepHtml: stepHtml, stepsHtml: stepsHtml, stepCount: stepCount, stepsLine: stepsLine,
    usageText: usageText, conversationsLine: conversationsLine, WAITS_FOR_ROOM: WAITS_FOR_ROOM, NEW_CONVERSATION: NEW_CONVERSATION,
    keepEarlier: keepEarlier, markMatches: markMatches, hitHtml: hitHtml, askHtml: askHtml
  };
})();
