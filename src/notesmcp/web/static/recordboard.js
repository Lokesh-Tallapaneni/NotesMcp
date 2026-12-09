/* A record type as a board: one column per option of an enum field, plus "No value" when the field may
   be empty. Each column reads its own page with the table's filters, search and sort; a move writes the
   new option with the version the card was read at, so a change made elsewhere is not overwritten.
   Loaded after board.js by the records page. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});
  var PAGE = 25, CARD_FIELDS = 3;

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
      more: function (key) { loadColumn(columnOf(key), true); }
    });

    function columnsWanted() {
      var cols = (group.options || []).map(function (o) { labels[o] = o; return { key: o, label: o, items: [], total: 0, cursor: null }; });
      if (!group.required) { labels[""] = "No value"; cols.push({ key: "", label: "No value", items: [], total: 0, cursor: null }); }
      return cols;
    }
    function columnOf(key) { return board.columns().filter(function (c) { return c.key === key; })[0]; }
    function cardHtml(row) {
      var title = ctx.titleOf(row);
      var rest = shown.filter(function (n) { return row[n] !== undefined && row[n] !== null && row[n] !== title; }).slice(0, CARD_FIELDS);
      return '<a class="title" href="' + NM.esc(ctx.urlOf(row.id)) + '" draggable="false">' + NM.title(String(title)) + "</a>" +
        rest.map(function (n) { var f = ctx.fieldOf(n); return '<span class="meta">' + NM.esc(ctx.human(n)) + ": " + ctx.cellHtml(row[n], f) + "</span>"; }).join("");
    }
    function query(col, cursor) {
      var base = ctx.query();
      var only = col.key ? { field: ctx.field, op: "eq", value: col.key } : { field: ctx.field, op: "is_empty" };
      return Object.assign({}, base, {
        limit: PAGE, cursor: cursor, fit: true,
        fields: shown.concat([ctx.field, "updated_at"]),
        filters: (base.filters || []).concat([only])
      });
    }
    function loadColumn(col, more) {
      return NM.withBusy(host.querySelector('[data-board-more="' + col.key + '"]'), NM.server.records.find(query(col, more ? col.cursor : null)).then(function (r) {
        col.items = more ? col.items.concat(r.items) : r.items;
        col.total = r.total;
        col.cursor = r.next_cursor;
        col.more = !!r.next_cursor;
        if (more) board.paint();
      }));
    }
    function remember() {
      var cols = board.columns(), ids = [], total = 0;
      cols.forEach(function (c) { c.items.forEach(function (row) { ids.push(row.id); }); total += c.total; });
      NM.listContext.remember(ids, ids.length);
      ctx.onLoaded(total);
    }

    /* Every column again, the board swapped in one pass when they have all answered. */
    function load() {
      var mine = ++seq, cols = columnsWanted();
      host.classList.add("is-searching");
      return Promise.all(cols.map(function (c) { return loadColumn(c, false); })).then(function () {
        if (mine !== seq) return;
        host.classList.remove("is-searching");
        board.paint(cols);
        remember();
      }, function (err) {
        if (mine !== seq) return;
        host.classList.remove("is-searching");
        throw err;
      });
    }

    function write(row, value, expected) {
      var values = {};
      values[ctx.field] = value === "" ? null : value;
      return NM.server.records.create({ project_id: ctx.project, type_name: def.name, record_id: row.id, values: values, expected_updated_at: expected });
    }
    function refused(err, row) {
      var errors = (err && err.details && err.details.errors) || [];
      if (err && err.code === "stale_write") return "Changed somewhere else, so it was not moved: " + ctx.titleOf(row) + ". The board shows the latest.";
      return "Could not move " + ctx.titleOf(row) + ": " + (errors.length ? ctx.say(errors[0]) : err.message);
    }
    function move(row, fromKey, toKey) {
      return write(row, toKey, row.updated_at).then(function (r) {
        NM.noteOwnWrite && NM.noteOwnWrite();
        row.updated_at = r.record.updated_at;
        row[ctx.field] = toKey || undefined;
        NM.toast("Moved to " + labels[toKey] + ": " + ctx.titleOf(row), function () {
          write(row, fromKey, row.updated_at).then(load).catch(function (e) { NM.toast(refused(e, row)); return load(); });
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
