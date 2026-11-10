// Map page: nested boxes for hierarchy, SVG arrows for "blocks", click to trace.
(function(){
  var dataEl = document.getElementById('map-data');
  var root = document.getElementById('map-root');
  var svg = document.getElementById('map-edges');
  var canvas = document.getElementById('map-canvas');
  if (!dataEl || !root || !svg || !canvas) return;

  var data = JSON.parse(dataEl.textContent);
  var byId = {};
  data.nodes.forEach(function(n){ byId[n.id] = n; });
  var collapsed = {};
  data.collapsed.forEach(function(id){ collapsed[id] = true; });
  var elements = {};
  var selected = null;
  var showRelated = false;

  function el(tag, cls, text){
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function nodeClass(n){
    var c = 'map-node';
    if (n.children) c += ' map-parent';
    if (n.done) c += ' is-done';
    if (n.overdue) c += ' is-overdue';
    if (n.blocked) c += ' is-blocked';
    if (n.placeholder) c += ' is-placeholder';
    return c;
  }

  function build(){
    root.textContent = '';
    elements = {};
    var kids = {};
    data.nodes.forEach(function(n){
      var key = n.parent && byId[n.parent] ? n.parent : '';
      (kids[key] = kids[key] || []).push(n);
    });
    function render(n, path){
      var box = el('div', nodeClass(n));
      box.dataset.id = n.id;
      var head = el('div', 'map-head');
      var link = el('a', 'map-title', n.title || 'Untitled');
      link.href = '/item/' + encodeURIComponent(n.id);
      head.appendChild(link);
      if (n.progress[1]) head.appendChild(el('span', 'map-progress', n.progress[0] + '/' + n.progress[1]));
      if (n.children){
        var toggle = el('button', 'map-toggle', collapsed[n.id] ? '+' + n.children : '−');
        toggle.type = 'button';
        toggle.setAttribute('aria-label', collapsed[n.id] ? 'Expand' : 'Collapse');
        toggle.addEventListener('click', function(e){
          e.stopPropagation();
          collapsed[n.id] = !collapsed[n.id];
          build();
        });
        head.appendChild(toggle);
      }
      box.appendChild(head);
      elements[n.id] = box;
      if (n.children && !collapsed[n.id]){
        var holder = el('div', 'map-children');
        (kids[n.id] || []).forEach(function(c){
          if (path.indexOf(c.id) === -1) holder.appendChild(render(c, path.concat(n.id)));
        });
        box.appendChild(holder);
      }
      box.addEventListener('click', function(e){
        if (e.target.closest('a, button')) return;
        e.stopPropagation();
        selected = selected === n.id ? null : n.id;
        paint();
      });
      return box;
    }
    (kids[''] || []).forEach(function(n){ root.appendChild(render(n, [])); });
    // Items only reachable through a parent cycle still get drawn.
    data.nodes.forEach(function(n){ if (!elements[n.id] && !isHidden(n)) root.appendChild(render(n, [])); });
    paint();
  }

  function isHidden(n){
    var cur = n;
    var guard = 0;
    while (cur.parent && byId[cur.parent] && guard++ < 1000){
      cur = byId[cur.parent];
      if (collapsed[cur.id]) return true;
    }
    return false;
  }

  // Nearest drawn ancestor, so edges to items inside a collapsed parent end at the parent box.
  function visibleOf(id){
    var cur = byId[id];
    var guard = 0;
    while (cur && !elements[cur.id] && cur.parent && guard++ < 1000) cur = byId[cur.parent];
    return cur && elements[cur.id] ? cur.id : null;
  }

  function trace(){
    if (!selected) return null;
    var keep = {};
    keep[selected] = 'self';
    (data.upstream[selected] || []).forEach(function(i){ keep[i] = 'up'; });
    (data.downstream[selected] || []).forEach(function(i){ keep[i] = 'down'; });
    return keep;
  }

  function paint(){
    var keep = trace();
    Object.keys(elements).forEach(function(id){
      var e = elements[id];
      e.classList.remove('trace-up', 'trace-down', 'trace-self', 'trace-dim');
      if (keep){
        var role = keep[id];
        var holdsTraced = Object.keys(keep).some(function(k){ return visibleOf(k) === id; });
        if (role) e.classList.add('trace-' + role);
        else if (!holdsTraced) e.classList.add('trace-dim');
      }
    });
    drawEdges(keep);
  }

  function edge(a, b, cls){
    var from = elements[a], to = elements[b];
    if (!from || !to || a === b) return;
    var c = canvas.getBoundingClientRect();
    var fr = from.getBoundingClientRect(), tr = to.getBoundingClientRect();
    var x1 = fr.right - c.left, y1 = fr.top + fr.height / 2 - c.top;
    var x2 = tr.left - c.left, y2 = tr.top + tr.height / 2 - c.top;
    var dx = Math.max(40, Math.abs(x2 - x1) / 2);
    var path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('d', 'M' + x1 + ',' + y1 + ' C' + (x1 + dx) + ',' + y1 + ' ' + (x2 - dx) + ',' + y2 + ' ' + x2 + ',' + y2);
    path.setAttribute('class', cls);
    if (cls.indexOf('block') !== -1) path.setAttribute('marker-end', 'url(#map-arrow)');
    svg.appendChild(path);
  }

  function drawEdges(keep){
    svg.textContent = '';
    var c = canvas.getBoundingClientRect();
    svg.setAttribute('width', canvas.scrollWidth);
    svg.setAttribute('height', canvas.scrollHeight);
    svg.setAttribute('viewBox', '0 0 ' + canvas.scrollWidth + ' ' + canvas.scrollHeight);
    var defs = document.createElementNS('http://www.w3.org/2000/svg', 'defs');
    defs.innerHTML = '<marker id="map-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="map-arrowhead"/></marker>';
    svg.appendChild(defs);
    var seen = {};
    data.blocks.forEach(function(pair){
      var a = visibleOf(pair[0]), b = visibleOf(pair[1]);
      if (!a || !b || a === b) return;
      var key = a + '>' + b;
      if (seen[key]) return;
      seen[key] = true;
      var overdueBlocker = byId[pair[0]] && byId[pair[0]].overdue && !byId[pair[0]].done;
      var cls = 'map-edge block' + (overdueBlocker ? ' late' : '');
      if (keep && !(keep[pair[0]] && keep[pair[1]])) cls += ' dim';
      edge(a, b, cls);
    });
    if (showRelated){
      data.related.forEach(function(pair){
        var a = visibleOf(pair[0]), b = visibleOf(pair[1]);
        if (a && b && a !== b) edge(a, b, 'map-edge related');
      });
    }
    void c;
  }

  canvas.addEventListener('click', function(){ selected = null; paint(); });
  window.addEventListener('resize', function(){ drawEdges(trace()); });
  document.getElementById('map-related').addEventListener('change', function(e){
    showRelated = e.target.checked;
    drawEdges(trace());
  });
  document.getElementById('map-expand').addEventListener('click', function(){ collapsed = {}; build(); });
  document.getElementById('map-collapse').addEventListener('click', function(){
    data.nodes.forEach(function(n){ if (n.children) collapsed[n.id] = true; });
    build();
  });
  build();
})();
