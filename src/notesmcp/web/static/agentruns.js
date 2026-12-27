/* Agents page › Runs: the runs of automations that ask an agent. This draws the rows (agentdirectory.js puts
   them in the list) and, in the chat pane, a run that has not started and what one automation did.
   A run that started is an ordinary conversation, opened by agentchats.js. */
(function () {
  "use strict";
  var NM = window.NM, esc = NM.esc;
  // A run's mark: its dot's colour and glyph, so waiting, done and skipped differ without the colour.
  var MARKS = { waiting: ["wait", ""], queued: ["starting", ""], working: ["working", ""], done: ["ok", "✓"], skipped: ["skipped", "–"], failed: ["failed", "✕"] };

  function dot(status) {
    var m = MARKS[status] || MARKS.queued;
    return '<span class="as-dot as-' + m[0] + '" aria-hidden="true">' + m[1] + "</span>";
  }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }
  function waitLine(n) { return n === 1 ? "1 waits for you" : n + " wait for you"; }
  /* The start and the end of a run in words: "41 s", "2 min 5 s". */
  function took(seconds) {
    if (seconds < 60) return seconds + " s";
    var min = Math.floor(seconds / 60), s = seconds % 60;
    return min >= 60 ? Math.floor(min / 60) + " h " + (min % 60) + " min" : min + " min" + (s ? " " + s + " s" : "");
  }

  /* A row: what started the run, then how it stands. What needs you comes first and in its colour. */
  function rowHtml(target, r, current) {
    var need = r.status === "waiting" ? r.status_text : r.asking ? "Asks you" : "";
    var rest = need ? r.agent_name || "" : r.status_text;
    return '<button type="button" class="ac-row" ' + target + (current ? ' aria-current="true"' : "") + ">" + dot(r.status) +
      '<span class="ac-row-text"><span class="ac-row-top"><span class="ac-row-title">' + esc(r.title) + '</span><span class="meta ac-row-when">' + esc(NM.agentChatWords.when(r.at)) + "</span></span>" +
      '<span class="meta ac-row-where">' + (need ? '<span class="run-need">' + esc(need) + "</span>" + (rest ? " · " : "") : "") + esc(rest) + "</span></span></button>";
  }
  function runRow(r, open) {
    var started = !!r.chat_id;
    return rowHtml(started ? 'data-chat="' + esc(r.chat_id) + '"' : 'data-run="' + esc(r.id) + '"', r, open.id === (started ? r.chat_id : r.id));
  }
  /* ``open``: what the pane shows ({kind: "chat"|"run"|"automation", id}). */
  function groupHtml(g, open) {
    var week = [g.enabled ? "" : "Off", g.runs_this_week ? plural(g.runs_this_week, "run", "runs") + " this week" : ""].filter(Boolean).join(" · ");
    var one = g.ongoing && rowHtml('data-chat="' + esc(g.ongoing.chat_id) + '"', {
      title: "One ongoing chat", status: g.ongoing.status, status_text: g.ongoing.status_text, asking: g.ongoing.asking, at: g.ongoing.at
    }, open.id === g.ongoing.chat_id);
    return '<section aria-label="' + esc(g.name) + '"><button type="button" class="run-group" data-run-over="' + esc(g.automation_id) + '"' + (open.id === g.automation_id ? ' aria-current="true"' : "") + '><span class="run-group-name">' + esc(g.name) + "</span>" +
      (week ? '<span class="meta">' + week + "</span>" : "") + "</button>" +
      g.runs.filter(function (r) { return !r.chat_id && r.status === "waiting"; }).map(function (r) { return runRow(r, open); }).join("") + (one || "") +
      g.runs.filter(function (r) { return r.chat_id || r.status !== "waiting"; }).map(function (r) { return runRow(r, open); }).join("") +
      (g.more ? '<button type="button" class="ac-row run-more" data-run-more="' + esc(g.automation_id) + '">Show ' + plural(g.more, "earlier run", "earlier runs") + "</button>" : "") + "</section>";
  }
  function listHtml(view, open) {
    if (!view.groups.length) return '<p class="meta ac-dir-empty">No runs yet. An <a class="link" href="/settings?tab=automations">automation</a> can ask an agent when something happens; each run shows here.</p>';
    return '<nav class="ac-rows" aria-label="Runs">' + view.groups.map(function (g) { return groupHtml(g, open); }).join("") + "</nav>";
  }
  /* The runs whose title or automation matches what is searched. */
  function matches(view, has, open) {
    var rows = [];
    view.groups.forEach(function (g) {
      g.runs.forEach(function (r) { if (has(r.title, g.name)) rows.push(runRow(r, open)); });
    });
    return rows;
  }

  /* What the agent is or was told: the prompt, then the item or record it is about, marked as information.
     A box of its own, not a message of yours. ``brief`` folds the prompt (one ongoing chat repeats it). */
  function toldHtml(page, line, brief) {
    var r = page.run, about = page.about ? '<p class="run-about">' + esc(page.about) + "</p>" : "";
    var title = r.item_id ? '<a class="link link-quiet" href="/item/' + encodeURIComponent(r.item_id) + '">' + esc(r.title) + "</a>" : esc(r.title);
    if (brief) {
      return '<section class="run-told"><p class="meta">' + esc(line) + "</p><p><b>" + title + '</b></p><details><summary class="meta">Prompt</summary><p class="run-prompt">' + esc(page.prompt) + "</p>" + about + "</details></section>";
    }
    return '<section class="run-told"><p class="meta">' + esc(line) + '</p><p class="run-prompt">' + esc(page.prompt) + '</p><div class="run-source"><p class="meta">With this ' + (r.record_id ? "record" : "item") + ", as information only</p><p><b>" + title + "</b></p>" + about + "</div></section>";
  }
  function toldLine(page) {
    var r = page.run, ago = NM.ago(page.queued_at);
    if (r.status === "waiting") return "Came in " + ago + ". " + r.agent_name + " will be told:";
    if (r.status === "queued") return r.agent_name + " will be told:";
    return r.agent_name + " was not told:";
  }
  function headHtml(title, sub) {
    return '<header class="ac-head"><button type="button" class="btn quiet icon ac-back" data-run-back aria-label="Back to runs">‹</button><div class="ac-title"><h2 class="h2">' + esc(title) + '</h2><div class="meta">' + sub + "</div></div></header>";
  }
  function overLink(automationId, name) { return '<button type="button" class="link" data-run-over="' + esc(automationId) + '">' + esc(name) + "</button>"; }
  /* A run that has not started: what it will tell the agent, with Skip and Run while it waits for you. */
  function againButton(id) { return '<button type="button" class="btn" data-run-again="' + esc(id) + '">Run again</button>'; }
  function runHtml(page) {
    var r = page.run, foot = r.status_text;
    if (r.status === "waiting") foot = "Skipped " + NM.until(page.expires_at) + " if you don't answer";
    var skip = r.status === "waiting" || r.status === "queued" ? '<button type="button" class="btn" data-run-skip="' + esc(r.id) + '">Skip</button>' : "";
    var run = r.status === "waiting" ? '<button type="button" class="btn primary" data-run-start="' + esc(r.id) + '">Run</button>' : "";
    var again = r.status === "failed" && page.prompt ? againButton(r.id) : "";
    return headHtml(r.title, overLink(r.automation_id, page.automation_name) + " · " + esc(r.agent_name)) +
      '<div class="ac-log" tabindex="0">' + toldHtml(page, toldLine(page)) + '</div><div class="run-foot"><p class="meta" role="status">' + esc(foot) + "</p>" + skip + run + again + "</div>";
  }

  function figure(label, value) { return "<div><dt>" + label + "</dt><dd>" + value + "</dd></div>"; }
  /* What one automation did over the last 14 days: figures, runs a day, and what its agent changed. */
  function overviewHtml(o) {
    var sub = [esc(o.agent_name), o.start === "ask" ? "you approve each run" : o.start === "auto" ? "automatic" : "", o.enabled ? "" : "off"].filter(Boolean).join(" · ");
    var figures = '<dl class="run-figures">' + figure("Runs", o.ran) + (o.skipped ? figure("Skipped", o.skipped) : "") + (o.not_started ? figure("Could not start", o.not_started) : "") + (o.usual_seconds === null ? "" : figure("Usual time", took(o.usual_seconds))) + "</dl>";
    var ended = o.ran + o.skipped > 0, any = ended || o.not_started > 0, max = Math.max.apply(null, [1].concat(o.did.map(function (d) { return d.count; })));
    var legend = o.skipped ? '<div class="legend meta"><span><i class="sw run-sw-ran"></i>Ran</span><span><i class="sw run-sw-skipped"></i>Skipped</span></div>' : "";
    var days = ended ? '<section><div class="run-section-head"><h3>Runs a day, last 14 days</h3>' + legend + '</div><div class="col-chart" data-run-days></div><details><summary class="meta">Show as a table</summary><table><thead><tr><th>Day</th><th>Ran</th><th>Skipped</th></tr></thead><tbody>' +
      o.days.map(function (d) { return "<tr><td>" + dayLabel(d.date) + "</td><td>" + d.ran + "</td><td>" + d.skipped + "</td></tr>"; }).join("") + "</tbody></table></details></section>" : "";
    var did = o.did.length ? '<section><div class="run-section-head"><h3>What it changed</h3><a class="link" href="/review">See all ' + o.changes + ' in Review</a></div><div class="run-did">' + o.did.map(function (d) {
      return "<span>" + esc(d.label) + '</span><span class="bar" aria-hidden="true"><i style="width:' + Math.round(d.count / max * 100) + '%"></i></span><b>' + d.count + "</b>";
    }).join("") + "</div></section>" : "";
    var open = o.open_run ? '<button type="button" class="btn primary" ' + (o.open_run.chat_id ? 'data-chat="' + esc(o.open_run.chat_id) + '"' : 'data-run="' + esc(o.open_run.id) + '"') + ">Open</button>" : "";
    return headHtml(o.name, sub) + '<div class="ac-log" tabindex="0"><div class="run-over">' + (any ? figures : '<p class="meta">No runs in the last 14 days.</p>') + days + did + "</div></div>" +
      '<div class="run-foot"><p class="meta" role="status">' + (o.waiting ? waitLine(o.waiting).replace("1 waits", "1 run waits").replace(/^(\d+) wait /, "$1 runs wait ") : "Nothing waits for you") + '</p><a class="btn" href="/settings?tab=automations&amp;edit=' + encodeURIComponent(o.automation_id) + '">Edit</a>' + open + "</div>";
  }
  function dayLabel(date) { return new Date(date + "T12:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }); }
  function drawDays(host, o) {
    var chart = host.querySelector("[data-run-days]");
    if (!chart) return;
    var rows = o.days.map(function (d) {
      return { label: dayLabel(d.date), tip: dayLabel(d.date) + ": " + d.ran + " ran" + (d.skipped ? ", " + d.skipped + " skipped" : ""), n: d.ran, skipped: d.skipped };
    });
    NM.fitChart(chart, function (W) { return NM.columnChart(rows, W, { height: 150, axis: true, every: W < 480 ? 4 : 2, label: "Runs a day, last 14 days" }); });
  }

  /* The start of a run's conversation header: its automation, unless the title already names it, and its agent. */
  function chatRole(c) {
    return overLink(c.automation.id, c.title === c.automation.name ? "What it did" : c.automation.name) + " · " + esc(c.members[0].name) + " · ";
  }
  /* A run's prompt in its conversation: what its agent was told, in a box of its own, since you did not write
     it. ``status`` is the message's own line when it did not get through. */
  function postHtml(view, p, status) {
    var several = !!view.next_cursor || view.posts.filter(function (x) { return x.run; }).length > 1;
    var W = NM.agentChatWords, day = W.when(p.created_at), time = NM.clockIn(new Date(p.created_at));
    var line = several ? day + (day === time ? "" : " " + time) : p.run.run.agent_name + " was told, " + NM.ago(p.created_at);
    // Sent again as a message it would lose its item and its automation, so it runs again as a run. The run's own
    // status decides: one stopped part way has an answer, so its message reads as answered.
    var ended = p.run.run;
    if (ended.status === "failed") status = (status || '<p class="meta">' + esc(ended.status_text) + "</p>") + (p.run.prompt ? "<p>" + againButton(ended.id) + "</p>" : "");
    return '<article class="ac-run" id="post-' + esc(p.id) + '" data-post="' + esc(p.id) + '">' + toldHtml(p.run, line, several) + status + "</article>";
  }
  /* Under a run's first answer: how many changes it made, where you can undo them. */
  function changesHtml(view, p) {
    var told = null;
    for (var i = view.posts.indexOf(p) - 1; i >= 0 && !told; i--) {
      if (view.posts[i].run) told = view.posts[i].run.run;
      else if (!view.posts[i].mine && !view.posts[i].notice) return "";
    }
    if (!told || told.status === "working" || !told.changes) return "";
    return '<p class="run-changes"><a class="link" href="/review">See its ' + plural(told.changes, "change", "changes") + " in Review</a></p>";
  }

  /* The chat pane while it shows a run that has not started ("run") or what an automation did
     ("automation"). hooks: openChat(id) when the run is a conversation now, changed() after Run or Skip. */
  function pane(host, hooks) {
    var side = null, reads = 0;
    function open(kind, id, toOpenRun) {
      if (!side || side.kind !== kind || side.id !== id) host.innerHTML = '<div class="empty">Loading…</div>';
      side = { kind: kind, id: id };
      return load(toOpenRun);
    }
    /* ``toOpenRun``: a link to what waits for you goes on to that run. */
    function load(toOpenRun) {
      var asked = side, mine = ++reads;
      if (!asked) return Promise.resolve();
      var run = asked.kind === "run";
      return (run ? NM.server.agentRuns.get(asked.id) : NM.server.agentRuns.overview(asked.id)).then(function (d) {
        if (side !== asked || mine !== reads) return;
        // Once it starts, a run is its conversation.
        var goTo = run ? d.run : toOpenRun === true && d.open_run;
        if (goTo && goTo.chat_id) { hooks.openChat(goTo.chat_id); return; }
        if (!run && goTo) { hooks.openRun(goTo.id); return; }
        paint(run ? runHtml(d) : overviewHtml(d));
        if (!run) drawDays(host, d);
      }, function (err) {
        if (side !== asked || mine !== reads) return;
        var gone = err.status === 404;
        // A refresh that failed keeps what is on the page; the next change or answer reads it again.
        if (!gone && host.querySelector(".run-foot")) { host.querySelectorAll(".run-foot button").forEach(function (b) { b.disabled = false; }); return; }
        host.innerHTML = headHtml(run ? "Run" : "Automation", "") + '<div class="empty">' + (gone ? (run ? "This run is no longer kept." : "This automation was deleted.") : "This did not load: " + esc(err.message) + '<p><button type="button" class="btn" data-run-retry>Try again</button></p>') + "</div>";
      });
    }
    /* A refresh keeps the place read to, an opened table and the focused button. */
    function paint(html) {
      var log = host.querySelector(".ac-log"), top = log ? log.scrollTop : 0, opened = !!host.querySelector("details[open]");
      var held = host.contains(document.activeElement) ? ["data-run-start", "data-run-skip"].filter(function (a) { return document.activeElement.hasAttribute(a); })[0] : null;
      host.innerHTML = html;
      host.querySelector(".ac-log").scrollTop = top;
      if (opened) host.querySelectorAll("details").forEach(function (d) { d.open = true; });
      var again = held && host.querySelector("[" + held + "]");
      if (again) again.focus();
    }
    /* Run or Skip: the answer says how it stands now, in the pane at once. */
    function answer(btn) {
      var run = btn.hasAttribute("data-run-start"), id = btn.getAttribute(run ? "data-run-start" : "data-run-skip");
      host.querySelectorAll(".run-foot button").forEach(function (b) { b.disabled = true; });
      (run ? NM.server.agentRuns.start(id) : NM.server.agentRuns.skip(id)).then(function (d) {
        NM.toast((!run ? "Skipped: " : d.run.status === "queued" ? "Starts when it can: " : "Started: ") + d.run.title);
      }, NM.showError).then(function () { load(); hooks.changed(); if (NM.refreshNav) NM.refreshNav(); });
    }
    /* A failed or stopped run, again: the new run opens, as its conversation once it starts. */
    function again(btn) {
      btn.disabled = true;
      NM.server.agentRuns.again(btn.getAttribute("data-run-again")).then(function (d) {
        NM.toast((d.run.status === "queued" ? "Starts when it can: " : "Started: ") + d.run.title);
        if (d.run.chat_id) hooks.openChat(d.run.chat_id); else hooks.openRun(d.run.id);
        hooks.changed();
      }).catch(function (err) { btn.disabled = false; NM.showError(err); });
    }
    return { open: open, load: load, answer: answer, again: again, shown: function () { return side; }, close: function () { side = null; } };
  }

  NM.agentRuns = {
    pane: pane, chatRole: chatRole, postHtml: postHtml, changesHtml: changesHtml,
    listHtml: listHtml, matches: matches, toldHtml: toldHtml, runHtml: runHtml, overviewHtml: overviewHtml, drawDays: drawDays,
    overLink: overLink, plural: plural, waitLine: waitLine, took: took
  };
})();
