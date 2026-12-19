package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult

/** Stops a server that keeps naming a next cursor from being read forever. */
internal const val MAX_LIST_PAGES = 20

/** The query of one page: its size, and [cursor], the previous page's next_cursor, after the first. */
internal fun pageQuery(limit: Int, cursor: String?): Map<String, String> = buildMap {
    put("limit", limit.toString())
    cursor?.let { put("cursor", it) }
}

/**
 * Reads up to [maxPages] pages, following each answer's cursor, and joins them. [join] keeps the newer page's cursor,
 * so a read the cap stopped still says there is more and the caller can show it or read on.
 */
internal suspend fun <D> readPages(
    maxPages: Int,
    fetch: suspend (cursor: String?) -> AppResult<D>,
    nextCursor: (D) -> String?,
    join: (D, D) -> D
): AppResult<D> {
    var joined = when (val first = fetch(null)) {
        is AppResult.Failure -> return first
        is AppResult.Success -> first.value
    }
    repeat(maxPages - 1) {
        val cursor = nextCursor(joined) ?: return AppResult.Success(joined)
        when (val page = fetch(cursor)) {
            is AppResult.Failure -> return page
            is AppResult.Success -> joined = join(joined, page.value)
        }
    }
    return AppResult.Success(joined)
}

/** Every page of a whole list, up to [MAX_LIST_PAGES]; a longer one comes back with its cursor still set. */
internal suspend fun <D> readAllPages(
    fetch: suspend (String?) -> AppResult<D>,
    nextCursor: (D) -> String?,
    join: (D, D) -> D
): AppResult<D> = readPages(MAX_LIST_PAGES, fetch, nextCursor, join)
