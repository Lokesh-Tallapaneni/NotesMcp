/* Every call the web client makes to the server lives in this file: the method, path, query and body of each
 * operation, grouped like the routes in web/api/__init__.py. A page calls NM.server.<group>.<operation>(...) and
 * keeps its own .then/.catch. NM.api (ds.js) stays the transport and is read at call time so tests can stub it.
 * A route, verb or body change is an edit here and nowhere else. */
(function () {
  "use strict";
  var NM = window.NM;
  if (!NM) return;

  var P = "/api/v1", enc = encodeURIComponent;
  function get(path) { return NM.api(P + path); }
  function post(path, body) { return NM.api(P + path, { body: body }); }
  function send(method, path, body) { return NM.api(P + path, { method: method, body: body }); }
  // key=value pairs joined with &, leaving out the ones that are empty; a list repeats its key
  function query(o) {
    return Object.keys(o).filter(function (k) { return o[k] !== null && o[k] !== undefined && o[k] !== ""; })
      .map(function (k) {
        return [].concat(o[k]).map(function (v) { return enc(k) + "=" + enc(v); }).join("&");
      }).join("&");
  }
  function withQuery(path, params) { var q = params ? query(params) : ""; return get(path + (q ? "?" + q : "")); }
  // every row of an offset-paged list, so a picker never silently stops at the page size
  function allPages(path, key, params, size) {
    var rows = [];
    function page(offset) {
      return withQuery(path, Object.assign({}, params, { limit: size || null, offset: offset })).then(function (r) {
        rows = rows.concat(r[key]);
        if (r.next_offset) return page(r.next_offset);
        var all = { truncated: false, total: rows.length, next_offset: null };
        all[key] = rows;
        return all;
      });
    }
    return page(0);
  }
  function editItem(id, fields) { return send("PATCH", "/items/" + enc(id), fields); }

  NM.server = {
    agents: {
      rules: function () { return get("/agents/rules"); },
      setRule: function (rule, enabled) { return post("/agents/rules", { rule: rule, enabled: enabled }); },
      list: function () { return get("/agents/list"); },
      connectedKeys: function () { return get("/agents/connected-keys"); },
      messages: function (limit) { return get("/agents/messages?limit=" + limit); },
      broadcast: function (text) { return post("/agents/broadcast", { body: text }); }
    },
    archive: {
      empty: function (confirm) { return send("DELETE", "/archive?confirm=" + enc(confirm)); },
      remove: function (ids) { return send("DELETE", "/archive/items?" + query({ ids: ids })); }
    },
    attachments: {
      forItem: function (itemId) { return get("/items/" + enc(itemId) + "/attachments"); },
      upload: function (itemId, body, onProgress) { return NM.upload(P + "/items/" + enc(itemId) + "/attachments", body, onProgress); },
      remove: function (id) { return send("DELETE", "/attachments/" + enc(id)); }
    },
    dates: {
      parse: function (text) { return get("/dates/parse?text=" + enc(text)); }
    },
    dependencies: {
      manage: function (body) { return post("/dependencies/manage", body); }
    },
    graph: {
      tree: function (queryString) { return get("/tree?" + queryString); },
      map: function (projectId) { return get("/graph?view=map" + (projectId ? "&project_id=" + enc(projectId) : "")); },
      clusters: function () { return get("/graph?clusters=1"); }
    },
    inbox: {
      changes: function (offset) { return get("/inbox/changes" + (offset ? "?offset=" + enc(offset) : "")); },
      accept: function (changeId) { return post("/inbox/changes/" + enc(changeId) + "/accept", {}); },
      revert: function (changeId) { return post("/inbox/changes/" + enc(changeId) + "/revert", {}); },
      activity: function (limit, offset) { return get("/activity/feed?limit=" + limit + (offset === undefined ? "" : "&offset=" + offset)); }
    },
    items: {
      get: function (id) { return get("/items/" + enc(id)); },
      view: function (id) { return get("/items/" + enc(id) + "/view"); },
      create: function (body) { return post("/items", body); },
      edit: editItem,
      history: function (id, limit) { return get("/items/" + enc(id) + "/history?limit=" + limit); },
      comments: function (id) { return get("/items/" + enc(id) + "/comments"); },
      addComment: function (id, text) { return post("/items/" + enc(id) + "/comments", { body: text }); },
      relationships: function (id) { return get("/items/" + enc(id) + "/relationships"); },
      authors: function (ids) { return post("/items/authors", { ids: ids }); },
      checkTaskLine: function (id, body) { return post("/items/" + enc(id) + "/body/task", body); },
      plan: function (id, day, evening) { return editItem(id, { plan: day, plan_evening: !!evening }); },
      assignee: function (id, assignee) { return editItem(id, { assignee: assignee === null || assignee === undefined ? "" : assignee }); },
      priority: function (id, level) { return editItem(id, { priority: level }); },
      repeat: function (id, rule) { return editItem(id, { repeat: rule }); }
    },
    links: {
      manage: function (body) { return post("/links/manage", body); }
    },
    nav: {
      counts: function () { return get("/nav/counts"); },
      about: function () { return get("/nav/about"); }
    },
    palette: {
      search: function (text) { return get("/palette?q=" + enc(text)); }
    },
    pins: {
      pin: function (id) { return editItem(id, { pinned: true }); },
      unpin: function (id) { return editItem(id, { pinned: false }); }
    },
    projects: {
      list: function (params) { return withQuery("/projects", params); },
      all: function (params) { return allPages("/projects", "projects", params, 500); },
      manage: function (body) { return post("/projects/manage", body); },
      unarchive: function (projectId) { return post("/projects/unarchive", { project_id: projectId }); },
      view: function (projectId) { return get("/projects/" + enc(projectId) + "/view"); },
      setTarget: function (projectId, target) { return post("/projects/manage", { action: "target", project_id: projectId, target: target }); },
      postUpdate: function (projectId, text, health) { return post("/projects/" + enc(projectId) + "/updates", { body: text, health: health }); }
    },
    queries: {
      findItems: function (queryString) { return get("/queries/find-items?" + queryString); },
      search: function (text, limit, remote, compact) { return withQuery("/queries/find-items", { text: text, limit: limit, remote: remote, compact: compact ? true : null }); },
      stats: function (days) { return get("/queries/stats" + (days === undefined ? "" : "?days=" + days)); },
      summarize: function (params) { return withQuery("/queries/summarize", params); },
      assignees: function () { return get("/queries/assignees"); },
      importRemote: function (body) { return post("/queries/import-remote", body); }
    },
    recordHistory: {
      versions: function (params) { return withQuery("/record-history/versions", params); },
      violations: function (params) { return withQuery("/record-history/violations", params); }
    },
    records: {
      overview: function () { return get("/record-types/overview"); },
      types: function (params) { return withQuery("/record-types", params); },
      defineType: function (projectId, definition) { return post("/record-types/manage", { action: "define", project_id: projectId, definition: definition }); },
      editType: function (typeId, definition, confirmBreaking) { return post("/record-types/manage", { action: "edit", type_id: typeId, definition: definition, confirm_breaking: !!confirmBreaking }); },
      find: function (body) { return post("/records/find", body); },
      create: function (body) { return post("/records", body); },
      get: function (id) { return get("/records/" + enc(id)); },
      archive: function (id, archived) { return post("/records/manage", { action: archived ? "archive" : "restore", record_id: id }); },
      remove: function (id) { return post("/records/manage", { action: "delete", record_id: id }); },
      search: function (text, limit) { return get("/record-search?q=" + enc(text) + "&limit=" + limit); }
    },
    savedViews: {
      list: function () { return get("/saved-views"); },
      save: function (name, state) { return post("/saved-views", { name: name, state: state }); },
      remove: function (id) { return send("DELETE", "/saved-views/" + enc(id)); }
    },
    settings: {
      mcp: function () { return get("/settings/mcp"); },
      sources: function () { return get("/settings/sources"); },
      connectSource: function (name, values) { return post("/settings/sources/" + enc(name), { values: values }); },
      security: function () { return get("/settings/security"); },
      saveSecurity: function (body) { return send("PUT", "/settings/security", body); },
      signInPassword: function () { return get("/settings/sign-in-password"); },
      setSignInPassword: function (body) { return send("PUT", "/settings/sign-in-password", body); },
      apiKeys: function () { return get("/settings/api-keys"); },
      mintApiKey: function (body) { return post("/settings/api-keys", body); },
      revokeApiKey: function (prefix) { return send("DELETE", "/settings/api-keys/" + enc(prefix)); },
      revokeSessions: function () { return send("DELETE", "/settings/sessions"); },
      masterKey: function () { return get("/settings/master-key"); },
      changeMasterKey: function (body) { return post("/settings/master-key", body); },
      me: function () { return get("/settings/me"); },
      setMe: function (name) { return send("PUT", "/settings/me", { name: name }); },
      connectAi: function (client) { return post("/settings/connect-ai", { client: client }); },
      connectPhone: function () { return post("/settings/connect-phone", {}); }
    },
    sources: {
      list: function () { return get("/sources"); },
      syncRules: function () { return get("/sources/sync-rules"); },
      status: function (name) { return withQuery("/sources", { detail: "status", name: name }); },
      sync: function (source, wait) { return post("/sources/sync", { source: source || null, wait: wait !== false }); }
    },
    tags: {
      list: function (params) { return withQuery("/tags", params); },
      all: function (params) { return allPages("/tags", "tags", params); },
      create: function (name) { return post("/tags/manage", { action: "create", name: name }); },
      manage: function (body) { return post("/tags/manage", body); }
    },
    tasks: {
      statuses: function (ids) { return get("/tasks/statuses?ids=" + enc(ids.join(","))); },
      byProject: function () { return get("/tasks/by-project"); },
      view: function (queryString) { return get("/tasks/view?" + queryString); }
    },
    today: {
      view: function () { return get("/today/view"); },
      close: function () { return get("/today/close"); }
    },
    // addresses for the browser itself (the live stream, a download link), not for fetch
    urls: {
      events: function () { return P + "/events"; },
      export: function () { return P + "/export"; }
    }
  };
})();
