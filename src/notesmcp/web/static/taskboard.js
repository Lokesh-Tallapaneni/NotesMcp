/* Tasks as a board: To do, Doing and Done. Doing is the tag "doing" on a local task and the label "doing"
   in the other tool for a synced one, so teammates see it there too; a source that takes no labels can
   only go between To do and Done. Each move is one item edit and its Undo is the opposite edit. Overdue
   and waiting show as badges, since a drop cannot make a task either. Loaded after board.js by Tasks. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});
  var DOING = "doing", DONE_SHOWN = 20;
  var LABELS = { todo: "To do", doing: "Doing", done: "Done" };

  function isDoing(t) { return (t.tag_names || []).some(function (n) { return String(n).toLowerCase() === DOING; }); }
  function columnOf(t) { return t.done ? "done" : isDoing(t) ? "doing" : "todo"; }
  function local(t) { return t.source === "local"; }
  function plain(t) { return NM.plainTitle(t.title); }

  /* The edit that takes ``t`` from one column to another; null when nothing changes. */
  function editFor(t, from, to) {
    var body = {}, tagKey = local(t) ? "tags" : "labels";
    if (to === "done") body.done = true;
    if (from === "done") body.done = false;
    if (to === "doing" && from !== "doing" && !(from === "done" && isDoing(t))) body["add_" + tagKey] = [DOING];
    if (to === "todo" && isDoing(t)) body["remove_" + tagKey] = [DOING];
    return body;
  }
  function undoFor(body) {
    var back = {};
    if ("done" in body) back.done = !body.done;
    ["tags", "labels"].forEach(function (k) {
      if (body["add_" + k]) back["remove_" + k] = body["add_" + k];
      if (body["remove_" + k]) back["add_" + k] = body["remove_" + k];
    });
    return back;
  }
  function applyLocally(t, body) {
    if ("done" in body) t.done = body.done;
    var names = (t.tag_names || []).filter(function (n) { return String(n).toLowerCase() !== DOING; });
    if (body.add_tags || body.add_labels) names.push(DOING);
    else if (!(body.remove_tags || body.remove_labels) && isDoing(t)) names.push(DOING);
    t.tag_names = names;
  }

  /* ctx: {rows() -> the tasks in view (done ones too when shown), doneTotal(), showDone(), onShowDone(),
     reload(), subline(t) -> the row's second line}. */
  NM.taskBoard = function (host, ctx) {
    var allDone = false;
    var board = NM.board(host, {
      label: "Tasks by status",
      idOf: function (t) { return t.id; },
      hrefOf: function (t) { return "/item/" + encodeURIComponent(t.id); },
      title: plain,
      card: function (t) {
        var src = [NM.refTag(t.ref), NM.srcTag(t.source, t.external_url)].filter(Boolean).join(" ");
        // The column already says Doing, so its tag is not repeated on the card.
        var rest = Object.assign({}, t, { tag_names: (t.tag_names || []).filter(function (n) { return String(n).toLowerCase() !== DOING; }) });
        var line = [ctx.subline(rest), src].filter(Boolean).join(" · ");
        return '<a class="title" href="/item/' + encodeURIComponent(t.id) + '" draggable="false">' + NM.title(t.title, "(untitled)") + "</a>" +
          (line ? '<span class="board-badges meta">' + line + "</span>" : "");
      },
      refuse: refuse,
      move: move,
      more: function () { if (ctx.showDone()) { allDone = true; paint(); } else ctx.onShowDone(); }
    });

    function refuse(t, to) {
      var from = columnOf(t);
      if (to === "done" && !NM.can(t, "done")) return "Can't complete " + plain(t) + " here: " + NM.srcName(t.source) + " is read-only.";
      if (from === "done" && !NM.can(t, "undone")) return "Can't reopen " + plain(t) + ": " + NM.srcName(t.source) + " doesn't reopen tasks from here.";
      if ((to === "doing" || isDoing(t) && to === "todo") && !NM.can(t, "tags")) return "Can't mark as Doing: " + plain(t) + " (" + NM.srcName(t.source) + " doesn't take labels here)";
      return null;
    }
    function edit(t, body) { return NM.server.items.edit(t.id, body); }
    function move(t, from, to) {
      var body = editFor(t, from, to), before = { done: t.done, tag_names: (t.tag_names || []).slice() };
      return edit(t, body).then(function () {
        NM.noteOwnWrite && NM.noteOwnWrite();
        applyLocally(t, body);
        NM.toast((to === "done" ? "Completed: " : to === "doing" ? "Doing: " : from === "done" ? "Reopened: " : "Back to To do: ") + plain(t), function () {
          edit(t, undoFor(body)).then(function () { t.done = before.done; t.tag_names = before.tag_names; ctx.reload(); }).catch(function (e) { NM.reportError(e); ctx.reload(); });
        });
      }).catch(function (err) {
        NM.reportError(err, function () { board.moveTo(t.id, to); });
        throw err;
      });
    }

    function paint() {
      var rows = ctx.rows(), cols = { todo: [], doing: [], done: [] };
      rows.forEach(function (t) { cols[columnOf(t)].push(t); });
      var done = cols.done, doneTotal = ctx.showDone() ? Math.max(done.length, ctx.doneTotal() || 0) : ctx.doneTotal() || 0;
      board.paint(["todo", "doing", "done"].map(function (key) {
        var items = key === "done" && !allDone ? done.slice(0, DONE_SHOWN) : cols[key];
        var col = { key: key, label: LABELS[key], total: key === "done" ? doneTotal : cols[key].length, items: items };
        // Done tasks are read only with "Show done"; the column offers it instead of looking empty.
        if (key === "done" && !ctx.showDone() && doneTotal) { col.more = true; col.moreLabel = "Show " + doneTotal + " done"; }
        else if (key === "done" && !allDone && done.length > DONE_SHOWN) { col.more = true; col.moreLabel = "Show all " + done.length; }
        return col;
      }));
      NM.listContext.remember(cols.todo.concat(cols.doing, done).map(function (t) { return t.id; }));
    }

    return { paint: paint };
  };
})();
