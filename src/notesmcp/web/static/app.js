// Top-nav active-state — mark the current app chip.
// Match is prefix-based so /console?scope=inbox → 'console' chip stays active,
// /settings/security → 'settings' chip stays active, etc.
// Item / tag / project deep-links fall back to the 'console' chip since they
// are workspace objects reached from the console.
(function(){
  var path = window.location.pathname || '/';
  var best = null; var bestLen = -1;
  document.querySelectorAll('.tb-apps a[data-app]').forEach(function(a){
    var href = a.getAttribute('href') || '';
    var base = href.split('?')[0].split('#')[0];
    if (path === base || path.indexOf(base + '/') === 0 || (base !== '/' && path.indexOf(base) === 0)){
      if (base.length > bestLen){ best = a; bestLen = base.length; }
    }
  });
  if (!best && (path.indexOf('/item/') === 0 || path.indexOf('/tag/') === 0 || path.indexOf('/project/') === 0)){
    best = document.querySelector('.tb-apps a[data-app="console"]');
  }
  if (best) best.classList.add('active');
})();

// Global sync-status pill — polls /api/v1/sources/backend-status every 30s so the
// header dot always reflects reality without a page reload. Any page can
// mint its own `<button class="sync-pill">` (the console has one in its
// own topbar) and it'll pick up the shared state + click handler.
(function(){
  var pills = document.querySelectorAll('.sync-pill');
  if (!pills.length) return;

  var SHORT = { ok: 'synced', syncing: 'syncing', stale: 'stale', error: 'error', local: 'local' };

  function paintAll(data){
    if (!data) return;
    pills.forEach(function(p){
      p.setAttribute('data-state', data.state || 'local');
      var lbl = p.querySelector('.lbl');
      if (lbl) lbl.textContent = SHORT[data.state] || data.state;
      var tip = data.label || SHORT[data.state];
      if (data.detail && data.detail !== SHORT[data.state]) tip += ' — ' + data.detail;
      p.setAttribute('title', tip);
    });
  }

  async function poll(){
    try {
      var r = await fetch('/api/v1/sources/backend-status', {headers: {Accept: 'application/json'}});
      if (!r.ok) return;
      paintAll(await r.json());
    } catch (e) { /* silent — offline is fine */ }
  }

  pills.forEach(function(pill){
    pill.addEventListener('click', async function(){
      if (pill.getAttribute('data-state') === 'local') { poll(); return; }
      pills.forEach(function(p){
        p.setAttribute('data-state', 'syncing');
        var l = p.querySelector('.lbl'); if (l) l.textContent = 'syncing';
      });
      try {
        await fetch('/api/v1/dashboard/sync', {
          method: 'POST',
          headers: {'X-Requested-With': 'NotesMCP'},
        });
      }
      catch (e) { return; }
      setTimeout(poll, 800);
      setTimeout(poll, 2500);
    });
  });

  poll();
  setInterval(poll, 30000);
})();

