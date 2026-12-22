/* Item attachments: list, upload, delete and a keyboard-driven viewer; every call is an API fetch. */
(function () {
  "use strict";
  var NM = window.NM;
  var $ = function (id) { return document.getElementById(id); };
  var itemId = $("page").getAttribute("data-item");
  var MAX = 5 * 1024 * 1024;
  var list = [], view = null, opener = null, confirming = null, failed = false;
  var TEXT_LIMIT = 512 * 1024;

  function isImage(a) { return a.mime_type.indexOf("image/") === 0; }
  // Pictures whose file could not be loaded (missing or unreadable); they show their kind instead.
  var lost = {};
  function shows(a) { return isImage(a) && !lost[a.id]; }
  function kind(a) { return NM.fileKind(a.file_name, a.mime_type); }

  /* The section shows only with something in it: a file, a source's files, an upload under way or a load error.
     Add property › File, dropping and pasting still add the first one. */
  NM.showAttachments = function () {
    $("attachments").hidden = !list.length && $("remote-att").hidden && $("att-progress").hidden && !failed;
  };
  function render() {
    NM.showAttachments();
    $("att-count").textContent = list.length ? list.length + (list.length === 1 ? " file" : " files") : "";
    var cards = list.map(function (a, i) {
      var thumb = shows(a) ? '<img data-att-img="' + NM.esc(a.id) + '" src="' + NM.href(a.url) + '" alt="" loading="lazy">' : '<span class="att-kind">' + NM.esc(kind(a).split(" ")[0]) + "</span>";
      // Removing deletes the stored file, so it takes a second, named confirmation.
      var del = confirming === a.id
        ? '<button type="button" class="link due-over" data-att-del="' + NM.esc(a.id) + '">Delete for good</button> · <button type="button" class="link" data-att-keep>Keep</button>'
        : '<button type="button" class="link" data-att-ask="' + NM.esc(a.id) + '" aria-label="Remove ' + NM.esc(a.file_name) + '">Remove</button>';
      return '<div class="att" data-key="' + NM.esc(a.id) + '"><button type="button" class="att-open" data-att-open="' + i + '" aria-label="Open ' + NM.esc(a.file_name) + '">' + thumb + '</button><div class="att-name" title="' + NM.esc(a.file_name) + '">' + NM.esc(a.file_name) + '</div><div class="meta">' + NM.bytes(a.size_bytes) + " · " + del + "</div></div>";
    }).join("");
    // Files are matched by id inside the grid, so an added file fades in and a removed one fades out.
    var grid = $("att-list").querySelector(".att-grid");
    if (grid && list.length) NM.reconcile(grid, cards);
    else $("att-list").innerHTML = list.length ? '<div class="att-grid">' + cards + "</div>" : '<p class="muted">No files attached. Drop, paste or add a screenshot, a PDF or any file up to 5 MB.</p>';
  }

  function load() {
    return NM.server.attachments.forItem(itemId).then(function (d) { failed = false; list = d.items; render(); }).catch(function (e) {
      failed = true;
      NM.showAttachments();
      $("att-list").innerHTML = '<p class="due-over" role="alert">Could not load attachments: ' + NM.esc(e.message) + "</p>";
    });
  }

  function toBase64(file) {
    return new Promise(function (resolve, reject) {
      var r = new FileReader();
      r.onload = function () { resolve(String(r.result).split(",")[1] || ""); };
      r.onerror = function () { reject(new Error("Could not read the file")); };
      r.readAsDataURL(file);
    });
  }

  /* One upload at a time, with a progress bar and a Cancel; a failed one offers Retry. */
  function upload(file) {
    if (file.size > MAX) { NM.toast(file.name + " is larger than 5 MB"); return Promise.resolve(); }
    var box = $("att-progress"), bar = $("att-bar"), label = $("att-progress-label");
    return toBase64(file).then(function (b64) {
      var job = NM.server.attachments.upload(itemId, { file_name: file.name, content_base64: b64 }, function (done) {
        var pct = Math.round(done * 100);
        bar.value = pct;
        label.textContent = "Uploading " + file.name + " · " + pct + "%";
      });
      box.hidden = false; bar.value = 0; label.textContent = "Uploading " + file.name + " · 0%";
      NM.showAttachments();
      $("att-cancel").onclick = job.cancel;
      return job.promise.finally(function () { box.hidden = true; NM.showAttachments(); });
    }).then(function () { NM.toast("Attached: " + file.name); return load(); }).catch(function (e) {
      if (e.code === "cancelled") { NM.toast("Upload of " + file.name + " cancelled"); return; }
      NM.reportError(e, function () { upload(file); });
    });
  }

  /* ---------------- viewer ---------------- */
  function open(i) {
    var stale = $("viewer");
    if (stale) { clearTimeout(stale.__leave); stale.remove(); }
    view = { i: i, zoom: 1, anim: "open" };
    opener = document.activeElement;
    var el = document.createElement("div");
    el.id = "viewer"; el.className = "viewer"; el.setAttribute("role", "dialog"); el.setAttribute("aria-modal", "true"); el.setAttribute("aria-label", "Attachment viewer");
    document.body.appendChild(el);
    document.body.style.overflow = "hidden";
    paint();
    $("v-close").focus();
  }
  /* The viewer fades out before it is removed; the timer finishes the job if no animation event comes. */
  function close() {
    var el = $("viewer");
    view = null;
    function done() {
      if (el) { clearTimeout(el.__leave); el.remove(); }
      if (!$("viewer")) document.body.style.overflow = "";
    }
    if (el && !NM.reduceMotion() && !el.classList.contains("closing")) {
      el.classList.add("closing");
      el.__leave = setTimeout(done, 200);
      el.addEventListener("animationend", function (e) { if (e.target === el) done(); });
    } else {
      done();
    }
    if (opener && opener.focus) opener.focus();
  }
  function paint() {
    var a = list[view.i], el = $("viewer");
    var anim = view.anim;
    view.anim = null;
    var textual = !isImage(a) && NM.isTextFile(a.file_name) && a.size_bytes <= TEXT_LIMIT;
    var stage = lost[a.id]
      ? '<div class="v-file"><div class="att-kind">' + NM.esc(kind(a).split(" ")[0]) + "</div><p>This picture could not be loaded; its file is missing on the server.</p></div>"
      : isImage(a)
      ? '<img id="v-img" data-att-img="' + NM.esc(a.id) + '" src="' + NM.href(a.url) + '" alt="' + NM.esc(a.file_name) + '" style="transform:scale(' + view.zoom + ')">'
      : textual ? '<pre class="v-text" id="v-text" tabindex="0" aria-label="Contents of ' + NM.esc(a.file_name) + '">Loading…</pre>'
      : '<div class="v-file"><div class="att-kind">' + NM.esc(kind(a).split(" ")[0]) + "</div><p>" + (a.inline ? "Opens in a new tab." : "No preview for this type. Download it to open it.") + '</p><a class="vbtn" href="' + NM.href(a.url) + '" ' + (a.inline ? 'target="_blank" rel="noopener">Open' : 'download="' + NM.esc(a.file_name) + '">Download') + "</a></div>";
    // A picture shows itself (the grid has loaded it already); any other file shows its name over its type.
    var strip = list.map(function (x, k) {
      var face = shows(x) ? '<img src="' + NM.href(x.url) + '" alt="">' : '<span class="v-thumb-name">' + NM.esc(x.file_name) + '</span><span class="v-thumb-kind">' + NM.esc(kind(x).split(" ")[0]) + "</span>";
      return '<button type="button" class="v-thumb' + (shows(x) ? " pic" : "") + '" data-v-go="' + k + '" aria-current="' + (k === view.i) + '" aria-label="' + NM.esc(x.file_name) + '" title="' + NM.esc(x.file_name) + '">' + face + "</button>";
    }).join("");
    var zoomBtns = shows(a) ? '<button type="button" class="vbtn" data-v-zoom="-1" aria-label="Zoom out">−</button><span class="v-dim" aria-live="polite">' + Math.round(view.zoom * 100) + '%</span><button type="button" class="vbtn" data-v-zoom="1" aria-label="Zoom in">+</button>' : "";
    var nav = list.length > 1 ? '<button type="button" class="v-nav prev" data-v-step="-1" aria-label="Previous file">‹</button><button type="button" class="v-nav next" data-v-step="1" aria-label="Next file">›</button>' : "";
    el.innerHTML = '<header class="v-bar"><div><b>' + NM.esc(a.file_name) + '</b> <span class="v-dim">' + (view.i + 1) + " of " + list.length + '</span></div><div class="v-actions">' + zoomBtns +
      '<a class="vbtn" href="' + NM.href(a.url) + '" download="' + NM.esc(a.file_name) + '">Download</a><button type="button" class="vbtn" data-v-copy>Copy link</button><button type="button" class="vbtn" id="v-close" aria-label="Close viewer">✕</button></div></header>' +
      '<div class="v-body"><div class="v-stage"' + (anim ? ' data-anim="' + anim + '"' : "") + '>' + nav + stage + '</div><aside class="v-side"><dl><dt>Type</dt><dd>' + NM.esc(kind(a)) + "</dd><dt>Size</dt><dd>" + NM.bytes(a.size_bytes) + "</dd><dt>From</dt><dd>" + NM.esc(a.source === "local" ? "Uploaded to NotesMCP" : NM.srcName(a.source)) + "</dd><dt>Added</dt><dd>" + NM.esc(a.added_by === "local" ? "You" : a.added_by) + " · " + NM.esc(NM.day(a.created_at)) + '</dd></dl><p class="v-dim"><kbd>←</kbd> <kbd>→</kbd> previous / next · <kbd>+</kbd> <kbd>-</kbd> zoom · <kbd>Esc</kbd> close</p></aside></div><footer class="v-strip">' + strip + "</footer>";
    var c = $("v-close");
    if (c && document.activeElement === document.body) c.focus();
    if (textual) showText(a);
  }
  /* Text files are shown as text, never as markup, so HTML and SVG appear as their source. */
  function showText(a) {
    NM.api(a.url, { text: true }).then(function (text) {
      var pre = $("v-text");
      if (pre && view && list[view.i] === a) pre.textContent = text;
    }).catch(function (e) {
      var pre = $("v-text");
      if (pre) pre.textContent = e.message;
    });
  }
  function step(n) { view.i = (view.i + n + list.length) % list.length; view.zoom = 1; view.anim = n < 0 ? "prev" : "next"; paint(); }
  function zoom(n) { view.zoom = Math.min(4, Math.max(0.25, view.zoom + n * 0.25)); paint(); }

  document.addEventListener("error", function (e) {
    var id = e.target && e.target.getAttribute && e.target.getAttribute("data-att-img");
    if (!id || lost[id]) return;
    lost[id] = true;
    render();
    if (view) paint();
  }, true);
  document.addEventListener("click", function (e) {
    var t = e.target;
    var o = t.closest("[data-att-open]");
    if (o) { open(parseInt(o.getAttribute("data-att-open"), 10)); return; }
    var ask = t.closest("[data-att-ask]");
    // Focus lands on Keep, so a second Enter never deletes for good.
    if (ask) { confirming = ask.getAttribute("data-att-ask"); render(); var keep = document.querySelector("[data-att-keep]"); if (keep) keep.focus(); return; }
    if (t.closest("[data-att-keep]")) { confirming = null; render(); return; }
    var d = t.closest("[data-att-del]");
    // The second click of a double click on Remove lands here, where Remove was: it is not a confirmation.
    if (d && e.detail > 1) return;
    if (d) {
      var id = d.getAttribute("data-att-del"), gone = list.filter(function (x) { return x.id === id; })[0];
      d.disabled = true;
      NM.server.attachments.remove(id).then(function () { confirming = null; NM.toast("Removed: " + (gone ? gone.file_name : "file")); return load(); }).catch(function (err) { d.disabled = false; NM.toast(err.message); });
      return;
    }
    if (!view) return;
    if (t.closest("#v-close")) { close(); return; }
    var s = t.closest("[data-v-step]");
    if (s) { step(parseInt(s.getAttribute("data-v-step"), 10)); return; }
    var z = t.closest("[data-v-zoom]");
    if (z) { zoom(parseInt(z.getAttribute("data-v-zoom"), 10)); return; }
    var g = t.closest("[data-v-go]");
    if (g) { var to = parseInt(g.getAttribute("data-v-go"), 10); view.anim = to < view.i ? "prev" : "next"; view.i = to; view.zoom = 1; paint(); return; }
    if (t.closest("[data-v-copy]")) {
      var url = location.origin + list[view.i].url;
      NM.copyText(url, "Link copied");
    }
  });

  document.addEventListener("keydown", function (e) {
    if (!view) return;
    if (e.key === "Escape") { close(); e.preventDefault(); }
    else if (e.key === "ArrowRight" && list.length > 1) { step(1); e.preventDefault(); }
    else if (e.key === "ArrowLeft" && list.length > 1) { step(-1); e.preventDefault(); }
    else if ((e.key === "+" || e.key === "=") && shows(list[view.i])) { zoom(1); e.preventDefault(); }
    else if (e.key === "-" && shows(list[view.i])) { zoom(-1); e.preventDefault(); }
    else if (e.key === "Tab") {
      var f = Array.prototype.slice.call($("viewer").querySelectorAll("button, a[href]"));
      if (!f.length) return;
      var first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { last.focus(); e.preventDefault(); }
      else if (!e.shiftKey && document.activeElement === last) { first.focus(); e.preventDefault(); }
    }
  });

  function uploadAll(files) {
    return Array.prototype.slice.call(files).reduce(function (p, f) { return p.then(function () { return upload(f); }); }, Promise.resolve());
  }
  // A real button opens the picker: a label for a hidden input cannot be reached with the keyboard.
  $("att-add").addEventListener("click", function () { $("att-file").click(); });
  $("att-file").addEventListener("change", function () {
    var files = Array.prototype.slice.call(this.files);
    this.value = "";
    uploadAll(files);
  });
  /* Drop files anywhere on the item (the section may still be hidden), or paste them outside a text field. */
  var zone = $("page");
  zone.addEventListener("dragover", function (e) {
    if (e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types, "Files") !== -1) { e.preventDefault(); zone.classList.add("att-drop"); }
  });
  zone.addEventListener("dragleave", function (e) { if (!zone.contains(e.relatedTarget)) zone.classList.remove("att-drop"); });
  zone.addEventListener("drop", function (e) {
    zone.classList.remove("att-drop");
    if (!e.dataTransfer || !e.dataTransfer.files.length) return;
    e.preventDefault();
    uploadAll(e.dataTransfer.files);
  });
  document.addEventListener("paste", function (e) {
    if (NM.isTyping(e) || view || !e.clipboardData || !e.clipboardData.files.length) return;
    e.preventDefault();
    uploadAll(e.clipboardData.files);
  });
  load();
})();
