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
    var parsed = NM.parseCapture(text, ignored);
    var lookup = parsed.dateWord || parsed.timeWord ? NM.dateFor(parsed.dateWord, parsed.timeWord) : Promise.resolve(null);
    return lookup.then(function (when) {
      if ((parsed.dateWord || parsed.timeWord) && !when) {
        if (parsed.dateWord) ignored.push(parsed.dateWord);
        if (parsed.timeWord) ignored.push("!" + parsed.timeWord);
        parsed = NM.parseCapture(text, ignored);
        when = null;
      }
      var request = { title: parsed.title || text, is_task: opts.isTask !== false };
      if (typeof opts.body === "string") request.body = opts.body;
      if (parsed.tags.length) request.tags = parsed.tags;
      if (opts.due) request.due = opts.due;
      else if (when && when.iso) request.due = when.iso;
      if (parsed.priority) request.priority = parsed.priority;
      if (opts.projectId) request.project_id = opts.projectId;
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
          return NM.server.items.create(prepared.request).then(function (created) {
            if (!prepared.parsed.repeat || !prepared.request.is_task) return created;
            return NM.server.items.repeat(created.id, prepared.parsed.repeat).then(function () { return created; });
          });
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
  quickAdd.busyUi = function (form, input, on) {
    if (!form) return;
    if (on) form.setAttribute("aria-busy", "true");
    else form.removeAttribute("aria-busy");
    if (input) input.readOnly = !!on;
    var buttons = form.querySelectorAll("[type=submit]");
    for (var i = 0; i < buttons.length; i++) buttons[i].disabled = !!on;
  };
})();
