package app.notesmcp.android.data.repository

import app.notesmcp.android.core.connectivity.ConnectivityMonitor
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.local.ItemEntity
import app.notesmcp.android.data.mapper.toNoteSummary
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.PaletteEntry
import app.notesmcp.android.domain.model.RecordMatches
import app.notesmcp.android.domain.model.SearchResults
import app.notesmcp.android.domain.note.NoteGroups
import kotlinx.coroutines.flow.first

private const val LOCAL_LIMIT = 50

/** The records whose text matches; a server that has none to offer answers with a failure. */
fun interface RecordSearch {
    /** The first page, or the page after [cursor]. */
    suspend fun find(text: String, cursor: String?): AppResult<RecordMatches>
}

interface SearchRepository {
    /** Online: the server's search and Jump entries. Offline: saved tasks and notes, marked as saved data. */
    suspend fun search(text: String): AppResult<SearchResults>

    /** The next page of records matching [text], after the page [cursor] ended. */
    suspend fun moreRecords(text: String, cursor: String): AppResult<RecordMatches>

    /** Saved tasks and notes whose title contains [text], newest first: offline, for picking one. */
    suspend fun savedTitles(text: String, limit: Int): List<NoteSummary>
}

class DefaultSearchRepository(
    private val api: NotesApi,
    /** Saved items whose title matches an escaped LIKE pattern, at most the given number. */
    private val titlesLike: suspend (String, Int) -> List<ItemEntity>,
    private val notes: Resource<List<NoteSummary>>,
    private val connectivity: ConnectivityMonitor,
    private val records: RecordSearch = RecordSearch { _, _ -> AppResult.Success(RecordMatches(emptyList(), 0)) }
) : SearchRepository {
    override suspend fun search(text: String): AppResult<SearchResults> {
        if (!connectivity.isOnline) return AppResult.Success(local(text))
        return when (val found = api.search(text)) {
            is AppResult.Failure -> found
            is AppResult.Success -> {
                val jump = (api.palette(text) as? AppResult.Success)?.value?.items.orEmpty()
                    .map { PaletteEntry(it.kind, it.id, it.label, it.sub, it.href) }
                val matches = (records.find(text, null) as? AppResult.Success)?.value
                AppResult.Success(
                    SearchResults(
                        found.value.items.map {
                            it.toNoteSummary()
                        },
                        jump,
                        fromSavedData = false,
                        records = matches?.hits.orEmpty(),
                        recordsTotal = matches?.total ?: 0,
                        recordsCursor = matches?.nextCursor,
                        hiddenMatches = found.value.hiddenMatches ?: 0,
                        didYouMean = found.value.didYouMean,
                        didYouMeanCount = found.value.didYouMeanCount ?: 0
                    )
                )
            }
        }
    }

    override suspend fun moreRecords(text: String, cursor: String): AppResult<RecordMatches> =
        records.find(text, cursor)

    override suspend fun savedTitles(text: String, limit: Int): List<NoteSummary> =
        titlesLike("%${escapeLike(text.trim())}%", limit)
            .map {
                NoteSummary(
                    it.id,
                    Markdown.plainTitle(it.title),
                    "",
                    it.updatedAt,
                    it.source,
                    it.isTask,
                    it.done,
                    archived = false
                )
            }

    private suspend fun local(text: String): SearchResults {
        val tasks = savedTitles(text, LOCAL_LIMIT)
        val savedNotes = NoteGroups.filter(notes.observe().first()?.value.orEmpty(), text)
        val all = (tasks + savedNotes).distinctBy { it.id }.take(LOCAL_LIMIT)
        return SearchResults(all, emptyList(), fromSavedData = true)
    }

    /** Makes %, _ and the escape character match themselves in a LIKE pattern. */
    private fun escapeLike(text: String): String = buildString {
        text.forEach { char ->
            if (char == '\\' || char == '%' || char == '_') append('\\')
            append(char)
        }
    }
}
