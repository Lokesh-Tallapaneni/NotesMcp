/* Shared table controls: a table's sort, filters, columns and search in the URL, and the filter
   popover. Loaded after pickers.js (it uses NM.popover) by the pages that show a table. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});

  /* A table's sort, filters, columns, search and layout as a query string, so reload, back and a shared
     link show the same table: ?sort=amount:desc&f=stage:eq:Won&cols=name,amount&q=acme&layout=board&by=stage. ``read`` keeps only
     the parts that name one of ``fields`` and counts the rest in ``dropped``. */
  NM.FILTER_OPS = ["eq", "ne", "lt", "lte", "gt", "gte", "contains"];
  NM.tableState = {
    read: function (search, fields) {
      var params = new URLSearchParams(search || ""), known = function (name) { return fields.indexOf(name) >= 0; };
      var state = { sort: null, filters: [], cols: null, q: params.get("q") || "", dropped: 0, layout: params.get("layout") === "board" ? "board" : "table", by: null };
      if (params.get("by")) { if (known(params.get("by"))) state.by = params.get("by"); else state.dropped++; }
      var sort = (params.get("sort") || "").split(":");
      if (sort[0]) {
        if (known(sort[0])) state.sort = { field: sort[0], dir: sort[1] === "desc" ? "desc" : "asc" };
        else state.dropped++;
      }
      params.getAll("f").forEach(function (raw) {
        var first = raw.indexOf(":"), second = raw.indexOf(":", first + 1);
        if (first < 0 || second < 0) { state.dropped++; return; }
        var filter = { field: raw.slice(0, first), op: raw.slice(first + 1, second), value: raw.slice(second + 1) };
        if (known(filter.field) && NM.FILTER_OPS.indexOf(filter.op) >= 0) state.filters.push(filter);
        else state.dropped++;
      });
      if (params.get("cols")) {
        var cols = params.get("cols").split(",").filter(Boolean);
        state.cols = cols.filter(known);
        if (state.cols.length < cols.length) state.dropped++;
        if (!state.cols.length) state.cols = null;
      }
      return state;
    },
    write: function (state) {
      var params = new URLSearchParams();
      if (state.sort) params.set("sort", state.sort.field + ":" + state.sort.dir);
      (state.filters || []).forEach(function (f) { params.append("f", f.field + ":" + f.op + ":" + f.value); });
      if (state.cols && state.cols.length) params.set("cols", state.cols.join(","));
      if (state.q) params.set("q", state.q);
      if (state.layout === "board") params.set("layout", "board");
      if (state.by) params.set("by", state.by);
      var text = params.toString();
      return text ? "?" + text : "";
    },
    /* A saved view stores the same choices: {sort: "field:dir", filters, cols, q, layout, group}, empty parts left out. */
    toView: function (state) {
      var view = {};
      if (state.sort) view.sort = state.sort.field + ":" + state.sort.dir;
      if (state.filters && state.filters.length) view.filters = state.filters.map(function (f) { return { field: f.field, op: f.op, value: f.value }; });
      if (state.cols && state.cols.length) view.cols = state.cols.slice();
      if (state.q) view.q = state.q;
      if (state.layout === "board") view.layout = "board";
      if (state.by) view.group = state.by;
      return view;
    },
    /* A view as table state; ``dropped`` is how many of its choices the type no longer has. */
    fromView: function (view, dropped) {
      var sort = view.sort ? view.sort.split(":") : null;
      return {
        sort: sort ? { field: sort.slice(0, -1).join(":"), dir: sort[sort.length - 1] } : null,
        filters: (view.filters || []).slice(), cols: view.cols ? view.cols.slice() : null, q: view.q || "", dropped: dropped || 0,
        layout: view.layout === "board" ? "board" : "table", by: view.group || null
      };
    }
  };

  /* --- filter editor: one row per filter, field · condition · value -------------------------- */
  NM.OP_WORDS = { eq: "is", ne: "is not", lt: "is below", lte: "is at most", gt: "is above", gte: "is at least", contains: "contains" };
  /* "Stage is Won": a filter as one short sentence, with the value as the caller shows it. */
  NM.filterSentence = function (label, op, valueText) { return label + " " + (NM.OP_WORDS[op] || op) + " " + valueText; };
  /* Edit filters in a popover under ``anchor``. opts: {fields: [{name, label, ops}], filters: [{field, op, value}],
     valueHtml(name, value): the value input of a row, readValue(name, row): its value ("" when empty)}.
     Resolves with the filters on Apply (rows without a value left out), or null when dismissed. */
  NM.editFilters = function (anchor, opts) {
    return new Promise(function (resolve) {
      var old = document.getElementById("filter-menu");
      if (old) old.remove();
      var rows = opts.filters.length ? opts.filters.slice() : [blank(opts.fields[0])];
      var box = document.createElement("div");
      box.id = "filter-menu"; box.className = "menu filter-menu"; box.setAttribute("role", "dialog"); box.setAttribute("aria-label", "Filters");
      function blank(field) { return { field: field.name, op: field.ops[0], value: "" }; }
      function fieldNamed(name) { return opts.fields.filter(function (f) { return f.name === name; })[0] || opts.fields[0]; }
      function option(value, label, on) { return '<option value="' + NM.esc(value) + '"' + (on ? " selected" : "") + ">" + NM.esc(label) + "</option>"; }
      function rowHtml(row, i) {
        var field = fieldNamed(row.field);
        return '<div class="filter-line" data-row="' + i + '">' +
          '<select class="field" data-part="field" aria-label="Field">' + opts.fields.map(function (f) { return option(f.name, f.label, f.name === field.name); }).join("") + "</select>" +
          '<select class="field" data-part="op" aria-label="Condition">' + field.ops.map(function (o) { return option(o, NM.OP_WORDS[o] || o, o === row.op); }).join("") + "</select>" +
          '<span class="filter-value">' + opts.valueHtml(field.name, row.value) + "</span>" +
          '<button type="button" class="btn quiet" data-remove aria-label="Remove this filter">Remove</button></div>';
      }
      function read() {
        rows = [].map.call(box.querySelectorAll(".filter-line"), function (el) {
          var name = el.querySelector('[data-part="field"]').value;
          return { field: name, op: el.querySelector('[data-part="op"]').value, value: opts.readValue(name, el) };
        });
      }
      function paint() {
        box.innerHTML = '<div class="menu-head">Show records where</div>' + rows.map(rowHtml).join("") +
          '<div class="dialog-actions"><button type="button" class="btn quiet" data-add>Add filter</button><button type="button" class="btn primary" data-apply>Apply</button></div>';
      }
      paint();
      var stop = NM.popover(box, {
        anchor: anchor,
        arrows: false,
        at: function () { var r = anchor.getBoundingClientRect(); return { left: r.left, top: r.bottom + 6 }; },
        onClose: function () { resolve(null); }
      });
      var first = box.querySelector("select");
      if (first) first.focus();
      box.addEventListener("change", function (e) {
        if (e.target.getAttribute("data-part") !== "field") return;
        read();
        var i = +e.target.closest(".filter-line").getAttribute("data-row");
        rows[i] = blank(fieldNamed(e.target.value));
        paint();
        box.querySelectorAll(".filter-line")[i].querySelector('[data-part="op"]').focus();
      });
      box.addEventListener("click", function (e) {
        var t = e.target.closest("button");
        if (!t) return;
        read();
        if (t.hasAttribute("data-add")) { rows.push(blank(opts.fields[0])); paint(); box.querySelectorAll(".filter-line")[rows.length - 1].querySelector("select").focus(); }
        else if (t.hasAttribute("data-remove")) { rows.splice(+t.closest(".filter-line").getAttribute("data-row"), 1); paint(); (box.querySelector("select") || box.querySelector("[data-add]")).focus(); }
        else if (t.hasAttribute("data-apply")) { stop(true); resolve(rows.filter(function (r) { return r.value !== "" && r.value !== undefined && r.value !== null; })); }
      });
      box.addEventListener("keydown", function (e) {
        if (e.key === "Enter" && e.target.tagName === "INPUT") { e.preventDefault(); box.querySelector("[data-apply]").click(); }
      });
    });
  };
})();
