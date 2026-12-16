/* Agent notices: on every page but Agents, say when an agent answers you or a message waits for your
 * approval, with Open; a long answer takes minutes and the chat need not stay open. A hidden tab shows a
 * desktop notification instead, only when the browser already allows them (Settings › Reminders asks). */
(function () {
  var NM = (window.NM = window.NM || {});
  var TEXT_CHARS = 80;
  // A heading, quote or list marker at the start of a markdown line is not part of what it says.
  var BLOCK_MARK = /^\s*(#{1,6}\s+|>\s*|[-*+]\s+|\d+[.)]\s+)/;

  /* The first line that says something, as plain text, cut to ``max`` characters. */
  function firstLine(text, max) {
    var line = String(text || "").split("\n").map(function (l) { return NM.plainTitle(l.replace(BLOCK_MARK, "")); }).filter(Boolean)[0] || "";
    return line.length > max ? line.slice(0, max).trimEnd() + "…" : line;
  }
  function text(n) {
    if (n.kind === "ask") return n.author + " asks to: " + firstLine(n.text, TEXT_CHARS);
    var head = n.kind === "approval" ? n.author + " wants to send to " + (n.to || []).join(", ") : n.author + " answered";
    var line = firstLine(n.text, TEXT_CHARS);
    return line ? head + ": " + line : head;
  }
  function open(chatId) { window.location.href = "/agents?chat=" + encodeURIComponent(chatId); }
  function tell(ev) {
    var n = ev.notify;
    if (!n || window.location.pathname.indexOf("/agents") === 0) return;
    if (document.hidden) {
      if (typeof window.Notification !== "function" || window.Notification.permission !== "granted") return;
      // One notice per post however many tabs are open: the tag makes the browser keep one.
      var title = n.kind === "approval" ? "Waiting for your approval" : n.kind === "ask" ? "Waiting for your answer" : n.author + " answered";
      var note = new window.Notification(title, { body: text(n), tag: n.post });
      note.onclick = function () { window.focus(); open(ev.chat); };
      return;
    }
    NM.toast(text(n), function () { open(ev.chat); }, "Open");
  }

  NM.agentNotices = { text: text, firstLine: firstLine };
  // The Agents badge counts held messages and waiting tool calls; it moves when either starts or ends.
  var BADGE_CHANGES = { held: true, asking: true, status: true };
  function recount(ev) { if (ev && BADGE_CHANGES[ev.change] && NM.refreshNav) NM.refreshNav(); }
  if (NM.onLive) {
    NM.onLive("agent_chat", tell);
    NM.onLive("agent_chat", recount);
  }
})();
