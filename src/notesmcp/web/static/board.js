/* A board: cards in columns, moved by dragging, by Shift+arrow keys, or on a phone by a long press that
   opens "Move to…". The records table (one column per option of an enum field) and Tasks (To do, Doing,
   Done) use it. The page writes the move and names it in a toast; the board moves the card at once and
   puts it back when the write fails. Loaded after ds.js. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});
  var LONG_PRESS_MS = 500, PRESS_SLOP_PX = 8;

  /* opts: {label, idOf(item), hrefOf(item), title(item) -> its plain title, card(item) -> inner html, locked(item) -> why it cannot move
     or null, refuse(item, toKey) -> why it cannot go there or null, move(item, fromKey, toKey) -> Promise
     (rejects to put the card back), more(colKey) when a column has more to load}. paint(columns) draws
     [{key, label, total, items, more, moreLabel}]; the keys are strings. */
  NM.board = function (host, opts) {
    var columns = [], sheet = null;

    function colOf(id) {
      for (var c = 0; c < columns.length; c++) {
        for (var i = 0; i < columns[c].items.length; i++) if (opts.idOf(columns[c].items[i]) === id) return { col: columns[c], index: i };
      }
      return null;
    }
    function cardHtml(item) {
      var id = opts.idOf(item), locked = opts.locked && opts.locked(item);
      return '<li class="board-card' + (locked ? " locked" : "") + '" tabindex="0" data-card="' + NM.esc(id) + '"' + (locked ? ' title="' + NM.esc(locked) + '"' : ' draggable="true"') + ">" + opts.card(item) + "</li>";
    }
    function paint(next) {
      if (next) columns = next;
      host.innerHTML = '<div class="board" role="group" aria-label="' + NM.esc(opts.label) + '">' + columns.map(function (col) {
        var empty = !col.items.length && !col.more;
        return '<section class="board-col' + (empty ? " is-empty" : "") + '" data-col="' + NM.esc(col.key) + '" aria-label="' + NM.esc(col.label) + '"><header class="board-head"><span>' + NM.esc(col.label) + '</span><span class="muted nums">' + col.total + "</span></header>" +
          '<ol class="board-cards">' + col.items.map(cardHtml).join("") + "</ol>" +
          (col.more ? '<button type="button" class="btn quiet board-more" data-board-more="' + NM.esc(col.key) + '">' + NM.esc(col.moreLabel || "Load more") + "</button>" : "") + "</section>";
      }).join("") + "</div>";
    }
    function cardEl(id) { return host.querySelector('[data-card="' + (window.CSS && CSS.escape ? CSS.escape(id) : id) + '"]'); }
    function spring(id) {
      var el = cardEl(id);
      if (!el) return;
      el.classList.remove("spring");
      void el.offsetWidth;
      el.classList.add("spring");
    }
    function shift(item, from, to) {
      from.items.splice(from.items.indexOf(item), 1);
      from.total = Math.max(0, from.total - 1);
      to.items.unshift(item);
      to.total += 1;
    }

    /* Moves the card at once; a failed write puts it back where it was. */
    function moveTo(id, toKey) {
      var at = colOf(id), to = columns.filter(function (c) { return c.key === toKey; })[0];
      if (!at || !to || at.col === to) return;
      var item = at.col.items[at.index], why = (opts.locked && opts.locked(item)) || (opts.refuse && opts.refuse(item, toKey));
      if (why) { spring(id); NM.toast(why); return; }
      var from = at.col, hadFocus = host.contains(document.activeElement);
      shift(item, from, to);
      paint();
      if (hadFocus && cardEl(id)) cardEl(id).focus();
      Promise.resolve(opts.move(item, from.key, toKey)).catch(function () {
        var now = colOf(id);
        if (now) { now.col.items.splice(now.index, 1); now.col.total = Math.max(0, now.col.total - 1); from.items.splice(at.index, 0, item); from.total += 1; paint(); }
        spring(id);
      });
    }

    /* --- drag ---------------------------------------------------------------------------------- */
    var dragging = null;
    function clearOver() { [].forEach.call(host.querySelectorAll(".board-col.over"), function (c) { c.classList.remove("over"); }); }
    host.addEventListener("dragstart", function (e) {
      var card = e.target.closest && e.target.closest(".board-card");
      if (!card) return;
      if (card.classList.contains("locked")) { e.preventDefault(); spring(card.getAttribute("data-card")); NM.toast(card.getAttribute("title")); return; }
      dragging = card.getAttribute("data-card");
      card.classList.add("dragging");
      host.firstChild.classList.add("is-dragging");
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", dragging);
    });
    host.addEventListener("dragend", function () { dragging = null; clearOver(); [].forEach.call(host.querySelectorAll(".dragging, .is-dragging"), function (c) { c.classList.remove("dragging", "is-dragging"); }); });
    host.addEventListener("dragover", function (e) {
      var col = dragging && e.target.closest && e.target.closest(".board-col");
      if (!col) return;
      e.preventDefault();
      if (!col.classList.contains("over")) { clearOver(); col.classList.add("over"); }
    });
    host.addEventListener("drop", function (e) {
      var col = dragging && e.target.closest && e.target.closest(".board-col");
      if (!col) return;
      e.preventDefault();
      var id = dragging;
      dragging = null;
      clearOver();
      moveTo(id, col.getAttribute("data-col"));
    });

    /* --- keys: arrows walk the cards, Shift+←/→ moves the focused one, Enter opens it ----------- */
    host.addEventListener("keydown", function (e) {
      var card = e.target.closest && e.target.closest(".board-card");
      if (!card || e.target !== card || e.metaKey || e.ctrlKey || e.altKey) return;
      var id = card.getAttribute("data-card"), at = colOf(id), c = columns.indexOf(at.col);
      if (e.key === "Enter") { e.preventDefault(); window.location.href = opts.hrefOf(at.col.items[at.index]); return; }
      var step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (step && e.shiftKey) {
        e.preventDefault();
        if (columns[c + step]) moveTo(id, columns[c + step].key);
        return;
      }
      if (e.shiftKey) return;
      var target = null;
      if (e.key === "ArrowUp" || e.key === "ArrowDown") target = at.col.items[at.index + (e.key === "ArrowUp" ? -1 : 1)];
      else if (step) {
        for (var n = c + step; columns[n] && !target; n += step) target = columns[n].items[Math.min(at.index, columns[n].items.length - 1)];
      }
      if (!target && !step && e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
      e.preventDefault();
      if (target) cardEl(opts.idOf(target)).focus();
    });

    /* --- phone: a long press opens "Move to…" ---------------------------------------------------- */
    var press = null;
    function cancelPress() { if (press) { clearTimeout(press.timer); press = null; } }
    host.addEventListener("pointerdown", function (e) {
      var card = e.pointerType === "touch" && e.target.closest && e.target.closest(".board-card");
      if (!card) return;
      press = { x: e.clientX, y: e.clientY, timer: setTimeout(function () { press = null; card.setAttribute("data-pressed", "1"); openSheet(card.getAttribute("data-card")); }, LONG_PRESS_MS) };
    });
    host.addEventListener("pointermove", function (e) { if (press && Math.abs(e.clientX - press.x) + Math.abs(e.clientY - press.y) > PRESS_SLOP_PX) cancelPress(); });
    ["pointerup", "pointercancel"].forEach(function (name) { host.addEventListener(name, cancelPress); });
    // The tap that ends a long press does not also open the card.
    host.addEventListener("click", function (e) {
      var card = e.target.closest && e.target.closest('.board-card[data-pressed]');
      if (card) { e.preventDefault(); card.removeAttribute("data-pressed"); }
    }, true);
    host.addEventListener("contextmenu", function (e) { if (e.target.closest && e.target.closest(".board-card")) e.preventDefault(); });

    function openSheet(id) {
      var at = colOf(id);
      if (!at) return;
      var item = at.col.items[at.index], locked = opts.locked && opts.locked(item);
      if (!sheet) {
        sheet = document.createElement("dialog");
        sheet.className = "panel dialog-box board-sheet";
        sheet.style.setProperty("--dialog-w", "360px");
        sheet.setAttribute("aria-labelledby", "board-sheet-title");
        document.body.appendChild(sheet);
        sheet.addEventListener("click", function (e) {
          var to = e.target.closest("[data-move-to]");
          if (e.target === sheet || e.target.closest("[data-move-cancel]")) { sheet.close(); return; }
          if (!to || to.disabled) return;
          sheet.close();
          moveTo(sheet.getAttribute("data-for"), to.getAttribute("data-move-to"));
        });
      }
      sheet.setAttribute("data-for", id);
      sheet.innerHTML = '<h2 class="h2" id="board-sheet-title">Move to…</h2><p class="meta u-mb-8">' + NM.title(String(opts.title ? opts.title(item) : "")) + "</p>" +
        (locked ? '<p class="meta">' + NM.esc(locked) + "</p>" : '<div class="board-sheet-list">' + columns.map(function (col) {
          var here = col === at.col, why = !here && opts.refuse && opts.refuse(item, col.key);
          return '<button type="button" class="btn board-sheet-opt" data-move-to="' + NM.esc(col.key) + '"' + (here || why ? " disabled" : "") + ">" + NM.esc(col.label) + (here ? " · here now" : "") + (why ? '<span class="meta">' + NM.esc(why) + "</span>" : "") + "</button>";
        }).join("") + "</div>") +
        '<div class="dialog-actions"><button type="button" class="btn" data-move-cancel>Cancel</button></div>';
      sheet.showModal();
    }

    host.addEventListener("click", function (e) {
      var more = e.target.closest && e.target.closest("[data-board-more]");
      if (more && opts.more) opts.more(more.getAttribute("data-board-more"));
    });

    return {
      paint: paint,
      moveTo: moveTo,
      columns: function () { return columns; }
    };
  };
})();
