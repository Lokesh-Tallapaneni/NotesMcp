/* A record type's schema editor: its fields with their kinds and details, which fields show in lists and which
   identify a record (a tick box on each field), options as chips, and for a new, empty type a template or a CSV
   file's columns to start from. Loaded before records.js, which calls NM.recordSchema on the schema page. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});
  var esc = NM.esc;

  // Kinds in plain words; the stored names stay what the API and agents use.
  var KINDS = [["text", "Text"], ["number", "Number"], ["boolean", "Yes or no"], ["date", "Date"], ["datetime", "Date and time"], ["url", "Web address"], ["email", "Email address"], ["money", "Money"], ["percent", "Percent"], ["enum", "One of a list"], ["list", "List"], ["reference", "Link to a record"], ["object", "Group of fields"]];
  var ITEM_KINDS = KINDS.slice(0, 4);
  // A field that fits a list row and one that can identify a record: the server's rules (core/records.py
  // is_summary_kind and _KEY_KINDS), said before saving. A key must also be required, which ticking it does.
  var KEY_KINDS = ["text", "number", "date", "enum", "reference", "datetime", "url", "email"];
  function fitsList(f) { return f.kind !== "list" && f.kind !== "object" && !(f.kind === "text" && f.long); }
  function canIdentify(f) { return KEY_KINDS.indexOf(f.kind) >= 0 && !f.many; }

  /* Templates fill a new, empty type; every name follows the field-name rule (lower case, digits, _). */
  var TEMPLATES = {
    Contact: { purpose: "People you work with", summary: ["name", "email", "company"], key: ["email"], fields: [{ name: "name", kind: "text", required: true }, { name: "email", kind: "email", required: true }, { name: "phone", kind: "text" }, { name: "company", kind: "text" }, { name: "notes", kind: "text", long: true }] },
    Deal: { purpose: "Sales opportunities and where each stands", summary: ["title", "stage", "amount"], key: ["title"], fields: [{ name: "title", kind: "text", required: true }, { name: "stage", kind: "enum", options: ["Lead", "Qualified", "Proposal", "Won", "Lost"] }, { name: "amount", kind: "money" }, { name: "close_date", kind: "date" }, { name: "owner", kind: "text" }] },
    Item: { purpose: "Things you keep in stock", summary: ["item", "quantity", "location"], key: ["sku"], fields: [{ name: "item", kind: "text", required: true }, { name: "sku", kind: "text", required: true }, { name: "quantity", kind: "number", minimum: 0 }, { name: "location", kind: "text" }, { name: "reorder", kind: "boolean" }] }
  };

  /* ---------------- a CSV file's columns as fields ---------------- */
  // One CSV text as rows of cells: quoted cells may hold commas, line breaks and doubled quotes.
  function parseCsv(text) {
    var rows = [], row = [], cell = "", quoted = false;
    for (var i = 0; i < text.length; i++) {
      var c = text[i];
      if (quoted) {
        if (c === '"' && text[i + 1] === '"') { cell += '"'; i++; } else if (c === '"') quoted = false; else cell += c;
      } else if (c === '"') quoted = true;
      else if (c === ",") { row.push(cell); cell = ""; }
      else if (c === "\n" || c === "\r") { if (c === "\r" && text[i + 1] === "\n") i++; row.push(cell); rows.push(row); row = []; cell = ""; }
      else cell += c;
    }
    if (cell !== "" || row.length) { row.push(cell); rows.push(row); }
    return rows.filter(function (r) { return r.some(function (x) { return x.trim() !== ""; }); });
  }
  // The name a typed one is stored under: "Renewal date" is renewal_date. One with nothing to convert stays
  // as typed, for the server to refuse by name.
  function storedName(text) {
    var name = text.trim();
    return /^[a-z][a-z0-9_]*$/.test(name) || !/[a-z0-9]/i.test(name) ? name : fieldName(name, []);
  }
  function fieldName(header, taken) {
    var base = header.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 60) || "field";
    if (!/^[a-z]/.test(base)) base = "f_" + base;
    var name = base, n = 2;
    while (taken.indexOf(name) >= 0) name = base + "_" + n++;
    taken.push(name);
    return name;
  }
  // The kind every sampled value fits; a few repeated words become a list of options.
  function kindOf(values) {
    var all = function (re) { return values.length && values.every(function (v) { return re.test(v); }); };
    if (all(/^-?\d+(\.\d+)?$/)) return { kind: "number" };
    if (all(/^\d{4}-\d{2}-\d{2}$/)) return { kind: "date" };
    if (all(/^(true|false|yes|no)$/i)) return { kind: "boolean" };
    if (all(/^[^\s@]+@[^\s@]+\.[^\s@]+$/)) return { kind: "email" };
    if (all(/^https?:\/\/\S+$/i)) return { kind: "url" };
    var distinct = values.filter(function (v, i) { return values.indexOf(v) === i; });
    if (values.length >= 4 && distinct.length <= 6 && distinct.length * 2 <= values.length) return { kind: "enum", options: distinct };
    return { kind: "text", long: values.some(function (v) { return v.length > 200; }) || undefined };
  }
  NM.csvFields = function (text) {
    var rows = parseCsv(text), head = rows[0] || [], sample = rows.slice(1, 201), taken = [];
    return head.map(function (h, i) {
      var values = sample.map(function (r) { return (r[i] || "").trim(); }).filter(Boolean);
      var f = kindOf(values);
      f.name = fieldName(h, taken);
      if (f.long === undefined) delete f.long;
      return f;
    });
  };

  /* ctx: {body, titleEl, sub, dlg, projectId, typeName, human, plural, tableUrl, errorsOf, say, notFound, fail}. */
  NM.recordSchema = function (ctx) {
    var $ = function (id) { return document.getElementById(id); };
    var human = ctx.human, body = ctx.body;
    // saved: the definition as the form showed it when it last matched the server.
    var schema = { def: null, typeId: "", types: [], saved: null };
    NM.unsaved = function () { return schema.saved !== null && !!$("schema-form") && JSON.stringify(definition()) !== schema.saved; };

    // A type being created can point at itself, so its typed name is offered too.
    function referenceTargets() {
      var own = !schema.typeId && $("schema-name") ? $("schema-name").value.trim() : "";
      return own && schema.types.indexOf(own) < 0 ? schema.types.concat(own) : schema.types;
    }
    function optionChip(o, field) {
      return '<span class="pill" data-opt="' + esc(o) + '">' + esc(o) + '<button type="button" data-opt-del aria-label="Remove option ' + esc(o) + (field ? " from " + esc(human(field)) : "") + '">×</button></span>';
    }
    function detailsHtml(f) {
      if (f.kind === "text") return '<input class="field" type="number" min="1" name="max_length" placeholder="Max length" aria-label="Max length" value="' + esc(f.max_length || "") + '"><label class="hstack"><input type="checkbox" name="long"' + (f.long ? " checked" : "") + "> Long text</label>";
      if (f.kind === "number") return '<input class="field" type="number" step="any" name="minimum" placeholder="Minimum" aria-label="Minimum" value="' + esc(f.minimum === undefined ? "" : f.minimum) + '"><input class="field" type="number" step="any" name="maximum" placeholder="Maximum" aria-label="Maximum" value="' + esc(f.maximum === undefined ? "" : f.maximum) + '">';
      if (f.kind === "money") return '<input class="field" type="text" name="currency" maxlength="3" size="4" placeholder="Any" title="Currency: leave empty to allow any" aria-label="Currency (leave empty for any)" value="' + esc(f.currency || "") + '"><input class="field" type="number" step="any" name="minimum" placeholder="Minimum" aria-label="Minimum" value="' + esc(f.minimum === undefined ? "" : f.minimum) + '">';
      if (f.kind === "percent") return '<select class="field" name="precision" aria-label="Decimals shown">' + [0, 1, 2, 3, 4].map(function (n) { return '<option value="' + n + '"' + ((f.precision === undefined ? 2 : f.precision) === n ? " selected" : "") + ">" + ctx.plural(n, "decimal") + "</option>"; }).join("") + "</select>";
      // Options are chips, so one can hold a comma; Enter adds the one being typed.
      if (f.kind === "enum") return '<div class="hstack wrap opt-chips" data-options>' + (f.options || []).map(function (o) { return optionChip(o, f.name); }).join("") + '<input class="field opt-new" name="option_new" placeholder="Add an option" aria-label="Add an option" autocomplete="off"></div>';
      if (f.kind === "reference") return '<select class="field" name="target_type" aria-label="Points at">' + referenceTargets().map(function (t) { return '<option value="' + esc(t) + '"' + (t === f.target_type ? " selected" : "") + ">" + esc(human(t)) + "</option>"; }).join("") + '</select><label class="hstack"><input type="checkbox" name="many"' + (f.many ? " checked" : "") + "> Many</label>";
      if (f.kind === "list") return '<select class="field" name="item_kind" aria-label="Item kind">' + ITEM_KINDS.map(function (k) { return '<option value="' + k[0] + '"' + (f.item && f.item.kind === k[0] ? " selected" : "") + ">" + k[1] + "</option>"; }).join("") + "</select>";
      if (f.kind === "object") return '<span class="meta">Nested fields are edited over the API.</span>';
      return "";
    }
    function tick(name, label, on, enabled) {
      // On a phone each row is a card, so the box is named next to it (cell-label shows only there).
      return '<td><label class="hstack"><input type="checkbox" name="' + name + '" aria-label="' + label + '"' + (on ? " checked" : "") + (enabled ? "" : " disabled") + '><span class="cell-label" aria-hidden="true">' + label + "</span></label></td>";
    }
    function rowHtml(f, def) {
      def = def || schema.def;
      // data-was: the name this row's values are stored under, so a new name is a rename.
      var was = schema.typeId && f.name ? ' data-was="' + esc(f.name) + '"' : "";
      return '<tr data-field-row' + was + ' data-orig="' + esc(JSON.stringify(f)) + '"><td><input class="field" name="name" value="' + esc(f.name || "") + '" placeholder="Field name" aria-label="Field name" autocomplete="off"><span class="meta" data-stored-as role="status"></span></td><td><select class="field" name="kind" aria-label="Kind">' +
        KINDS.map(function (k) { return '<option value="' + k[0] + '"' + (k[0] === f.kind ? " selected" : "") + ">" + k[1] + "</option>"; }).join("") + "</select></td>" +
        tick("required", "Required", f.required, true) +
        tick("summary", "In lists", (def.summary_fields || []).indexOf(f.name) >= 0, fitsList(f)) +
        tick("key", "Identifies a record", (def.key_fields || []).indexOf(f.name) >= 0, canIdentify(f)) +
        '<td><div class="hstack wrap" data-details>' + detailsHtml(f) + '</div></td><td><button type="button" class="btn quiet" data-remove-field aria-label="' + esc(removeLabel(f.name)) + '">Remove</button></td></tr>';
    }
    // Each Remove names the field as it is typed now, so a screen reader can tell the buttons apart.
    function removeLabel(name) { return name ? "Remove field " + name : "Remove the unnamed field"; }

    // Name, kind and required only: the details inputs belong to the kind drawn before a kind change.
    function baseField(tr) {
      var orig = JSON.parse(tr.getAttribute("data-orig")), q = function (n) { return tr.querySelector('[name="' + n + '"]'); };
      var kind = q("kind").value, f = kind === orig.kind ? orig : { kind: kind };
      f.name = storedName(q("name").value);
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
      // An option still being typed counts, so Save never drops it.
      if (kind === "enum") f.options = [].map.call(tr.querySelectorAll("[data-opt]"), function (el) { return el.getAttribute("data-opt"); }).concat(q("option_new").value.trim() ? [q("option_new").value.trim()] : []);
      if (kind === "reference") { f.target_type = q("target_type").value; if (q("many").checked) f.many = true; else delete f.many; }
      if (kind === "list") f.item = { name: "item", kind: q("item_kind").value };
      return f;
    }
    // The ticked rows, in the table's order, are the list and key fields.
    function ticked(name) {
      return [].filter.call(document.querySelectorAll("[data-field-row]"), function (tr) { return tr.querySelector('[name="' + name + '"]').checked; })
        .map(function (tr) { return storedName(tr.querySelector('[name="name"]').value); }).filter(Boolean);
    }
    function renames() {
      var out = {};
      [].forEach.call(document.querySelectorAll("[data-field-row][data-was]"), function (tr) {
        var was = tr.getAttribute("data-was"), now = storedName(tr.querySelector('[name="name"]').value);
        if (now && now !== was) out[was] = now;
      });
      return out;
    }
    function sayStoredAs(tr) {
      var text = tr.querySelector('[name="name"]').value.trim(), name = storedName(text);
      tr.querySelector("[data-stored-as]").textContent = name && name !== text ? "Stored as " + name : "";
    }
    function definition() {
      return {
        name: schema.typeId ? schema.def.name : $("schema-name").value.trim(),
        purpose: $("schema-purpose").value,
        mode: $("schema-mode").value,
        fields: [].map.call(document.querySelectorAll("[data-field-row]"), fieldFromRow),
        summary_fields: ticked("summary"),
        key_fields: ticked("key")
      };
    }

    // A new type with no fields yet can start from a template or a CSV file's header row.
    function startHtml() {
      return '<div class="panel u-pad-16 u-mb-12" id="schema-start"><b>Start from</b> <span class="meta">a template, or the columns of a CSV file. You can change everything before saving.</span><div class="hstack wrap u-mt-8">' +
        Object.keys(TEMPLATES).map(function (t) { return '<button type="button" class="btn" data-template="' + t + '">' + t + "s</button>"; }).join("") +
        '<label class="btn" for="schema-csv">Import CSV…</label><input type="file" id="schema-csv" accept=".csv,text/csv" class="sr-only"></div></div>';
    }
    function syncStart() {
      var start = $("schema-start");
      if (start) start.hidden = !!document.querySelector("[data-field-row]");
    }
    function fill(def, note) {
      if (!$("schema-name").value.trim()) $("schema-name").value = def.name;
      if (!$("schema-purpose").value.trim()) $("schema-purpose").value = def.purpose || "";
      $("schema-fields").innerHTML = def.fields.map(function (f) { return rowHtml(f, def); }).join("");
      $("schema-note").textContent = note;
      syncStart();
      var first = document.querySelector('[data-field-row] [name="name"]');
      if (first) first.focus();
    }
    function importCsv(file) {
      var reader = new FileReader();
      reader.onload = function () {
        var fields = NM.csvFields(String(reader.result));
        if (!fields.length) { $("schema-msg").textContent = file.name + " has no header row to read."; return; }
        var base = file.name.replace(/\.csv$/i, "").replace(/[^A-Za-z0-9]+/g, " ").trim();
        var name = base ? base.charAt(0).toUpperCase() + base.slice(1).replace(/ (\w)/g, function (m, c) { return c.toUpperCase(); }) : "";
        fill({ name: name, purpose: "", fields: fields, summary_fields: fields.filter(fitsList).slice(0, 3).map(function (f) { return f.name; }), key_fields: [] },
          ctx.plural(fields.length, "column") + " read from " + file.name + ". Check each kind before saving; the rows themselves are not imported.");
      };
      reader.onerror = function () { $("schema-msg").textContent = "Could not read " + file.name + "."; };
      reader.readAsText(file);
    }

    function paint() {
      var d = schema.def, isNew = !schema.typeId;
      ctx.titleEl.textContent = isNew ? "New record type" : human(d.name);
      ctx.sub.innerHTML = isNew ? "Describe the fields once; the web, the API and agents all use it." : '<a href="' + ctx.tableUrl(ctx.projectId, d.name) + '">Back to records</a> · version ' + d.version;
      body.innerHTML = '<form id="schema-form" class="u-pad-16" novalidate>' + (isNew && !(d.fields || []).length ? startHtml() : "") +
        '<div class="u-mb-12"><label class="meta" for="schema-name">Name</label><input class="field" id="schema-name" value="' + esc(d.name || "") + '"' + (isNew ? "" : " readonly") + ' autocomplete="off"></div>' +
        '<div class="u-mb-12"><label class="meta" for="schema-purpose">What it is</label><input class="field" id="schema-purpose" value="' + esc(d.purpose || "") + '" autocomplete="off"></div>' +
        '<div class="u-mb-12"><label class="meta" for="schema-mode">When a record breaks the rules</label><select class="field" id="schema-mode"><option value="report"' + (d.mode === "report" ? " selected" : "") + '>Save it and report the problem</option><option value="enforce"' + (d.mode === "enforce" ? " selected" : "") + ">Refuse it</option></select></div>" +
        '<p class="meta" id="schema-note" role="status"></p>' +
        '<table class="grid schema-grid"><thead><tr><th>Field</th><th>Kind</th><th>Required</th><th title="Shown in lists, up to 5">In lists</th><th title="Never added twice: a record with the same values is the same record">Identifies a record</th><th>Details</th><th><span class="sr-only">Remove</span></th></tr></thead><tbody id="schema-fields">' + (d.fields || []).map(function (f) { return rowHtml(f); }).join("") + "</tbody></table>" +
        '<div class="u-mt-12 u-mb-12"><button type="button" class="btn" id="schema-add-field">Add field</button></div>' +
        '<p id="schema-msg" class="due-over" role="alert"></p><div class="hstack wrap"><button type="submit" class="btn primary" id="schema-save">Save</button>' +
        (isNew ? "" : '<span class="grow"></span><button type="button" class="btn" id="schema-archive" aria-haspopup="dialog">Archive type…</button>') + "</div></form>" +
        (isNew ? "" : '<div class="u-pad-16"><h2 class="h2">History</h2><ul id="schema-history" class="u-mt-8"></ul></div>');
      schema.saved = JSON.stringify(definition());
      if (!isNew) loadHistory();
    }
    function loadHistory() {
      NM.server.recordHistory.versions({ project_id: ctx.projectId, type_name: schema.def.name }).then(function (r) {
        $("schema-history").innerHTML = r.items.map(function (v) { return "<li>Version " + v.version + " · " + esc(v.summary) + ' <span class="meta">' + esc(v.author) + "</span></li>"; }).join("");
      }).catch(ctx.fail);
    }

    /* After a save each row stands for the field as stored; what was typed since then stays typed. */
    function settleRows(rows, sent) {
      rows.forEach(function (tr, i) {
        var name = tr.querySelector('[name="name"]');
        if (storedName(name.value) === sent.fields[i].name) name.value = sent.fields[i].name;
        tr.setAttribute("data-was", sent.fields[i].name);
        tr.setAttribute("data-orig", JSON.stringify(sent.fields[i]));
        sayStoredAs(tr);
      });
      schema.saved = JSON.stringify(sent);
    }
    /* Before an edit that touches stored records: what to do with a removed field's values, and how many
       records the new rules would break. */
    function askApply(err) {
      var removed = (err.details && err.details.removed) || [], broken = (err.details && err.details.affected) || 0;
      var named = removed.map(function (r) { return human(r.field.replace(/\./g, " ")); }).join(", ");
      var choice = function (value, label, on) { return '<label class="hstack u-mb-8"><input type="radio" name="removed_values" value="' + value + '"' + (on ? " checked" : "") + "><span>" + label + "</span></label>"; };
      ctx.dlg.innerHTML = '<form id="confirm-form" novalidate><h2 class="h2 u-dialog-title" id="record-dialog-title">' + (removed.length ? "Remove " + esc(named) + "?" : "Apply this change?") + "</h2>" +
        (removed.length ? '<div role="radiogroup" aria-labelledby="removed-said" class="u-mb-12"><p class="meta u-my-8-12" id="removed-said">' + removed.map(function (r) { return ctx.plural(r.records, "record") + (r.records === 1 ? " has" : " have") + " a value in " + esc(human(r.field.replace(/\./g, " "))); }).join(", ") + ".</p>" +
          choice("keep", "Keep the values hidden. They come back if you add a field with this name again.", true) + choice("delete", "Delete the values for good. Webhook calls and messages about these records that still wait to be sent are dropped.", false) + "</div>" : "") +
        (broken ? '<p class="meta u-my-8-12">' + (removed.length ? ctx.plural(broken, "record") + " will break the new rules and be listed as a problem." : esc(err.message)) + "</p>" : "") +
        '<div class="dialog-actions"><button type="button" class="btn" id="record-cancel">Cancel</button><button type="submit" class="btn primary" id="confirm-go">' + (removed.length ? "Save change" : "Apply anyway") + "</button></div></form>";
      ctx.dlg.showModal();
    }

    var asked = null;
    /* ``again`` is the request a dialog asked about: the answer covers that edit, not what was changed since. */
    function save(again) {
      var button = $("schema-save");
      // One save at a time: a double click must not define the type twice.
      if (button.disabled) return;
      $("schema-msg").textContent = "";
      var sent = again || { def: definition(), rows: [].slice.call(document.querySelectorAll("[data-field-row]")), how: { confirm_breaking: false, renames: renames(), expected_version: schema.def.version } };
      var def = sent.def, how = sent.how;
      button.disabled = true;
      var request = schema.typeId ? NM.server.records.editType(schema.typeId, def, how) : NM.server.records.defineType(ctx.projectId, def);
      request.then(function (row) {
        NM.toast("Saved type: " + human(def.name));
        if (!schema.typeId) { schema.saved = null; location.href = ctx.tableUrl(ctx.projectId, def.name); return; }
        settleRows(sent.rows, def);
        // The rows show what was sent, so they keep its version: a newer one read below is somebody else's edit.
        schema.def = Object.assign({}, schema.def, def, { version: row.version });
        return NM.server.records.type(ctx.projectId, def.name).then(function (d) { button.disabled = false; if (document.activeElement === document.body) button.focus(); if (d.version === row.version) schema.def = d; $("schema-msg").textContent = ""; ctx.sub.innerHTML = '<a href="' + ctx.tableUrl(ctx.projectId, d.name) + '">Back to records</a> · version ' + row.version; loadHistory(); });
      }).catch(function (err) {
        // A disabled button drops the focus to the page; the keyboard goes back to where it was.
        button.disabled = false;
        if (document.activeElement === document.body) button.focus();
        var errs = ctx.errorsOf(err);
        if (errs.length) { $("schema-msg").innerHTML = errs.map(function (e) { return esc(ctx.say(e)); }).join("<br>"); return; }
        if (err.code === "confirm_required") {
          asked = sent;
          asked.how.reviewed_removal = (err.details && err.details.reviewed_removal) || null;
          askApply(err);
          return;
        }
        if (err.code === "stale_write") {
          $("schema-msg").innerHTML = 'This type changed somewhere else since you opened it, so nothing was saved. Your edits are still here: <a href="' + location.pathname + '" target="_blank" rel="noopener">open the latest version in a new tab</a> to compare.';
          return;
        }
        $("schema-msg").textContent = err.message || "Could not save.";
      });
    }
    /* Archiving is reversible, so it asks once, naming the records it hides, and Undo or Restore brings it back. */
    function askArchive() {
      var d = schema.def, n = d.records || 0;
      ctx.dlg.innerHTML = '<form id="archive-type-form" novalidate><h2 class="h2 u-dialog-title" id="record-dialog-title">Archive ' + esc(human(d.name)) + (n ? " with " + n + (n === 1 ? " record" : " records") : "") + '?</h2><p class="meta u-my-8-12">The type and its records are hidden from lists, search and agents until you restore it.</p><p id="record-form-error" class="due-over" role="alert"></p><div class="dialog-actions"><button type="button" class="btn" id="record-cancel">Cancel</button><button type="submit" class="btn danger" id="archive-type-go">Archive</button></div></form>';
      ctx.dlg.showModal();
      $("record-cancel").focus();
    }
    function archive() {
      var d = schema.def, go = $("archive-type-go");
      go.disabled = true;
      NM.server.records.archiveType(schema.typeId, true).then(function () {
        ctx.dlg.close();
        showArchived();
        NM.toast("Archived type: " + human(d.name), restore);
      }).catch(function (err) {
        // Another type points at it: the server's sentence names the fields to change first.
        go.disabled = false;
        $("record-form-error").textContent = err.message || "Could not archive.";
      });
    }
    function showArchived() {
      ctx.sub.textContent = "Archived";
      body.innerHTML = '<div class="empty"><b class="empty-title">Archived</b><p class="meta">' + esc(human(schema.def.name)) + ' and its records are hidden until you restore it.</p><button type="button" class="btn" id="schema-restore">Restore</button></div>';
      $("schema-restore").focus();
    }
    function restore() {
      return NM.server.records.archiveType(schema.typeId, false).then(function () {
        NM.toast("Restored type: " + human(schema.def.name));
        paint();
      }).catch(function (err) { NM.toast(err.message || "Could not restore"); });
    }

    function addOption(input) {
      var v = input.value.trim(), box = input.closest("[data-options]");
      if (!v) return;
      var have = [].map.call(box.querySelectorAll("[data-opt]"), function (el) { return el.getAttribute("data-opt"); });
      if (have.indexOf(v) < 0) input.insertAdjacentHTML("beforebegin", optionChip(v, input.closest("tr").querySelector('[name="name"]').value.trim()));
      input.value = "";
    }

    ctx.dlg.addEventListener("submit", function (e) {
      if (e.target.id === "confirm-form") {
        e.preventDefault();
        var values = e.target.querySelector('[name="removed_values"]:checked');
        ctx.dlg.close();
        asked.how.confirm_breaking = true;
        if (values) asked.how.removed_values = values.value;
        save(asked);
      }
      else if (e.target.id === "archive-type-form") { e.preventDefault(); archive(); }
    });
    body.addEventListener("submit", function (e) { if (e.target.id === "schema-form") { e.preventDefault(); save(null); } });
    body.addEventListener("click", function (e) {
      var t = e.target, chip = t.closest("[data-opt-del]"), template = t.closest("[data-template]");
      if (t.id === "schema-archive") { askArchive(); return; }
      if (t.id === "schema-restore") { t.disabled = true; restore(); return; }
      if (t.id === "schema-add-field") { $("schema-fields").insertAdjacentHTML("beforeend", rowHtml({ name: "", kind: "text" })); syncStart(); $("schema-fields").lastElementChild.querySelector('[name="name"]').focus(); }
      else if (template) { var tpl = TEMPLATES[template.getAttribute("data-template")]; fill({ name: template.getAttribute("data-template"), purpose: tpl.purpose, fields: tpl.fields, summary_fields: tpl.summary, key_fields: tpl.key }, ""); }
      else if (chip) { var input = chip.closest("[data-options]").querySelector(".opt-new"); chip.parentNode.remove(); input.focus(); }
      else if (t.closest("[data-remove-field]")) {
        // The keyboard stays in the list: on the next row's Remove, else on Add field.
        var gone = t.closest("tr"), after = gone.nextElementSibling || gone.previousElementSibling;
        gone.remove();
        syncStart();
        (after ? after.querySelector("[data-remove-field]") : $("schema-add-field")).focus();
      }
    });
    body.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && e.target.classList.contains("opt-new")) { e.preventDefault(); addOption(e.target); }
      else if (e.key === "Backspace" && e.target.classList.contains("opt-new") && !e.target.value) {
        var last = e.target.previousElementSibling;
        if (last && last.hasAttribute("data-opt")) last.remove();
      }
    });
    body.addEventListener("input", function (e) {
      var tr = e.target.closest("[data-field-row]");
      if (!tr || e.target.name !== "name") return;
      tr.querySelector("[data-remove-field]").setAttribute("aria-label", removeLabel(e.target.value.trim()));
      sayStoredAs(tr);
    });
    body.addEventListener("change", function (e) {
      if (e.target.id === "schema-csv" && e.target.files[0]) { importCsv(e.target.files[0]); e.target.value = ""; return; }
      var tr = e.target.closest("[data-field-row]");
      if (!tr) return;
      // A field that identifies a record must be filled in: ticking the key ticks Required, unticking Required
      // unticks the key.
      if (e.target.name === "key" && e.target.checked) tr.querySelector('[name="required"]').checked = true;
      if (e.target.name === "required" && !e.target.checked) tr.querySelector('[name="key"]').checked = false;
      if (e.target.name === "kind") tr.querySelector("[data-details]").innerHTML = detailsHtml(baseField(tr));
      // Kind, Long text and Many decide whether the field fits a list and can be a key; a choice it lost is cleared.
      if (["kind", "long", "many"].indexOf(e.target.name) >= 0) {
        var f = fieldFromRow(tr);
        [["summary", fitsList(f)], ["key", canIdentify(f)]].forEach(function (p) { var box = tr.querySelector('[name="' + p[0] + '"]'); box.disabled = !p[1]; if (!p[1]) box.checked = false; });
      }
    });

    var lists = NM.server.records.types(ctx.projectId);
    var def = ctx.typeName ? NM.server.records.type(ctx.projectId, ctx.typeName) : Promise.resolve({ name: "", purpose: "", mode: "report", fields: [], summary_fields: [], key_fields: [] });
    Promise.all([lists, def]).then(function (r) {
      schema.types = r[0].items.map(function (t) { return t.name; });
      schema.def = r[1];
      schema.typeId = ctx.typeName ? r[1].id : "";
      if (schema.def.name && schema.types.indexOf(schema.def.name) < 0) schema.types.push(schema.def.name);
      paint();
    }).catch(function (e) { ctx.notFound(e, "Record type"); });
  };
})();
