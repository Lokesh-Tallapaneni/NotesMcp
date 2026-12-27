/* The When and Only if parts of an automation and of a webhook: tick boxes for the events, and groups of rules
   ("all of" / "any of") over the fields the catalog lists. A record type's own fields show once that type is picked,
   and each value is typed in a control for its kind. Loaded before webhooks.js and automations.js. */
(function () {
  "use strict";
  var NM = window.NM, esc = NM.esc;
  var OP_WORDS = {
    is: "is", is_not: "is not", any_of: "is any of", none_of: "is none of", contains: "contains", not_contains: "does not contain",
    gt: "is more than", gte: "is at least", lt: "is less than", lte: "is at most", before: "is before", after: "is after",
    is_empty: "is empty", not_empty: "is not empty", changed: "changed", changed_to: "changed to", changed_from: "changed from", is_me: "is me"
  };
  var LIST_WORDS = { any_of: "has any of", all_of: "has all of", none_of: "has none of" };
  var CHOICE_WORDS = {
    "who.kind": { person: "You", agent: "An agent", source: "A sync", system: "NotesMCP itself" },
    "item.kind": { task: "Task", note: "Note" }
  };
  var CHANGE_WORDS = { title: "Title", body: "Text", is_task: "Task or note", done: "Done", due_at: "Due date", snoozed_until: "Snooze", project_id: "Project", archived: "Archived", tags: "Tags", priority: "Priority", plan: "Plan", repeat: "Repeat", pinned: "Pin" };
  var VALUELESS = ["is_empty", "not_empty", "changed", "is_me"], MANY = ["any_of", "all_of", "none_of"];
  var OWN = "record.fields.";

  function human(name) { return (name.charAt(0).toUpperCase() + name.slice(1)).replace(/_/g, " "); }
  function option(value, text, on) { return '<option value="' + esc(value) + '"' + (on ? " selected" : "") + ">" + esc(text) + "</option>"; }
  function typeOf(catalog, id) { return catalog.record_types.filter(function (t) { return t.id === id; })[0]; }
  function typeName(catalog, t) {
    var twins = catalog.record_types.filter(function (o) { return o.name === t.name; }).length > 1;
    return t.name + (twins && t.project ? " · " + t.project : "");
  }

  /* What a rule's field is: its label, kind, operators and choices; null for one its type no longer has. */
  function fieldOf(catalog, rule) {
    if (rule.field.indexOf(OWN) !== 0) return catalog.fields.filter(function (f) { return f.path === rule.field; })[0] || null;
    var t = typeOf(catalog, rule.record_type), name = rule.field.slice(OWN.length);
    var f = t && t.fields.filter(function (x) { return x.name === name; })[0];
    if (!f) return null;
    return { path: rule.field, label: human(name), kind: f.kind, ops: catalog.operators[f.kind], options: f.options || [], of: f.of, currency: f.currency, target: f.target_type, type: t };
  }
  function opWord(f, op) { return (f && f.kind === "list" && LIST_WORDS[op]) || OP_WORDS[op] || op; }
  function valueKind(f) { return f.kind === "list" ? f.of || "text" : f.kind; }
  function choiceWord(catalog, f, value) {
    if (f.path === "event.name") { var t = catalog.triggers.filter(function (x) { return x.name === value; })[0]; return t ? t.label : value; }
    if (f.path === "change.fields") return CHANGE_WORDS[value] || human(value);
    return (CHOICE_WORDS[f.path] || {})[value] || value;
  }

  /* The choices a value is picked from, as [value, words]; null for one that is typed. */
  function choices(ctx, f, types) {
    var kind = valueKind(f);
    if (kind === "project") return NM.projectTree(ctx.projects).map(function (e) { return [e.project.id, e.path]; });
    if (kind === "record_type") return ctx.catalog.record_types.map(function (t) { return [t.id, typeName(ctx.catalog, t)]; });
    if (kind === "reference") return (ctx.refs[refKey(f)] || { list: [] }).list;
    var options = f.options || [];
    if (f.path === "change.fields") {
      (types || []).forEach(function (t) { t.fields.forEach(function (x) { if (options.indexOf(x.name) < 0) options = options.concat([x.name]); }); });
    }
    return options.length ? options.map(function (o) { return [o, choiceWord(ctx.catalog, f, o)]; }) : null;
  }
  function valueWord(ctx, f, value) {
    if (value === undefined || value === null || value === "") return "…";
    var list = f && choices(ctx, f), hit = list && list.filter(function (c) { return c[0] === value; })[0];
    if (hit) return hit[1];
    if (f && valueKind(f) === "reference") return ((ctx.refs[refKey(f)] || {}).names || {})[value] || "a chosen record";
    if (typeof value === "boolean") return value ? "yes" : "no";
    if (f && f.kind === "percent") return shownPercent(value) + "%";
    if (typeof value === "object") return value.amount + " " + value.currency;
    return String(value);
  }
  function refKey(f) { return f.type.project_id + "|" + f.target; }
  function shownPercent(value) { return value === undefined || value === "" ? "" : String(Math.round(Number(value) * 1e6) / 1e4); }

  /* One line of plain words for a card: "Deal stage changed to Won and amount is more than 900 EUR". */
  function summary(conditions, given) {
    var ctx = { catalog: given.catalog, projects: given.projects, refs: {} };
    var groups = (conditions && conditions.groups) || [];
    var said = groups.map(function (g) {
      var text = g.rules.map(function (r) {
        var f = fieldOf(ctx.catalog, r), name = f ? (f.type ? f.type.name + " " + f.label.toLowerCase() : f.label.toLowerCase()) : r.field.replace(OWN, "") + " (no longer there)";
        var value = VALUELESS.indexOf(r.op) >= 0 ? "" : " " + [].concat(r.value).map(function (v) { return valueWord(ctx, f, v); }).join(", ");
        return name + " " + opWord(f, r.op) + value;
      }).join(g.match === "any" ? " or " : " and ");
      return groups.length > 1 && g.rules.length > 1 ? "(" + text + ")" : text;
    }).join(conditions && conditions.match === "any" ? " or " : " and ");
    var also = conditions && conditions.expression;
    return said + (also ? (said ? " and " : "") + also : "");
  }

  /* The events as tick boxes, one line per group; ``names`` keeps to those (a webhook has no "assigned"). */
  function eventBoxes(triggers, chosen, names) {
    var groups = {};
    triggers.forEach(function (t) { if (!names || names.indexOf(t.name) >= 0) (groups[t.group] = groups[t.group] || []).push(t); });
    return Object.keys(groups).map(function (g) {
      return '<div class="auto-group" role="group" aria-label="' + esc(g) + '"><span class="meta">' + esc(g) + "</span>" + groups[g].map(function (t) {
        return '<label class="hstack" title="' + esc(t.description) + '"><input type="checkbox" name="events" value="' + esc(t.name) + '"' + (chosen.indexOf(t.name) >= 0 ? " checked" : "") + "> " + esc(t.label) + "</label>";
      }).join("") + "</div>";
    }).join("");
  }
  function pickedEvents(form) {
    return Array.prototype.map.call(form.querySelectorAll("[name=events]:checked"), function (i) { return i.value; });
  }

  /* The builder in ``host``. ``given`` has the catalog, the projects, the saved conditions and the events. */
  function mount(host, given) {
    var saved = given.conditions || {}, named = JSON.stringify(saved);
    // The active projects, and any the saved rules name even when archived since: an unrelated edit never drops one.
    var offered = given.projects.filter(function (p) { return !p.archived || named.indexOf(p.id) >= 0; });
    var ctx = { catalog: given.catalog, projects: offered, refs: {} };
    var state = JSON.parse(JSON.stringify({ match: saved.match || "all", groups: saved.groups || [] }));
    var events = given.events || [], wrong = null;
    var extra = rules().map(function (r) { return r.record_type; }).filter(Boolean)[0] || "";
    function rules() { return state.groups.reduce(function (all, g) { return all.concat(g.rules); }, []); }
    function uses(prefix) { return rules().some(function (r) { return r.field.indexOf(prefix) === 0; }); }
    function hasRecords() { return events.some(function (e) { return e.indexOf("record.") === 0; }); }
    function hasItems() { return events.some(function (e) { return e.indexOf("record.") !== 0; }); }
    // The types whose fields are offered: the one picked and any a rule already names; the only one there is.
    function shownTypes() {
      var ids = rules().map(function (r) { return r.record_type; }).concat([extra]);
      var all = ctx.catalog.record_types;
      if (all.length === 1 && hasRecords()) return all;
      return all.filter(function (t) { return ids.indexOf(t.id) >= 0; });
    }

    /* A reference's records arrive after the first drawing: only the values picked from them are drawn again, so
       whatever is being typed in another rule stays. */
    function loadRefs() {
      rules().forEach(function (r) {
        var f = fieldOf(ctx.catalog, r);
        if (!f || valueKind(f) !== "reference") return;
        if (ctx.refs[refKey(f)]) return;
        ctx.refs[refKey(f)] = { list: [], names: {}, q: "", more: false, asked: 0 };
        findRefs(f);
      });
    }
    /* One page of them; with more than a page a box appears that searches them all on the server. */
    function findRefs(f) {
      var held = ctx.refs[refKey(f)], asked = ++held.asked;
      NM.server.records.find({ project_id: f.type.project_id, type_name: f.target, q: held.q.trim() || null, limit: 100, fit: true }).then(function (found) {
        if (asked !== held.asked) return;
        held.list = found.items.map(function (row) {
          var name = Object.keys(row).filter(function (k) { return k !== "id" && typeof row[k] === "string" && row[k]; })[0];
          held.names[row.id] = name ? row[name] : row.id;
          return [row.id, held.names[row.id]];
        });
        held.more = held.more || !!found.next_cursor;
        state.groups.forEach(function (g, i) {
          g.rules.forEach(function (r, n) {
            var of = fieldOf(ctx.catalog, r), key = i + "." + n + ".";
            if (of && valueKind(of) === "reference" && refKey(of) === refKey(f)) drawValue(r, of, key);
          });
        });
      }).catch(NM.showError);
    }
    function drawValue(rule, f, key) {
      var cell = host.querySelector('[data-rb="' + key + 'field"]').closest(".rule-row").querySelector(".rule-value");
      var on = cell.contains(document.activeElement) ? document.activeElement : null, caret = on && on.type === "search" ? on.selectionStart : null;
      cell.innerHTML = valueHtml(rule, f, key);
      var next = on && cell.querySelector('[data-rb="' + on.getAttribute("data-rb") + '"]');
      if (!next) return;
      next.focus();
      if (caret !== null) next.setSelectionRange(caret, caret);
    }

    function fieldSelect(rule, key) {
      var chosen = rule.field + "|" + (rule.record_type || ""), html = "";
      function group(label, rows) {
        if (rows.length) html += '<optgroup label="' + esc(label) + '">' + rows.map(function (r) { return option(r[0], r[1], r[0] === chosen); }).join("") + "</optgroup>";
      }
      var shown = { Change: true, Item: hasItems() || uses("item."), Record: hasRecords() || uses("record.") };
      ["Change", "Item", "Record"].forEach(function (g) {
        if (!shown[g]) return;
        group(g, ctx.catalog.fields.filter(function (f) { return f.group === g && (f.path !== "event.name" || events.length > 1 || f.path === rule.field); })
          // Both an item and a record have a title and a project: with both offered, each says whose.
          .map(function (f) { return [f.path + "|", g !== "Change" && shown.Item && shown.Record ? g + " " + f.label.replace(/^Record /, "").toLowerCase() : f.label]; }));
      });
      shownTypes().forEach(function (t) {
        group(typeName(ctx.catalog, t) + " fields", t.fields.map(function (f) { return [OWN + f.name + "|" + t.id, human(f.name)]; }));
      });
      if (!fieldOf(ctx.catalog, rule)) html += option(chosen, rule.field.replace(OWN, "") + " (no longer there)", true);
      return '<select class="field" data-rb="' + key + 'field" aria-label="Field">' + html + "</select>";
    }

    function pillHtml(word, at) {
      return '<span class="pill">' + esc(word) + '<button type="button" data-rb-drop="' + at + '" aria-label="Remove ' + esc(word) + '">×</button></span>';
    }

    function valueHtml(rule, f, key) {
      if (!f || VALUELESS.indexOf(rule.op) >= 0) return "";
      var many = MANY.indexOf(rule.op) >= 0, kind = valueKind(f), list = choices(ctx, f, shownTypes()), v = rule.value;
      var at = ' data-rb="' + key + 'value" aria-label="Value"';
      function input(type, shown, more) { return '<input class="field" type="' + type + '"' + at + ' value="' + esc(shown === undefined ? "" : shown) + '"' + (more || "") + ">"; }
      var held = kind === "reference" ? ctx.refs[refKey(f)] : null;
      var find = held && held.more ? '<input class="field" type="search" data-rb="' + key + 'find" aria-label="Find a record" placeholder="Find a record…" autocomplete="off" value="' + esc(held.q) + '">' : "";
      if (many) {
        var picked = v || [], pills = picked.map(function (p, i) { return pillHtml(valueWord(ctx, f, p), key + i); }).join("");
        // A typed value is added one at a time, so one with a comma in it stays one value.
        if (!list) return '<div class="rule-picks">' + pills + '<input class="field" type="' + ({ number: "number", date: "date" }[kind] || "text") + '" data-rb="' + key + 'typed" aria-label="Add a value" placeholder="Type one, then Enter" autocomplete="off" maxlength="500"></div>';
        return '<div class="rule-picks">' + pills + find + '<select class="field" data-rb="' + key + 'add" aria-label="Add a value">' + option("", picked.length ? "Add another…" : "Choose…", true) +
          list.filter(function (c) { return picked.indexOf(c[0]) < 0; }).map(function (c) { return option(c[0], c[1]); }).join("") + "</select></div>";
      }
      if (list) {
        var known = list.some(function (c) { return c[0] === v; });
        return find + '<select class="field"' + at + ">" + (known ? "" : option(v || "", v ? valueWord(ctx, f, v) : "Choose…", true)) + list.map(function (c) { return option(c[0], c[1], c[0] === v); }).join("") + "</select>";
      }
      if (kind === "boolean") return '<select class="field"' + at + ">" + option("true", "Yes", v !== false) + option("false", "No", v === false) + "</select>";
      if (kind === "number") return input("number", v, ' step="any"');
      if (kind === "percent") return '<span class="hstack">' + input("number", shownPercent(v), ' step="any"') + '<span aria-hidden="true">%</span></span>';
      if (kind === "money") {
        return '<span class="hstack">' + input("number", v && v.amount, ' step="any"') + (f.currency ? "<span>" + esc(f.currency) + "</span>"
          : '<input class="field rule-currency" data-rb="' + key + 'currency" aria-label="Currency" maxlength="3" placeholder="EUR" value="' + esc((v && v.currency) || "") + '">') + "</span>";
      }
      // A day, in the server's zone; a saved time of day (an agent can set one) stays as it was written.
      if (kind === "date" || kind === "datetime") return v && v.length > 10 ? input("text", v) : input("date", v);
      return input("text", v, ' autocomplete="off" maxlength="500"');
    }

    function ruleHtml(rule, g, r) {
      var f = fieldOf(ctx.catalog, rule), key = g + "." + r + ".";
      var bad = wrong && wrong.g === g && wrong.r === r;
      return '<div class="rule-row" role="group" aria-label="Rule ' + (r + 1) + '"' + (bad ? ' data-wrong="true"' : "") + ">" + fieldSelect(rule, key) +
        (f ? '<select class="field" data-rb="' + key + 'op" aria-label="Check">' + f.ops.map(function (op) { return option(op, opWord(f, op), op === rule.op); }).join("") + "</select>" : "") +
        '<div class="rule-value">' + valueHtml(rule, f, key) + "</div>" +
        '<button type="button" class="btn quiet" data-rb-remove="' + key + '" aria-label="Remove rule ' + (r + 1) + '">Remove</button>' +
        (bad ? '<p class="due-over rule-wrong">' + esc(wrong.text) + "</p>" : "") + "</div>";
    }

    function matchSelect(key, value, label, words) {
      return '<select class="field" data-rb="' + key + '" aria-label="' + label + '">' + option("all", words[0], value !== "any") + option("any", words[1], value === "any") + "</select>";
    }

    function draw(focus) {
      var held = document.activeElement, at = focus || (held && host.contains(held) && held.getAttribute("data-rb"));
      var html = state.groups.map(function (g, i) {
        var join = "";
        if (i === 1) join = '<div class="rule-join">' + matchSelect("match", state.match, "How the groups join", ["and", "or"]) + "</div>";
        else if (i > 1) join = '<div class="rule-join meta">' + (state.match === "any" ? "or" : "and") + "</div>";
        return join + '<div class="rule-group" role="group" aria-label="Group ' + (i + 1) + '">' +
          (g.rules.length > 1 ? matchSelect(i + ".match", g.match, "How the rules of group " + (i + 1) + " join", ["All of these", "Any of these"]) : "") +
          g.rules.map(function (r, n) { return ruleHtml(r, i, n); }).join("") +
          '<button type="button" class="btn quiet" data-rb-add="' + i + '">Add rule</button></div>';
      }).join("");
      if (!state.groups.length) html += '<p class="meta">Every one of these events counts.</p>';
      html += '<button type="button" class="btn" data-rb-group>' + (state.groups.length ? "Add group" : "Add a rule") + "</button>";
      if (hasRecords() && ctx.catalog.record_types.length > 1) {
        html = '<label class="s-fae00db"><span>Offer the fields of</span><select class="field" data-rb="type">' + option("", "Pick a record type…", !extra) +
          ctx.catalog.record_types.map(function (t) { return option(t.id, typeName(ctx.catalog, t), t.id === extra); }).join("") + "</select></label>" + html;
      }
      host.innerHTML = html;
      var next = at && host.querySelector('[data-rb="' + at + '"]');
      if (next) next.focus();
      loadRefs();
    }

    function setField(rule, path, type) {
      rule.field = path;
      if (type) rule.record_type = type; else delete rule.record_type;
      var f = fieldOf(ctx.catalog, rule);
      if (f.ops.indexOf(rule.op) < 0) rule.op = f.ops[0];
      startValue(rule, f);
    }
    function startValue(rule, f) {
      delete rule.value;
      if (VALUELESS.indexOf(rule.op) < 0 && MANY.indexOf(rule.op) < 0 && valueKind(f) === "boolean") rule.value = true;
    }
    function newRule() {
      var rule = { field: "", op: "" }, types = shownTypes();
      if (!hasItems() && types.length && types[0].fields.length) setField(rule, OWN + types[0].fields[0].name, types[0].id);
      else setField(rule, hasItems() ? "item.project" : "record.type", "");
      return rule;
    }

    function readTyped(rule, f, raw) {
      var kind = valueKind(f), number = raw === "" || isNaN(Number(raw)) ? undefined : Number(raw);
      if (kind === "boolean") return raw === "true";
      if (kind === "number") return number;
      if (kind === "percent") return number === undefined ? undefined : Number((number / 100).toFixed(10));
      if (kind === "money") return raw === "" ? undefined : { amount: raw, currency: f.currency || (rule.value && rule.value.currency) || "" };
      return raw === "" ? undefined : raw;
    }

    function changed(el) {
      var key = el.getAttribute("data-rb"), parts = key.split(".");
      wrong = null;
      if (key === "match") { state.match = el.value; draw(); return; }
      if (key === "type") { extra = el.value; draw(); return; }
      if (parts[1] === "match") { state.groups[parts[0]].match = el.value; return; }
      var rule = state.groups[parts[0]].rules[parts[1]], f = fieldOf(ctx.catalog, rule);
      if (parts[2] === "field") { var to = el.value.split("|"); setField(rule, to[0], to[1]); draw(); return; }
      if (parts[2] === "op") {
        var was = rule.value, wasMany = MANY.indexOf(rule.op) >= 0;
        rule.op = el.value;
        startValue(rule, f);
        if (was !== undefined && VALUELESS.indexOf(rule.op) < 0) {
          var many = MANY.indexOf(rule.op) >= 0;
          rule.value = many === wasMany ? was : many ? [was] : was[0];
        }
        draw(); return;
      }
      if (parts[2] === "add") { if (el.value) rule.value = (rule.value || []).concat([el.value]); draw(); return; }
      if (parts[2] === "find") {
        var held = ctx.refs[refKey(f)];
        if (held.q === el.value) return;
        held.q = el.value;
        clearTimeout(held.wait);
        held.wait = setTimeout(function () { findRefs(f); }, 200);
        return;
      }
      if (parts[2] === "currency") { rule.value = { amount: (rule.value && rule.value.amount) || "", currency: el.value.trim().toUpperCase() }; return; }
      rule.value = readTyped(rule, f, el.value.trim());
    }

    /* A typed value becomes a pill in place, without a redraw: the click that left the box still lands. */
    function addTyped(el) {
      var raw = el.value.trim(), key = el.getAttribute("data-rb"), parts = key.split(".");
      if (!raw) return;
      var rule = state.groups[parts[0]].rules[parts[1]], f = fieldOf(ctx.catalog, rule), value = valueKind(f) === "number" ? Number(raw) : raw;
      el.value = "";
      rule.value = rule.value || [];
      if (rule.value.indexOf(value) >= 0) return;
      rule.value.push(value);
      el.insertAdjacentHTML("beforebegin", pillHtml(valueWord(ctx, f, value), parts[0] + "." + parts[1] + "." + (rule.value.length - 1)));
    }
    function isTyped(el) { return el.matches("input[data-rb$='.typed']"); }
    host.addEventListener("change", function (e) {
      if (isTyped(e.target)) addTyped(e.target); else if (e.target.matches("[data-rb]")) changed(e.target);
    });
    host.addEventListener("keydown", function (e) {
      if (e.key !== "Enter" || !isTyped(e.target) || !e.target.value.trim()) return;
      e.preventDefault(); // adds the value, never saves the form
      addTyped(e.target);
    });
    // Typing is read as it goes, so Preview (or Enter) never sees an older value.
    host.addEventListener("input", function (e) { if (e.target.matches("input[data-rb]") && !isTyped(e.target)) changed(e.target); });
    host.addEventListener("click", function (e) {
      var b = e.target.closest("button");
      if (!b) return;
      var add = b.getAttribute("data-rb-add"), gone = b.getAttribute("data-rb-remove"), drop = b.getAttribute("data-rb-drop"), parts;
      wrong = null;
      if (b.matches("[data-rb-group]")) {
        state.groups.push({ match: "all", rules: [newRule()] });
        draw((state.groups.length - 1) + ".0.field");
      } else if (add !== null) {
        var rules = state.groups[add].rules;
        rules.push(newRule());
        draw(add + "." + (rules.length - 1) + ".field");
      } else if (gone !== null) {
        parts = gone.split(".");
        state.groups[parts[0]].rules.splice(parts[1], 1);
        if (!state.groups[parts[0]].rules.length) state.groups.splice(parts[0], 1);
        draw();
        // The keyboard stays in the builder: the button that adds one back.
        (host.querySelector('[data-rb-add="' + parts[0] + '"]') || host.querySelector("[data-rb-group]")).focus();
      } else if (drop !== null) {
        parts = drop.split(".");
        state.groups[parts[0]].rules[parts[1]].value.splice(parts[2], 1);
        var back = parts[0] + "." + parts[1] + ".";
        draw(host.querySelector('[data-rb="' + back + 'add"]') ? back + "add" : back + "typed");
      }
    });
    draw();

    function point(g, r, text) {
      wrong = { g: g, r: r, text: text };
      draw();
      var row = host.querySelector("[data-wrong]"), control = row && (row.querySelector(".rule-value .field") || row.querySelector(".field"));
      if (control) control.focus();
    }
    /* The first rule that still needs its value, as [group, rule], or null. */
    function unfinished() {
      for (var g = 0; g < state.groups.length; g++) {
        for (var r = 0; r < state.groups[g].rules.length; r++) {
          var rule = state.groups[g].rules[r], v = rule.value;
          var missing = v === undefined || v === null || v.length === 0 || (typeof v === "object" && !Array.isArray(v) && (!v.amount || !v.currency));
          if (VALUELESS.indexOf(rule.op) < 0 && missing) return [g, r];
        }
      }
      return null;
    }
    return {
      /* The groups as the server takes them, {} for none. */
      value: function () { return state.groups.length ? JSON.parse(JSON.stringify(state)) : {}; },
      setEvents: function (names) { events = names; draw(); },
      types: shownTypes,
      /* False, with the rule marked, when one still needs its value. */
      complete: function () {
        var at = unfinished();
        if (at) point(at[0], at[1], "Give this rule a value.");
        return !at;
      },
      /* The same question without marking anything, for a page that asks while you are still choosing. */
      finished: function () { return !unfinished(); },
      /* The server's refusal shown on the rule it names; false when it names none. */
      fail: function (message) {
        var at = /^conditions\.groups\[(\d+)\]\.rules\[(\d+)\]\S*: ([\s\S]*)$/.exec(message || "");
        // The rule may have been removed while the server answered.
        if (!at || !state.groups[at[1]] || !state.groups[at[1]].rules[at[2]]) return false;
        point(+at[1], +at[2], at[3].charAt(0).toUpperCase() + at[3].slice(1) + ".");
        return true;
      }
    };
  }

  NM.ruleBuilder = { mount: mount, summary: summary, eventBoxes: eventBoxes, pickedEvents: pickedEvents };
})();
