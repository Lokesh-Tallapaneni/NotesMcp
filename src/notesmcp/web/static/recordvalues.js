/* How a record's value reads in a table cell, a board card and the record page: each kind's format, the
   same validity checks the server makes, and which kinds keep to one line. Loaded before records.js. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});
  var esc = NM.esc;

  /* A date, an amount or a number is read whole, so its cell and header never wrap inside it;
     amounts and numbers also end on the right, so a column of them lines up by magnitude. */
  var ONE_LINE_KINDS = ["date", "datetime", "money", "number", "percent"];
  var RIGHT_KINDS = ["money", "number", "percent"];
  function kindClass(f) {
    if (!f || ONE_LINE_KINDS.indexOf(f.kind) < 0) return "";
    return "k-" + f.kind + (RIGHT_KINDS.indexOf(f.kind) >= 0 ? " num" : "");
  }
  /* A value as a row or the record page shows it; ``f`` (when known) picks the kind's format, and
     ``plain`` leaves links out (the first column is already a link to the record). */
  /* A many-reference: nothing when empty, else two names and "+n", like a row's tags. */
  function manyCell(v) {
    var names = (v.preview || []).slice(0, 2), rest = v.count - names.length;
    return esc(names.join(", ")) + (rest > 0 ? ' <span class="meta">+' + rest + "</span>" : "");
  }
  // Dates, amounts and numbers use tabular figures wherever they show: table, board card, record page.
  function cell(v, f, plain) {
    var out = cellText(v, f, plain);
    return out && kindClass(f) ? '<span class="nums">' + out + "</span>" : out;
  }
  function cellText(v, f, plain) {
    if (v === undefined || v === null) return "";
    var shown = f ? kindCell(v, f, plain) : null;
    if (shown !== null) return shown;
    if (Array.isArray(v)) return esc(v.join(", "));
    if (typeof v === "object") return v.count !== undefined ? manyCell(v) : esc(JSON.stringify(v));
    if (typeof v === "boolean") return v ? "Yes" : "No";
    return esc(String(v));
  }
  var formats = {};
  function formatOf(key, options) { return formats[key] || (formats[key] = new Intl.NumberFormat(undefined, options)); }
  /* The same checks the server makes (core/record_values.py): a value that fails them is shown as
     typed and marked, never formatted into nonsense or turned into a link. */
  var AMOUNT = /^-?\d{1,15}(\.\d{1,6})?$/;
  function isWebUrl(v) {
    if (/\s/.test(v)) return false;
    try { var u = new URL(v); return (u.protocol === "http:" || u.protocol === "https:") && !!u.hostname && !u.username && !u.password; } catch (x) { return false; }
  }
  function isEmail(v) {
    var parts = v.split("@");
    if (parts.length !== 2 || !parts[0] || /\s/.test(v)) return false;
    var labels = parts[1].split(".");
    return labels.length > 1 && labels.every(Boolean);
  }
  function asTyped(text) { return '<span class="due-over">' + esc(text) + "</span>"; }
  function moneyText(v) {
    var n = Number(v.amount);
    try { return formatOf("c:" + v.currency, { style: "currency", currency: v.currency }).format(n); } catch (x) { return v.amount + " " + v.currency; }
  }
  function whenText(iso) {
    var d = new Date(iso);
    if (isNaN(d)) return iso;
    return new Intl.DateTimeFormat(undefined, { timeZone: NM.zoneId(), weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }).format(d);
  }
  // "2026-12-09 10:30" on the server's clock: what the form shows, and reads back the same.
  function whenInput(iso) {
    var d = new Date(iso);
    return isNaN(d) ? iso : NM.ymdIn(NM.zoneId(), d) + " " + NM.clockIn(d);
  }
  function kindCell(v, f, plain) {
    if (f.kind === "datetime" && typeof v === "string") return esc(whenText(v));
    if (f.kind === "percent" && typeof v === "number") {
      var digits = f.precision === undefined ? 2 : f.precision;
      return esc(formatOf("p:" + digits, { style: "percent", minimumFractionDigits: digits, maximumFractionDigits: digits }).format(v));
    }
    if (f.kind === "money" && v && typeof v === "object" && v.amount !== undefined) {
      if (!v.currency || !AMOUNT.test(String(v.amount))) return asTyped(String(v.amount) + (v.currency ? " " + v.currency : ""));
      return esc(moneyText(v));
    }
    if ((f.kind === "url" && typeof v === "string" && !isWebUrl(v)) || (f.kind === "email" && typeof v === "string" && !isEmail(v))) return asTyped(v);
    if (f.kind === "url" && typeof v === "string") {
      var shown = v.replace(/^https?:\/\//i, "").replace(/\/$/, "");
      if (shown.length > 48) shown = shown.slice(0, 47) + "…";
      return plain ? esc(shown) : '<a class="link" href="' + esc(v) + '" target="_blank" rel="noopener noreferrer">' + esc(shown) + "</a>";
    }
    if (f.kind === "email" && typeof v === "string") return plain ? esc(v) : '<a class="link" href="mailto:' + esc(v) + '">' + esc(v) + "</a>";
    return null;
  }

  /* A day the calendar has: 2026-02-30 is not one. */
  function isDay(v) {
    var d = /^\d{4}-\d{2}-\d{2}$/.test(v) ? new Date(v + "T00:00:00Z") : null;
    return !!d && !isNaN(d) && d.toISOString().slice(0, 10) === v;
  }

  /* Whether a field in a group still holds what the form opened with. */
  function leftAlone(name, scope) {
    return [].every.call(scope.querySelectorAll('[name="' + name + '"], [name^="' + name + '."], [name="' + name + '#currency"]'), function (c) {
      if (c.type === "checkbox") return c.checked === c.defaultChecked;
      if (c.options) return !c.selectedOptions[0] || c.selectedOptions[0].defaultSelected || (!c.selectedIndex && !c.querySelector("[selected]"));
      return !c.validity.badInput && c.value === c.defaultValue;
    });
  }

  /* Redrawing a table's rows would drop the keyboard to the page. Called before the redraw, it answers what
     to call after it: focus goes back to the same control, or after a batch action (its bar is gone) to the
     row now at ``nth``. */
  function keepFocus(body, dlg, nth) {
    var at = document.activeElement, row = at && at.closest("tr[data-id]"), sort = at && at.getAttribute("data-sort");
    var inside = !!at && body.contains(at);
    return function place() {
      // A dialog on its way out hands the focus back only once it has closed.
      if (dlg.open) { dlg.addEventListener("close", function () { requestAnimationFrame(place); }, { once: true }); return; }
      if (document.activeElement !== document.body && document.activeElement.offsetParent) return;
      var rows = body.querySelectorAll("tr[data-id]"), to = null;
      if (inside && sort) to = body.querySelector('[data-sort="' + sort + '"]');
      else if (inside && row) {
        var same = body.querySelector('tr[data-id="' + row.getAttribute("data-id") + '"]');
        to = same && same.querySelector(at.matches("[data-pick]") ? "[data-pick]" : "a");
      } else if (typeof nth === "number" && rows.length) to = rows[Math.min(nth, rows.length - 1)].querySelector("a");
      if (to) to.focus({ preventScroll: true });
    };
  }

  NM.recordValues = { cell: cell, kindCell: kindCell, kindClass: kindClass, moneyText: moneyText, whenInput: whenInput, keepFocus: keepFocus, isDay: isDay, leftAlone: leftAlone };
})();
