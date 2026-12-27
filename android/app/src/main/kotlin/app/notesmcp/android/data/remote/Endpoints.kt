package app.notesmcp.android.data.remote

private const val API = "api/v1"

/** Page read models: only the web pages and this app read them; they are not MCP tools. */
private const val UI = "api/ui"

/** Every server path the app calls, relative to the server address; a route change is one edit here. */
internal object Endpoints {
    const val HEALTH = "healthz"
    const val API_HEALTH = "$API/health"

    /** Sign in with the password and a code from an authenticator app; answers a key. */
    const val PHONE_SIGN_IN = "settings/login/phone"
    const val NAV_COUNTS = "$UI/nav/counts"
    const val TODAY = "$UI/today/view"
    const val PALETTE = "$UI/palette"
    const val GRAPH = "$UI/graph"
    const val MAP = "$UI/map"
    const val MAP_CLUSTERS = "$UI/map/clusters"
    const val TREE = "$UI/tree"
    const val MEDIA = "$API/media"
    const val SOURCES = "$API/sources"
    const val SYNC_SOURCES = "$API/sources/sync"
    const val TASKS = "$UI/tasks/view"
    const val TASKS_BY_PROJECT = "$UI/tasks/by-project"
    const val RECORDS_BOARD = "$UI/records/board"
    const val SAVED_VIEWS = "$API/saved-views"
    const val EVENTS = "$API/events"
    const val ME = "$API/settings/me"
    const val SETTINGS_APPEARANCE = "$API/settings/appearance"
    const val SETTINGS_PHONE_TABS = "$API/settings/phone-tabs"
    const val API_KEYS = "$API/api-keys"
    const val OWN_KEY = "$API_KEYS/current"
    const val SETTINGS_SESSIONS = "$API/settings/sessions"
    const val LINKS = "$API/links"
    const val COMMENTS = "$API/comments"
    const val ARCHIVE_PURGE = "$API/archive/purge"

    const val FIND_ITEMS = "$API/queries/find-items"
    const val SEARCH_ITEMS = "$API/queries/search"
    const val STATS = "$API/queries/stats"

    const val AGENT_CONNECTED_KEYS = "$API_KEYS/connected"
    const val AGENT_WHOAMI = "$API/messages/peers/me"
    const val AGENT_RULES = "$API/agent-rules"
    const val AGENT_SESSIONS = "$API/agents"
    const val AGENT_CHATS = "$API/agent-chats"
    const val AGENT_CHAT_LIST = "$UI/agent-chats/list"
    const val AGENT_CHAT_SEARCH = "$UI/agent-chats/search"
    const val AGENT_CHAT_MESSAGES_APPROVE = "$API/agent-chats/messages/approve"
    const val AGENT_GROUPS = "$API/agent-groups"
    const val AGENT_CONVERSATION_LIMITS = "$API/agents/limits"
    const val AGENTS_VIEW = "$UI/agents/view"
    const val AGENT_GROUPS_VIEW = "$UI/agent-groups/view"
    const val AGENT_RUNS_VIEW = "$UI/agent-runs/view"

    /** The change log: activity, the review queue and an item's history are filters of it. */
    const val CHANGES = "$API/changes"
    const val CHANGES_ACCEPT_ALL = "$CHANGES/accept-all"

    const val ITEMS = "$API/items"
    const val PROJECTS = "$API/projects"
    const val TAGS = "$API/tags"

    const val ITEMS_BULK = "$API/items/bulk"
    const val RECORDS = "$API/records"
    const val RECORDS_FIND = "$API/records/find"
    const val RECORDS_BULK = "$API/records/bulk"
    const val RECORD_TYPES_OVERVIEW = "$UI/record-types/overview"
    const val RECORD_SEARCH = "$UI/record-search"

    fun agentSessionStart(id: String) = "$AGENT_SESSIONS/$id/start"

    fun agentSessionStop(id: String) = "$AGENT_SESSIONS/$id/stop"

    fun agentSessionRestart(id: String) = "$AGENT_SESSIONS/$id/restart"

    fun agentSessionStopAnswer(id: String) = "$AGENT_SESSIONS/$id/stop-answer"

    fun agentChat(chatId: String) = "$AGENT_CHATS/$chatId"

