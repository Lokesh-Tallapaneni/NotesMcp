/* A record type as a board: one column per option of an enum field, plus "No value" (always when the
   field may be empty, else only while a record has none) and "Other values" (a value outside the
   options, kept in report mode), so the board holds every record the table does. The first page of
   every column comes in one read (records.board); a column's next page is records.find with the
   table's filters, search and sort plus the column's own, the filters the server used. A move writes
   the new option with the version the card was read at, so a change made elsewhere is not overwritten.
   Loaded after board.js by the records page. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});
  var PAGE = 25, CARD_FIELDS = 3, OTHER = "\u0000other";

  /* ctx: {project, def, field (the enum's name), query() -> the table's find arguments, titleOf(row),
     cellHtml(value, fieldDef), fieldOf(name), human(name), urlOf(id), say(error), onLoaded(total)}. */
  NM.recordBoard = function (host, ctx) {
    var def = ctx.def, group = ctx.fieldOf(ctx.field), seq = 0;
    var labels = {};
    var shown = (def.shown_fields || def.summary_fields || []).filter(function (n) { return n !== ctx.field; }).slice(0, CARD_FIELDS + 1);
    var board = NM.board(host, {
      label: "Records by " + ctx.human(ctx.field),
      idOf: function (row) { return row.id; },
      hrefOf: function (row) { return ctx.urlOf(row.id); },
      title: function (row) { return ctx.titleOf(row); },
      card: cardHtml,
      move: move,
      refuse: refuse,
      more: function (key) { loadColumn(columnOf(key)); }
    });

    function columnsWanted() {
      var cols = (group.options || []).map(function (o) { labels[o] = o; return { key: o, label: o, items: [], total: 0, cursor: null }; });
      labels[""] = "No value";
      cols.push({ key: "", label: "No value", items: [], total: 0, cursor: null, extra: !!group.required });
      cols.push({ key: OTHER, label: "Other values", items: [], total: 0, cursor: null, extra: true });
      return cols;
    }
    function isEmpty(v) { return v === undefined || v === null || v === ""; }
    function refuse(row, toKey) {
      if (toKey === OTHER) return "Pick one of the options for " + ctx.human(ctx.field) + ".";
      if (toKey === "" && group.required) return ctx.say({ path: ctx.field, rule: "required" });
      return null;
    }
    function columnOfIn(cols, key) { return cols.filter(function (c) { return c.key === key; })[0]; }
    function columnOf(key) { return columnOfIn(board.columns(), key); }
    function cardHtml(row) {
      var title = ctx.titleOf(row);
      var rest = shown.filter(function (n) { return row[n] !== undefined && row[n] !== null && row[n] !== title; }).slice(0, CARD_FIELDS);
      var value = row[ctx.field], stray = !isEmpty(value) && (group.options || []).indexOf(value) < 0;
      return '<a class="title" href="' + NM.esc(ctx.urlOf(row.id)) + '" draggable="false">' + NM.title(String(title)) + "</a>" +
        (stray ? '<span class="due-over">' + NM.esc(ctx.human(ctx.field)) + ": " + NM.esc(String(value)) + "</span>" : "") +
        rest.map(function (n) { var f = ctx.fieldOf(n); return '<span class="meta">' + NM.esc(ctx.human(n)) + ": " + ctx.cellHtml(row[n], f) + "</span>"; }).join("");
    }
    function cardFields() { return shown.concat([ctx.field, "updated_at"]); }
    function query(col, cursor) {
      var base = ctx.query();
      // "Other values" is every value that is none of the options; ne also matches an empty field,
      // so those rows are dropped here and counted in "No value".
      var only = col.key === OTHER
        ? (group.options || []).map(function (o) { return { field: ctx.field, op: "ne", value: o }; })
        : [col.key ? { field: ctx.field, op: "eq", value: col.key } : { field: ctx.field, op: "is_empty" }];
      return Object.assign({}, base, {
        limit: PAGE, cursor: cursor, fit: true,
        fields: cardFields(),
        filters: (base.filters || []).concat(only)
      });
    }
    function loadColumn(col) {
      return NM.withBusy(host.querySelector('[data-board-more="' + col.key + '"]'), NM.server.records.find(query(col, col.cursor)).then(function (r) {
        var rows = col.key === OTHER ? r.items.filter(function (row) { return !isEmpty(row[ctx.field]); }) : r.items;
        col.items = col.items.concat(rows);
        col.cursor = r.next_cursor;
        col.more = !!r.next_cursor;
        board.paint();
      }));
    }
    function fill(cols, answer) {
      answer.columns.forEach(function (c) {
        var col = columnOfIn(cols, c.key === null ? OTHER : c.key);
        col.items = c.items;
        col.total = c.total;
        col.cursor = c.next_cursor;
        col.more = !!c.next_cursor;
      });
    }
    function remember() {
      var cols = board.columns(), ids = [], total = 0;
      cols.forEach(function (c) { c.items.forEach(function (row) { ids.push(row.id); }); total += c.total; });
      NM.listContext.remember(ids, ids.length);
      ctx.onLoaded(total);
    }

    /* Every column again in one read, the board swapped in one pass. */
    function load() {
      var mine = ++seq, cols = columnsWanted();
      var body = Object.assign({}, ctx.query(), { field: ctx.field, fields: cardFields(), per_column: PAGE });
      delete body.limit; delete body.cursor;
      return NM.dimWhile(host, NM.server.records.board(body)).then(function (answer) {
        if (mine !== seq) return;
        fill(cols, answer);
        board.paint(cols.filter(function (c) { return !c.extra || c.total > 0; }));
        remember();
      }, function (err) {
        if (mine !== seq) return;
        throw err;
      });
    }

    function write(row, value, expected) {
      var values = {};
      values[ctx.field] = isEmpty(value) ? null : value;
      return NM.server.records.create({ project_id: ctx.project, type_name: def.name, record_id: row.id, values: values, expected_updated_at: expected });
    }
    function refused(err, row) {
      var errors = (err && err.details && err.details.errors) || [];
      if (err && err.code === "stale_write") return "Changed somewhere else, so it was not moved: " + ctx.titleOf(row) + ". The board shows the latest.";
      return "Could not move " + ctx.titleOf(row) + ": " + (errors.length ? ctx.say(errors[0]) : err.message);
    }
    function move(row, fromKey, toKey) {
      // Marked before the write: the server may announce it before its answer arrives.
      if (ctx.wrote) ctx.wrote(row.id);
      // Undo puts back the value itself: "Other values" is a column, not a value.
      var before = row[ctx.field];
      return write(row, toKey, row.updated_at).then(function (r) {
        NM.noteOwnWrite && NM.noteOwnWrite();
        row.updated_at = r.record.updated_at;
        row[ctx.field] = toKey || undefined;
        NM.toast("Moved to " + labels[toKey] + ": " + ctx.titleOf(row), function () {
          write(row, before, row.updated_at).then(load).catch(function (e) { NM.toast(refused(e, row)); return load(); });
        });
      }).catch(function (err) {
        NM.toast(refused(err, row));
        if (err && err.code === "stale_write") load();
        throw err;
      });
    }

    return { load: load };
  };
})();
