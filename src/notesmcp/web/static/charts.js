/* Charts: the created-versus-done chart shared by Today and Insights, sizing to the page, the
   first-paint motion, and the column names a stacked table shows on a phone. Loaded after ds.js. */
(function () {
  "use strict";
  var NM = (window.NM = window.NM || {});

  /* --- created versus done: one pair of bars per bucket (a day on Today, a week on Insights) ----------- */
  function flowRect(x, y, w, h, fill, title) {
    return '<rect x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" rx="2" fill="' + fill + '"><title>' + title + "</title></rect>";
  }
  /* A layout says where each pair sits and how it is labelled; the pairs and the svg are drawn once below. */
  var FLOW_LAYOUTS = {
    day: function (n, W) {
      var H = 170, pad = 28, bw = (W - pad) / n, step = Math.max(1, Math.ceil(30 / bw)), w = bw / 2 - 4;
      function value(cx, top, count) {
        return count && w >= 12 ? '<text x="' + cx + '" y="' + (top - 4) + '" fill="var(--ink-2)" text-anchor="middle">' + count + "</text>" : "";
      }
      return {
        H: H, base: H - 24, span: H - 40, aria: "day",
        axis: '<line x1="' + pad + '" x2="' + W + '" y1="' + (H - 24) + '" y2="' + (H - 24) + '" stroke="var(--line)"/>',
        head: function (max) { return '<text x="0" y="14" fill="var(--ink-3)">' + max + "</text>"; },
        place: function (idx) { var x = pad + idx * bw; return { x1: x + 3, x2: x + bw / 2, w: w, mid: x + bw / 2 }; },
        title: function (b, what) { return b.key + " " + what + " " + (what === "created" ? b.c : b.d); },
        labels: function (b, idx, g, top1, top2) {
          return value(g.x1 + w / 2, top1, b.c) + value(g.x2 + w / 2, top2, b.d) +
            (idx % step === 0 ? '<text x="' + g.mid + '" y="' + (H - 8) + '" fill="var(--ink-3)" text-anchor="middle">' + Number(b.key.slice(8)) + "</text>" : "");
        }
      };
    },
    week: function (n, W) {
      var H = 220, base = H - 34, slot = W / n, w = Math.min(26, slot / 3);
      return {
        H: H, base: base, span: base - 26, aria: "week",
        axis: '<line x1="0" x2="' + W + '" y1="' + base + '" y2="' + base + '" stroke="var(--line)"/>',
        head: function () { return ""; },
        place: function (idx) { var cx = slot * idx + slot / 2; return { x1: cx - w - 1, x2: cx + 1, w: w, mid: cx }; },
        title: function (b, what) { return (what === "created" ? "Created " + b.c : "Done " + b.d); },
        labels: function (b, idx, g, top1, top2) {
          // An empty week draws no figures: a row of zeros reads louder than the bars that matter.
          return (b.c ? '<text x="' + (g.mid - w / 2 - 1) + '" y="' + (top1 - 6) + '" fill="var(--ink-2)" text-anchor="middle">' + b.c + "</text>" : "") +
            (b.d ? '<text x="' + (g.mid + w / 2 + 1) + '" y="' + (top2 - 6) + '" fill="var(--ink-2)" text-anchor="middle">' + b.d + "</text>" : "") +
            '<text x="' + g.mid + '" y="' + (this.H - 10) + '" fill="var(--ink-3)" text-anchor="middle">' + NM.esc(b.label) + "</text>";
        }
      };
    }
  };
  /* ``buckets``: [{c, d, key, label}] in order; ``kind``: "day" or "week". Returns the svg. */
  NM.flowChart = function (buckets, W, kind) {
    var max = Math.max(1, Math.max.apply(null, buckets.map(function (b) { return Math.max(b.c, b.d); })));
    var L = FLOW_LAYOUTS[kind](buckets.length, W);
    var bars = buckets.map(function (b, idx) {
      var g = L.place(idx), c = b.c / max * L.span, d = b.d / max * L.span;
      return flowRect(g.x1, L.base - c, g.w, c, "var(--ink-3)", L.title(b, "created")) +
        flowRect(g.x2, L.base - d, g.w, d, "var(--accent)", L.title(b, "done")) + L.labels(b, idx, g, L.base - c, L.base - d);
    }).join("");
    return '<svg class="chart" viewBox="0 0 ' + W + " " + L.H + '" role="img" aria-label="Created versus done per ' + L.aria + '">' + L.axis + L.head(max) + bars + "</svg>";
  };
  NM.flowChartDays = function (created, done, W) {
    return NM.flowChart(NM.recentDays(14).map(function (k) { return { c: created[k] || 0, d: done[k] || 0, key: k }; }), W, "day");
  };
  NM.flowChartWeeks = function (created, done, days, W) {
    var weeks = Math.max(1, Math.ceil(days / 7)), buckets = [];
    for (var w = weeks - 1; w >= 0; w--) {
      var b = { c: 0, d: 0, label: "" };
      for (var k = 6; k >= 0; k--) {
        var key = NM.addDays(NM.todayKey(), -(w * 7 + k));
        b.c += created[key] || 0; b.d += done[key] || 0;
        if (k === 6) b.label = new Date(key + "T12:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
      }
      buckets.push(b);
    }
    return NM.flowChart(buckets, W, "week");
  };

  /* --- a count per day as columns on one baseline (an automation's runs, or its last 7 days) -------------
     ``rows``: [{label, tip, n, skipped}]; ``o``: height, label, axis (a scale with grid lines), values (each
     count above its column), every (label each nth column, counted back from the last). Every column has a
     hover and focus target that shows its ``tip``. */
  NM.columnChart = function (rows, W, o) {
    var H = o.height, L = o.axis ? 24 : 0, B = 20, T = 16, plot = H - B - T, slot = (W - L) / rows.length, w = Math.min(20, slot * 0.6);
    var top = Math.max.apply(null, rows.map(function (r) { return r.n + (r.skipped || 0); }));
    var max = o.axis ? Math.max(2, Math.ceil(top / 2) * 2) : Math.max(1, top);
    var y = function (n) { return T + plot - plot * n / max; }, out = "";
    (o.axis ? [0, max / 2, max] : [0]).forEach(function (n) {
      out += '<line class="grid-line" x1="' + L + '" x2="' + W + '" y1="' + y(n) + '" y2="' + y(n) + '"/>' + (o.axis ? '<text x="0" y="' + (y(n) + 4) + '">' + n + "</text>" : "");
    });
    // The top of a stack is rounded; a part that sits on another starts 2 px above it.
    function column(cls, x, from, to, round) {
      var h = Math.max(1, y(from) - y(to) - (from ? 2 : 0)), r = round ? Math.min(4, h) : 0;
      return '<path class="' + cls + '" d="M' + x + " " + (y(to) + h) + "V" + (y(to) + r) + "q0 " + -r + " " + r + " " + -r + "h" + (w - 2 * r) + "q" + r + " 0 " + r + " " + r + "V" + (y(to) + h) + 'z"/>';
    }
    rows.forEach(function (row, i) {
      var x = L + slot * i + (slot - w) / 2, mid = x + w / 2, skipped = row.skipped || 0;
      if (row.n) out += column("col-n", x, 0, row.n, !skipped);
      if (skipped) out += column("col-skipped", x, row.n, row.n + skipped, true);
      if (o.values && row.n) out += '<text text-anchor="middle" x="' + mid + '" y="' + (y(row.n) - 4) + '">' + row.n + "</text>";
      if ((rows.length - 1 - i) % (o.every || 1) === 0) {
        // On a narrow chart the last day's label ends with its column instead of running past the edge.
        var edge = i === rows.length - 1 && slot < 44;
        out += '<text text-anchor="' + (edge ? "end" : "middle") + '" x="' + (edge ? L + slot * rows.length : mid) + '" y="' + (H - 4) + '">' + NM.esc(row.label) + "</text>";
      }
      out += '<rect class="col-hit" tabindex="0" role="img" aria-label="' + NM.esc(row.tip) + '" x="' + (L + slot * i) + '" y="' + T + '" width="' + slot + '" height="' + plot + '" rx="4"/>';
    });
    return '<svg class="chart" viewBox="0 0 ' + W + " " + H + '" role="group" aria-label="' + NM.esc(o.label) + '">' + out + '</svg><div class="col-tip" hidden></div>';
  };
  function columnTip(e) {
    var hit = e.target.closest && e.target.closest(".col-hit");
    document.querySelectorAll(".col-tip:not([hidden])").forEach(function (t) { t.hidden = true; });
    if (!hit) return;
    var host = hit.closest(".col-chart"), tip = host.querySelector(".col-tip"), a = hit.getBoundingClientRect(), b = host.getBoundingClientRect();
    tip.textContent = hit.getAttribute("aria-label");
    tip.hidden = false;
    var half = tip.offsetWidth / 2;
    tip.style.left = Math.max(half, Math.min(b.width - half, a.left + a.width / 2 - b.left)) + "px";
  }
  document.addEventListener("pointerover", columnTip);
  document.addEventListener("focusin", columnTip);

  /* --- a chart drawn at the width it is shown, redrawn on resize ----------------------------------- */
  var fitted = [];
  NM.fitChart = function (host, draw) {
    host.__draw = draw;
    if (fitted.indexOf(host) === -1) fitted.push(host);
    paintChart(host);
  };
  function paintChart(host) {
    var probe = 600;
    host.innerHTML = host.__draw(probe);
    var svg = host.querySelector("svg");
    var width = svg ? Math.round(svg.getBoundingClientRect().width) : 0;
    if (width > 0 && Math.abs(width - probe) > 2) host.innerHTML = host.__draw(Math.max(240, width));
  }
  var chartTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(chartTimer);
    chartTimer = setTimeout(function () {
      fitted = fitted.filter(function (h) { return document.contains(h); });
      fitted.forEach(paintChart);
    }, 120);
  });

  /* --- first-paint motion (claudedocs/motion-audit.md): each plays once, never on a redraw ------------ */
  var calm = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };
  /* Bars in ``host`` grow from their baseline, a step apart; the class goes after, so a resize redraws at once. */
  /* A value's column name inside its cell, shown only where a stack-grid table drops its header. */
  NM.cellLabel = function (name) { return '<span class="cell-label">' + NM.esc(name) + "</span> "; };

  NM.growIn = function (host) {
    if (!host || calm.matches) return;
    host.querySelectorAll("svg.chart rect, .bar-fill").forEach(function (bar, i) { bar.style.setProperty("--i", String(Math.min(i, 24))); });
    host.classList.add("grow");
    setTimeout(function () { host.classList.remove("grow"); }, 1000);
  };
  /* A figure counts up to ``n``; its box is held at the final width so the line beside it never moves. */
  NM.countUp = function (el, n) {
    if (!el) return;
    el.textContent = String(n);
    if (calm.matches || !(n > 1)) return;
    el.style.display = "inline-block";
    el.style.minWidth = String(n).length + "ch";
    var start = performance.now(), span = 400;
    (function step(now) {
      var t = Math.min(1, (now - start) / span);
      el.textContent = String(Math.round(n * (1 - Math.pow(1 - t, 3))));
      if (t < 1) requestAnimationFrame(step);
    })(start);
  };
  /* A list that replaces its loading skeleton fades in over one pass instead of cutting. Only the box around a
     skeleton is watched, and only until the skeleton is gone; a script that draws a skeleton passes it here. */
  NM.watchSkeleton = function (skeleton) {
    var box = skeleton && (skeleton.parentElement && skeleton.parentElement.closest("[id]") || skeleton.parentElement);
    if (!box || box.nmSkeletonWatch || !window.MutationObserver) return;
    var watch = box.nmSkeletonWatch = new MutationObserver(function (records) {
      records.forEach(function (r) {
        var host = r.target;
        if (!(host instanceof Element) || host.querySelector(".skeleton")) return;
        var hadSkeleton = Array.prototype.some.call(r.removedNodes, function (n) {
          return n.nodeType === 1 && (n.classList.contains("skeleton") || n.querySelector(".skeleton"));
        });
        if (hadSkeleton) NM.fillIn(host);
      });
      if (!box.querySelector(".skeleton")) { watch.disconnect(); box.nmSkeletonWatch = null; }
    });
    watch.observe(box, { childList: true, subtree: true });
  };
  Array.prototype.forEach.call(document.querySelectorAll(".skeleton"), NM.watchSkeleton);
  /* The tick of a checkbox you just checked pops in; ticks drawn with the page do not. */
  document.addEventListener("change", function (e) {
    var box = e.target;
    if (!(box instanceof HTMLInputElement) || box.type !== "checkbox" || !box.checked) return;
    box.classList.add("ticked");
    setTimeout(function () { box.classList.remove("ticked"); }, 400);
  });
})();
