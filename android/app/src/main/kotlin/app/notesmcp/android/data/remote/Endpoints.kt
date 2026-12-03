package app.notesmcp.android.data.remote

private const val API = "api/v1"

/** Every server path the app calls, relative to the server address; a route change is one edit here. */
internal object Endpoints {
    const val HEALTH = "health"
    const val API_HEALTH = "$API/health"
    const val NAV_COUNTS = "$API/nav/counts"
    const val TODAY = "$API/today/view"
    const val PALETTE = "$API/palette"
    const val GRAPH = "$API/graph"
    const val TREE = "$API/tree"
    const val MEDIA = "$API/media"
    const val SOURCES = "$API/sources"
    const val SYNC_SOURCES = "$API/sources/sync"
    const val TASKS = "$API/tasks/view"
    const val TASKS_BY_PROJECT = "$API/tasks/by-project"
    const val SAVED_VIEWS = "$API/saved-views"
    const val ACTIVITY_FEED = "$API/activity/feed"
    const val ME = "$API/settings/me"
    const val LINKS_MANAGE = "$API/links/manage"
    const val DEPENDENCIES_MANAGE = "$API/dependencies/manage"
    const val ARCHIVE_DELETE = "$API/archive/delete"
    const val ARCHIVE_EMPTY = "$API/archive/empty"

    const val FIND_ITEMS = "$API/queries/find-items"
    const val SEARCH = "$API/queries/search"
    const val STATS = "$API/queries/stats"
    const val ASSIGNEES = "$API/queries/assignees"

    const val AGENT_CONNECTED_KEYS = "$API/agents/connected-keys"
    const val AGENT_WHOAMI = "$API/agents/whoami"
    const val AGENT_RULES = "$API/agents/rules"

    const val INBOX_CHANGES = "$API/inbox/changes"
    const val INBOX_ACCEPT_ALL = "$API/inbox/changes/accept-all"

    const val ITEMS = "$API/items"
    const val PROJECTS_LIST = "$API/projects/list"
    const val PROJECTS_MANAGE = "$API/projects/manage"
    const val PROJECTS_UNARCHIVE = "$API/projects/unarchive"
    const val TAGS_LIST = "$API/tags/list"
    const val TAGS_MANAGE = "$API/tags/manage"

    const val RECORDS = "$API/records"
    const val RECORDS_FIND = "$API/records/find"
    const val RECORD_TYPES = "$API/record-types"
    const val RECORD_TYPES_OVERVIEW = "$API/record-types/overview"
    const val RECORD_SEARCH = "$API/record-search"

    fun item(id: String) = "$ITEMS/$id"

    fun itemView(id: String) = "$ITEMS/$id/view"

    fun itemHistory(id: String) = "$ITEMS/$id/history"

    fun itemComments(id: String) = "$ITEMS/$id/comments"

    fun itemAttachments(id: String) = "$ITEMS/$id/attachments"

    fun itemAssignee(id: String) = "$ITEMS/$id/assignee"

    fun itemBodyTask(id: String) = "$ITEMS/$id/body/task"

    fun projectView(id: String) = "$API/projects/$id/view"

    fun attachment(id: String) = "$API/attachments/$id"

    fun attachmentFile(id: String) = "$API/attachments/$id/file"

    fun savedView(id: String) = "$SAVED_VIEWS/$id"

    fun inboxAccept(changeId: Long) = "$INBOX_CHANGES/$changeId/accept"

    fun inboxRevert(changeId: Long) = "$INBOX_CHANGES/$changeId/revert"

    fun record(id: String) = "$RECORDS/$id"
}
