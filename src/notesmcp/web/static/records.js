/* Records: the types overview, one type's table, one record and a type's schema editor.
   The page is a shell; every number and row comes from the record-types, records and
   /record-history. A write goes through the same validator as the MCP tools, so a rule broken
   here is explained with the server's own errors, next to the field they name. */
(function () {
  "use strict";
  var NM = window.NM;
  var root = document.getElementById("records-root");
  if (!root) return;
  var $ = function (id) { return document.getElementById(id); };
  var esc = NM.esc;
  var view = root.getAttribute("data-view");
  var projectId = root.getAttribute("data-project") || "";
  var typeName = root.getAttribute("data-type") || "";
  var recordId = root.getAttribute("data-record") || "";
  var body = $("records-body"), actions = $("head-actions"), titleEl = $("records-title"), sub = $("sub");
  var dlg = $("record-dialog");
  var fail = NM.showError;

  /* ---------------- small helpers ---------------- */
  function enc(s) { return encodeURIComponent(s); }
  function tableUrl(project, type) { return "/records/" + enc(project) + "/" + enc(type); }
  function recordUrl(id) { return "/record/" + enc(id); }
  function human(name) { var s = String(name).replace(/_/g, " "); return s.charAt(0).toUpperCase() + s.slice(1); }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : (many || one + "s")); }
  // The words the Android app uses for records that break their type's rules.
  function breaking(n) { return plural(n, "record") + (n === 1 ? " breaks a rule" : " break a rule"); }
  // One record's own count, the same words as the Android app.
  function breaks(n) { return "breaks " + plural(n, "rule"); }
  // The top-level field an error belongs to ("contacts[2]" and "address.city" belong to their field).
  function errorField(e) { return String(e.path).split(/[.\[]/)[0]; }
  function empty(msg) { body.innerHTML = '<div class="empty">' + msg + "</div>"; }
  function debounce(fn, ms) { var t; return function () { var a = arguments; clearTimeout(t); t = setTimeout(function () { fn.apply(null, a); }, ms); }; }
  function fieldOf(def, name) { return (def.fields || []).filter(function (f) { return f.name === name; })[0]; }
  function isRef(f) { return !!f && (f.kind === "reference" || (f.kind === "list" && f.item && f.item.kind === "reference")); }
  function refTarget(f) { return f.kind === "reference" ? f.target_type : f.item.target_type; }
  function refMany(f) { return f.kind === "list" || !!f.many; }

  /* One sentence per server error, in the person's words. */
  function say(e) {
    var who = human(String(e.path || "record").replace(/\[\d+\]/g, "").replace(/\./g, " "));
    var x = e.expected;
    var rules = {
      required: who + " is required.",
      type: who + " must be " + (x === "a value" ? "a value" : (/^[aeiou]/.test(String(x)) ? "an " : "a ") + x) + ".",
      one_of: who + " must be one of: " + (e.options || []).join(", ") + ".",
      minimum: who + " must be at least " + x + ".",
      maximum: who + " must be at most " + x + ".",
      min_length: who + " needs at least " + plural(Number(x), "character") + ".",
      max_length: who + " can have at most " + plural(Number(x), "character") + ".",
      pattern: who + " is not in the expected format.",
      min_items: who + " needs at least " + plural(Number(x), "item") + ".",
      max_items: who + " can have at most " + plural(Number(x), "item") + ".",
      unknown_field: who + " is not a field of this type.",
      reference_not_found: who + " points at a record that does not exist.",
      reference_wrong_type: who + " must point at a " + x + " record.",
      invalid_field_name: "“" + (e.received || e.path) + "” is not a usable field name: use lowercase letters, digits and underscores, starting with a letter.",
      reserved_name: "“" + (e.received || e.path) + "” is a name every record already uses; pick another field name.",
      invalid_pattern: who + " has a pattern that cannot be used: " + x + ".",
      invalid_name: "The type name must be " + x + ".",
      immutable_name: "A type keeps the name it was created with (“" + x + "”).",
      fields_required: "Add at least one field.",
      too_many_fields: "A type can have at most " + x + " fields; this one has " + e.received + ".",
      too_many_summary_fields: "Lists can show at most " + x + " fields; " + e.received + " are picked.",
      options_required: who + " needs at least one option.",
      target_required: who + " needs the record type it points at.",
      item_required: who + " needs to say what each item in the list is.",
      invalid_item_kind: who + " can only hold plain values, not " + e.received + " items.",
      reference_in_object: who + " cannot hold a reference inside a group of fields.",
      default_invalid: who + " has a default that does not fit: it must be " + x + ".",
      unknown_summary_field: "“" + (e.received || e.path) + "” is shown in lists but is not a field of this type.",
      invalid_summary_field: "“" + (e.received || e.path) + "” cannot be shown in lists: pick a short plain field.",
      unknown_key_field: "“" + (e.received || e.path) + "” is part of the key but is not a field of this type.",
      invalid_key_field: "“" + (e.received || e.path) + "” cannot be part of the key: it must be a required plain field.",
      duplicate_field: who + " is used twice.",
      unknown_target_type: who + " points at a type that does not exist yet.",
      too_large: "That record is too big (" + x + ").",
      datetime: who + " must be a real date and time, such as 2026-12-09 09:30 or “fri 3pm”.",
      url: who + " must be a web address starting with http:// or https://.",
      email: who + " must be an email address, such as name@example.com.",
      money: who + " must be an amount such as 12.50.",
      currency: who + " must use " + x + ".",
      precision: who + " can show " + x + " decimals.",
      invalid_attribute: who + " cannot have that setting: " + x + ".",
      invalid_value: who + " must be " + x + ".",
      invalid_operator: who + " cannot be compared that way.",
      invalid_sort: "“" + (e.received || e.path) + "” cannot be sorted: sort by " + x + ".",
      filter_needs_currency: who + " can be filtered or sorted only with one fixed currency."
    };
    return rules[e.rule] || (who + ": " + e.rule + (x ? " (expected " + x + ")" : "") + ".");
  }
  var STALE_FORM = "This record changed somewhere else since you opened it. Your edit was not saved; close the form and open it again to see the latest.";
  function errorsOf(err) { return (err && err.details && err.details.errors) || []; }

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
  function rowTitle(row) {
    var keys = Object.keys(row);
    for (var i = 0; i < keys.length; i++) {
      if (["id", "text_clipped", "related", "referenced_by"].indexOf(keys[i]) < 0 && typeof row[keys[i]] === "string" && row[keys[i]]) return row[keys[i]];
    }
    return row.id;
  }
  /* The server decides which fields a compact row carries (shown_fields), so columns and rows agree. */
  function columnsOf(def) { return def.shown_fields || def.summary_fields || []; }
  function titleOf(def, record) {
    var cols = columnsOf(def);
    for (var i = 0; i < cols.length; i++) { if (typeof record[cols[i]] === "string" && record[cols[i]]) return record[cols[i]]; }
    return record.id;
  }
  function notFound(err, what) {
    if (err && err.status === 404) { if (titleEl) titleEl.textContent = what; if (sub) sub.textContent = ""; empty("This " + what.toLowerCase() + " does not exist."); return; }
    fail(err);
  }

  /* ---------------- types overview ---------------- */
  function showTypes() {
    titleEl.textContent = "Records";
    Promise.all([NM.server.records.overview(), NM.server.projects.all({ include_archived: false })]).then(function (r) {
      var projects = r[0].projects, all = r[1].items;
      var types = projects.reduce(function (n, p) { return n + p.types.length; }, 0);
      sub.textContent = projects.length ? plural(projects.length, "project") + " · " + plural(types, "type") : "";
      // A type belongs to a project: with none there is nothing to pick, so the empty state says where to start.
      if (!all.length) { actions.innerHTML = ""; empty('No record types yet. A record type belongs to a project, so <a class="link" href="/projects">create a project</a> first.'); return; }
      var pick = '<select class="field" id="new-type-project" aria-label="Project for a new type">' + NM.projectOptions(all, projects.length ? projects[0].id : "") + "</select>";
      actions.innerHTML = pick + '<a class="btn primary" id="new-type" href="#">New record type</a>';
      var link = function () { $("new-type").setAttribute("href", tableUrl($("new-type-project").value, "_new") + "/schema"); };
      link();
      $("new-type-project").addEventListener("change", link);
      if (!projects.length) { empty("No record types yet. A record type describes the things you keep, such as companies or jobs, so an agent and you can both read and write them the same way."); return; }
      body.innerHTML = projects.map(function (p) {
        return '<div data-project="' + esc(p.id) + '"><h2 class="h2 u-pad-16">' + esc(p.name) + '</h2><table class="grid stack-grid"><thead><tr><th>Type</th><th>What it is</th><th class="num">Records</th><th>Mode</th><th></th></tr></thead><tbody>' +
          p.types.map(function (t) {
            return '<tr data-type="' + esc(t.name) + '"><td><a data-type-link="' + esc(t.name) + '" href="' + tableUrl(p.id, t.name) + '">' + esc(t.name) + "</a></td><td>" + esc(t.purpose) + '</td><td class="num">' + NM.cellLabel("Records") + t.records + "</td><td>" + NM.cellLabel("Mode") + esc(t.mode) + "</td><td>" +
              (t.violations ? '<a href="' + tableUrl(p.id, t.name) + '">' + breaking(t.violations) + "</a>" : "") + "</td></tr>";
          }).join("") + "</tbody></table></div>";
      }).join("");
    }).catch(fail);
  }

  /* ---------------- one type's table ---------------- */
  // ``view`` is what the URL holds: sort, filters, columns and search (NM.tableState).
  var tab = { def: null, next: null, total: 0, seq: 0, rows: [], view: null, filterErrors: {}, refTitles: {}, views: [] };
  // The rows picked for a batch action: their ids, or every record the table matches (all), and why
  // each one the last action refused was left as it was.
  var pick = { ids: new Set(), all: false, last: -1, why: {} };

  function showTable() {
    NM.server.records.type(projectId, typeName).then(function (def) {
      tab.def = def;
      tab.view = NM.tableState.read(window.location.search, (def.fields || []).map(function (f) { return f.name; }));
      // A link made before the schema changed may name a filter or sort the type no longer offers.
      var offered = tab.view.filters.filter(function (f) { return (def.filterable[f.field] || []).indexOf(f.op) >= 0; });
      tab.view.dropped += tab.view.filters.length - offered.length;
      tab.view.filters = offered;
      if (tab.view.sort && def.sortable.indexOf(tab.view.sort.field) < 0) { tab.view.sort = null; tab.view.dropped++; }
      titleEl.textContent = def.name;
      actions.innerHTML = '<input class="field" id="rec-q" type="search" placeholder="Search ' + esc(def.name.toLowerCase()) + '" aria-label="Search records" autocomplete="off">' +
        '<span id="rec-layout"></span><button type="button" class="btn primary" id="rec-new">New record</button><a class="btn" id="rec-schema" href="' + tableUrl(projectId, def.name) + '/schema">Schema</a>';
      $("rec-q").value = tab.view.q;
      $("rec-q").addEventListener("input", debounce(function () { tab.view.q = $("rec-q").value.trim(); loadRows(true); }, 200));
      $("rec-new").addEventListener("click", function () { openForm(def, null, { project: projectId, after: function () { loadRows(true); } }); });
      body.insertAdjacentHTML("beforebegin", '<div class="tabs ink u-mb-8" role="tablist" aria-label="Saved views" id="rec-views" hidden></div><div id="rec-tools" class="rec-tools hstack wrap"></div>');
      paintTools();
      loadRows(true);
      loadViews();
    }).catch(function (e) { notFound(e, "Record type"); });
  }

  /* ---------------- the table's sort, filters and columns ---------------- */
  function shownColumns(def) { return tab.view && tab.view.cols ? tab.view.cols : columnsOf(def); }
  function filterFields(def) {
    return Object.keys(def.filterable).map(function (name) { return { name: name, label: human(name), ops: def.filterable[name] }; });
  }
  // A filter keeps its value as text (as the URL does); the request sends the type each kind compares.
  function sentValue(f, text) {
    if (f.kind === "boolean") return text === "true";
    if (["number", "percent", "money"].indexOf(f.kind) >= 0) return isNaN(Number(text)) ? text : Number(text);
    return text;
  }
  function filterValueText(f, text) {
    if (f.kind === "boolean") return text === "true" ? "Yes" : "No";
    if (f.kind === "reference") return tab.refTitles[text] || "a chosen record";
    if (f.kind === "money") return moneyText({ amount: text, currency: f.currency });
    if (f.kind === "percent" || f.kind === "datetime") return kindCell(sentValue(f, text), f, true) || text;
    return text;
  }
  function filterValueHtml(name, value) {
    var f = fieldOf(tab.def, name), v = value === undefined || value === null ? "" : String(value);
    var input = function (type, shown, extra) { return '<input class="field" type="' + type + '" data-filter-value value="' + esc(shown) + '" aria-label="Value"' + (extra || "") + ">"; };
    if (f.kind === "enum") return '<select class="field" data-filter-value aria-label="Value">' + (f.options || []).map(function (o) { return '<option value="' + esc(o) + '"' + (o === v ? " selected" : "") + ">" + esc(o) + "</option>"; }).join("") + "</select>";
    if (f.kind === "boolean") return '<select class="field" data-filter-value aria-label="Value"><option value="true">Yes</option><option value="false"' + (v === "false" ? " selected" : "") + ">No</option></select>";
    if (f.kind === "reference") {
      // The records it can point at, filled once they arrive; a value from the URL stays chosen meanwhile.
      var sel = '<select class="field" data-filter-value data-ref-target="' + esc(f.target_type) + '" aria-label="Value">' + (v ? '<option value="' + esc(v) + '" selected>' + esc(tab.refTitles[v] || "Loading…") + "</option>" : "") + "</select>";
      setTimeout(function () { fillReferenceChoices(f.target_type, v); }, 0);
      return sel;
    }
    if (f.kind === "number" || f.kind === "money") return input("number", v, ' step="any"');
    if (f.kind === "percent") return input("number", v === "" ? "" : String(Math.round(Number(v) * 1e6) / 1e4), ' step="any"') + '<span aria-hidden="true">%</span>';
    if (f.kind === "date") return input("date", v);
    if (f.kind === "datetime") return input("datetime-local", v ? whenInput(v).replace(" ", "T") : "");
    return input("text", v, ' autocomplete="off"');
  }
  function readFilterValue(name, row) {
    var f = fieldOf(tab.def, name), el = row.querySelector("[data-filter-value]"), raw = el ? el.value.trim() : "";
    if (raw === "") return "";
    if (f.kind === "percent") return isNaN(Number(raw)) ? raw : String(Number((Number(raw) / 100).toFixed(10)));
    if (f.kind === "datetime") return NM.atInZone(raw.slice(0, 10), +raw.slice(11, 13), +raw.slice(14, 16)).toISOString().replace(".000Z", "Z");
    if (f.kind === "reference") { var opt = el.options[el.selectedIndex]; if (opt) tab.refTitles[raw] = opt.textContent; }
    return raw;
  }
  function fillReferenceChoices(target, chosen) {
    NM.server.records.find({ project_id: projectId, type_name: target, limit: 100, fit: true }).then(function (r) {
      r.items.forEach(function (row) { tab.refTitles[row.id] = rowTitle(row); });
      [].forEach.call(document.querySelectorAll('#filter-menu [data-ref-target="' + target + '"]'), function (sel) {
        var keep = sel.value || chosen;
        sel.innerHTML = r.items.map(function (row) { return '<option value="' + esc(row.id) + '"' + (row.id === keep ? " selected" : "") + ">" + esc(rowTitle(row)) + "</option>"; }).join("");
      });
    }).catch(fail);
  }
  function remember() { history.replaceState(history.state, "", window.location.pathname + NM.tableState.write(tab.view)); }

  function paintTools() {
    if (tab.views.length) paintViews();
    var def = tab.def, view = tab.view, host = $("rec-tools");
    var count = view.filters.length;
    var sortChoices = '<option value="">No sort</option>' + def.sortable.map(function (name) {
      return ["asc", "desc"].map(function (dir) {
        var on = view.sort && view.sort.field === name && view.sort.dir === dir;
        return '<option value="' + esc(name) + ":" + dir + '"' + (on ? " selected" : "") + ">" + esc(human(name)) + (dir === "asc" ? " ↑" : " ↓") + "</option>";
      }).join("");
    }).join("");
    var enums = enumFields(def), onBoard = !!boardField();
    var layout = enums.length ? '<div class="seg" role="group" aria-label="Layout"><button type="button" data-layout="table" aria-pressed="' + !onBoard + '">Table</button><button type="button" data-layout="board" aria-pressed="' + onBoard + '">Board</button></div>' : "";
    var groupBy = onBoard && enums.length > 1 ? '<select class="field" id="rec-group" aria-label="Board columns by">' + enums.map(function (f) { return '<option value="' + esc(f.name) + '"' + (f.name === boardField() ? " selected" : "") + ">By " + esc(human(f.name)) + "</option>"; }).join("") + "</select>" : "";
    // The layout sits with the page's actions, so a phone's tool row stays one line above the rows.
    $("rec-layout").innerHTML = layout;
    body.classList.toggle("is-board", onBoard);
    host.innerHTML = groupBy + (Object.keys(def.filterable).length ? '<button type="button" class="btn" id="rec-filter" aria-haspopup="dialog">' + (count ? "Filter · " + count : "Filter") + "</button>" : "") +
      (onBoard ? "" : '<button type="button" class="btn" id="rec-columns" aria-haspopup="dialog">Columns</button>') +
      '<button type="button" class="btn quiet" id="rec-save-view" aria-haspopup="dialog"' + (unsaved() ? "" : " hidden") + ">Save view</button>" +
      (def.sortable.length ? '<select class="field rec-sort-phone" id="rec-sort" aria-label="Sort by">' + sortChoices + "</select>" : "") +
      view.filters.map(function (filter, i) {
        var f = fieldOf(def, filter.field), error = tab.filterErrors[i];
        var text = NM.filterSentence(human(filter.field), filter.op, filterValueText(f, filter.value));
        return '<span class="pill' + (error ? " is-error" : "") + '" data-filter-chip="' + i + '"' + (error ? ' title="' + esc(error) + '"' : "") + ">" + esc(error ? text + ": " + error : text) +
          '<button type="button" data-unfilter="' + i + '" aria-label="Remove filter ' + esc(text) + '">×</button></span>';
      }).join("") +
      (view.dropped ? '<span class="pill" role="status" id="rec-dropped">' + plural(view.dropped, "saved setting") + " no longer " + (view.dropped === 1 ? "applies" : "apply") + '<button type="button" data-undrop aria-label="Dismiss">×</button></span>' : "");
  }

  /* ---------------- saved views: "All", then each view, as tabs above the table ---------------- */
  function viewScope() { return "record_type:" + tab.def.id; }
  function loadViews() {
    return NM.server.savedViews.list(viewScope()).then(function (d) { tab.views = d.items; paintViews(); paintTools(); }).catch(fail);
  }
  // A view and a link are the same thing: the tab whose choices match the URL's is the selected one.
  function paintViews() {
    var host = $("rec-views"), now = NM.tableState.write(tab.view);
    host.hidden = !tab.views.length;
    if (host.hidden) return;
    var tabHtml = function (attrs, selected, label) { return '<button type="button" role="tab" class="tab" ' + attrs + ' aria-selected="' + selected + '">' + esc(label) + "</button>"; };
    host.innerHTML = tabHtml("data-view-all", now === "", "All") + tab.views.map(function (v) {
      var mine = NM.tableState.write(NM.tableState.fromView(v.state)) === now;
      return '<span class="tab-wrap s-f1fab47">' + tabHtml('data-view-id="' + esc(v.id) + '" aria-keyshortcuts="Delete" title="Saved view (press Delete to remove it)"', mine, v.name) +
        '<button type="button" class="btn quiet s-ca0e247" data-view-del="' + esc(v.id) + '" aria-hidden="true" tabindex="-1">×</button></span>';
    }).join("");
    NM.ink.sync(host);
  }
  // Save view shows only while the table has choices that no view (and not All) already keeps;
  // the selected tab follows the same comparison. Nothing is re-rendered under an open popover.
  function syncViews() {
    var button = $("rec-save-view");
    if (button) button.hidden = !unsaved();
    if (tab.views.length) paintViews();
  }
  function unsaved() {
    var now = NM.tableState.write(tab.view);
    return now !== "" && !tab.views.some(function (v) { return NM.tableState.write(NM.tableState.fromView(v.state)) === now; });
  }
  function openView(view) {
    tab.view = view ? NM.tableState.fromView(view.state, view.dropped.length) : NM.tableState.fromView({}, 0);
    tab.filterErrors = {};
    $("rec-q").value = tab.view.q;
    remember(); paintTools(); loadRows(true);
  }
  function deleteView(id) {
    var gone = tab.views.filter(function (v) { return v.id === id; })[0];
    if (!gone) return;
    NM.server.savedViews.remove(id).then(function () {
      // Undo saves the same name and choices again.
      NM.toast("Removed view: " + gone.name, function () {
        NM.server.savedViews.save(viewScope(), gone.name, gone.state).then(loadViews).catch(function (err) { NM.toast(err.message); });
      });
      return loadViews();
    }).catch(function (err) { NM.toast(err.message); });
  }
  function saveView(name) {
    $("vd-save").disabled = true;
    NM.server.savedViews.save(viewScope(), name, NM.tableState.toView(tab.view)).then(function (v) {
      $("view-dialog").close();
      NM.toast("Saved view: " + v.name);
      return loadViews();
    }).catch(function (err) { $("vd-err").textContent = err.message; }).then(function () { $("vd-save").disabled = false; });
  }

  function setFilters(filters) {
    tab.view.filters = filters;
    tab.filterErrors = {};
    remember(); paintTools(); loadRows(true);
  }
  function openFilters() {
    NM.editFilters($("rec-filter"), { fields: filterFields(tab.def), filters: tab.view.filters, valueHtml: filterValueHtml, readValue: readFilterValue })
      .then(function (filters) { if (filters) setFilters(filters); });
  }
  function setLayout(layout, by) {
    tab.view.layout = layout;
    tab.view.by = layout === "board" ? by || null : null;
    paintTools();
    loadRows(true);
  }
  function setSort(sort) { tab.view.sort = sort; remember(); paintTools(); loadRows(true); }
  // Header buttons go ascending, descending, then back to no sort.
  function cycleSort(name) {
    var now = tab.view.sort;
    if (!now || now.field !== name) setSort({ field: name, dir: "asc" });
    else if (now.dir === "asc") setSort({ field: name, dir: "desc" });
    else setSort(null);
  }
  function openColumns(anchor) {
    var def = tab.def, shown = shownColumns(def);
    var box = document.createElement("div");
    box.id = "columns-menu"; box.className = "menu columns-menu"; box.setAttribute("role", "dialog"); box.setAttribute("aria-label", "Columns");
    box.innerHTML = '<div class="menu-head">Columns</div>' + (def.fields || []).filter(function (f) { return f.kind !== "object"; }).map(function (f) {
      return '<label><input type="checkbox" value="' + esc(f.name) + '"' + (shown.indexOf(f.name) >= 0 ? " checked" : "") + "> " + esc(human(f.name)) + "</label>";
    }).join("") + '<div class="dialog-actions"><button type="button" class="btn quiet" data-cols-reset>Default</button></div>';
    var stop = NM.popover(box, { anchor: anchor, arrows: false, at: function () { var r = anchor.getBoundingClientRect(); return { left: r.left, top: r.bottom + 6 }; } });
    box.addEventListener("change", function () {
      var picked = [].filter.call(box.querySelectorAll("input:checked"), function () { return true; }).map(function (el) { return el.value; });
      // A table keeps at least one column: the last box cannot be unticked.
      if (!picked.length) { box.querySelector("input").checked = true; return; }
      var order = (def.fields || []).map(function (f) { return f.name; });
      picked.sort(function (a, b) { return order.indexOf(a) - order.indexOf(b); });
      tab.view.cols = picked.join(",") === columnsOf(def).join(",") ? null : picked;
      remember(); loadRows(true);
    });
    box.querySelector("[data-cols-reset]").addEventListener("click", function () { tab.view.cols = null; remember(); stop(true); loadRows(true); });
  }
  function rowsQuery(reset) {
    var def = tab.def, view = tab.view;
    return {
      project_id: projectId, type_name: def.name, limit: 25, cursor: reset ? null : tab.next, q: view.q || null,
      fields: view.cols ? shownColumns(def) : null,
      order_by: view.sort ? view.sort.field : null, order: view.sort ? view.sort.dir : "asc",
      filters: view.filters.length ? view.filters.map(function (filter) { return { field: filter.field, op: filter.op, value: sentValue(fieldOf(def, filter.field), filter.value) }; }) : null
    };
  }

  /* ``keep`` holds the selection over a reload (after a batch action, the refused rows stay picked). */
  function loadRows(reset, keep) {
    var mine = ++tab.seq;
    if (reset && !keep) clearPick();
    remember();
    syncViews();
    if (boardField()) { loadBoard(mine); return; }
    // The old rows stay where they are, dimmed, until the answer swaps them in one pass.
    body.classList.add("is-searching"); body.setAttribute("aria-busy", "true");
    var settle = function () { if (mine === tab.seq) { body.classList.remove("is-searching"); body.setAttribute("aria-busy", "false"); } };
    // Which rows break a rule rides along only when the type has any.
    NM.server.records.find(Object.assign(rowsQuery(reset), { fit: true }, tab.def.violations ? { include: ["violations"] } : {})).then(function (r) {
      if (mine !== tab.seq) return;
      settle();
      tab.broken = Object.assign(reset ? {} : tab.broken || {}, r.violations || {});
      tab.rows = reset ? r.items : tab.rows.concat(r.items);
      tab.next = r.next_cursor;
      tab.total = r.total;
      NM.listContext.remember(tab.rows.map(function (row) { return row.id; }), tab.total,
        { call: "records.find", arg: Object.assign(rowsQuery(true), { fit: true }), cursor: tab.next });
      paintTable(null);
      paintBulk();
    }).catch(function (e) {
      if (mine !== tab.seq) return;
      settle();
      rowsFailed(e);
    });
  }

  function rowsFailed(e) {
    if (e.code === "page_too_large") { tab.rows = []; tab.next = null; tab.total = e.details.total; paintTable(e.details.reason); return; }
    var errors = errorsOf(e).filter(function (x) { return /^filters\[\d+\]/.test(String(x.path)); });
    if (errors.length) {
      // A filter the server refuses turns its chip red with the reason; the rows stay as they were.
      errors.forEach(function (x) { tab.filterErrors[+/\d+/.exec(x.path)[0]] = say(Object.assign({}, x, { path: tab.view.filters[+/\d+/.exec(x.path)[0]].field })); });
      paintTools();
      return;
    }
    fail(e);
  }

  /* ---------------- the board: the same records in one column per option of an enum field ---------------- */
  function enumFields(def) { return (def.fields || []).filter(function (f) { return f.kind === "enum"; }); }
  // The field the board groups by, or null while the table is shown.
  function boardField() {
    if (tab.view.layout !== "board") return null;
    var enums = enumFields(tab.def), named = enums.filter(function (f) { return f.name === tab.view.by; })[0];
    return (named || enums[0] || {}).name || null;
  }
  var boardNow = null;
  function loadBoard(mine) {
    paintBulk();
    var field = boardField();
    if (!boardNow || boardNow.field !== field || !body.contains(boardNow.host)) {
      body.innerHTML = '<div class="rec-board"></div>';
      var host = body.firstChild;
      boardNow = { field: field, host: host, board: NM.recordBoard(host, {
        project: projectId, def: tab.def, field: field, fieldOf: function (n) { return fieldOf(tab.def, n); },
        query: function () { var q = rowsQuery(true); delete q.fields; return q; },
        titleOf: function (row) { return titleOf(tab.def, row); },
        cellHtml: function (v, f) { return cell(v, f, true); },
        human: human, urlOf: recordUrl, say: say,
        onLoaded: function (total) { tab.total = total; sub.textContent = plural(total, "record") + " · " + tab.def.mode + " mode"; }
      }) };
    }
    boardNow.board.load().catch(function (e) { if (mine === tab.seq) rowsFailed(e); });
  }

  /* A date, an amount or a number is read whole, so its cell and header never wrap inside it;
     amounts and numbers also end on the right, so a column of them lines up by magnitude. */
  var ONE_LINE_KINDS = ["date", "datetime", "money", "number", "percent"];
  var RIGHT_KINDS = ["money", "number", "percent"];
  function kindClass(f) {
    if (!f || ONE_LINE_KINDS.indexOf(f.kind) < 0) return "";
    return "k-" + f.kind + (RIGHT_KINDS.indexOf(f.kind) >= 0 ? " num" : "");
  }
  function paintTable(tooBig) {
    var def = tab.def, cols = shownColumns(def), view = tab.view;
    sub.textContent = plural(tab.total, "record") + " · " + def.mode + " mode";
    var panel = $("rec-violations-panel") ? $("rec-violations-panel").outerHTML : "";
    var open = !!panel && !$("rec-violations-panel").hidden;
    // A lasting status, so a slim chip above the rows rather than a full button row.
    var note = def.violations ? '<div class="rec-breaks"><button type="button" class="status-chip" id="rec-violations" aria-controls="rec-violations-panel" aria-expanded="' + open + '"><span>' + breaking(def.violations) + "</span></button></div>" + (panel || '<div id="rec-violations-panel" hidden></div>') : "";
    if (tooBig) { body.innerHTML = note + '<div class="empty">' + esc(tooBig) + "</div>"; return; }
    if (!tab.rows.length) {
      var narrowed = view.q || view.filters.length;
      body.innerHTML = note + '<div class="empty">' + (narrowed ? (view.q ? "Nothing matches “" + esc(view.q) + "”" + (view.filters.length ? " with these filters." : ".") : "No records match these filters.") : "No " + esc(def.name.toLowerCase()) + " records yet. Add the first one.") + "</div>";
      return;
    }
    var allShown = tab.rows.every(function (row) { return pick.all || pick.ids.has(row.id); });
    var kinds = cols.map(function (c) { var k = kindClass(fieldOf(def, c)); return k ? ' class="' + k + '"' : ""; });
    body.innerHTML = note + '<div class="u-scroll-x"><table class="grid stack-grid rec-table' + (pick.all || pick.ids.size ? " selecting" : "") + '"><thead><tr><th class="sel-col"><input type="checkbox" data-pick-shown aria-label="Select every record shown"' + (allShown ? " checked" : "") + "></th>" + cols.map(function (c, i) {
      if (def.sortable.indexOf(c) < 0) return "<th" + kinds[i] + ">" + esc(human(c)) + "</th>";
      var dir = view.sort && view.sort.field === c ? view.sort.dir : "";
      var mark = dir === "asc" ? "↑" : dir === "desc" ? "↓" : "";
      return "<th" + kinds[i] + ' aria-sort="' + (dir === "asc" ? "ascending" : dir === "desc" ? "descending" : "none") + '"><button type="button" class="sort-btn" data-sort="' + esc(c) + '">' + esc(human(c)) + '<span class="sort-mark" aria-hidden="true">' + mark + "</span></button></th>";
    }).join("") + "</tr></thead><tbody>" +
      tab.rows.map(function (row) {
        var picked = pick.all || pick.ids.has(row.id), errs = (tab.broken || {})[row.id];
        var why = pick.why[row.id] || (errs && errs.length ? breaks(errs.length) : "");
        return '<tr data-id="' + esc(row.id) + '" class="selectable' + (picked ? " is-picked" : "") + '"><td class="sel-col"><input type="checkbox" data-pick aria-label="Select ' + esc(rowTitle(row)) + '"' + (picked ? " checked" : "") + "></td>" + cols.map(function (c, i) {
          var text = cell(row[c], fieldOf(def, c), i === 0);
          return "<td" + kinds[i] + ">" + (i === 0 ? '<a class="rec-title" href="' + recordUrl(row.id) + '">' + (text || esc(row.id)) + "</a>" + (why ? '<p class="due-over row-why">' + esc(why) + "</p>" : "") : text ? NM.cellLabel(human(c)) + text : "") + "</td>";
        }).join("") + "</tr>";
      }).join("") + "</tbody></table></div>" + (tab.next ? '<div class="u-pad-16"><button type="button" class="btn" id="rec-more">Show more</button></div>' : "");
  }

  /* ---------------- picking rows and acting on them in one call ---------------- */
  function clearPick() { pick.ids.clear(); pick.all = false; pick.last = -1; pick.why = {}; }
  function pickedCount() { return pick.all ? tab.total : pick.ids.size; }
  function paintBulk() {
    var bar = $("rec-bulk"), n = pickedCount();
    bar.hidden = !n;
    var table = body.querySelector(".rec-table");
    if (table) table.classList.toggle("selecting", n > 0);
    if (!n) return;
    var more = !pick.all && tab.total > n;
    bar.innerHTML = '<strong id="rec-bulk-n">' + (pick.all ? "All " + plural(n, "record") + " selected" : n + " selected") + "</strong>" +
      (more ? '<button type="button" class="btn" data-rbulk="all">Select all ' + tab.total + "</button>" : "") +
      '<button type="button" class="btn" data-rbulk="set" aria-haspopup="dialog">Set field…</button>' +
      '<button type="button" class="btn" data-rbulk="archive">Archive</button>' +
      '<button type="button" class="btn" data-rbulk="delete" aria-haspopup="dialog">Delete…</button>' +
      '<button type="button" class="btn s-6d00061" data-rbulk="clear">Clear</button>';
  }
  function repaintPicks() {
    [].forEach.call(body.querySelectorAll("tr[data-id]"), function (tr) {
      var on = pick.all || pick.ids.has(tr.getAttribute("data-id"));
      tr.classList.toggle("is-picked", on);
      tr.querySelector("[data-pick]").checked = on;
    });
    var shown = body.querySelector("[data-pick-shown]");
    if (shown) shown.checked = tab.rows.length > 0 && tab.rows.every(function (row) { return pick.all || pick.ids.has(row.id); });
    paintBulk();
  }
  // Picking "all matching" and then unticking a row goes back to the rows that are shown.
  function leaveAll() {
    if (!pick.all) return;
    pick.all = false;
    tab.rows.forEach(function (row) { pick.ids.add(row.id); });
  }
  /* A click on a row's box; Shift picks every row between it and the last one clicked the same way. */
  function togglePick(id, shift) {
    leaveAll();
    var index = tab.rows.map(function (row) { return row.id; }).indexOf(id), on = !pick.ids.has(id);
    var from = shift && pick.last >= 0 ? Math.min(pick.last, index) : index, to = shift && pick.last >= 0 ? Math.max(pick.last, index) : index;
    tab.rows.slice(from, to + 1).forEach(function (row) { if (on) pick.ids.add(row.id); else pick.ids.delete(row.id); });
    pick.last = index;
    delete pick.why[id];
    repaintPicks();
  }
  function pickShown(on) {
    leaveAll();
    tab.rows.forEach(function (row) { if (on) pick.ids.add(row.id); else pick.ids.delete(row.id); });
    repaintPicks();
  }
  // What a batch call names: the picked ids, or the table's own filters and search for "all".
  function picked() {
    var q = rowsQuery(true);
    return pick.all ? { project_id: projectId, type_name: tab.def.name, filters: q.filters || [], q: q.q } : { project_id: projectId, type_name: tab.def.name, ids: Array.from(pick.ids) };
  }
  function rowWhy(error) {
    var errs = (error.details && error.details.errors) || [];
    return errs.length ? say(errs[0]) : error.message;
  }
  // One title for the toast when the action was on a single shown record.
  function onlyTitle(results) {
    if (results.length !== 1) return "";
    var row = tab.rows.filter(function (r) { return r.id === results[0].id; })[0];
    return row ? rowTitle(row) : "";
  }
  /* The toast for a batch result: the action and the record ("Archived: Acme") or the count, how many
     were refused (they stay picked, each with its reason in its row), and Undo for what changed. */
  function reportBulk(out, done, undo) {
    var ok = out.results.filter(function (r) { return r.ok; }), bad = out.results.filter(function (r) { return !r.ok; });
    clearPick();
    bad.forEach(function (r) { pick.ids.add(r.id); pick.why[r.id] = rowWhy(r.error); });
    loadRows(true, true);
    if (!out.matched) { NM.toast("Nothing matched"); return; }
    if (!ok.length) { NM.toast("Could not change them: " + rowWhy(bad[0].error)); return; }
    var title = onlyTitle(ok);
    var text = title && !bad.length ? done.past + ": " + NM.plainTitle(title) : done.past + (done.on ? " on " : " ") + plural(ok.length, "record");
    if (bad.length) text += "; " + bad.length + " could not be changed. " + (bad.length === 1 ? "It is" : "They are") + " still selected.";
    NM.toast(text, undo ? function () {
      undo(ok).then(function () { loadRows(true); }, fail);
    } : null);
  }
  function runBulk(body, button) {
    return NM.withBusy(button, NM.server.records.bulk(Object.assign(picked(), body)));
  }
  function bulkArchive(button) {
    runBulk({ action: "archive" }, button).then(function (out) {
      reportBulk(out, { past: "Archived" }, function (ok) {
        var back = ok.filter(function (r) { return r.previous && !r.previous.archived; }).map(function (r) { return r.id; });
        return back.length ? NM.server.records.bulk({ project_id: projectId, type_name: tab.def.name, action: "restore", ids: back }) : Promise.resolve();
      });
    }).catch(fail);
  }
  function askBulkDelete() {
    var n = pickedCount();
    dlg.innerHTML = '<form id="bulk-delete-form" novalidate><h2 class="h2 u-text-18" id="record-dialog-title">Delete ' + plural(n, "record") + ' for good?</h2><p class="meta u-my-8-12">This cannot be undone. A record that others point at is skipped and stays selected.</p><p id="record-form-error" class="due-over" role="alert"></p><div class="dialog-actions"><button type="button" class="btn" id="record-cancel">Cancel</button><button type="submit" class="btn primary" id="bulk-delete-go">Delete ' + plural(n, "record") + "</button></div></form>";
    dlg.showModal();
  }
  function bulkDelete() {
    runBulk({ action: "delete" }, $("bulk-delete-go")).then(function (out) {
      dlg.close();
      reportBulk(out, { past: "Deleted" }, null);
    }).catch(function (err) { $("record-form-error").textContent = err.message || "Could not delete."; });
  }
  // A field a batch can set: one value per record (not a list, an object or several references).
  function settableFields(def) {
    return (def.fields || []).filter(function (f) { return f.kind !== "list" && f.kind !== "object" && !f.many; });
  }
  function askBulkSet() {
    var def = tab.def, fields = settableFields(def), n = pickedCount();
    form = { def: def, record: null, ctx: { project: projectId }, refSeq: 0 };
    dlg.innerHTML = '<form id="bulk-set-form" novalidate><h2 class="h2 u-text-18" id="record-dialog-title">Set a field on ' + plural(n, "record") + "</h2>" +
      '<label class="meta" for="bulk-field">Field</label><select class="field u-mb-12" id="bulk-field">' + fields.map(function (f) { return '<option value="' + esc(f.name) + '">' + esc(human(f.name)) + "</option>"; }).join("") + "</select>" +
      '<div id="bulk-value" class="u-mb-12"></div><p class="meta">Leave it empty to clear it on every record.</p><p id="record-form-error" class="due-over" role="alert"></p>' +
      '<div class="dialog-actions"><button type="button" class="btn" id="record-cancel">Cancel</button><button type="submit" class="btn primary" id="bulk-set-go">Set on ' + plural(n, "record") + "</button></div></form>";
    paintBulkValue();
    dlg.showModal();
  }
  function paintBulkValue() {
    var f = fieldOf(tab.def, $("bulk-field").value), wrap = f.kind === "boolean" ? "" : labelHtml(f, "f-" + f.name).replace(" *", "");
    $("bulk-value").innerHTML = wrap + inputHtml(f, undefined, form.ctx, "");
  }
  function bulkSet() {
    var f = fieldOf(tab.def, $("bulk-field").value), value = read(f, $("bulk-set-form"), "", undefined);
    if (value === undefined) value = f.kind === "boolean" ? false : null;
    var shown = value === null ? "" : cell(value, f, true).replace(/<[^>]*>/g, "");
    runBulk({ action: "set_field", field: f.name, value: value }, $("bulk-set-go")).then(function (out) {
      dlg.close();
      var past = value === null ? "Cleared " + human(f.name) : "Set " + human(f.name) + " to " + shown;
      reportBulk(out, { past: past, on: true }, function (ok) {
        // Each record gets back the value it had: one call per distinct old value.
        var groups = {};
        ok.forEach(function (r) { var key = JSON.stringify(r.previous ? r.previous[f.name] : null); (groups[key] = groups[key] || []).push(r.id); });
        return Promise.all(Object.keys(groups).map(function (key) {
          return NM.server.records.bulk({ project_id: projectId, type_name: tab.def.name, action: "set_field", field: f.name, value: JSON.parse(key), ids: groups[key] });
        }));
      });
    }).catch(function (err) { $("record-form-error").textContent = err.message || "Could not change them."; });
  }

  function showViolations() {
    var box = $("rec-violations-panel");
    if (!box) return;
    var button = $("rec-violations");
    if (!box.hidden && box.innerHTML) { box.hidden = true; button.setAttribute("aria-expanded", "false"); return; }
    NM.server.recordHistory.violations({ project_id: projectId, type_name: tab.def.name, limit: 25 }).then(function (r) {
      box.hidden = false;
      button.setAttribute("aria-expanded", "true");
      box.innerHTML = '<div class="u-pad-16">' + r.items.map(function (row) {
        return "<div><a href=\"" + recordUrl(row.id) + '">' + esc(rowTitle(row.summary)) + '</a><ul class="meta">' + row.errors.map(function (e) { return "<li>" + esc(say(e)) + (e.received !== null && e.received !== undefined ? " (now " + esc(String(e.received)) + ")" : "") + "</li>"; }).join("") + "</ul></div>";
      }).join("") + "</div>";
    }).catch(fail);
  }

  /* ---------------- the record form ---------------- */
  var form = { def: null, record: null, ctx: null, refSeq: 0 };

  function labelHtml(f, forId) { return '<label class="meta" for="' + forId + '">' + esc(human(f.name)) + (f.required ? " *" : "") + "</label>"; }
  function chipHtml(id, title) { return '<span class="pill" data-id="' + esc(id) + '">' + esc(title) + '<button type="button" data-ref-remove aria-label="Remove ' + esc(title) + '">×</button></span>'; }

  /* An example goes in a help line under the field, never in a placeholder, where it reads as a value. */
  function helpOf(id) { return ' data-help="' + id + '-help" aria-describedby="' + id + '-help"'; }
  function helpHtml(id, text) { return '<p class="meta" id="' + id + '-help">' + text + "</p>"; }
  function inputHtml(f, value, ctx, prefix) {
    var name = (prefix ? prefix + "." : "") + f.name, id = "f-" + name.replace(/\./g, "-");
    var v = value === undefined || value === null ? "" : value;
    if (f.kind === "boolean") return '<label class="hstack"><input type="checkbox" name="' + esc(name) + '" id="' + id + '"' + (value === true ? " checked" : "") + "> " + esc(human(f.name)) + "</label>";
    var input;
    if (f.kind === "enum") {
      input = '<select class="field" name="' + esc(name) + '" id="' + id + '"><option value=""></option>' + (f.options || []).map(function (o) { return '<option value="' + esc(o) + '"' + (o === v ? " selected" : "") + ">" + esc(o) + "</option>"; }).join("") + "</select>";
    } else if (f.kind === "number") {
      input = '<input class="field" type="number" step="any" name="' + esc(name) + '" id="' + id + '" value="' + esc(String(v)) + '">';
    } else if (f.kind === "date") {
      input = '<input class="field" type="date" name="' + esc(name) + '" id="' + id + '" value="' + esc(String(v)) + '">';
    } else if (f.kind === "datetime") {
      input = '<input class="field" type="text" name="' + esc(name) + '" id="' + id + '" value="' + esc(v ? whenInput(String(v)) : "") + '" autocomplete="off"' + helpOf(id) + ">" + helpHtml(id, "A date and time such as 2026-12-09 09:30 on the server’s clock (" + esc(NM.zoneId()) + "), or words such as “fri 3pm”.");
    } else if (f.kind === "url" || f.kind === "email") {
      input = '<input class="field" type="' + f.kind + '" name="' + esc(name) + '" id="' + id + '" value="' + esc(String(v)) + '" autocomplete="off">';
    } else if (f.kind === "percent") {
      var pct = v === "" ? "" : String(Math.round(Number(v) * 1e6) / 1e4);
      input = '<span class="hstack center"><input class="field" type="text" inputmode="decimal" name="' + esc(name) + '" id="' + id + '" value="' + esc(pct) + '" autocomplete="off"><span aria-hidden="true">%</span></span>';
    } else if (f.kind === "money") {
      var amount = v && v.amount !== undefined ? v.amount : "", held = (v && v.currency) || f.currency || "";
      var free = !f.currency;
      var pick = free ? '<input class="field" type="text" name="' + esc(name) + '#currency" value="' + esc(held) + '" maxlength="3" size="4" aria-label="' + esc(human(f.name)) + ' currency" autocomplete="off"' + helpOf(id) + ">" : '<span class="meta">' + esc(f.currency) + "</span>";
      input = '<span class="hstack center"><input class="field" type="text" inputmode="decimal" name="' + esc(name) + '" id="' + id + '" value="' + esc(amount) + '" autocomplete="off"' + (free ? helpOf(id) : "") + ">" + pick + "</span>" +
        (free ? helpHtml(id, "The amount, then its three-letter currency code, such as EUR.") : "");
    } else if (f.kind === "list" && !isRef(f)) {
      input = '<textarea class="field" rows="3" name="' + esc(name) + '" id="' + id + '" placeholder="One per line">' + esc(Array.isArray(value) ? value.join("\n") : "") + "</textarea>";
    } else if (isRef(f)) {
      var chosen = ((ctx.refs && ctx.refs[f.name]) || []).map(function (r) { return chipHtml(r.id, r.title); }).join("");
      input = '<div class="chips" data-ref-chosen="' + esc(f.name) + '">' + chosen + '</div><input class="field" type="search" data-ref="' + esc(f.name) + '" id="' + id + '" autocomplete="off" role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="' + id + '-menu" placeholder="Find ' + esc(refTarget(f)) + '" aria-label="Find ' + esc(refTarget(f)) + '"><div class="menu" id="' + id + '-menu" role="listbox" aria-label="' + esc(refTarget(f)) + '" data-ref-menu="' + esc(f.name) + '" hidden></div>';
    } else if (f.kind === "object") {
      input = '<fieldset class="u-mb-8">' + (f.fields || []).map(function (sub) { return '<div class="u-mb-8">' + labelHtml(sub, "f-" + name.replace(/\./g, "-") + "-" + sub.name) + inputHtml(sub, v && typeof v === "object" ? v[sub.name] : undefined, ctx, name) + "</div>"; }).join("") + "</fieldset>";
    } else {
      input = (f.long ? '<textarea class="field" rows="4" name="' + esc(name) + '" id="' + id + '">' + esc(String(v)) + "</textarea>" : '<input class="field" type="text" name="' + esc(name) + '" id="' + id + '" value="' + esc(String(v)) + '" autocomplete="off">');
    }
    return input;
  }

  function openForm(def, record, ctx) {
    form = { def: def, record: record, ctx: ctx, refSeq: 0 };
    var data = record || {};
    dlg.innerHTML = '<form id="record-form" novalidate><h2 class="h2 u-text-18" id="record-dialog-title">' + (record ? "Edit " : "New ") + esc(def.name) + "</h2>" +
      (def.fields || []).map(function (f) {
        var wrap = f.kind === "boolean" ? "" : labelHtml(f, "f-" + f.name);
        return '<div class="u-mb-12" data-wrap="' + esc(f.name) + '">' + wrap + inputHtml(f, data[f.name], ctx, "") + '<p class="due-over" data-error-for="' + esc(f.name) + '" role="alert"></p></div>';
      }).join("") + '<p id="record-form-error" class="due-over" role="alert"></p><div class="dialog-actions"><button type="button" class="btn" id="record-cancel">Cancel</button><button type="submit" class="btn primary" id="record-save">Save</button></div></form>';
    dlg.showModal();
    // A record that already breaks rules opens with each one at its field.
    showErrors(ctx.violations || []);
  }

  // A control is described by its help line (if any) and its error (if any), so an error never hides the help.
  function describe(control, errorId) {
    var ids = [control.getAttribute("data-help"), errorId].filter(Boolean).join(" ");
    if (ids) control.setAttribute("aria-describedby", ids); else control.removeAttribute("aria-describedby");
  }

  // Puts each error under its field and ties it to the control; the ones with no field go to the form's
  // own line. ``focus`` takes the cursor to the first field in error (not when a form opens).
  function showErrors(errs, focus) {
    var loose = [], first = null;
    errs.forEach(function (e) {
      var name = errorField(e), slot = dlg.querySelector('[data-error-for="' + name + '"]');
      if (!slot) { loose.push(say(e)); return; }
      slot.textContent = (slot.textContent ? slot.textContent + " " : "") + say(e);
      slot.id = "rec-err-" + name;
      var control = dlg.querySelector('[data-wrap="' + name + '"] :is([data-ref], input:not([type=hidden]), select, textarea)');
      if (!control) return;
      control.setAttribute("aria-invalid", "true");
      describe(control, slot.id);
      first = first || control;
    });
    $("record-form-error").textContent = loose.join(" ");
    if (focus && first) { first.focus(); first.scrollIntoView({ block: "center" }); }
  }

  function read(f, scope, prefix, original) {
    var name = (prefix ? prefix + "." : "") + f.name;
    var el = scope.elements[name];
    var had = original !== undefined && original !== null;
    if (isRef(f)) {
      var ids = [].map.call(scope.querySelectorAll('[data-ref-chosen="' + f.name + '"] [data-id]'), function (c) { return c.getAttribute("data-id"); });
      if (!ids.length) return undefined;
      return refMany(f) ? ids : ids[0];
    }
    if (f.kind === "object") {
      var out = {}, any = false;
      (f.fields || []).forEach(function (sub) { var v = read(sub, scope, name, undefined); if (v !== undefined) { out[sub.name] = v; any = true; } });
      return any ? out : undefined;
    }
    if (!el) return undefined;
    if (f.kind === "boolean") return el.checked ? true : (had || f.required ? false : undefined);
    var raw = el.value;
    if (f.kind === "list") {
      var items = raw.split("\n").map(function (s) { return s.trim(); }).filter(Boolean);
      if (!items.length) return undefined;
      return f.item && f.item.kind === "number" ? items.map(function (s) { return isNaN(Number(s)) ? s : Number(s); }) : items;
    }
    if (raw === "") return undefined;
    if (f.kind === "number") return isNaN(Number(raw)) ? raw : Number(raw);
    if (f.kind === "percent") {
      var n = Number(raw.replace(",", ".").replace("%", "").trim());
      return isNaN(n) ? raw : Number((n / 100).toFixed(10));
    }
    if (f.kind === "money") {
      // The form takes "12,50" as typed in many locales; the API itself stays strict.
      var amount = raw.trim();
      if (amount.indexOf(".") < 0) amount = amount.replace(",", ".");
      var cur = scope.elements[name + "#currency"];
      var money = { amount: amount };
      if (cur && cur.value.trim()) money.currency = cur.value.trim().toUpperCase();
      return money;
    }
    return ["datetime", "url", "email"].indexOf(f.kind) >= 0 ? raw.trim() : raw;
  }

  function collect() {
    var values = {}, original = form.record || {};
    form.def.fields.forEach(function (f) {
      var v = read(f, $("record-form"), "", original[f.name]);
      if (v !== undefined) values[f.name] = v;
      else if (original[f.name] !== undefined && original[f.name] !== null) values[f.name] = null;
    });
    return values;
  }

  function clearErrors() {
    [].forEach.call(dlg.querySelectorAll("[data-error-for]"), function (p) { p.textContent = ""; });
    [].forEach.call(dlg.querySelectorAll("[aria-invalid]"), function (c) { c.removeAttribute("aria-invalid"); describe(c, ""); });
    $("record-form-error").innerHTML = "";
  }

  var MISSING_REQUIRED = "Some required fields are empty. Fill them in, or save again to send it as it is.";
  function saveForm() {
    clearErrors();
    var def = form.def, req = { project_id: form.ctx.project, type_name: def.name, values: collect() };
    // Empty required fields are pointed out once; a second Save sends the record as it is (report mode keeps it).
    var missing = def.fields.filter(function (f) { return f.required && (req.values[f.name] === undefined || req.values[f.name] === null); });
    if (missing.length && !form.warnedMissing) {
      form.warnedMissing = true;
      showErrors(missing.map(function (f) { return { path: f.name, rule: "required" }; }), true);
      $("record-form-error").textContent = MISSING_REQUIRED;
      return;
    }
    // The version the form was opened with: a change made since then is a conflict, not overwritten.
    if (form.record) { req.record_id = form.record.id; req.expected_updated_at = form.record.updated_at; }
    $("record-save").disabled = true;
    NM.server.records.create(req).then(function (r) {
      NM.noteOwnWrite && NM.noteOwnWrite();
      dlg.close();
      var said = (form.record ? "Saved " : "Added ") + def.name + ": " + titleOf(def, r.record);
      // A record stored with broken rules (report mode) says so, and offers the page that shows them.
      if (r.violations.length) NM.toast(said + " · " + breaks(r.violations.length), r.record.id === recordId ? null : function () { location.assign(recordUrl(r.record.id)); }, "Open");
      else NM.toast(said);
      form.ctx.after(r);
    }).catch(function (err) {
      $("record-save").disabled = false;
      var errs = errorsOf(err);
      if (errs.length) { showErrors(errs, true); return; }
      var existing = err.details && err.details.existing_id;
      if (err.code === "stale_write") { $("record-form-error").textContent = STALE_FORM; return; }
      $("record-form-error").innerHTML = esc(err.message || "Could not save.") + (existing ? ' <a href="' + recordUrl(existing) + '">Open it</a>' : "");
    });
  }

  var REF_CHECK = '<svg class="ref-check" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M3.5 8.5l3 3 6-7" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  /* A reference search is a combobox: arrows move the active option, Enter picks it (never saves the
     form), Escape closes the list (not the dialog), and focus stays in the search after a pick. */
  function refMenu(input) { return dlg.querySelector('[data-ref-menu="' + input.getAttribute("data-ref") + '"]'); }

  function setActive(input, at) {
    var opts = refMenu(input).querySelectorAll("[data-ref-option]");
    if (!opts.length) { input.removeAttribute("aria-activedescendant"); return; }
    at = (at + opts.length) % opts.length;
    [].forEach.call(opts, function (o, i) { o.setAttribute("aria-selected", String(i === at)); });
    input.setAttribute("aria-activedescendant", opts[at].id);
    opts[at].scrollIntoView({ block: "nearest" });
  }

  function activeAt(input) {
    var opts = [].slice.call(refMenu(input).querySelectorAll("[data-ref-option]"));
    return opts.indexOf(refMenu(input).querySelector('[aria-selected="true"]'));
  }

  function closeRefMenu(input) {
    refMenu(input).hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }

  function refSearch(input) {
    var name = input.getAttribute("data-ref"), f = fieldOf(form.def, name), mine = ++form.refSeq;
    NM.server.records.find({ project_id: form.ctx.project, type_name: refTarget(f), q: input.value.trim() || null, limit: 8, fit: true }).then(function (r) {
      if (mine !== form.refSeq) return;
      var menu = refMenu(input);
      // Like the Android list: a one-record field shows its current pick checked, a many-record field leaves picks out.
      var chosen = [].map.call(dlg.querySelectorAll('[data-ref-chosen="' + name + '"] [data-id]'), function (c) { return c.getAttribute("data-id"); });
      var rows = r.items.filter(function (row) { return !refMany(f) || chosen.indexOf(row.id) < 0; });
      menu.innerHTML = rows.length ? rows.map(function (row, i) {
        var picked = !refMany(f) && chosen.indexOf(row.id) >= 0;
        return '<button type="button" class="menu-item" role="option" aria-selected="false" tabindex="-1" id="' + esc(menu.id + "-" + i) + '" data-ref-option data-id="' + esc(row.id) + '" data-title="' + esc(rowTitle(row)) + '"' + (picked ? ' aria-current="true"' : "") + "><span>" + esc(rowTitle(row)) + "</span>" + (picked ? REF_CHECK : "") + "</button>";
      }).join("") : '<div class="meta u-pad-16" role="status">No match</div>';
      menu.hidden = false;
      input.setAttribute("aria-expanded", "true");
      setActive(input, 0);
    }).catch(fail);
  }

  function pickRef(opt) {
    var holder = opt.closest("[data-ref-menu]"), name = holder.getAttribute("data-ref-menu"), f = fieldOf(form.def, name);
    var chosen = dlg.querySelector('[data-ref-chosen="' + name + '"]');
    var input = dlg.querySelector('[data-ref="' + name + '"]');
    if (!refMany(f)) chosen.innerHTML = "";
    if (!chosen.querySelector('[data-id="' + opt.getAttribute("data-id") + '"]')) chosen.insertAdjacentHTML("beforeend", chipHtml(opt.getAttribute("data-id"), opt.getAttribute("data-title")));
    input.value = "";
    closeRefMenu(input);
    input.focus();
  }

  dlg.addEventListener("keydown", function (e) {
    var input = e.target.closest && e.target.closest("[data-ref]");
    if (!input) return;
    var open = !refMenu(input).hidden;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!open) { refSearch(input); return; }
      setActive(input, activeAt(input) + (e.key === "ArrowDown" ? 1 : -1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      var opt = open && refMenu(input).querySelector('[aria-selected="true"]');
      if (opt) pickRef(opt); else if (input.value.trim()) refSearch(input);
    } else if (e.key === "Escape" && open) {
      e.preventDefault();
      e.stopPropagation();
      closeRefMenu(input);
    }
  });

  dlg.addEventListener("input", debounce(function (e) { var input = e.target.closest && e.target.closest("[data-ref]"); if (input) refSearch(input); }, 150));
  dlg.addEventListener("submit", function (e) { e.preventDefault(); if (e.target.id === "record-form") saveForm(); });
  dlg.addEventListener("click", function (e) {
    var t = e.target, opt = t.closest("[data-ref-option]"), rm = t.closest("[data-ref-remove]");
    if (t.id === "record-cancel") { dlg.close(); return; }
    if (opt) pickRef(opt);
    else if (rm) {
      // Focus goes back to the search, not to the page, once its chip is gone.
      var search = rm.closest(".chips").nextElementSibling;
      rm.closest(".pill").remove();
      if (search) search.focus();
    }
  });

  /* ---------------- one record ---------------- */
  var rec = { page: null };

  function valueHtml(f, page) {
    var v = page.record[f.name];
    if (v === undefined || v === null || v === "" || (Array.isArray(v) && !v.length)) return "";
    if (isRef(f)) return (page.references[f.name] || []).map(function (r) { return '<a href="' + recordUrl(r.id) + '">' + esc(r.title) + "</a>" + (r.archived ? ' <span class="meta">(archived)</span>' : ""); }).join(", ");
    if (f.kind === "list") return esc(v.map(String).join(", "));
    if (f.kind === "object") return Object.keys(v).map(function (k) { return '<div><span class="meta">' + esc(human(k)) + "</span> " + cell(v[k], fieldOf(f, k)) + "</div>"; }).join("");
    return cell(v, f);
  }

  function showRecord() {
    NM.listPager($("list-pager"), recordId, recordUrl);
    NM.server.records.get(recordId).then(function (page) {
      rec.page = page;
      titleEl.textContent = page.title;
      sub.innerHTML = '<a href="' + tableUrl(page.project.id, page.type.name) + '">' + esc(page.type.name) + "</a> · " + esc(page.project.name) + (page.record.archived ? " · archived" : "");
      actions.innerHTML = '<button type="button" class="btn primary" id="rec-edit">Edit</button><button type="button" class="btn" id="rec-archive">' + (page.record.archived ? "Restore" : "Archive") + '</button><button type="button" class="btn quiet" id="rec-delete">Delete…</button>';
      // Each broken rule sits under its field; a broken field shows even when it is empty.
      var notes = {}, loose = [];
      page.violations.forEach(function (e) {
        var name = errorField(e);
        if (fieldOf(page.type, name)) (notes[name] = notes[name] || []).push(say(e)); else loose.push(say(e));
      });
      var rows = page.type.fields.map(function (f) {
        var html = valueHtml(f, page), why = notes[f.name];
        if (!html && !why) return "";
        return '<tr data-field="' + esc(f.name) + '"><th scope="row">' + esc(human(f.name)) + "</th><td>" + html + (why ? '<p class="due-over">' + esc(why.join(" ")) + "</p>" : "") + "</td></tr>";
      }).join("");
      var out = page.violations.length ? '<p class="due-over u-pad-16" data-section="violations">This record ' + breaks(page.violations.length) + "." + (loose.length ? " " + esc(loose.join(" ")) : "") + "</p>" : "";
      out += '<table class="grid"><tbody>' + rows + "</tbody></table>";
      if (page.referenced_by.length) out += '<div class="u-pad-16" data-section="pointed-by"><h2 class="h2">Pointed to by</h2>' + page.referenced_by.map(function (g) { return "<div><span class=\"meta\">" + esc(g.type) + " · " + esc(human(g.field)) + " (" + g.count + ")</span> " + g.items.map(function (i) { return '<a href="' + recordUrl(i.id) + '">' + esc(i.title) + "</a>"; }).join(", ") + "</div>"; }).join("") + "</div>";
      if (page.links.length) out += '<div class="u-pad-16" data-section="links"><h2 class="h2">Notes and tasks</h2>' + page.links.map(function (l) { return '<div><a href="/item/' + enc(l.item_id) + '">' + esc(l.title) + "</a></div>"; }).join("") + "</div>";
      body.innerHTML = out + '<div class="u-pad-16">' + NM.comments.sectionHtml() + "</div>";
      recordThread(page);
    }).catch(function (e) { notFound(e, "Record"); });
  }

  // The record's comments; @ suggests the people of its project.
  function recordThread(page) {
    var people = null, api = NM.server.records;
    NM.comments.mount({
      title: function () { return page.title; },
      list: function () { return api.comments(recordId); },
      add: function (text) { return api.addComment(recordId, text); },
      edit: function (cid, text) { return api.editComment(recordId, cid, text); },
      remove: function (cid) { return api.deleteComment(recordId, cid); },
      restore: function (cid) { return api.restoreComment(recordId, cid); },
      people: function () { return people || (people = NM.server.projects.people(page.project.id)); }
    }).load();
  }

  function typeDefOf(page) { return { name: page.type.name, fields: page.type.fields, summary_fields: page.type.summary_fields, shown_fields: page.type.shown_fields }; }
  function archive(flag) {
    var page = rec.page;
    NM.server.records.archive(recordId, flag).then(function () {
      NM.toast((flag ? "Archived: " : "Restored: ") + page.title, function () { archive(!flag); });
      showRecord();
    }).catch(function (e) { NM.reportError(e); });
  }
  function askDelete() {
    var page = rec.page;
    dlg.innerHTML = '<form id="delete-form" novalidate><h2 class="h2 u-text-18" id="record-dialog-title">Delete ' + esc(page.title) + ' for good?</h2><p class="meta u-my-8-12">This removes the record and cannot be undone. A record that others point at cannot be deleted.</p><p id="record-form-error" class="due-over" role="alert"></p><div class="dialog-actions"><button type="button" class="btn" id="record-cancel">Cancel</button><button type="submit" class="btn primary" id="delete-go">Delete for good</button></div></form>';
    dlg.showModal();
  }
  dlg.addEventListener("submit", function (e) {
    if (e.target.id !== "delete-form") return;
    e.preventDefault();
    NM.server.records.remove(recordId).then(function () {
      NM.toast("Deleted: " + rec.page.title);
      location.href = tableUrl(rec.page.project.id, rec.page.type.name);
    }).catch(function (err) {
      // The records that still point here, as links, so each can be opened and changed.
      var users = (err.details && err.details.referrers) || [];
      $("record-form-error").innerHTML = esc(err.message || "Could not delete.") + (users.length ? '<ul class="u-my-8-12">' + users.map(function (r) {
        return '<li><a href="' + recordUrl(r.id) + '">' + NM.title(r.title) + "</a> <span class=\"meta\">" + esc(r.type) + "</span></li>";
      }).join("") + "</ul>" : "");
    });
  });

  /* ---------------- the schema editor ---------------- */
  var schema = { def: null, typeId: "", types: [] };
  var KINDS = ["text", "number", "boolean", "date", "datetime", "url", "email", "money", "percent", "enum", "list", "reference", "object"];
  var ITEM_KINDS = ["text", "number", "boolean", "date"];

  // A type being created can point at itself, so its typed name is offered too.
  function referenceTargets() {
    var own = !schema.typeId && $("schema-name") ? $("schema-name").value.trim() : "";
    return own && schema.types.indexOf(own) < 0 ? schema.types.concat(own) : schema.types;
  }

  function detailsHtml(f) {
    if (f.kind === "text") return '<input class="field" type="number" min="1" name="max_length" placeholder="Max length" aria-label="Max length" value="' + esc(f.max_length || "") + '"><label class="hstack"><input type="checkbox" name="long"' + (f.long ? " checked" : "") + "> Long text</label>";
    if (f.kind === "number") return '<input class="field" type="number" step="any" name="minimum" placeholder="Minimum" aria-label="Minimum" value="' + esc(f.minimum === undefined ? "" : f.minimum) + '"><input class="field" type="number" step="any" name="maximum" placeholder="Maximum" aria-label="Maximum" value="' + esc(f.maximum === undefined ? "" : f.maximum) + '">';
    if (f.kind === "money") return '<input class="field" type="text" name="currency" maxlength="3" size="4" placeholder="Any" title="Currency: leave empty to allow any" aria-label="Currency (leave empty for any)" value="' + esc(f.currency || "") + '"><input class="field" type="number" step="any" name="minimum" placeholder="Minimum" aria-label="Minimum" value="' + esc(f.minimum === undefined ? "" : f.minimum) + '">';
    if (f.kind === "percent") return '<select class="field" name="precision" aria-label="Decimals shown">' + [0, 1, 2, 3, 4].map(function (n) { return '<option value="' + n + '"' + ((f.precision === undefined ? 2 : f.precision) === n ? " selected" : "") + ">" + plural(n, "decimal") + "</option>"; }).join("") + "</select>";
    if (f.kind === "enum") return '<input class="field" type="text" name="options" placeholder="Options, comma separated" aria-label="Options" value="' + esc((f.options || []).join(", ")) + '">';
    if (f.kind === "reference") return '<select class="field" name="target_type" aria-label="Points at">' + referenceTargets().map(function (t) { return '<option value="' + esc(t) + '"' + (t === f.target_type ? " selected" : "") + ">" + esc(t) + "</option>"; }).join("") + '</select><label class="hstack"><input type="checkbox" name="many"' + (f.many ? " checked" : "") + "> Many</label>";
    if (f.kind === "list") return '<select class="field" name="item_kind" aria-label="Item kind">' + ITEM_KINDS.map(function (k) { return '<option value="' + k + '"' + (f.item && f.item.kind === k ? " selected" : "") + ">" + k + "</option>"; }).join("") + "</select>";
    if (f.kind === "object") return '<span class="meta">Nested fields are edited over the API.</span>';
    return "";
  }

  function rowHtml(f) {
    // On a phone each row is a card, so "Required" is said next to its box (cell-label shows only there).
    return '<tr data-field-row data-orig="' + esc(JSON.stringify(f)) + '"><td><input class="field" name="name" value="' + esc(f.name || "") + '" placeholder="Field name" aria-label="Field name" autocomplete="off"></td><td><select class="field" name="kind" aria-label="Kind">' +
      KINDS.map(function (k) { return '<option value="' + k + '"' + (k === f.kind ? " selected" : "") + ">" + k + "</option>"; }).join("") + '</select></td><td><label class="hstack"><input type="checkbox" name="required" aria-label="Required"' + (f.required ? " checked" : "") + '><span class="cell-label" aria-hidden="true">Required</span></label></td><td><div class="hstack wrap" data-details>' + detailsHtml(f) + '</div></td><td><button type="button" class="btn quiet" data-remove-field aria-label="' + esc(removeLabel(f.name || "")) + '">Remove</button></td></tr>';
  }
  // Each Remove names the field as it is typed now, so a screen reader can tell the buttons apart.
  function removeLabel(name) { return name ? "Remove field " + name : "Remove the unnamed field"; }

  // Name, kind and required only: the details inputs belong to the kind drawn before a kind change.
  function baseField(tr) {
    var orig = JSON.parse(tr.getAttribute("data-orig")), q = function (n) { return tr.querySelector('[name="' + n + '"]'); };
    var kind = q("kind").value, f = kind === orig.kind ? orig : { kind: kind };
    f.name = q("name").value.trim();
    if (q("required").checked) f.required = true; else delete f.required;
    return f;
  }

  function fieldFromRow(tr) {
    var f = baseField(tr), kind = f.kind, q = function (n) { return tr.querySelector('[name="' + n + '"]'); };
    var num = function (n, whole) { var el = q(n); if (!el) return; if (el.value === "") delete f[n]; else f[n] = whole ? parseInt(el.value, 10) : Number(el.value); };
    if (kind === "text") { num("max_length", true); if (q("long").checked) f.long = true; else delete f.long; }
    if (kind === "number") { num("minimum"); num("maximum"); }
    if (kind === "money") { var c = q("currency").value.trim().toUpperCase(); if (c) f.currency = c; else delete f.currency; num("minimum"); }
    if (kind === "percent") f.precision = parseInt(q("precision").value, 10);
    if (kind === "enum") f.options = q("options").value.split(",").map(function (s) { return s.trim(); }).filter(Boolean);
    if (kind === "reference") { f.target_type = q("target_type").value; if (q("many").checked) f.many = true; else delete f.many; }
    if (kind === "list") f.item = { name: "item", kind: q("item_kind").value };
    return f;
  }

  function csv(v) { return v.split(",").map(function (s) { return s.trim(); }).filter(Boolean); }

  function schemaDefinition() {
    return {
      name: schema.typeId ? schema.def.name : $("schema-name").value.trim(),
      purpose: $("schema-purpose").value,
      mode: $("schema-mode").value,
      fields: [].map.call(document.querySelectorAll("[data-field-row]"), fieldFromRow),
      summary_fields: csv($("schema-summary").value),
      key_fields: csv($("schema-key").value)
    };
  }

  function paintSchema() {
    var d = schema.def, isNew = !schema.typeId;
    titleEl.textContent = isNew ? "New record type" : d.name;
    sub.innerHTML = isNew ? "Describe the fields once; the web, the API and agents all use it." : '<a href="' + tableUrl(projectId, d.name) + '">Back to records</a> · version ' + d.version;
    body.innerHTML = '<form id="schema-form" class="u-pad-16" novalidate>' +
      '<div class="u-mb-12"><label class="meta" for="schema-name">Name</label><input class="field" id="schema-name" value="' + esc(d.name || "") + '"' + (isNew ? "" : " readonly") + ' autocomplete="off"></div>' +
      '<div class="u-mb-12"><label class="meta" for="schema-purpose">What it is</label><input class="field" id="schema-purpose" value="' + esc(d.purpose || "") + '" autocomplete="off"></div>' +
      '<div class="u-mb-12"><label class="meta" for="schema-mode">When a record breaks the rules</label><select class="field" id="schema-mode"><option value="report"' + (d.mode === "report" ? " selected" : "") + '>Save it and report the problem</option><option value="enforce"' + (d.mode === "enforce" ? " selected" : "") + ">Refuse it</option></select></div>" +
      '<table class="grid schema-grid"><thead><tr><th>Field</th><th>Kind</th><th>Required</th><th>Details</th><th><span class="sr-only">Remove</span></th></tr></thead><tbody id="schema-fields">' + (d.fields || []).map(rowHtml).join("") + "</tbody></table>" +
      '<div class="u-mt-12"><button type="button" class="btn" id="schema-add-field">Add field</button></div>' +
      '<div class="u-mt-12 u-mb-12"><label class="meta" for="schema-summary">Fields shown in lists (up to 5, comma separated)</label><input class="field" id="schema-summary" value="' + esc((d.summary_fields || []).join(", ")) + '" autocomplete="off"></div>' +
      '<div class="u-mb-12"><label class="meta" for="schema-key">Fields that identify a record, so it is never added twice (comma separated)</label><input class="field" id="schema-key" value="' + esc((d.key_fields || []).join(", ")) + '" autocomplete="off"></div>' +
      '<p id="schema-msg" class="due-over" role="alert"></p><button type="submit" class="btn primary" id="schema-save">Save</button></form>' +
      (isNew ? "" : '<div class="u-pad-16"><h2 class="h2">History</h2><ul id="schema-history" class="u-mt-8"></ul></div>');
    if (!isNew) loadHistory();
  }

  function loadHistory() {
    NM.server.recordHistory.versions({ project_id: projectId, type_name: schema.def.name }).then(function (r) {
      $("schema-history").innerHTML = r.items.map(function (v) { return "<li>Version " + v.version + " · " + esc(v.summary) + ' <span class="meta">' + esc(v.author) + "</span></li>"; }).join("");
    }).catch(fail);
  }

  function showSchema() {
    var lists = NM.server.records.types(projectId);
    var def = typeName ? NM.server.records.type(projectId, typeName) : Promise.resolve({ name: "", purpose: "", mode: "report", fields: [], summary_fields: [], key_fields: [] });
    Promise.all([lists, def]).then(function (r) {
      schema.types = r[0].types.map(function (t) { return t.name; });
      schema.def = r[1];
      schema.typeId = typeName ? r[1].id : "";
      if (schema.def.name && schema.types.indexOf(schema.def.name) < 0) schema.types.push(schema.def.name);
      paintSchema();
    }).catch(function (e) { notFound(e, "Record type"); });
  }

  function saveSchema(confirmed) {
    var save = $("schema-save");
    // One save at a time: a double click must not define the type twice.
    if (save.disabled) return;
    $("schema-msg").textContent = "";
    var definition = schemaDefinition();
    save.disabled = true;
    var request = schema.typeId ? NM.server.records.editType(schema.typeId, definition, confirmed) : NM.server.records.defineType(projectId, definition);
    request.then(function () {
      NM.toast("Saved " + definition.name);
      if (!schema.typeId) { location.href = tableUrl(projectId, definition.name); return; }
      save.disabled = false;
      return NM.server.records.type(projectId, definition.name).then(function (d) { schema.def = d; $("schema-msg").textContent = ""; sub.innerHTML = '<a href="' + tableUrl(projectId, d.name) + '">Back to records</a> · version ' + d.version; loadHistory(); });
    }).catch(function (err) {
      save.disabled = false;
      var errs = errorsOf(err);
      if (errs.length) { $("schema-msg").innerHTML = errs.map(function (e) { return esc(say(e)); }).join("<br>"); return; }
      if (err.code === "confirm_required") {
        dlg.innerHTML = '<form id="confirm-form" novalidate><h2 class="h2 u-text-18" id="record-dialog-title">Apply this change?</h2><p class="meta u-my-8-12">' + esc(err.message) + '</p><div class="dialog-actions"><button type="button" class="btn" id="record-cancel">Cancel</button><button type="submit" class="btn primary" id="confirm-go">Apply anyway</button></div></form>';
        dlg.showModal();
        return;
      }
      $("schema-msg").textContent = err.message || "Could not save.";
    });
  }
  dlg.addEventListener("submit", function (e) { if (e.target.id === "confirm-form") { e.preventDefault(); dlg.close(); saveSchema(true); } });

  /* ---------------- wiring ---------------- */
  document.addEventListener("click", function (e) {
    var t = e.target;
    var sortBtn = t.closest && t.closest("[data-sort]"), unfilter = t.closest && t.closest("[data-unfilter]");
    if (sortBtn) cycleSort(sortBtn.getAttribute("data-sort"));
    else if (unfilter) { var rest = tab.view.filters.slice(); rest.splice(+unfilter.getAttribute("data-unfilter"), 1); setFilters(rest); }
    else if (t.closest && t.closest("[data-undrop]")) { tab.view.dropped = 0; paintTools(); }
    else if (t.closest && t.closest("[data-view-all]")) openView(null);
    else if (t.closest && t.closest("[data-view-del]")) deleteView(t.closest("[data-view-del]").getAttribute("data-view-del"));
    else if (t.closest && t.closest("[data-view-id]")) openView(tab.views.filter(function (v) { return v.id === t.closest("[data-view-id]").getAttribute("data-view-id"); })[0]);
    else if (t.id === "rec-save-view") { $("vd-err").textContent = ""; $("vd-name").value = ""; $("view-dialog").showModal(); $("vd-name").focus(); }
    else if (t.id === "vd-cancel") $("view-dialog").close();
    else if (t.closest && t.closest("[data-layout]")) setLayout(t.closest("[data-layout]").getAttribute("data-layout"), tab.view.by);
    else if (t.id === "rec-filter") openFilters();
    else if (t.id === "rec-columns") openColumns(t);
    else if (t.id === "rec-more") loadRows(false);
    else if (t.closest && t.closest("[data-rbulk]")) {
      var what = t.closest("[data-rbulk]"), kind = what.getAttribute("data-rbulk");
      if (kind === "all") { pick.all = true; pick.ids.clear(); repaintPicks(); } else if (kind === "clear") { clearPick(); repaintPicks(); } else if (kind === "archive") bulkArchive(what); else if (kind === "delete") askBulkDelete(); else askBulkSet();
    }
    else if (t.matches && t.matches("[data-pick]")) togglePick(t.closest("tr").getAttribute("data-id"), e.shiftKey);
    else if (t.matches && t.matches("[data-pick-shown]")) pickShown(t.checked);
    else if (t.closest && t.closest("#rec-violations")) showViolations();
    else if (t.id === "rec-edit") { var p = rec.page; openForm(typeDefOf(p), p.record, { project: p.project.id, refs: p.references, violations: p.violations, after: showRecord }); }
    else if (t.id === "rec-archive") archive(!rec.page.record.archived);
    else if (t.id === "rec-delete") askDelete();
    else if (t.id === "schema-add-field") { $("schema-fields").insertAdjacentHTML("beforeend", rowHtml({ name: "", kind: "text" })); }
    else if (t.closest && t.closest("[data-remove-field]")) {
      // The keyboard stays in the list: on the next row's Remove, else on Add field.
      var gone = t.closest("tr"), after = gone.nextElementSibling || gone.previousElementSibling;
      gone.remove();
      (after ? after.querySelector("[data-remove-field]") : $("schema-add-field")).focus();
    }
  });
  document.addEventListener("input", function (e) {
    var tr = e.target.closest && e.target.closest("[data-field-row]");
    if (tr && e.target.name === "name") tr.querySelector("[data-remove-field]").setAttribute("aria-label", removeLabel(e.target.value.trim()));
  });
  document.addEventListener("change", function (e) {
    if (e.target.id === "rec-sort") { var v = e.target.value.split(":"); setSort(v[0] ? { field: v[0], dir: v[1] } : null); return; }
    if (e.target.id === "bulk-field") { paintBulkValue(); return; }
    if (e.target.id === "rec-group") { setLayout("board", e.target.value); return; }
    var tr = e.target.closest && e.target.closest("[data-field-row]");
    if (tr && e.target.name === "kind") tr.querySelector("[data-details]").innerHTML = detailsHtml(baseField(tr));
  });
  document.addEventListener("submit", function (e) {
    if (e.target.id === "schema-form") { e.preventDefault(); saveSchema(false); }
    if (e.target.id === "bulk-set-form") { e.preventDefault(); bulkSet(); }
    if (e.target.id === "bulk-delete-form") { e.preventDefault(); bulkDelete(); }
    if (e.target.id === "view-form") {
      e.preventDefault();
      var name = $("vd-name").value.trim();
      if (name) saveView(name); else $("vd-err").textContent = "A view needs a name.";
    }
  });
  // The × beside a view is for the mouse; keyboard and screen reader users press Delete on the view's tab.
  document.addEventListener("keydown", function (e) {
    var viewTab = e.key === "Delete" && e.target.closest ? e.target.closest("[data-view-id]") : null;
    if (viewTab) { e.preventDefault(); deleteView(viewTab.getAttribute("data-view-id")); return; }
    if (view !== "table" || NM.isTyping(e) || e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
    // X picks the row you are on; Esc lets go of every picked row.
    var row = e.target.closest && e.target.closest("tr[data-id]");
    if ((e.key === "x" || e.key === "X") && row) { e.preventDefault(); togglePick(row.getAttribute("data-id"), e.shiftKey); }
    else if (e.key === "Escape" && pickedCount()) { clearPick(); repaintPicks(); }
  });

  // J and K walk the table's rows (Enter opens the record, X ticks it), with the shared cursor bar.
  NM.listKeys(function () { return Array.prototype.slice.call(document.querySelectorAll("#records-body .rec-table tbody tr[data-id]")); });

  var starts = { types: showTypes, table: showTable, record: showRecord, schema: showSchema };
  (starts[view] || showTypes)();
})();