    fun sourceCredentials(name: String) = "$API/sources/$name/credentials"

    fun apiKey(prefix: String) = "$API_KEYS/$prefix"

    fun agentSessionConversations(id: String) = "$AGENT_SESSIONS/$id/conversations"

    fun agentRule(rule: String) = "$AGENT_RULES/$rule"

    fun agentGroup(groupId: String) = "$AGENT_GROUPS/$groupId"

    fun agentGroupConversations(groupId: String) = "$AGENT_GROUPS/$groupId/conversations"

    fun agentView(id: String) = "$UI/agents/$id/view"

    fun agentGroupView(groupId: String) = "$UI/agent-groups/$groupId/view"

    fun agentChatView(chatId: String) = "$UI/agent-chats/$chatId/view"

    fun agentChatExport(chatId: String) = "$UI/agent-chats/$chatId/export"

    fun agentChatPosts(chatId: String) = "$AGENT_CHATS/$chatId/posts"

    fun agentChatPostSteps(postId: String) = "$UI/agent-chats/posts/$postId/steps"

    fun agentChatMessage(messageId: String) = "$AGENT_CHATS/messages/$messageId"

    fun agentChatMessageSendEdited(messageId: String) = "$AGENT_CHATS/messages/$messageId/send-edited"

    fun agentChatRead(chatId: String) = "$AGENT_CHATS/$chatId/read"
    fun agentChatSendNow(chatId: String) = "$AGENT_CHATS/$chatId/send-now"
    fun agentChatStopAnswers(chatId: String) = "$AGENT_CHATS/$chatId/stop-answers"
    fun agentChatAsk(chatId: String, askId: String) = "$AGENT_CHATS/$chatId/asks/$askId"
    fun agentChatMessageDecline(messageId: String) = "$AGENT_CHATS/messages/$messageId/decline"

    fun agentRunView(runId: String) = "$UI/agent-runs/$runId/view"

    fun agentRunStart(runId: String) = "$API/agent-runs/$runId/start"

    fun agentRunSkip(runId: String) = "$API/agent-runs/$runId/skip"

    fun agentRunAgain(runId: String) = "$API/agent-runs/$runId/again"

    fun automationView(automationId: String) = "$UI/automations/$automationId/view"

    fun item(id: String) = "$ITEMS/$id"

    fun itemView(id: String) = "$UI/items/$id/view"

    /** GET only: a new comment is posted to [COMMENTS]. */
    fun itemComments(id: String) = "$ITEMS/$id/comments"

    fun itemComment(id: String, commentId: String) = "$ITEMS/$id/comments/$commentId"

    fun itemCommentRestore(id: String, commentId: String) = "$ITEMS/$id/comments/$commentId/restore"

    fun itemAttachments(id: String) = "$ITEMS/$id/attachments"

    fun itemBodyTask(id: String) = "$ITEMS/$id/body/task"

    fun project(id: String) = "$PROJECTS/$id"

    fun projectPeople(id: String) = "$PROJECTS/$id/people"

    fun projectView(id: String) = "$UI/projects/$id/view"

    fun recordType(projectId: String, typeName: String) = "$PROJECTS/$projectId/record-types/$typeName"

    fun projectStar(id: String) = "$PROJECTS/$id/star"

    fun tag(id: String) = "$TAGS/$id"

    fun attachment(id: String) = "$API/attachments/$id"

    fun attachmentFile(id: String) = "$API/attachments/$id/file"

    fun savedView(id: String) = "$SAVED_VIEWS/$id"

    fun changeAccept(changeId: Long) = "$CHANGES/$changeId/accept"

    fun changeRevert(changeId: Long) = "$CHANGES/$changeId/revert"

    /** Puts an undone change back; it waits in Review again. */
    fun changeRestore(changeId: Long) = "$CHANGES/$changeId/restore"

    fun record(id: String) = "$RECORDS/$id"

    /** GET only: a new comment is posted to [COMMENTS]. */
    fun recordComments(id: String) = "$RECORDS/$id/comments"

    fun recordComment(id: String, commentId: String) = "$RECORDS/$id/comments/$commentId"

    fun recordCommentRestore(id: String, commentId: String) = "$RECORDS/$id/comments/$commentId/restore"
}