// ⌘K / Ctrl+K / "/" — global command palette
// Fetches /api/v1/palette?q=... and shows items + scopes + projects + tags.
(function(){
  var veil = document.getElementById('cmdk');
  var input = document.getElementById('cmdk-input');
  var list = document.getElementById('cmdk-list');
  if (!veil || !input || !list) return;

  var activeIdx = 0;
  var results = [];
  var seq = 0;

  function open(){
    veil.classList.add('open');
    input.value = '';
    activeIdx = 0;
    render([]);
    load('');
    setTimeout(function(){ input.focus(); }, 0);
  }
  function close(){ veil.classList.remove('open'); }

  function render(items){
    results = items;
    if (items.length === 0){
      list.innerHTML = '<li class="cmdk-item" style="color:var(--text-2);cursor:default"><span>Type to search — projects, tags, items, scopes.</span></li>';
      return;
    }
    list.innerHTML = items.map(function(it, i){
      var cls = 'cmdk-item' + (i === activeIdx ? ' active' : '');
      var sub = it.sub ? '<span class="cmdk-sub">' + escapeHtml(it.sub) + '</span>' : '';
      return '<li class="' + cls + '" data-i="' + i + '"><span class="cmdk-kind">' + escapeHtml(it.kind) + '</span><span>' + escapeHtml(it.label) + '</span>' + sub + '</li>';
    }).join('');
    list.querySelectorAll('.cmdk-item').forEach(function(el){
      el.addEventListener('click', function(){
        activeIdx = parseInt(el.dataset.i, 10);
        commit();
      });
      el.addEventListener('mouseenter', function(){
        activeIdx = parseInt(el.dataset.i, 10);
        highlight();
      });
    });
  }
  function highlight(){
    var kids = list.querySelectorAll('.cmdk-item');
    kids.forEach(function(k, i){ k.classList.toggle('active', i === activeIdx); });
    var el = kids[activeIdx];
    if (el) el.scrollIntoView({block:'nearest'});
  }
  function commit(){
    var it = results[activeIdx];
    if (!it || !it.href) return;
    location.href = it.href;
  }

  function escapeHtml(s){
    return String(s).replace(/[&<>"']/g, function(c){
      return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
    });
  }

  async function load(q){
    var mySeq = ++seq;
    try {
      var res = await fetch('/api/v1/palette?q=' + encodeURIComponent(q), {headers:{'Accept':'application/json'}});
      if (!res.ok) return;
      var data = await res.json();
      if (mySeq !== seq) return; // stale — a newer query fired
      activeIdx = 0;
      render(data.items || []);
    } catch (e) { /* silent */ }
  }

  input.addEventListener('input', function(){ load(input.value); });
  input.addEventListener('keydown', function(e){
    if (e.key === 'ArrowDown'){ e.preventDefault(); if (activeIdx < results.length - 1) { activeIdx++; highlight(); } }
    else if (e.key === 'ArrowUp'){ e.preventDefault(); if (activeIdx > 0) { activeIdx--; highlight(); } }
    else if (e.key === 'Enter'){ e.preventDefault(); commit(); }
    else if (e.key === 'Escape'){ e.preventDefault(); close(); }
  });
  veil.addEventListener('click', function(e){ if (e.target === veil) close(); });

  document.addEventListener('keydown', function(e){
    var tag = (e.target && e.target.tagName) || '';
    var typing = tag === 'INPUT' || tag === 'TEXTAREA';
    if ((e.key === 'k' && (e.metaKey || e.ctrlKey)) ||
        (e.key === '/' && !typing && !veil.classList.contains('open'))){
      e.preventDefault();
      if (veil.classList.contains('open')) close(); else open();
    } else if (e.key === 'Escape' && veil.classList.contains('open')){
      e.preventDefault(); close();
    }
  });

  // Wire the persistent header search input into the palette so a keystroke
  // there shows live results (no duplicate render/fetch code) — Enter still
  // submits the form and lands on /console with the query bound as usual.
  var header = document.querySelector('.tb-search input[name="q"]');
  if (header){
    header.addEventListener('focus', function(){
      if (!veil.classList.contains('open')) open();
      // open() sets its own value=''; carry the header's current text over.
      input.value = header.value;
      load(header.value);
    });
    header.addEventListener('input', function(){
      if (!veil.classList.contains('open')) open();
      input.value = header.value;
      load(header.value);
    });
    header.addEventListener('keydown', function(e){
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'Enter'){
        // Hand these off to the palette so ↓↑ navigate results and Enter
        // commits the highlighted item instead of submitting the raw query.
        if (veil.classList.contains('open') && results.length){
          e.preventDefault();
          if (e.key === 'ArrowDown' && activeIdx < results.length - 1) { activeIdx++; highlight(); }
          else if (e.key === 'ArrowUp' && activeIdx > 0) { activeIdx--; highlight(); }
          else if (e.key === 'Enter') { commit(); }
        }
      } else if (e.key === 'Escape'){
        header.blur();
        if (veil.classList.contains('open')) close();
      }
    });
  }
})();

// Theme toggle — persists to localStorage, animates via CSS transitions
(function(){
  var btn = document.getElementById('theme-toggle');
  if (!btn) return;
  btn.addEventListener('click', function(){
    var cur = document.documentElement.getAttribute('data-theme') || 'dark';
    var next = cur === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    try { localStorage.setItem('nm-theme', next); } catch(e) {}
  });
})();

