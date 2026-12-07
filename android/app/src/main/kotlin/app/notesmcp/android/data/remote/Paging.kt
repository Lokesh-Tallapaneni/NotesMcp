package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult

/** Stops a server that keeps naming a next cursor from being read forever. */
internal const val MAX_LIST_PAGES = 20

/** The query of one page: its size, and [cursor], the previous page's next_cursor, after the first. */
internal fun pageQuery(limit: Int, cursor: String?): Map<String, String> = buildMap {
    put("limit", limit.toString())
    cursor?.let { put("cursor", it) }
}

/** Reads page after page while the answer names a next cursor, joining each into the pages before it. */
internal suspend fun <D> readAllPages(
    fetch: suspend (String?) -> AppResult<D>,
    nextCursor: (D) -> String?,
    join: (D, D) -> D
): AppResult<D> {
    var merged: D? = null
    var cursor: String? = null
    repeat(MAX_LIST_PAGES) {
        when (val page = fetch(cursor)) {
            is AppResult.Failure -> return page
            is AppResult.Success -> {
                val all = merged?.let { join(it, page.value) } ?: page.value
                merged = all
                cursor = nextCursor(page.value) ?: return AppResult.Success(all)
            }
        }
    }
    return AppResult.Success(checkNotNull(merged))
}
