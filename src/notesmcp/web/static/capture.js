/* Quick add (dates and #tags read as you type) and the new item dialog. Loaded after ds.js. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});
  var empty = NM.isEmpty;


  /* --- quick add: read dates and #tags as you type; click a highlight to undo it ---------------- */
  /* The date phrases a capture box lifts out of a title: the same table as the server's
     CAPTURE_DATE_PHRASE (core/dates.py) and Android's DatePhrases, all three tested against
     android/fixtures/capture_phrases.json. The phrase is sent to the date-parse route, which
     decides the day. Longer forms come first. */
  var MONTH = "(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)";
  var DAY_NUMBER = "(?:[12]\\d|3[01]|0?[1-9])(?:st|nd|rd|th)?";
  var WEEKDAY = "(?:mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:r(?:s(?:day)?)?)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)";
  NM.DATE_PHRASE = "(?:today|tomorrow|tmrw|next\\s+week|\\d{4}-\\d{2}-\\d{2}|(?:next|this)\\s+" + WEEKDAY + "|in\\s+\\d{1,3}\\s+(?:days?|weeks?)|" +
    MONTH + "\\s+" + DAY_NUMBER + "(?:,?\\s+\\d{4})?|" + DAY_NUMBER + "\\s+(?:of\\s+)?" + MONTH + "(?:,?\\s+\\d{4})?|" + WEEKDAY + ")";
  var DATE_WORD = new RegExp("(?:^|\\s)(" + NM.DATE_PHRASE + ")(?=\\s|$)", "i");
  var PRIORITY_WORD = /(?:^|\s)!(urgent|high|medium|med|low)(?=\s|$)/i;
  /* p1 to p4, as common task apps write them: p1 is the most urgent. */
  var P_WORD = /(?:^|\s)(p[1-4])(?=\s|$)/i, P_LEVEL = { p1: "urgent", p2: "high", p3: "medium", p4: "low" };
  /* "project:Home", "project:Work/API" (a path), 'project:"Garden plans"'. */
  var PROJECT_WORD = /(?:^|\s)project:("[^"]+"|\S+)(?=\s|$)/i;
  NM.REPEATS = [["days:1", "Daily"], ["weekdays:1", "Every weekday"], ["weeks:1", "Weekly"], ["weeks:2", "Every other week"], ["months:1", "Monthly"], ["years:1", "Yearly"]];
  NM.PLANS = [["none", "Not planned"], ["today", "Today"], ["evening", "This evening"], ["tomorrow", "Tomorrow"]];
  NM.PRIORITIES = [["urgent", "Urgent"], ["high", "High"], ["medium", "Medium"], ["low", "Low"]];
  NM.priorityChip = function (level) {
    return level ? '<span class="prio prio-' + level + '">' + level.charAt(0).toUpperCase() + level.slice(1) + "</span>" : "";
  };
  /* "every day", "every 2 weeks", "every other month", "every weekday": a repeat phrase in the capture text. */
  var REPEAT_PHRASE = /(?:^|\s)(every\s+(?:other\s+(?:day|week|month|year)|\d+\s+(?:days|weeks|months|years)|(?:day|week|weekday|month|year)))(?=\s|$)/i;
  /* "!14:00", "!2pm", "!9:30am": the time of day for the due date (today, or the next time it comes round).
     Without the "!", a time with am or pm is read anywhere ("4pm", "at 9:30 am"), and a 24-hour time only right after
     a day ("tomorrow 16:00"), so "John 3:16" stays a title. */
  var TIME_TOKEN = /(?:^|\s)!((?:1[0-2]|0?[1-9])(?::[0-5]\d)?\s?(?:am|pm)|(?:[01]?\d|2[0-3]):[0-5]\d)(?=\s|$)/i;
  var AMPM_TIME = /(?:^|\s)(?:at\s+)?((?:1[0-2]|0?[1-9])(?::[0-5]\d)?\s?(?:am|pm))(?=\s|$)/i;
  var DAY_THEN_TIME = new RegExp("(?:^|\\s)" + "(" + NM.DATE_PHRASE + ")\\s+(?:at\\s+)?((?:[01]?\\d|2[0-3]):[0-5]\\d)(?=\\s|$)", "i");
  NM.parseCapture = function (raw, ignored) {
    ignored = ignored || [];
    var tags = [], title = raw, dateWord = null, priority = null, priorityWord = null, repeat = null, timeWord = null, projectWord = null;
    (raw.match(/#[\w-]+/g) || []).forEach(function (t) {
      var name = t.slice(1).toLowerCase();
      if (ignored.indexOf("#" + name) === -1 && tags.indexOf(name) === -1) tags.push(name);
    });
    tags.forEach(function (t) { title = title.replace(new RegExp("\\s*#" + t + "(?![\\w-])", "i"), ""); });
    var jm = title.match(PROJECT_WORD), jw = jm && jm[1].replace(/^"|"$/g, "");
    if (jm && ignored.indexOf("project:" + jw.toLowerCase()) === -1) { projectWord = jw; title = title.replace(PROJECT_WORD, " "); }
    var pm = title.match(PRIORITY_WORD);
    if (pm && ignored.indexOf("!" + pm[1].toLowerCase()) === -1) { priorityWord = "!" + pm[1].toLowerCase(); priority = priorityWord === "!med" ? "medium" : priorityWord.slice(1); title = title.replace(PRIORITY_WORD, " "); }
    var qm = !priority && title.match(P_WORD);
    if (qm && ignored.indexOf(qm[1].toLowerCase()) === -1) { priorityWord = qm[1].toLowerCase(); priority = P_LEVEL[priorityWord]; title = title.replace(P_WORD, " "); }
    // The first form that matches and was not undone; an undone time ("!4pm") stays as typed.
    [[TIME_TOKEN, 0], [AMPM_TIME, 0], [DAY_THEN_TIME, 1]].some(function (form) {
      var tm = title.match(form[0]), word = tm && tm[1 + form[1]].toLowerCase().replace(/\s+/g, "");
      if (!tm || ignored.indexOf("!" + word) !== -1) return false;
      timeWord = word;
      // Keep the day in a "tomorrow 16:00" match: only the time (and its "at") leaves the title.
      title = form[1] ? title.replace(form[0], function (all, day) { return " " + day; }) : title.replace(form[0], " ");
      return true;
    });
    var rm = title.match(REPEAT_PHRASE), count = rm && /\d+/.exec(rm[1]);
    // The server repeats every 1 to 365 units; another count stays in the title.
    if (count && !(+count[0] >= 1 && +count[0] <= 365)) rm = null;
    if (rm && ignored.indexOf(rm[1].toLowerCase()) === -1) { repeat = rm[1].toLowerCase().replace(/\s+/g, " "); title = title.replace(REPEAT_PHRASE, " "); }
    var m = title.match(DATE_WORD);
    if (m && ignored.indexOf(m[1].toLowerCase()) === -1) { dateWord = m[1].toLowerCase(); title = title.replace(DATE_WORD, " "); }
    return { title: title.replace(/\s+/g, " ").trim(), tags: tags, dateWord: dateWord, priority: priority, priorityWord: priorityWord, repeat: repeat, timeWord: timeWord, projectWord: projectWord };
  };
  /* The one project a "project:" word names, by name or by path ("Work/API"); case, spaces, dashes and underscores
     do not count. Two projects with the same name match neither, so an item is never filed by a guess. */
  function projectKey(text) { return String(text || "").toLowerCase().replace(/[\s_-]+/g, ""); }
  NM.captureProject = function (word, projects) {
    if (!word) return null;
    var want = projectKey(word.replace(/\s*[\/›]\s*/g, "/"));
    var hits = NM.projectTree(projects || []).filter(function (e) {
      return projectKey(e.project.name) === want || projectKey(e.path.replace(/\s*›\s*/g, "/")) === want;
    });
    return hits.length === 1 ? { id: hits[0].project.id, path: hits[0].path } : null;
  };
  /* The projects a capture box matches "project:" words against: read on first use and kept for 30 seconds, so
     typing does not ask on every key and a project made a moment ago is still found. */
  var captureProjects = null, captureProjectsAt = 0, PROJECTS_FRESH_MS = 30000;
  NM.captureProjects = function () {
    if (!captureProjects || Date.now() - captureProjectsAt > PROJECTS_FRESH_MS) {
      captureProjectsAt = Date.now();
      captureProjects = NM.server.projects.all({}).then(function (r) { return r.items; }, function (e) { captureProjects = null; throw e; });
    }
    return captureProjects;
  };
  /* What a date phrase means, kept for 30 seconds: typing past a date word ("tomorrow buy milk") asks once, not per key. */
  var parsed = {}, PARSE_FRESH_MS = 30000;
  NM.dateFor = function (word, timeWord) {
    function ask(text) {
      var kept = parsed[text];
      if (kept && Date.now() - kept.at < PARSE_FRESH_MS) return kept.answer;
      var answer = NM.server.dates.parse(text).catch(function (e) { if (e.status === 422) return null; delete parsed[text]; throw e; });
      parsed[text] = { at: Date.now(), answer: answer };
      return answer;
    }
    if (!timeWord) return ask(word);
    // A time with no day means today, or tomorrow when that time has already passed.
    return ask((word || "today") + " " + timeWord).then(function (r) {
      if (r && !word && new Date(r.iso).getTime() < Date.now()) return ask("tomorrow " + timeWord);
      return r;
    });
  };

  /* Live feedback for a capture box: chips for the date, time, tags, priority and repeat read from the text.
   * Clicking a chip keeps that part as plain text (it is remembered in ignored()). */
  NM.captureChips = function (input, chipsEl) {
    var ignored = [], seq = 0, timer = null, PAUSE_MS = 150;
    function chip(token, label, aria, what) {
      return '<button type="button" class="chip" data-ignore="' + NM.esc(token) + '" aria-label="Undo ' + aria + " " + NM.esc(what === undefined ? token : what) + '">' + label + " ×</button>";
    }
    function paint() {
      var mine = ++seq, p = NM.parseCapture(input.value, ignored);
      var chips = [];
      if (p.repeat) chips.push(chip(p.repeat, "Repeats " + NM.esc(p.repeat), "repeat"));
      if (p.priority) chips.push(chip(p.priorityWord, "Priority " + p.priority, "priority", p.priority));
      p.tags.forEach(function (t) { chips.push(chip("#" + t, "Tag " + NM.esc(t), "tag", t)); });
      function show() {
        chipsEl.innerHTML = chips.join(" ");
        chipsEl.hidden = !chips.length;
        NM.announce(Array.prototype.map.call(chipsEl.querySelectorAll(".chip"), function (b) { return b.textContent.replace(/ ×$/, ""); }).join(", "));
      }
      if (!p.dateWord && !p.timeWord && !p.projectWord) return show();
      // One Due chip stands for the day and the time ("tomorrow 16:00"), so undoing it keeps both as words.
      var undo = [p.dateWord, p.timeWord && "!" + p.timeWord].filter(Boolean).join("\n");
      // A date or project that cannot be read shows no chip, so it stays in the title when the item is made. The
      // server is asked after a pause in typing; the chips shown stay until the answer replaces them.
      clearTimeout(timer);
      timer = setTimeout(function () { if (mine === seq) readServer(); }, PAUSE_MS);
      function readServer() { Promise.all([
        p.dateWord || p.timeWord ? NM.dateFor(p.dateWord, p.timeWord) : null,
        p.projectWord ? NM.captureProjects().then(function (list) { return NM.captureProject(p.projectWord, list); }) : null,
      ]).then(function (found) {
        if (mine !== seq) return;
        var r = found[0], project = found[1];
        if (r) {
          var at = p.timeWord ? " " + new Date(r.iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "";
          chips.unshift(chip(undo, "Due " + NM.esc(NM.day(r.iso)) + NM.esc(at), "date"));
        }
        if (project) chips.push(chip("project:" + p.projectWord.toLowerCase(), "Project " + NM.esc(project.path), "project", project.path));
        show();
      }, function () { if (mine === seq) show(); }); }
    }
    input.addEventListener("input", paint);
    chipsEl.addEventListener("click", function (e) {
      var b = e.target.closest("[data-ignore]");
      if (!b) return;
      ignored.push.apply(ignored, b.getAttribute("data-ignore").split("\n"));
      paint();
      input.focus();
    });
    return {
      ignored: function () { return ignored; },
      reset: function () { ignored = []; seq++; chipsEl.innerHTML = ""; chipsEl.hidden = true; },
    };
  };

  /* --- new item dialog -------------------------------------------------------------------- */
  function wireNewItem() {
    var dlg = document.getElementById("new-item");
    if (!dlg || typeof dlg.showModal !== "function") return;
    var form = dlg.querySelector("form");
    var err = dlg.querySelector("[data-err]");
    var chipsEl = document.getElementById("ni-chips");
    var chips = NM.captureChips(form.elements.title, chipsEl);
    // One shared session per opening: a double click or a retry after a lost answer returns the first item.
    var qa = NM.quickAdd.session();
    // On a project's page a new item starts in that project; anywhere else in none.
    var here = (/^\/projects\/([0-9A-Z]{26})/.exec(location.pathname) || [])[1] || "";
    var projectsLoaded = null;
    function fillProjects() {
      var pick = form.elements.project;
      if (!pick) return;
      projectsLoaded = projectsLoaded || NM.server.projects.all({}).then(function (r) { return r.items; });
      projectsLoaded.then(function (list) {
        pick.innerHTML = '<option value="">No project</option>' + NM.projectOptions(list, here);
      }).catch(function () { projectsLoaded = null; });
    }
    var heading = dlg.querySelector("h2");
    var KIND_TITLE = { task: "New task", note: "New note" }, openedFor = "";
    var moreBtn = dlg.querySelector(".ni-more"), details = document.getElementById("ni-details");
    function showDetails(on) {
      details.hidden = !on;
      moreBtn.hidden = on;
      moreBtn.setAttribute("aria-expanded", String(on));
    }
    // A due date is a task's; a note has none to set.
    function syncKind() { dlg.querySelector("[data-ni-due]").hidden = form.elements.kind.value !== "task"; }
    // The app's own date picker, not the browser's, which no page style reaches.
    var dueShown = document.getElementById("ni-due-v");
    function setDue(key) {
      form.elements.due.value = key;
      dueShown.textContent = key ? NM.dayOfKey(key) : "No date";
    }
    dlg.querySelector("[data-ni-due-pick]").addEventListener("click", function (e) {
      NM.pickDate(e.currentTarget, { value: form.elements.due.value }).then(function (c) {
        if (c) setDue(c.clear ? "" : c.date);
      });
    });
    moreBtn.addEventListener("click", function () {
      showDetails(true);
      form.elements.body.focus();
    });
    // Opened for one kind, the title then follows the kind chosen in the dialog.
    form.addEventListener("change", function (e) {
      if (e.target.name !== "kind") return;
      syncKind();
      if (openedFor) heading.textContent = KIND_TITLE[e.target.value];
    });
    /* Closed without saving (Esc or Cancel) while a title or notes are typed, the dialog keeps them for its next
       open, as the phone's sheet does; a save or an empty close starts the next one fresh. */
    var saved = false, keepDraft = false;
    dlg.addEventListener("close", function () {
      keepDraft = !saved && !!(form.elements.title.value.trim() || form.elements.body.value.trim());
      saved = false;
    });
    // ``kind`` comes from the button (data-new-item="note"); a key press takes the page's own New button's.
    function open(kind) {
      if (keepDraft) {
        err.textContent = "";
        dlg.showModal();
        form.elements.title.focus();
        return;
      }
      if (!KIND_TITLE[kind]) {
        var own = document.querySelector('[data-new-item="note"], [data-new-item="task"]');
        kind = own ? own.getAttribute("data-new-item") : "";
      }
      err.textContent = "";
      form.reset();
      setDue("");  // reset leaves a hidden field's value as it was
      if (KIND_TITLE[kind]) form.elements.kind.value = kind;
      openedFor = KIND_TITLE[kind] ? kind : "";
      heading.textContent = KIND_TITLE[kind] || "New item";
      showDetails(false);
      syncKind();
      chips.reset();
      qa = NM.quickAdd.session();
      NM.quickAdd.busyUi(form, form.elements.title, false);
      fillProjects();
      dlg.showModal();
      form.elements.title.focus();
    }
    // One listener for the page, so a button drawn after load (an empty-state "New task") works too.
    document.addEventListener("click", function (e) {
      var b = e.target.closest && e.target.closest("[data-new-item]");
      if (b) open(b.getAttribute("data-new-item"));
    });
    dlg.querySelector("[data-cancel]").addEventListener("click", function () {
      dlg.close();
    });
    /* "Create and add another" (Ctrl or Cmd+Enter) keeps the dialog open, its kind, project and details, with an
       empty title for the next one. */
    var another = false;
    dlg.querySelector("[data-another]").addEventListener("click", function () { another = true; form.requestSubmit(); });
    form.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.altKey) { e.preventDefault(); another = true; form.requestSubmit(); }
    });
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var more = another;
      another = false;
      if (qa.busy()) return;
      var title = form.elements.title.value.trim();
      if (!title) {
        err.textContent = "Give it a title.";
        return;
      }
      err.textContent = "";
      NM.quickAdd.busyUi(form, form.elements.title, true);
      var pick = form.elements.project, projectId = pick ? pick.value : "";
      var isTask = form.elements.kind.value === "task";
      qa.submit(title, { ignored: chips.ignored(), body: form.elements.body.value, isTask: isTask, projectId: projectId || null, due: isTask ? form.elements.due.value : "" })
        .then(function (item) {
          if (more) {
            form.elements.title.value = "";
            chips.reset();
            qa = NM.quickAdd.session();
            form.elements.title.focus();
          } else {
            saved = true;
            dlg.close();
          }
          NM.quickAdd.addedText(item).then(function (text) {
            NM.toast(text, function () { NM.itemActions.run("archive", [item.id]).then(NM.refreshNav); });
          });
          NM.refreshNav();
          document.dispatchEvent(new CustomEvent("nm:created", { detail: item }));
          document.dispatchEvent(new CustomEvent("nm:changed"));
        })
        .catch(function (e2) {
          err.textContent = e2.message;
        })
        .then(function () { NM.quickAdd.busyUi(form, form.elements.title, false); });
    });
    document.addEventListener("keydown", function (e) {
      if (!NM.isTyping(e) && !e.metaKey && !e.ctrlKey && !e.altKey && e.key === "c") {
        e.preventDefault();
        open();
      }
    });
  }
  NM.wireNewItem = wireNewItem;
})();
