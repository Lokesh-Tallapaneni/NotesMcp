/* Quick add (dates and #tags read as you type) and the new item dialog. Loaded after ds.js. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});
  var empty = NM.isEmpty;


  /* --- quick add: read dates and #tags as you type; click a highlight to undo it ---------------- */
  /* The date phrases a capture box lifts out of a title: the same table as the server's
     CAPTURE_DATE_PHRASE (core/dates.py) and claudedocs/round4-contract.md section 4. The phrase
     is sent to the date-parse route, which decides the day. Longer forms come first. */
  var MONTH = "(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)";
  var DAY_NUMBER = "(?:[12]\\d|3[01]|0?[1-9])(?:st|nd|rd|th)?";
  var WEEKDAY = "(?:mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:r(?:s(?:day)?)?)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)";
  NM.DATE_PHRASE = "(?:today|tomorrow|(?:next|this)\\s+" + WEEKDAY + "|in\\s+\\d{1,3}\\s+(?:days?|weeks?)|" +
    MONTH + "\\s+" + DAY_NUMBER + "(?:,?\\s+\\d{4})?|" + DAY_NUMBER + "\\s+(?:of\\s+)?" + MONTH + "(?:,?\\s+\\d{4})?|" + WEEKDAY + ")";
  var DATE_WORD = new RegExp("(?:^|\\s)(" + NM.DATE_PHRASE + ")(?=\\s|$)", "i");
  var PRIORITY_WORD = /(?:^|\s)!(urgent|high|medium|low)(?=\s|$)/i;
  NM.REPEATS = [["days:1", "Daily"], ["weekdays:1", "Every weekday"], ["weeks:1", "Weekly"], ["weeks:2", "Every other week"], ["months:1", "Monthly"], ["years:1", "Yearly"]];
  NM.PLANS = [["none", "Not planned"], ["today", "Today"], ["evening", "This evening"], ["tomorrow", "Tomorrow"]];
  NM.PRIORITIES = [["urgent", "Urgent"], ["high", "High"], ["medium", "Medium"], ["low", "Low"]];
  NM.priorityChip = function (level) {
    return level ? '<span class="prio prio-' + level + '">' + level.charAt(0).toUpperCase() + level.slice(1) + "</span>" : "";
  };
  /* "every day", "every 2 weeks", "every other month", "every weekday": a repeat phrase in the capture text. */
  var REPEAT_PHRASE = /(?:^|\s)(every\s+(?:other\s+(?:day|week|month|year)|\d+\s+(?:days|weeks|months|years)|(?:day|week|weekday|month|year)))(?=\s|$)/i;
  /* "!14:00", "!2pm", "!9:30am": the time of day for the due date (today, or the next time it comes round). */
  var TIME_TOKEN = /(?:^|\s)!((?:1[0-2]|0?[1-9])(?::[0-5]\d)?\s?(?:am|pm)|(?:[01]?\d|2[0-3]):[0-5]\d)(?=\s|$)/i;
  NM.parseCapture = function (raw, ignored) {
    ignored = ignored || [];
    var tags = [], title = raw, dateWord = null, priority = null, repeat = null, timeWord = null;
    (raw.match(/#[\w-]+/g) || []).forEach(function (t) {
      var name = t.slice(1).toLowerCase();
      if (ignored.indexOf("#" + name) === -1 && tags.indexOf(name) === -1) tags.push(name);
    });
    tags.forEach(function (t) { title = title.replace(new RegExp("\\s*#" + t + "(?![\\w-])", "i"), ""); });
    var pm = title.match(PRIORITY_WORD);
    if (pm && ignored.indexOf("!" + pm[1].toLowerCase()) === -1) { priority = pm[1].toLowerCase(); title = title.replace(PRIORITY_WORD, " "); }
    var tm = title.match(TIME_TOKEN);
    if (tm && ignored.indexOf("!" + tm[1].toLowerCase()) === -1) { timeWord = tm[1].toLowerCase().replace(/\s+/g, ""); title = title.replace(TIME_TOKEN, " "); }
    var rm = title.match(REPEAT_PHRASE), count = rm && /\d+/.exec(rm[1]);
    // The server repeats every 1 to 365 units; another count stays in the title.
    if (count && !(+count[0] >= 1 && +count[0] <= 365)) rm = null;
    if (rm && ignored.indexOf(rm[1].toLowerCase()) === -1) { repeat = rm[1].toLowerCase().replace(/\s+/g, " "); title = title.replace(REPEAT_PHRASE, " "); }
    var m = title.match(DATE_WORD);
    if (m && ignored.indexOf(m[1].toLowerCase()) === -1) { dateWord = m[1].toLowerCase(); title = title.replace(DATE_WORD, " "); }
    return { title: title.replace(/\s+/g, " ").trim(), tags: tags, dateWord: dateWord, priority: priority, repeat: repeat, timeWord: timeWord };
  };
  NM.dateFor = function (word, timeWord) {
    function ask(text) { return NM.server.dates.parse(text).catch(function (e) { if (e.status === 422) return null; throw e; }); }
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
    var ignored = [], seq = 0;
    function chip(token, label, aria, what) {
      return '<button type="button" class="chip" data-ignore="' + NM.esc(token) + '" aria-label="Undo ' + aria + " " + NM.esc(what === undefined ? token : what) + '">' + label + " ×</button>";
    }
    function paint() {
      var mine = ++seq, p = NM.parseCapture(input.value, ignored);
      var chips = [];
      if (p.repeat) chips.push(chip(p.repeat, "Repeats " + NM.esc(p.repeat), "repeat"));
      if (p.priority) chips.push(chip("!" + p.priority, "Priority " + p.priority, "priority", p.priority));
      p.tags.forEach(function (t) { chips.push(chip("#" + t, "Tag " + NM.esc(t), "tag", t)); });
      if (!p.dateWord && !p.timeWord) { chipsEl.innerHTML = chips.join(" "); chipsEl.hidden = !chips.length; return; }
      var undo = p.timeWord && !p.dateWord ? "!" + p.timeWord : p.dateWord;
      NM.dateFor(p.dateWord, p.timeWord).then(function (r) {
        if (mine !== seq) return;
        if (r) {
          var at = p.timeWord ? " " + new Date(r.iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "";
          chips.unshift(chip(undo, "Due " + NM.esc(NM.day(r.iso)) + NM.esc(at), "date"));
        }
        chipsEl.innerHTML = chips.join(" "); chipsEl.hidden = !chips.length;
      });
    }
    input.addEventListener("input", paint);
    chipsEl.addEventListener("click", function (e) {
      var b = e.target.closest("[data-ignore]");
      if (!b) return;
      ignored.push(b.getAttribute("data-ignore"));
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
    // ``kind`` comes from the button (data-new-item="note"); a key press takes the page's own New button's.
    function open(kind) {
      if (!KIND_TITLE[kind]) {
        var own = document.querySelector('[data-new-item="note"], [data-new-item="task"]');
        kind = own ? own.getAttribute("data-new-item") : "";
      }
      err.textContent = "";
      form.reset();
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
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      if (qa.busy()) return;
      var title = form.elements.title.value.trim();
      if (!title) {
        err.textContent = "Give it a title.";
        return;
      }
      err.textContent = "";
      NM.quickAdd.busyUi(form, form.elements.title, true);
      var pick = form.elements.project, projectId = pick ? pick.value : "";
      var projectName = projectId ? pick.options[pick.selectedIndex].textContent : "";
      var isTask = form.elements.kind.value === "task";
      qa.submit(title, { ignored: chips.ignored(), body: form.elements.body.value, isTask: isTask, projectId: projectId || null, due: isTask ? form.elements.due.value : "" })
        .then(function (item) {
          dlg.close();
          NM.toast(NM.addedText(item, projectName), function () {
            NM.itemActions.run("archive", [item.id]).then(NM.refreshNav);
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
