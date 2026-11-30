/* Reminders: while NotesMCP is open, tell the person when a task with a due time is about to be due.
 * Off by default. Turning it on asks the browser for permission (only from a button press). A task
 * is announced once per due time. Needs the page open; no background push. */
(function () {
  var NM = (window.NM = window.NM || {});
  var KEY = "nm_reminders", SEEN = "nm_reminded", EVERY_MS = 30000, LATE_MS = 15 * 60000;

  function read(key, fallback) {
    try { return JSON.parse(localStorage.getItem(key)) || fallback; } catch (e) { return fallback; }
  }
  function write(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* storage full or blocked: reminders stay off */ }
  }

  var reminders = (NM.reminders = {
    LEADS: [[0, "When it is due"], [10, "10 minutes before"], [30, "30 minutes before"], [60, "1 hour before"]],
    supported: function () { return typeof window.Notification === "function"; },
    permission: function () { return reminders.supported() ? window.Notification.permission : "unsupported"; },
    settings: function () {
      var s = read(KEY, { on: false, lead: 10 });
      return { on: !!s.on, lead: Number(s.lead) || 0 };
    },
    save: function (s) { write(KEY, { on: !!s.on, lead: Number(s.lead) || 0 }); reminders.start(); },
    /* Turn on from a button press: asks the browser, and stays off when the answer is no. */
    enable: function (lead) {
      if (!reminders.supported()) return Promise.resolve("unsupported");
      return Promise.resolve(window.Notification.requestPermission()).then(function (answer) {
        reminders.save({ on: answer === "granted", lead: lead });
        return answer;
      });
    },
    disable: function () { reminders.save({ on: false, lead: reminders.settings().lead }); },
    /* A due time at exactly local midnight means "a day", not a time: it never fires a reminder. */
    hasTime: function (iso) {
      var d = new Date(iso);
      return d.getHours() !== 0 || d.getMinutes() !== 0;
    },
    due: function (items, now, leadMin, seen) {
      return items.filter(function (it) {
        if (!it.due_at || it.done || !reminders.hasTime(it.due_at)) return false;
        var due = new Date(it.due_at).getTime();
        return due - now <= leadMin * 60000 && now - due <= LATE_MS && !seen[it.id + "|" + it.due_at];
      });
    },
    check: function () {
      var s = reminders.settings();
      if (!s.on || reminders.permission() !== "granted") return Promise.resolve([]);
      var now = Date.now();
      var lo = new Date(now - LATE_MS).toISOString(), hi = new Date(now + s.lead * 60000).toISOString();
      var url = "/api/v1/queries/find-items?is_task=true&done=false&order_by=due&order=asc&limit=50&compact=true&due_after=" + encodeURIComponent(lo) + "&due_before=" + encodeURIComponent(hi);
      return NM.api(url).then(function (r) {
        var seen = read(SEEN, {});
        var fresh = reminders.due(r.items, now, s.lead, seen);
        fresh.forEach(function (it) {
          seen[it.id + "|" + it.due_at] = now;
          var n = new window.Notification(it.title, { body: "Due " + new Date(it.due_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }), tag: it.id });
          n.onclick = function () { window.focus(); window.location.href = "/item/" + encodeURIComponent(it.id); };
        });
        Object.keys(seen).forEach(function (k) { if (now - seen[k] > 2 * 86400000) delete seen[k]; });
        write(SEEN, seen);
        return fresh;
      }).catch(function () { return []; });
    },
    timer: null, holding: false, waiting: false,
    start: function () {
      if (reminders.timer) { clearInterval(reminders.timer); reminders.timer = null; }
      if (!reminders.settings().on) return;
      // One tab polls for all of them: the others wait for the lock and take over when that tab closes.
      var locks = typeof navigator !== "undefined" && navigator.locks;
      if (locks && !reminders.holding) {
        if (!reminders.waiting) {
          reminders.waiting = true;
          locks.request("nm-reminders", function () { reminders.holding = true; reminders.poll(); return new Promise(function () {}); });
        }
        return;
      }
      reminders.poll();
    },
    poll: function () {
      if (reminders.timer) return;
      reminders.check();
      reminders.timer = setInterval(reminders.check, EVERY_MS);
    },
  });
  reminders.start();
})();