// j/k move selection, x mark done, e snooze (prompt), / focus search
(function () {
  const itemsSelector = "ul.items li.item";
  let selectedIdx = -1;

  function items() { return Array.from(document.querySelectorAll(itemsSelector)); }
  function select(idx) {
    const all = items();
    if (all.length === 0) return;
    selectedIdx = Math.max(0, Math.min(idx, all.length - 1));
    all.forEach((li, i) => li.classList.toggle("selected", i === selectedIdx));
    all[selectedIdx].scrollIntoView({block: "nearest"});
  }
  function currentId() {
    const all = items();
    return selectedIdx >= 0 ? all[selectedIdx].dataset.id : null;
  }
  async function post(url, body) {
    return fetch(url, {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-Requested-With": "NotesMCP"},
      body: body ? JSON.stringify(body) : null
    });
  }
  document.addEventListener("keydown", async (e) => {
    if (e.target.matches("input, textarea, [contenteditable]")) return;
    if (e.key === "j") { e.preventDefault(); select(selectedIdx + 1); }
    else if (e.key === "k") { e.preventDefault(); select(selectedIdx - 1); }
    else if (e.key === "x") {
      e.preventDefault();
      const id = currentId(); if (!id) return;
      await post(`/api/v1/items/${id}/done`); location.reload();
    } else if (e.key === "e") {
      e.preventDefault();
      const id = currentId(); if (!id) return;
      const until = prompt("snooze until (e.g. 'tomorrow 9am'):");
      if (until) { await post(`/api/v1/items/${id}/snooze`, {until}); location.reload(); }
    } else if (e.key === "/") {
      e.preventDefault();
      const input = document.querySelector("input[name=q]");
      if (input) input.focus();
    }
  });
})();

// Item page inline editing — title (contenteditable) and body (raw Markdown
// in a textarea). Lives here, not in hx-vals='js:…', because the CSP blocks eval.
(function(){
  var titleEl = document.getElementById('item-title');
  var bodyEl = document.getElementById('body');
  var rawEl = document.getElementById('body-raw');
  var stateEl = document.getElementById('save-state');
  if (!titleEl && !bodyEl) return;
  var HEADERS = {'Content-Type': 'application/json', 'X-Requested-With': 'NotesMCP'};

  function setState(text){ if (stateEl) stateEl.textContent = text; }

  async function save(el, value){
    setState('saving…');
    try {
      var payload = {}; payload[el.dataset.saveField] = value;
      var r = await fetch(el.dataset.saveUrl, {method: 'PATCH', headers: HEADERS, body: JSON.stringify(payload)});
      if (!r.ok){ setState('save failed · ' + r.status); return false; }
      setState('saved');
      return true;
    } catch (err){ setState('save failed · network'); return false; }
  }

  if (titleEl){
    var savedTitle = titleEl.innerText.trim();
    titleEl.addEventListener('keydown', function(e){
      if (e.key === 'Enter'){ e.preventDefault(); titleEl.blur(); }
    });
    titleEl.addEventListener('blur', async function(){
      var clean = (titleEl.innerText || '').replace(/\s+/g, ' ').trim();
      if (!clean){ titleEl.innerText = savedTitle; return; }
      if (clean !== titleEl.innerText) titleEl.innerText = clean;
      if (clean === savedTitle) return;
      if (await save(titleEl, clean)) savedTitle = clean;
    });
  }

  if (bodyEl && rawEl){
    var startEdit = function(){
      if (bodyEl.dataset.editing) return;
      bodyEl.dataset.editing = '1';
      var ta = document.createElement('textarea');
      ta.id = 'body-editor';
      ta.className = 'body-editor';
      ta.spellcheck = false;
      ta.value = rawEl.value;
      ta.style.cssText = 'width:100%;min-height:240px;font:inherit;box-sizing:border-box;';
      bodyEl.hidden = true;
      bodyEl.after(ta);
      ta.focus();
      ta.addEventListener('blur', async function(){
        var changed = ta.value !== rawEl.value;
        if (!changed){ ta.remove(); bodyEl.hidden = false; delete bodyEl.dataset.editing; return; }
        if (await save(bodyEl, ta.value)) location.reload();
        else ta.focus();
      });
    };
    bodyEl.addEventListener('click', function(e){ if (!e.target.closest('a, input, .wikilink')) startEdit(); });
    bodyEl.addEventListener('keydown', function(e){ if (e.key === 'Enter' && !e.target.closest('.wikilink')) startEdit(); });
  }
})();

