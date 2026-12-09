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
      filter_needs_currency: who + " can be filtered or sorted only with one fixed currency."
    };
    return rules[e.rule] || (who + ": " + e.rule + (x ? " (expected " + x + ")" : "") + ".");
  }
  function errorsOf(err) { return (err && err.details && err.details.errors) || []; }

  /* A value as a row or the record page shows it; ``f`` (when known) picks the kind's format, and
     ``plain`` leaves links out (the first column is already a link to the record). */
  function cell(v, f, plain) {
    if (v === undefined || v === null) return "";
    var shown = f ? kindCell(v, f, plain) : null;
    if (shown !== null) return shown;
    if (Array.isArray(v)) return esc(v.join(", "));
    if (typeof v === "object") return v.count !== undefined ? esc(v.count + (v.preview && v.preview.length ? ": " + v.preview.join(", ") : "")) : esc(JSON.stringify(v));
    if (typeof v === "boolean") return v ? "Yes" : "No";
    return esc(String(v));
  }
  var formats = {};
  function formatOf(key, options) { return formats[key] || (formats[key] = new Intl.NumberFormat(undefined, options)); }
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
    if (f.kind === "money" && v && typeof v === "object" && v.amount !== undefined) return esc(moneyText(v));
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
  var tab = { def: null, next: null, total: 0, q: "", seq: 0, rows: [] };

  function showTable() {
    NM.server.records.type(projectId, typeName).then(function (def) {
      tab.def = def;
      titleEl.textContent = def.name;
      actions.innerHTML = '<input class="field" id="rec-q" type="search" placeholder="Search ' + esc(def.name.toLowerCase()) + '" aria-label="Search records" autocomplete="off">' +
        '<button type="button" class="btn primary" id="rec-new">New record</button><a class="btn" id="rec-schema" href="' + tableUrl(projectId, def.name) + '/schema">Schema</a>';
      $("rec-q").addEventListener("input", debounce(function () { tab.q = $("rec-q").value.trim(); loadRows(true); }, 200));
      $("rec-new").addEventListener("click", function () { openForm(def, null, { project: projectId, after: function () { loadRows(true); } }); });
      loadRows(true);
    }).catch(function (e) { notFound(e, "Record type"); });
  }

  function loadRows(reset) {
    var mine = ++tab.seq;
    NM.server.records.find({ project_id: projectId, type_name: tab.def.name, limit: 25, cursor: reset ? null : tab.next, q: tab.q || null, fit: true }).then(function (r) {
      if (mine !== tab.seq) return;
      tab.rows = reset ? r.items : tab.rows.concat(r.items);
      tab.next = r.next_cursor;
      tab.total = r.total;
      paintTable(null);
    }).catch(function (e) {
      if (mine !== tab.seq) return;
      if (e.code === "page_too_large") { tab.rows = []; tab.next = null; tab.total = e.details.total; paintTable(e.details.reason); return; }
      fail(e);
    });
  }

  function paintTable(tooBig) {
    var def = tab.def, cols = columnsOf(def);
    sub.textContent = plural(tab.total, "record") + " · " + def.mode + " mode";
    var panel = $("rec-violations-panel") ? $("rec-violations-panel").outerHTML : "";
    var note = def.violations ? '<div class="u-pad-16"><button type="button" class="btn quiet" id="rec-violations">' + breaking(def.violations) + "</button></div>" + (panel || '<div id="rec-violations-panel" hidden></div>') : "";
    if (tooBig) { body.innerHTML = note + '<div class="empty">' + esc(tooBig) + "</div>"; return; }
    if (!tab.rows.length) {
      body.innerHTML = note + '<div class="empty">' + (tab.q ? "Nothing matches “" + esc(tab.q) + "”." : "No " + esc(def.name.toLowerCase()) + " records yet. Add the first one.") + "</div>";
      return;
    }
    body.innerHTML = note + '<div class="u-scroll-x"><table class="grid stack-grid"><thead><tr>' + cols.map(function (c) { return "<th>" + esc(human(c)) + "</th>"; }).join("") + "</tr></thead><tbody>" +
      tab.rows.map(function (row) {
        return '<tr data-id="' + esc(row.id) + '">' + cols.map(function (c, i) {
          var text = cell(row[c], fieldOf(def, c), i === 0);
          return "<td>" + (i === 0 ? '<a href="' + recordUrl(row.id) + '">' + (text || esc(row.id)) + "</a>" : text ? NM.cellLabel(human(c)) + text : "") + "</td>";
        }).join("") + "</tr>";
      }).join("") + "</tbody></table></div>" + (tab.next ? '<div class="u-pad-16"><button type="button" class="btn" id="rec-more">Show more</button></div>' : "");
  }

  function showViolations() {
    var box = $("rec-violations-panel");
    if (!box) return;
    if (!box.hidden && box.innerHTML) { box.hidden = true; return; }
    NM.server.recordHistory.violations({ project_id: projectId, type_name: tab.def.name, limit: 25 }).then(function (r) {
      box.hidden = false;
      box.innerHTML = '<div class="u-pad-16">' + r.items.map(function (row) {
        return "<div><a href=\"" + recordUrl(row.id) + '">' + esc(rowTitle(row.summary)) + '</a><div class="meta">' + row.errors.map(function (e) { return esc(say(e)) + (e.received !== null && e.received !== undefined ? " (now " + esc(String(e.received)) + ")" : ""); }).join(" ") + "</div></div>";
      }).join("") + "</div>";
    }).catch(fail);
  }

  /* ---------------- the record form ---------------- */
  var form = { def: null, record: null, ctx: null, refSeq: 0 };

  function labelHtml(f, forId) { return '<label class="meta" for="' + forId + '">' + esc(human(f.name)) + (f.required ? " *" : "") + "</label>"; }
  function chipHtml(id, title) { return '<span class="pill" data-id="' + esc(id) + '">' + esc(title) + '<button type="button" data-ref-remove aria-label="Remove ' + esc(title) + '">×</button></span>'; }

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
      input = '<input class="field" type="text" name="' + esc(name) + '" id="' + id + '" value="' + esc(v ? whenInput(String(v)) : "") + '" placeholder="2026-12-09 09:30, or fri 3pm" autocomplete="off" aria-describedby="' + id + '-help"><p class="meta" id="' + id + '-help">A date and time on the server’s clock (' + esc(NM.zoneId()) + "), or words such as “tomorrow 9am”.</p>";
    } else if (f.kind === "url" || f.kind === "email") {
      input = '<input class="field" type="' + f.kind + '" name="' + esc(name) + '" id="' + id + '" value="' + esc(String(v)) + '" autocomplete="off" placeholder="' + (f.kind === "url" ? "https://" : "name@example.com") + '">';
    } else if (f.kind === "percent") {
      var pct = v === "" ? "" : String(Math.round(Number(v) * 1e6) / 1e4);
      input = '<span class="hstack center"><input class="field" type="text" inputmode="decimal" name="' + esc(name) + '" id="' + id + '" value="' + esc(pct) + '" autocomplete="off"><span aria-hidden="true">%</span></span>';
    } else if (f.kind === "money") {
      var amount = v && v.amount !== undefined ? v.amount : "", held = (v && v.currency) || f.currency || "";
      var pick = f.currency ? '<span class="meta">' + esc(f.currency) + "</span>" : '<input class="field" type="text" name="' + esc(name) + '#currency" value="' + esc(held) + '" maxlength="3" size="4" placeholder="EUR" aria-label="' + esc(human(f.name)) + ' currency" autocomplete="off">';
      input = '<span class="hstack center"><input class="field" type="text" inputmode="decimal" name="' + esc(name) + '" id="' + id + '" value="' + esc(amount) + '" placeholder="12.50" autocomplete="off">' + pick + "</span>";
    } else if (f.kind === "list" && !isRef(f)) {
      input = '<textarea class="field" rows="3" name="' + esc(name) + '" id="' + id + '" placeholder="One per line">' + esc(Array.isArray(value) ? value.join("\n") : "") + "</textarea>";
    } else if (isRef(f)) {
      var chosen = ((ctx.refs && ctx.refs[f.name]) || []).map(function (r) { return chipHtml(r.id, r.title); }).join("");
      input = '<div class="chips" data-ref-chosen="' + esc(f.name) + '">' + chosen + '</div><input class="field" type="search" data-ref="' + esc(f.name) + '" id="' + id + '" autocomplete="off" placeholder="Find ' + esc(refTarget(f)) + '" aria-label="Find ' + esc(refTarget(f)) + '"><div class="menu" data-ref-menu="' + esc(f.name) + '" hidden></div>';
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
      missing.forEach(function (f) { var slot = dlg.querySelector('[data-error-for="' + f.name + '"]'); if (slot) slot.textContent = say({ path: f.name, rule: "required" }); });
      $("record-form-error").textContent = MISSING_REQUIRED;
      return;
    }
    if (form.record) req.record_id = form.record.id;
    $("record-save").disabled = true;
    NM.server.records.create(req).then(function (r) {
      NM.noteOwnWrite && NM.noteOwnWrite();
      dlg.close();
      NM.toast((form.record ? "Saved " : "Added ") + def.name + ": " + titleOf(def, r.record));
      form.ctx.after(r);
    }).catch(function (err) {
      $("record-save").disabled = false;
      var errs = errorsOf(err), loose = [];
      errs.forEach(function (e) {
        var slot = dlg.querySelector('[data-error-for="' + String(e.path).split(/[.\[]/)[0] + '"]');
        if (slot) slot.textContent = (slot.textContent ? slot.textContent + " " : "") + say(e); else loose.push(say(e));
      });
      if (errs.length) { $("record-form-error").textContent = loose.join(" "); return; }
      var existing = err.details && err.details.existing_id;
      $("record-form-error").innerHTML = esc(err.message || "Could not save.") + (existing ? ' <a href="' + recordUrl(existing) + '">Open it</a>' : "");
    });
  }

  function refSearch(input) {
    var name = input.getAttribute("data-ref"), f = fieldOf(form.def, name), mine = ++form.refSeq;
    NM.server.records.find({ project_id: form.ctx.project, type_name: refTarget(f), q: input.value.trim() || null, limit: 8, fit: true }).then(function (r) {
      if (mine !== form.refSeq) return;
      var menu = dlg.querySelector('[data-ref-menu="' + name + '"]');
      menu.innerHTML = r.items.length ? r.items.map(function (row) { return '<button type="button" class="menu-item" data-ref-option data-id="' + esc(row.id) + '" data-title="' + esc(rowTitle(row)) + '">' + esc(rowTitle(row)) + "</button>"; }).join("") : '<div class="meta u-pad-16">No match</div>';
      menu.hidden = false;
    }).catch(fail);
  }

  dlg.addEventListener("input", debounce(function (e) { var input = e.target.closest && e.target.closest("[data-ref]"); if (input) refSearch(input); }, 150));
  dlg.addEventListener("submit", function (e) { e.preventDefault(); if (e.target.id === "record-form") saveForm(); });
  dlg.addEventListener("click", function (e) {
    var t = e.target, opt = t.closest("[data-ref-option]"), rm = t.closest("[data-ref-remove]");
    if (t.id === "record-cancel") { dlg.close(); return; }
    if (opt) {
      var holder = opt.closest("[data-ref-menu]"), name = holder.getAttribute("data-ref-menu"), f = fieldOf(form.def, name);
      var chosen = dlg.querySelector('[data-ref-chosen="' + name + '"]');
      if (!refMany(f)) chosen.innerHTML = "";
      if (!chosen.querySelector('[data-id="' + opt.getAttribute("data-id") + '"]')) chosen.insertAdjacentHTML("beforeend", chipHtml(opt.getAttribute("data-id"), opt.getAttribute("data-title")));
      holder.hidden = true;
      dlg.querySelector('[data-ref="' + name + '"]').value = "";
    } else if (rm) { rm.closest(".pill").remove(); }
  });

  /* ---------------- one record ---------------- */
  var rec = { page: null };

  function valueHtml(f, page) {
    var v = page.record[f.name];
    if (v === undefined || v === null || v === "" || (Array.isArray(v) && !v.length)) return "";
    if (isRef(f)) return (page.references[f.name] || []).map(function (r) { return '<a href="' + recordUrl(r.id) + '">' + esc(r.title) + "</a>" + (r.archived ? ' <span class="meta">(archived)</span>' : ""); }).join(", ");
    if (f.kind === "list") return '<span class="chips">' + v.map(function (x) { return '<span class="chip">' + esc(String(x)) + "</span>"; }).join("") + "</span>";
    if (f.kind === "object") return Object.keys(v).map(function (k) { return '<div><span class="meta">' + esc(human(k)) + "</span> " + cell(v[k], fieldOf(f, k)) + "</div>"; }).join("");
    return cell(v, f);
  }

  function showRecord() {
    NM.server.records.get(recordId).then(function (page) {
      rec.page = page;
      titleEl.textContent = page.title;
      sub.innerHTML = '<a href="' + tableUrl(page.project.id, page.type.name) + '">' + esc(page.type.name) + "</a> · " + esc(page.project.name) + (page.record.archived ? " · archived" : "");
      actions.innerHTML = '<button type="button" class="btn primary" id="rec-edit">Edit</button><button type="button" class="btn" id="rec-archive">' + (page.record.archived ? "Restore" : "Archive") + '</button><button type="button" class="btn quiet" id="rec-delete">Delete…</button>';
      var rows = page.type.fields.map(function (f) { var html = valueHtml(f, page); return html ? '<tr data-field="' + esc(f.name) + '"><th scope="row">' + esc(human(f.name)) + "</th><td>" + html + "</td></tr>" : ""; }).join("");
      var out = '<table class="grid"><tbody>' + rows + "</tbody></table>";
      if (page.violations.length) out += '<div class="u-pad-16" data-section="violations"><h2 class="h2">Needs fixing</h2>' + page.violations.map(function (e) { return "<div>" + esc(say(e)) + "</div>"; }).join("") + "</div>";
      if (page.referenced_by.length) out += '<div class="u-pad-16" data-section="pointed-by"><h2 class="h2">Pointed to by</h2>' + page.referenced_by.map(function (g) { return "<div><span class=\"meta\">" + esc(g.type) + " · " + esc(human(g.field)) + " (" + g.count + ")</span> " + g.items.map(function (i) { return '<a href="' + recordUrl(i.id) + '">' + esc(i.title) + "</a>"; }).join(", ") + "</div>"; }).join("") + "</div>";
      if (page.links.length) out += '<div class="u-pad-16" data-section="links"><h2 class="h2">Notes and tasks</h2>' + page.links.map(function (l) { return '<div><a href="/item/' + enc(l.item_id) + '">' + esc(l.title) + "</a></div>"; }).join("") + "</div>";
      body.innerHTML = out;
    }).catch(function (e) { notFound(e, "Record"); });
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
    return '<tr data-field-row data-orig="' + esc(JSON.stringify(f)) + '"><td><input class="field" name="name" value="' + esc(f.name || "") + '" aria-label="Field name" autocomplete="off"></td><td><select class="field" name="kind" aria-label="Kind">' +
      KINDS.map(function (k) { return '<option value="' + k + '"' + (k === f.kind ? " selected" : "") + ">" + k + "</option>"; }).join("") + '</select></td><td><input type="checkbox" name="required" aria-label="Required"' + (f.required ? " checked" : "") + '></td><td class="hstack wrap" data-details>' + detailsHtml(f) + '</td><td><button type="button" class="btn quiet" data-remove-field>Remove</button></td></tr>';
  }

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
      '<table class="grid"><thead><tr><th>Field</th><th>Kind</th><th>Required</th><th>Details</th><th></th></tr></thead><tbody id="schema-fields">' + (d.fields || []).map(rowHtml).join("") + "</tbody></table>" +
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
    if (t.id === "rec-more") loadRows(false);
    else if (t.id === "rec-violations") showViolations();
    else if (t.id === "rec-edit") { var p = rec.page; openForm(typeDefOf(p), p.record, { project: p.project.id, refs: p.references, after: showRecord }); }
    else if (t.id === "rec-archive") archive(!rec.page.record.archived);
    else if (t.id === "rec-delete") askDelete();
    else if (t.id === "schema-add-field") { $("schema-fields").insertAdjacentHTML("beforeend", rowHtml({ name: "", kind: "text" })); }
    else if (t.closest && t.closest("[data-remove-field]")) { t.closest("tr").remove(); }
  });
  document.addEventListener("change", function (e) {
    var tr = e.target.closest && e.target.closest("[data-field-row]");
    if (tr && e.target.name === "kind") tr.querySelector("[data-details]").innerHTML = detailsHtml(baseField(tr));
  });
  document.addEventListener("submit", function (e) { if (e.target.id === "schema-form") { e.preventDefault(); saveSchema(false); } });

  var starts = { types: showTypes, table: showTable, record: showRecord, schema: showSchema };
  (starts[view] || showTypes)();
})();
