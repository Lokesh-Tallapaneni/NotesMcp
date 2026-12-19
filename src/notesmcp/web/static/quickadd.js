/* Quick add: the one guarded, idempotent create pipeline behind every capture box.
 *
 * The Today box and the New item dialog both use it, so a fix lands in one place:
 *   prepare()  turns typed text into ONE create request (title, tags, due, priority ...);
 *   session()  sends it once: single flight, and one idempotency key per distinct request, so
 *              a double Enter or a retry after a lost answer can never make a second item;
 *   busyUi()   marks a form busy without taking keyboard focus away.
 * Everything calls NM.api at run time (never captured at load), so tests can stub it.
 */
(function () {
  "use strict";
  var NM = window.NM;
  if (!NM) return;

  var quickAdd = (NM.quickAdd = {});

  /* The create request for `raw`, or a rejection. A date word the server cannot read stays in the
   * title instead of vanishing. opts: ignored[] tokens the user undid, body, isTask (default true),
   * projectId, due (a picked YYYY-MM-DD day, which wins over a date typed in the title).
   * Resolves { request, parsed }. */
  quickAdd.prepare = function (raw, opts) {
    opts = opts || {};
    var text = String(raw || "").trim();
    var ignored = (opts.ignored || []).slice();
    // Each word that names nothing stays in the title, and the text is read again: keeping one word (a project
    // that does not exist) can bring back another (a date inside it), which is then looked up in its turn.
    function settle(ignored) {
      var parsed = NM.parseCapture(text, ignored);
      var lookup = parsed.dateWord || parsed.timeWord ? NM.dateFor(parsed.dateWord, parsed.timeWord) : Promise.resolve(null);
      var findProject = parsed.projectWord
        ? NM.captureProjects().then(function (list) { return NM.captureProject(parsed.projectWord, list); })
        : Promise.resolve(null);
      return Promise.all([lookup, findProject]).then(function (found) {
        var when = found[0], project = found[1], keep = [];
        if (!when && parsed.dateWord) keep.push(parsed.dateWord);
        if (!when && parsed.timeWord) keep.push("!" + parsed.timeWord);
        if (!project && parsed.projectWord) keep.push("project:" + parsed.projectWord.toLowerCase());
        if (keep.length) return settle(ignored.concat(keep));
        return { parsed: parsed, when: when, project: project };
      });
    }
    return settle(ignored).then(function (got) {
      var parsed = got.parsed, when = got.when, project = got.project;
      var request = { title: parsed.title || text, is_task: opts.isTask !== false };
      if (typeof opts.body === "string") request.body = opts.body;
      if (parsed.tags.length) request.tags = parsed.tags;
      if (opts.due) request.due = opts.due;
      else if (when && when.iso) request.due = when.iso;
      if (parsed.priority) request.priority = parsed.priority;
      // Only a task repeats; the create carries it so the item never exists without it.
      if (parsed.repeat && request.is_task) request.repeat = parsed.repeat;
      // A project typed in the text wins over the one picked in a form: it is the more specific choice.
      if (project) request.project_id = project.id;
      else if (opts.projectId) request.project_id = opts.projectId;
      return { request: request, parsed: parsed };
    });
  };

  /* One session per capture box (or per opening of the dialog). submit() resolves the created item,
   * or null when there was nothing to create, and rejects with the server's error. */
  quickAdd.session = function () {
    var key = null;
    var fingerprint = null;
    var inflight = null;

    function submit(raw, opts) {
      if (inflight) return inflight;
      if (!String(raw || "").trim()) return Promise.resolve(null);
      var run = quickAdd
        .prepare(raw, opts)
        .then(function (prepared) {
          var shape = JSON.stringify(prepared.request);
          // The same request keeps its key (retry, double Enter); a changed one gets a new key,
          // because reusing a key with different content is refused by the server.
          if (shape !== fingerprint) {
            fingerprint = shape;
            key = NM.uniqueKey();
          }
          prepared.request.idempotency_key = key;
          return NM.server.items.create(prepared.request);
        });
      inflight = run;
      run.then(
        function () {
          key = null;
          fingerprint = null;
          inflight = null;
        },
        function () {
          inflight = null;
        }
      );
      return run;
    }

    return {
      submit: submit,
      busy: function () {
        return inflight !== null;
      },
      reset: function () {
        key = null;
        fingerprint = null;
      },
    };
  };

  /* Busy look for a form while a submit is in flight. The text field becomes read-only (not
   * disabled: a disabled field loses keyboard focus), the form announces aria-busy, and every submit
   * button is switched off. */
  /* The toast for a created item, naming its project by path ("Added to Work › API: Fix bug"). */
  quickAdd.addedText = function (item) {
    if (!item.project_id) return Promise.resolve(NM.addedText(item));
    return NM.captureProjects().then(function (list) {
      var hit = NM.projectTree(list).filter(function (e) { return e.project.id === item.project_id; })[0];
      return NM.addedText(item, hit ? hit.path : "");
    }, function () { return NM.addedText(item); });
  };

  /* A capture made away from a list (the palette, an empty search): the toast with Undo, the counts, and every
   * open list told, as the New item dialog does. */
  quickAdd.announce = function (item) {
    quickAdd.addedText(item).then(function (text) {
      NM.toast(text, function () { quickAdd.undoAdded(item); });
    });
    NM.refreshNav();
    document.dispatchEvent(new CustomEvent("nm:created", { detail: item }));
    document.dispatchEvent(new CustomEvent("nm:changed"));
  };

  /* Whether typed words can be offered as a new task. A search filter (tag:x, source:github) or a palette mode
   * (#tag, @person, >command, #12) makes it a search; a #tag or a time later in the words is quick-add syntax.
   * The filter names are core/search_query.py's; Android's createOffer uses the same rule. */
  var SEARCH_ONLY = /^[#@>]|\b(source|project|is|assignee|type|state|due|tag|done|assigned|mention):\S/i;
  quickAdd.offers = function (text) {
    var typed = String(text || "").trim();
    return !!typed && !SEARCH_ONLY.test(typed);
  };

  /* Undo on the "Added" toast: the new item goes to Archive (the archive job clears it later), every open
   * list drops it, and a toast says where it went. */
  quickAdd.undoAdded = function (item) {
    return NM.itemActions.run("archive", [item.id]).then(function (res) {
      if (!res.ok.length) { if (res.failed.length) NM.reportError(res.failed[0].error); return; }
      document.dispatchEvent(new CustomEvent("nm:changed"));
      NM.refreshNav();
      NM.toast("Removed: " + NM.plainTitle(item.title || "") + ". It is in Archive.", null);
    });
  };

  quickAdd.busyUi = function (form, input, on) {
    if (!form) return;
    if (on) form.setAttribute("aria-busy", "true");
    else form.removeAttribute("aria-busy");
    if (input) input.readOnly = !!on;
    var buttons = form.querySelectorAll("[type=submit]");
    for (var i = 0; i < buttons.length; i++) buttons[i].disabled = !!on;
  };
})();
