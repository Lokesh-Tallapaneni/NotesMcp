/* The created-versus-done chart shared by Today and Insights. Loaded after ds.js. */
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
        return count && w >= 12 ? '<text x="' + cx + '" y="' + (top - 4) + '" font-size="12" fill="var(--ink-2)" text-anchor="middle">' + count + "</text>" : "";
      }
      return {
        H: H, base: H - 24, span: H - 40, aria: "day",
        axis: '<line x1="' + pad + '" x2="' + W + '" y1="' + (H - 24) + '" y2="' + (H - 24) + '" stroke="var(--line)"/>',
        head: function (max) { return '<text x="0" y="14" font-size="12" fill="var(--ink-3)">' + max + "</text>"; },
        place: function (idx) { var x = pad + idx * bw; return { x1: x + 3, x2: x + bw / 2, w: w, mid: x + bw / 2 }; },
        title: function (b, what) { return b.key + " " + what + " " + (what === "created" ? b.c : b.d); },
        labels: function (b, idx, g, top1, top2) {
          return value(g.x1 + w / 2, top1, b.c) + value(g.x2 + w / 2, top2, b.d) +
            (idx % step === 0 ? '<text x="' + g.mid + '" y="' + (H - 8) + '" font-size="12" fill="var(--ink-3)" text-anchor="middle">' + Number(b.key.slice(8)) + "</text>" : "");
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
          return (b.c ? '<text x="' + (g.mid - w / 2 - 1) + '" y="' + (top1 - 6) + '" font-size="12" fill="var(--ink-2)" text-anchor="middle">' + b.c + "</text>" : "") +
            (b.d ? '<text x="' + (g.mid + w / 2 + 1) + '" y="' + (top2 - 6) + '" font-size="12" fill="var(--ink-2)" text-anchor="middle">' + b.d + "</text>" : "") +
            '<text x="' + g.mid + '" y="' + (this.H - 10) + '" font-size="12" fill="var(--ink-3)" text-anchor="middle">' + NM.esc(b.label) + "</text>";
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
      return flowRect(g.x1, L.base - c, g.w, c, "var(--line-strong)", L.title(b, "created")) +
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
})();
