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
  // Page read models live under /api/ui: only the pages and the phone app read them.
  function ui(path) { return NM.api("/api/ui" + path); }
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
  function uiQuery(path, params) { var q = params ? query(params) : ""; return ui(path + (q ? "?" + q : "")); }
  function uiPost(path, body) { return NM.api("/api/ui" + path, { body: body }); }
  // every row of a list, following next_cursor, so a picker never silently stops at the page size;
  // the answer is the first page's with all the rows in ``items``
  function allPages(path, params, size) {
    var rows = [], first = null;
    function page(cursor) {
      return withQuery(path, Object.assign({}, params, { limit: size || null, cursor: cursor })).then(function (r) {
        first = first || r;
        rows = rows.concat(r.items);
        if (r.next_cursor) return page(r.next_cursor);
        return Object.assign({}, first, { items: rows, next_cursor: null, total: rows.length });
      });
    }
    return page(null);
  }
  function editItem(id, fields) { return send("PATCH", "/items/" + enc(id), fields); }

  NM.server = {
    agents: {
      rules: function () { return get("/agent-rules"); },
      setRule: function (rule, enabled) { return send("PATCH", "/agent-rules/" + enc(rule), { enabled: enabled }); },
      list: function () { return allPages("/messages/peers", {}, 500); },
      connectedKeys: function () { return allPages("/api-keys/connected", {}, 500); },
      messages: function (limit) { return get("/messages?limit=" + limit); },
      broadcast: function (text) { return post("/messages/broadcast", { body: text }); }
    },
    agentChats: {
      update: function (id, body) { return send("PATCH", "/agent-chats/" + enc(id), body); },
      post: function (id, body) { return post("/agent-chats/" + enc(id) + "/posts", body); },
      approve: function (ids) { return post("/agent-chats/messages/approve", { ids: ids }); },
      sendEdited: function (id, body) { return post("/agent-chats/messages/" + enc(id) + "/send-edited", { body: body }); },
      read: function (id) { return post("/agent-chats/" + enc(id) + "/read", {}); },
      sendNow: function (id) { return post("/agent-chats/" + enc(id) + "/send-now", {}); },
      stopAnswers: function (id) { return post("/agent-chats/" + enc(id) + "/stop-answers", {}); },
      answerAsk: function (id, askId, allow) { return post("/agent-chats/" + enc(id) + "/asks/" + enc(askId), { allow: allow }); },
      decline: function (id, reason) { return post("/agent-chats/messages/" + enc(id) + "/decline", reason ? { reason: reason } : {}); },
      editQueued: function (id, body) { return send("PATCH", "/agent-chats/messages/" + enc(id), { body: body }); },
      removeQueued: function (id) { return send("DELETE", "/agent-chats/messages/" + enc(id)); },
      chats: function () { return ui("/agent-chats/list"); },
      view: function (id, params) { return uiQuery("/agent-chats/" + enc(id) + "/view", params); },
      steps: function (postId) { return ui("/agent-chats/posts/" + enc(postId) + "/steps"); },
      search: function (q, chatId, within) { return uiQuery("/agent-chats/search", chatId ? { q: q, chat_id: chatId } : within ? { q: q, within: within } : { q: q }); }
    },
    agentGroups: {
      create: function (body) { return post("/agent-groups", body); },
      update: function (id, body) { return send("PATCH", "/agent-groups/" + enc(id), body); },
      startConversation: function (id, body) { return post("/agent-groups/" + enc(id) + "/conversations", body); },
      view: function () { return ui("/agent-groups/view"); },
      page: function (id) { return ui("/agent-groups/" + enc(id) + "/view"); }
    },
    agentConversations: {
      start: function (agentId, body) { return post("/agents/" + enc(agentId) + "/conversations", body); },
      agents: function () { return ui("/agents/view"); },
      agent: function (agentId) { return ui("/agents/" + enc(agentId) + "/view"); },
      usage: function () { return get("/agents/usage"); },
      limits: function () { return get("/agents/limits"); },
      setLimits: function (body) { return send("PATCH", "/agents/limits", body); }
    },
    agentRuns: {
      list: function (automationId) { return uiQuery("/agent-runs/view", automationId ? { automation_id: automationId } : {}); },
      get: function (id) { return ui("/agent-runs/" + enc(id) + "/view"); },
      start: function (id) { return post("/agent-runs/" + enc(id) + "/start", {}); },
      again: function (id) { return post("/agent-runs/" + enc(id) + "/again", {}); },
      skip: function (id) { return post("/agent-runs/" + enc(id) + "/skip", {}); },
      overview: function (automationId) { return ui("/automations/" + enc(automationId) + "/view"); }
    },
    automations: {
      catalog: function () { return get("/automations/catalog"); },
      list: function () { return allPages("/automations", {}, 50); },
      save: function (body) { return post("/automations", body); },
      tryIt: function (body) { return post("/automations/try", body); },
      setEnabled: function (id, enabled, updatedAt) { return send("PATCH", "/automations/" + enc(id), { enabled: !!enabled, updated_at: updatedAt || null }); },
      remove: function (id) { return send("DELETE", "/automations/" + enc(id)); },
      runs: function (id) { return get("/automations/" + enc(id) + "/runs"); },
      describe: function (agentId, text) { return post("/automations/describe", { agent_id: agentId, text: text }); },
      channels: function () { return get("/automations/channels"); },
      addChannel: function (body) { return post("/automations/channels", body); },
      saveChannel: function (id, body) { return send("PUT", "/automations/channels/" + enc(id), body); },
      setChannelEnabled: function (id, enabled) { return send("PATCH", "/automations/channels/" + enc(id), { enabled: !!enabled }); },
      removeChannel: function (id) { return send("DELETE", "/automations/channels/" + enc(id)); },
      testChannel: function (id) { return post("/automations/channels/" + enc(id) + "/test", {}); }
    },
    agentSessions: {
      list: function () { return get("/agents"); },
      get: function (id) { return get("/agents/" + enc(id)); },
      create: function (body) { return post("/agents", body); },
      update: function (id, body) { return send("PATCH", "/agents/" + enc(id), body); },
      remove: function (id) { return send("DELETE", "/agents/" + enc(id)); },
      start: function (id) { return post("/agents/" + enc(id) + "/start", {}); },
      stop: function (id) { return post("/agents/" + enc(id) + "/stop", {}); },
      restart: function (id) { return post("/agents/" + enc(id) + "/restart", {}); },
      stopAnswer: function (id) { return post("/agents/" + enc(id) + "/stop-answer", {}); },
      resumePair: function (pair) { return post("/agents/pairs/resume", { pair: pair }); },
      runtimes: function () { return get("/agents/runtimes"); },
      folders: function (path) { return get("/agents/folders" + (path ? "?path=" + enc(path) : "")); }
    },
    archive: {
      empty: function (confirm) { return post("/archive/purge", { all: true, confirm: confirm }); },
      remove: function (ids) { return post("/archive/purge", { ids: ids }); }
    },
    attachments: {
      forItem: function (itemId) { return allPages("/items/" + enc(itemId) + "/attachments", {}, 500); },
      upload: function (itemId, body, onProgress) { return NM.upload(P + "/items/" + enc(itemId) + "/attachments", body, onProgress); },
      remove: function (id) { return send("DELETE", "/attachments/" + enc(id)); }
    },
    dates: {
      parse: function (text) { return ui("/dates/parse?text=" + enc(text)); }
    },
    // A dependency is a link of type blocks: the blocker must be done before the blocked item.
    dependencies: {
      add: function (blockerId, blockedId) { return post("/links", { from_item_id: blockerId, to_item_id: blockedId, link_type: "blocks" }); },
      remove: function (blockerId, blockedId) { return send("DELETE", "/links?" + query({ from_item_id: blockerId, to_item_id: blockedId, link_type: "blocks" })); }
    },
    graph: {
      tree: function (params) { return uiQuery("/tree", params); },
      map: function (projectId) { return uiQuery("/map", { project_id: projectId || null }); },
      clusters: function () { return ui("/map/clusters"); }
    },
    changes: {
      // One change log: the review queue, the activity feed and an item's history are filters of it.
      pending: function (cursor) { return withQuery("/changes", { review: "pending", limit: 100, cursor: cursor }); },
      accept: function (changeId) { return post("/changes/" + enc(changeId) + "/accept", {}); },
      revert: function (changeId) { return post("/changes/" + enc(changeId) + "/revert", {}); },
      // was: the review being taken back ("accepted" | "reverted"); refused when it has the other one by now.
      restore: function (changeId, was) { return post("/changes/" + enc(changeId) + "/restore", { was: was }); },
      // Every waiting change up to the newest one shown, loaded or not; one that arrives later stays for review.
      acceptAll: function (upToId) { return post("/changes/accept-all", { up_to_id: upToId }); },
      // filters: who ("agents" | "people"), kind (one kind of change, "refused" is every refused write); the server narrows the whole log.
      activity: function (limit, cursor, filters) { return withQuery("/changes", Object.assign({ days: 30, limit: limit, cursor: cursor }, filters || {})); }
    },
    items: {
      // One action on many items: {action, ids | query, ...}; answers a result per item with its value before.
      bulk: function (body) { return post("/items/bulk", body); },
      get: function (id) { return get("/items/" + enc(id)); },
      view: function (id) { return ui("/items/" + enc(id) + "/view"); },
      create: function (body) { return post("/items", body); },
      edit: editItem,
      history: function (id, limit, cursor) { return withQuery("/changes", { item_id: id, limit: limit, cursor: cursor }); },
      comments: function (id) { return get("/items/" + enc(id) + "/comments"); },
      addComment: function (id, text) { return post("/comments", { item_id: id, body: text }); },
      // A kept comment (a local item's) is edited, deleted and restored by its author.
      editComment: function (id, cid, text) { return send("PATCH", "/items/" + enc(id) + "/comments/" + enc(cid), { body: text }); },
      deleteComment: function (id, cid) { return send("DELETE", "/items/" + enc(id) + "/comments/" + enc(cid)); },
      restoreComment: function (id, cid) { return post("/items/" + enc(id) + "/comments/" + enc(cid) + "/restore", {}); },
      // The item's own read answers its relationships (waits_on, holds_up, children...).
      relationships: function (id) { return get("/items/" + enc(id)).then(function (d) { return d.relationships; }); },
      checkTaskLine: function (id, body) { return post("/items/" + enc(id) + "/body/task", body); },
      plan: function (id, day, evening) { return editItem(id, { plan: day, plan_evening: !!evening }); },
      assignee: function (id, assignee) { return editItem(id, { assignee: assignee || null }); },
      priority: function (id, level) { return editItem(id, { priority: level }); },
      repeat: function (id, rule) { return editItem(id, { repeat: rule }); }
    },
    links: {
      add: function (fromId, toId, linkType) { return post("/links", { from_item_id: fromId, to_item_id: toId, link_type: linkType || null }); },
      remove: function (fromId, toId, linkType) { return send("DELETE", "/links?" + query({ from_item_id: fromId, to_item_id: toId, link_type: linkType })); }
    },
    nav: {
      counts: function () { return ui("/nav/counts"); },
      about: function () { return ui("/nav/about"); }
    },
    palette: {
      search: function (text) { return ui("/palette?q=" + enc(text)); }
    },
    pins: {
      pin: function (id) { return editItem(id, { pinned: true }); },
      unpin: function (id) { return editItem(id, { pinned: false }); }
    },
    projects: {
      list: function (params) { return withQuery("/projects", params); },
      all: function (params) { return allPages("/projects", params, 500); },
      create: function (name, parentId) { return post("/projects", { name: name, parent_id: parentId || null }); },
      update: function (projectId, fields) { return send("PATCH", "/projects/" + enc(projectId), fields); },
      archive: function (projectId) { return send("PATCH", "/projects/" + enc(projectId), { archived: true }); },
      restore: function (projectId) { return send("PATCH", "/projects/" + enc(projectId), { archived: false }); },
      view: function (projectId) { return ui("/projects/" + enc(projectId) + "/view"); },
      people: function (projectId) { return get("/projects/" + enc(projectId) + "/people"); },
      addPerson: function (projectId, name) { return post("/projects/" + enc(projectId) + "/people", { name: name }); },
      removePerson: function (projectId, personId) { return send("DELETE", "/projects/" + enc(projectId) + "/people/" + enc(personId)); },
      star: function (projectId, starred) { return send("PUT", "/projects/" + enc(projectId) + "/star", { starred: !!starred }); },
      setTarget: function (projectId, target) { return send("PATCH", "/projects/" + enc(projectId), { target: target }); },
      postUpdate: function (projectId, text, health) { return post("/projects/" + enc(projectId) + "/updates", { body: text, health: health }); }
    },
    queries: {
      findItems: function (queryString) { return get("/queries/find-items?" + queryString); },
      searchItems: function (queryString) { return get("/queries/search?" + queryString); },
      /* ``page``: {sort: "best" | "updated" | "due", cursor} for the search page's own order and its next page. */
      search: function (text, limit, remote, compact, page) {
        page = page || {};
        return withQuery("/queries/search", { q: text, limit: limit, remote: remote, compact: compact ? true : null, sort: page.sort && page.sort !== "best" ? page.sort : null, cursor: page.cursor || null });
      },
      stats: function (days) { return get("/queries/stats" + (days === undefined ? "" : "?days=" + days)); },
      summarize: function (params) { return withQuery("/queries/summarize", params); },
      importRemote: function (body) { return post("/items/import", body); }
    },
    recordHistory: {
      versions: function (params) { return withQuery("/record-history/versions", params); },
      violations: function (params) { return withQuery("/record-history/violations", params); }
    },
    records: {
      overview: function () { return ui("/record-types/overview"); },
      types: function (projectId) { return withQuery("/record-types", { project_id: projectId }); },
      type: function (projectId, typeName) { return get("/projects/" + enc(projectId) + "/record-types/" + enc(typeName)); },
      defineType: function (projectId, definition) { return post("/record-types", { project_id: projectId, definition: definition }); },
      archiveType: function (typeId, archived) { return send("PATCH", "/record-types/" + enc(typeId), { archived: !!archived }); },
      // how: confirm_breaking, renames {old: new}, removed_values (keep or delete), expected_version.
      editType: function (typeId, definition, how) { return send("PATCH", "/record-types/" + enc(typeId), Object.assign({ definition: definition }, how)); },
      find: function (body) { return post("/records/find", body); },
      // A board's first page of every column, read together; a column's next page is find.
      board: function (body) { return uiPost("/records/board", body); },
      create: function (body) { return post("/records", body); },
      get: function (id) { return get("/records/" + enc(id)); },
      history: function (id, limit, cursor) { return withQuery("/records/" + enc(id) + "/history", { limit: limit, cursor: cursor }); },
      // Archiving one record is write_record's archived field; it names the record's project and type.
      archive: function (id, archived, projectId, typeName) { return post("/records", { project_id: projectId, type_name: typeName, record_id: id, archived: !!archived }); },
      remove: function (id) { return send("DELETE", "/records/" + enc(id)); },
      comments: function (id) { return get("/records/" + enc(id) + "/comments"); },
      addComment: function (id, text) { return post("/comments", { record_id: id, body: text }); },
      editComment: function (id, cid, text) { return send("PATCH", "/records/" + enc(id) + "/comments/" + enc(cid), { body: text }); },
      deleteComment: function (id, cid) { return send("DELETE", "/records/" + enc(id) + "/comments/" + enc(cid)); },
      restoreComment: function (id, cid) { return post("/records/" + enc(id) + "/comments/" + enc(cid) + "/restore", {}); },
      // One action on many records: { ids } or { filters, q }, a result per record.
      bulk: function (body) { return post("/records/bulk", body); },
      search: function (text, limit, cursor) { return uiQuery("/record-search", { q: text, limit: limit, cursor: cursor }); }
    },
    savedViews: {
      // A view belongs to one page: "tasks", or "record_type:<id>" for a record type's table.
      list: function (scope) { return get("/saved-views?scope=" + enc(scope)); },
      save: function (scope, name, state) { return post("/saved-views", { scope: scope, name: name, state: state }); },
      rename: function (id, name) { return send("PATCH", "/saved-views/" + enc(id), { name: name }); },
      remove: function (id) { return send("DELETE", "/saved-views/" + enc(id)); }
    },
    settings: {
      mcp: function () { return get("/settings/mcp"); },
      database: function () { return get("/settings/database"); },
      sources: function () { return get("/settings/sources"); },
      disconnectSource: function (name, purgeItems) { return send("DELETE", "/sources/" + enc(name) + "/credentials" + (purgeItems ? "?purge_items=true" : "")); },
      connectSource: function (name, values, clear) { return send("PUT", "/sources/" + enc(name) + "/credentials", clear && clear.length ? { values: values, clear: clear } : { values: values }); },
      security: function () { return get("/settings/security"); },
      saveSecurity: function (body) { return send("PUT", "/settings/security", body); },
      signInPassword: function () { return get("/settings/sign-in-password"); },
      setSignInPassword: function (body) { return send("PUT", "/settings/sign-in-password", body); },
      signInCodes: function () { return get("/settings/sign-in-codes"); },
      setupSignInCodes: function () { return send("POST", "/settings/sign-in-codes", {}); },
      confirmSignInCodes: function (code) { return send("PUT", "/settings/sign-in-codes", { code: code }); },
      signInCodesOff: function (code) { return send("DELETE", "/settings/sign-in-codes", { code: code }); },
      apiKeys: function () { return allPages("/api-keys", {}, 500); },
      mintApiKey: function (body) { return post("/api-keys", body); },
      revokeApiKey: function (prefix) { return send("DELETE", "/api-keys/" + enc(prefix)); },
      setKeyLimits: function (prefix, limits) { return send("PATCH", "/api-keys/" + enc(prefix) + "/fence", limits); },
      appRequest: function (form) { return get("/settings/connected-apps/requests/" + enc(form)); },
      connectedApps: function () { return get("/settings/connected-apps"); },
      disconnectApp: function (id) { return send("DELETE", "/settings/connected-apps/" + enc(id)); },
      answerApp: function (body) { return post("/settings/connected-apps/approve", body); },
      revokeSessions: function () { return send("DELETE", "/settings/sessions"); },
      masterKey: function () { return get("/settings/master-key"); },
      changeMasterKey: function (body) { return post("/settings/master-key", body); },
      me: function () { return get("/settings/me"); },
      setAppearance: function (palette) { return send("PUT", "/settings/appearance", { palette: palette }); },
      setPhoneTabs: function (tabs) { return send("PUT", "/settings/phone-tabs", { tabs: tabs }); },
      setMe: function (name) { return send("PUT", "/settings/me", { name: name }); },
      // existing: "keep" (the default: a tool that uses its key keeps it), "replace" or "another".
      connectAi: function (client, kind, existing, replaces, limits) { return post("/api-keys/ai", Object.assign({ client: client, kind: kind || "agent", existing: existing || "keep", replaces: replaces || null }, limits || {})); },
      connectAiClients: function () { return get("/api-keys/ai"); },
      reach: function () { return get("/settings/reach"); },
      setReach: function (body) { return send("PUT", "/settings/reach", body); },
      restart: function () { return post("/settings/restart", {}); },
      // Liveness, read while the desktop app restarts its server.
      alive: function () { return NM.api("/healthz"); },
      update: function () { return get("/settings/update"); },
      checkUpdate: function () { return post("/settings/update/check", {}); },
      installUpdate: function () { return post("/settings/update/install", {}); },
      uninstall: function (deleteData, confirm) { return post("/settings/uninstall", { delete_data: deleteData, confirm: confirm }); },
      setStartAtSignIn: function (enabled) { return send("PUT", "/settings/start-at-sign-in", { enabled: enabled }); },
      phoneAddress: function () { return get("/api-keys/phone"); },
      connectPhone: function (admin) { return post("/api-keys/phone", { admin: !!admin }); },
      webhooks: function () { return get("/webhooks/outbound"); },
      addWebhook: function (body) { return post("/webhooks/outbound", body); },
      updateWebhook: function (id, body) { return send("PATCH", "/webhooks/outbound/" + enc(id), body); },
      deleteWebhook: function (id) { return send("DELETE", "/webhooks/outbound/" + enc(id)); },
      rotateWebhookSecret: function (id) { return post("/webhooks/outbound/" + enc(id) + "/secret", {}); },
      testWebhook: function (id) { return post("/webhooks/outbound/" + enc(id) + "/test", {}); },
      webhookAttempts: function (id) { return get("/webhooks/outbound/" + enc(id) + "/attempts"); }
    },
    sources: {
      list: function () { return get("/sources"); },
      syncRules: function () { return get("/sources/sync-rules"); },
      status: function (name) { return get("/sources/" + enc(name)); },
      sync: function (source, wait) { return post("/sources/sync", { source: source || null, wait: wait !== false }); }
    },
    tags: {
      list: function (params) { return withQuery("/tags", params); },
      all: function (params) { return allPages("/tags", params, 500); },
      // Resolves {status, data}: 201 made the tag, 200 means one by that name already existed.
      create: function (name) { return NM.api(P + "/tags", { body: { name: name }, withStatus: true }); },
      rename: function (tagId, name) { return send("PATCH", "/tags/" + enc(tagId), { name: name }); },
      // A name another tag already has merges into that tag.
      merge: function (tagId, intoName) { return send("PATCH", "/tags/" + enc(tagId), { name: intoName }); },
      remove: function (tagId) { return send("DELETE", "/tags/" + enc(tagId)); }
    },
    tasks: {
      statuses: function (ids) { return withQuery("/queries/find-items", { ids: ids, with_status: true, compact: true }).then(function (d) { return d.statuses || {}; }); },
      byProject: function () { return ui("/tasks/by-project"); },
      view: function (params) { return uiQuery("/tasks/view", params); }
    },
    today: {
      view: function () { return ui("/today/view"); },
      close: function () { return ui("/today/close"); }
    },
    // addresses for the browser itself (the live stream, a download link), not for fetch
    urls: {
      events: function () { return P + "/events"; },
      export: function () { return P + "/export"; }
    }
  };

  // A source's one sign-in form, in Settings, Sources (Edit sign-in, Reconnect, the wizard's connected rows).
  NM.sourceSignInUrl = function (name) { return "/settings?tab=sources&source=" + encodeURIComponent(name); };

  /* Polls liveness every half second while the server restarts (Restart now, Install update). */
  NM.waitForServer = function (tries) {
    return NM.server.settings.alive().catch(function () {
      if (tries <= 0) throw new Error("NotesMCP did not come back. Start it again from the Start menu or the tray.");
      return new Promise(function (ok) { setTimeout(ok, 500); }).then(function () { return NM.waitForServer(tries - 1); });
    });
  };
})();
