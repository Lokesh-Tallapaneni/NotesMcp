package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.EmptyArchiveRequestDto
import app.notesmcp.android.data.remote.dto.ItemPageDto
import app.notesmcp.android.data.remote.dto.PurgeRequestDto
import kotlinx.serialization.json.JsonElement

/** What emptying the archive must send, so a stray call cannot empty it. */
const val EMPTY_ARCHIVE_CONFIRM = "EMPTY ARCHIVE"

/** Reading the archive and deleting from it for good. */
class ArchiveApi(private val client: ApiClient) {
    /** A page of archived items (the first with the total); the caller drops unarchived ones. */
    suspend fun archived(cursor: String? = null): AppResult<ItemPageDto> =
        client.get(
            Endpoints.FIND_ITEMS,
            archivedQuery(ARCHIVE_PAGE).apply {
                firstWithTotal(cursor)
            },
            ItemPageDto.serializer()
        )

    /** How many items Empty the archive deletes: the archived local ones, since synced ones are kept. */
    suspend fun localCount(): AppResult<Int> {
        val query = archivedQuery(1).apply {
            put("source", "local")
            put("with_total", "true")
        }
        return client.get(Endpoints.FIND_ITEMS, query, ItemPageDto.serializer()).map { it.total ?: it.items.size }
    }

    suspend fun deleteForGood(ids: List<String>): AppResult<Unit> =
        client.post(
            Endpoints.ARCHIVE_PURGE,
            ApiClient.defaultJson.encodeToString(PurgeRequestDto.serializer(), PurgeRequestDto(ids)),
            strategy = JsonElement.serializer()
        ).map { }

    suspend fun empty(): AppResult<Unit> =
        client.post(
            Endpoints.ARCHIVE_PURGE,
            ApiClient.defaultJson.encodeToString(
                EmptyArchiveRequestDto.serializer(),
                EmptyArchiveRequestDto(all = true, confirm = EMPTY_ARCHIVE_CONFIRM)
            ),
            strategy = JsonElement.serializer()
        ).map { }

    private fun archivedQuery(limit: Int): MutableMap<String, String> = mutableMapOf(
        "include_archived" to "true",
        "archived_only" to "true",
        "compact" to "true",
        "order_by" to "updated",
        "order" to "desc",
        "limit" to limit.toString()
    )

    companion object {
        const val ARCHIVE_PAGE = 500
    }
}