// Sticky column headers sit directly under the list header, whatever its height.
(function(){
  var head = document.querySelector('.list-head');
  if (!head || !document.querySelector('.col-head')) return;
  function sync(){
    document.documentElement.style.setProperty('--list-head-h', head.offsetHeight + 'px');
  }
  sync();
  if (window.ResizeObserver) new ResizeObserver(sync).observe(head);
  else window.addEventListener('resize', sync);
})();

// Clickable Markdown task checkboxes in the item body.
(function(){
  var body = document.getElementById('body');
  if (!body || !body.dataset.saveUrl) return;
  body.addEventListener('click', async function(e){
    var box = e.target.closest('input[data-task-line]');
    if (!box) return;
    var r = await fetch(body.dataset.saveUrl + '/task', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Requested-With': 'NotesMCP'},
      body: JSON.stringify({line: Number(box.dataset.taskLine), checked: box.checked}),
    });
    if (r.ok){
      location.reload();
    } else {
      box.checked = !box.checked;
      var state = document.getElementById('save-state');
      if (state) state.textContent = 'save failed · ' + r.status;
    }
  });
})();

// Item picker — choose a link target by title instead of pasting an id.
(function(){
  document.querySelectorAll('input[data-item-picker]').forEach(function(input){
    var hidden = input.parentElement.querySelector('input[type="hidden"]');
    var list = input.parentElement.querySelector('.item-picker-results');
    var seq = 0, timer = null;

    function choose(entry){
      input.value = entry.label;
      hidden.value = entry.id;
      input.setCustomValidity('');
      list.hidden = true;
    }
    function show(entries){
      list.textContent = '';
      entries.forEach(function(entry){
        var li = document.createElement('li');
        li.textContent = entry.label;
        li.addEventListener('mousedown', function(e){ e.preventDefault(); choose(entry); });
        list.appendChild(li);
      });
      list.hidden = entries.length === 0;
    }
    async function search(q){
      var mine = ++seq;
      var res = await fetch('/api/v1/palette?q=' + encodeURIComponent(q), {headers: {'Accept': 'application/json'}});
      if (!res.ok || mine !== seq) return;
      var data = await res.json();
      show((data.items || []).filter(function(it){ return it.kind === 'item' && /^\/item\//.test(it.href || ''); })
        .map(function(it){ return {label: it.label, id: it.href.split('/').pop()}; }));
    }
    input.addEventListener('input', function(){
      hidden.value = '';
      input.setCustomValidity('');
      clearTimeout(timer);
      var q = input.value.trim();
      if (!q){ list.hidden = true; return; }
      timer = setTimeout(function(){ search(q); }, 200);
    });
    input.addEventListener('blur', function(){ list.hidden = true; });
  });
})();

// Narrow-screen nav menu.
(function(){
  var btn = document.getElementById('nav-toggle');
  var nav = document.getElementById('tb-apps');
  if (!btn || !nav) return;
  btn.addEventListener('click', function(){
    var open = nav.toggleAttribute('data-open');
    btn.setAttribute('aria-expanded', String(open));
  });
})();

// Unresolved [[wikilink]] -> create the note, then open it.
(function(){
  var body = document.getElementById('body');
  if (!body) return;
  async function create(el){
    var title = el.dataset.createTitle;
    var r = await fetch('/api/v1/items', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Requested-With': 'NotesMCP'},
      body: JSON.stringify({title: title}),
    });
    if (!r.ok) return;
    var item = await r.json();
    location.href = '/item/' + encodeURIComponent(item.id);
  }
  body.addEventListener('click', function(e){
    var el = e.target.closest('.wikilink.unresolved');
    if (el){ e.stopPropagation(); create(el); }
  });
  body.addEventListener('keydown', function(e){
    var el = e.target.closest('.wikilink.unresolved');
    if (el && e.key === 'Enter'){ e.stopPropagation(); create(el); }
  });
})();
