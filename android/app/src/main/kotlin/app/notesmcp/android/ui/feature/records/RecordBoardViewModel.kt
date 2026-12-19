package app.notesmcp.android.ui.feature.records

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.RecordEditor
import app.notesmcp.android.domain.model.RecordTypeDefinition
import app.notesmcp.android.domain.record.RecordBoard
import app.notesmcp.android.domain.record.RecordBoardCard
import app.notesmcp.android.domain.record.RecordBoardColumn
import app.notesmcp.android.domain.record.RecordColumnRead
import app.notesmcp.android.domain.record.RecordFieldChange
import app.notesmcp.android.domain.record.RecordFilterValue
import app.notesmcp.android.domain.record.RecordTableQuery
import java.time.ZoneId
import java.time.ZoneOffset
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/** What a move said: [undoTo] is the column Undo puts the card back in, null for a move that was itself an undo. */
sealed interface RecordBoardNotice {
    val id: Long

    data class Moved(
        override val id: Long,
        val cardId: String,
        val title: String,
        val to: String,
        val undoTo: String?,
        /** The value Undo writes back: the card's own, which for "Other values" is none of the options. */
        val undoValue: String? = null
    ) : RecordBoardNotice

    /** A move the board refuses before sending it (into "Other values", or emptying a required field). */
    data class Refused(override val id: Long, val title: String, val field: String, val why: RecordBoard.Refusal) :
        RecordBoardNotice

    /** The record changed elsewhere since the board read it, so it stayed; the board was read again. */
    data class Stale(override val id: Long, val title: String) : RecordBoardNotice

    data class Failed(override val id: Long, val title: String, val error: AppError) : RecordBoardNotice

    /** A column's next page could not be read. */
    data class MoreFailed(override val id: Long, val error: AppError) : RecordBoardNotice
}

data class RecordBoardState(
    /** The enum field the columns are; null until a type with one is shown. */
    val field: String? = null,
    /** Every column read; [shown] are the ones drawn. */
    val keys: List<String> = emptyList(),
    val shown: List<String> = emptyList(),
    /** The shown columns a card may be moved into. */
    val targets: Set<String> = emptySet(),
    val columns: Map<String, RecordBoardColumn> = emptyMap(),
    val loading: Boolean = false,
    val error: AppError? = null,
    val notice: RecordBoardNotice? = null
)

/**
 * The records of one type as a board. Each column is read on its own (the table's filters and search plus its value);
 * a move shows at once and is put back when the server refuses it.
 */
class RecordBoardViewModel(
    private val editor: RecordEditor,
    private val projectId: String,
    private val zone: ZoneId = ZoneOffset.UTC
) : ViewModel() {
    private val mutableState = MutableStateFlow(RecordBoardState())
    val state: StateFlow<RecordBoardState> = mutableState.asStateFlow()

    private var definition: RecordTypeDefinition? = null
    private var query = RecordTableQuery()
    private var nextNotice = 1L

    /** Reads every column for [asked] (or the type's first enum field); does nothing when that is already shown. */
    fun show(type: RecordTypeDefinition, tableQuery: RecordTableQuery, asked: String?) {
        val field = RecordBoard.fieldFor(type, asked) ?: return
        val current = mutableState.value
        val sameBoard = definition == type && query == tableQuery && current.field == field.name
        if (sameBoard && current.error == null) return
        definition = type
        query = tableQuery
        mutableState.update { it.copy(field = field.name, keys = RecordBoard.keys(field)) }
        reload()
    }

    fun reload() {
        val type = definition ?: return
        val field = mutableState.value.field ?: return
        mutableState.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            val keys = mutableState.value.keys
            val pages = keys.map { key -> async { read(type, field, key, null) } }.awaitAll()
            val failure = pages.filterIsInstance<AppResult.Failure>().firstOrNull()
            mutableState.update { state ->
                if (failure != null) {
                    state.copy(loading = false, error = failure.error)
                } else {
                    val read = keys.zip(pages).associate { (key, page) -> key to (page as AppResult.Success).value }
                    val columns = RecordBoard.settled(read)
                    val shown = shownFor(columns)
                    state.copy(loading = false, columns = columns, shown = shown, targets = targetsOf(shown))
                }
            }
        }
    }

    fun loadMore(key: String) {
        val type = definition ?: return
        val field = mutableState.value.field ?: return
        val cursor = mutableState.value.columns[key]?.next ?: return
        viewModelScope.launch {
            when (val page = read(type, field, key, cursor)) {
                // Into the column as it is now: a card moved out while the page loaded stays out.
                is AppResult.Success -> mutableState.update { state ->
                    val column = state.columns[key] ?: return@update state
                    val here = column.cards.mapTo(HashSet()) { it.id }
                    val moved = state.columns.filterKeys {
                        it != key
                    }.values.flatMapTo(HashSet()) { c -> c.cards.map { it.id } }
                    val added = RecordBoard.kept(key, page.value.cards).filter { it.id !in here && it.id !in moved }
                    state.copy(
                        columns =
                        state.columns + (key to column.copy(cards = column.cards + added, next = page.value.next))
                    )
                }
                is AppResult.Failure -> mutableState.update {
                    it.copy(notice = RecordBoardNotice.MoreFailed(nextNotice++, page.error))
                }
            }
        }
    }

    fun move(cardId: String, to: String) {
        val columns = mutableState.value.columns
        val from = RecordBoard.columnOf(columns, cardId) ?: return
        val card = columns.getValue(from).cards.first { it.id == cardId }
        if (from == to) return
        val field = groupField() ?: return
        val why = RecordBoard.refusal(field, to)
        if (why != null) {
            val notice = RecordBoardNotice.Refused(nextNotice++, card.title, field.name, why)
            mutableState.update { it.copy(notice = notice) }
            return
        }
        send(card, from, to, RecordBoard.valueOf(to), undoable = true)
    }

    private fun groupField() = mutableState.value.field?.let { name -> definition?.field(name) }

    private fun shownFor(columns: Map<String, RecordBoardColumn>): List<String> =
        groupField()?.let { RecordBoard.shown(it, columns) }.orEmpty()

    private fun targetsOf(shown: List<String>): Set<String> =
        groupField()?.let { field -> shown.filter { RecordBoard.refusal(field, it) == null }.toSet() }.orEmpty()

    /** Undo of notice [noticeId]: the card goes back where it was, with the version the move left it at. */
    fun undo(noticeId: Long) {
        val moved = mutableState.value.notice as? RecordBoardNotice.Moved ?: return
        val back = moved.undoTo ?: return
        if (moved.id != noticeId) return
        mutableState.update { it.copy(notice = null) }
        val columns = mutableState.value.columns
        val now = RecordBoard.columnOf(columns, moved.cardId) ?: return
        send(columns.getValue(now).cards.first { it.id == moved.cardId }, now, back, moved.undoValue, undoable = false)
    }

    fun dismissNotice(id: Long) = mutableState.update { if (it.notice?.id == id) it.copy(notice = null) else it }

    private fun send(card: RecordBoardCard, from: String, to: String, value: String?, undoable: Boolean) {
        val type = definition ?: return
        val field = mutableState.value.field ?: return
        mutableState.update { state ->
            state.copy(columns = RecordBoard.moved(state.columns, card, from, to).withValue(card.id, value))
        }
        viewModelScope.launch {
            val result = editor.setField(projectId, type.name, RecordFieldChange(card.id, field, value, card.updatedAt))
            when (result) {
                is AppResult.Success -> {
                    val fresh = card.copy(updatedAt = result.value ?: card.updatedAt, value = value)
                    mutableState.update { state ->
                        state.copy(
                            columns = state.columns.mapValues { (_, column) ->
                                column.copy(cards = column.cards.map { if (it.id == card.id) fresh else it })
                            },
                            notice = RecordBoardNotice.Moved(
                                nextNotice++,
                                card.id,
                                card.title,
                                to,
                                from.takeIf { undoable },
                                if (from == RecordBoard.OTHER) card.value else RecordBoard.valueOf(from)
                            )
                        )
                    }
                }
                is AppResult.Failure -> refused(card, from, to, result.error)
            }
        }
    }

    private fun refused(card: RecordBoardCard, from: String, to: String, error: AppError) {
        if (error is AppError.Conflict) {
            mutableState.update { it.copy(notice = RecordBoardNotice.Stale(nextNotice++, card.title)) }
            reload()
            return
        }
        mutableState.update {
            it.copy(
                columns = RecordBoard.moved(it.columns, card, to, from).withValue(card.id, card.value),
                notice = RecordBoardNotice.Failed(nextNotice++, card.title, error)
            )
        }
    }

    private suspend fun read(
        type: RecordTypeDefinition,
        field: String,
        key: String,
        cursor: String?
    ): AppResult<RecordBoardColumn> {
        val filters = query.filters.mapNotNull { filter ->
            val def = type.field(filter.field) ?: return@mapNotNull null
            RecordFilterValue.of(def, filter.value, zone)?.let { Triple(filter.field, filter.op, it) }
        } + type.field(field)?.let { RecordBoard.filters(it, key) }.orEmpty()
        return editor.boardColumn(projectId, type, query, RecordColumnRead(field, filters, cursor))
    }
}

/** A moved card now holds [value], so "Other values" and the stray mark follow it. */
private fun Map<String, RecordBoardColumn>.withValue(cardId: String, value: String?): Map<String, RecordBoardColumn> =
    mapValues { (_, column) ->
        column.copy(cards = column.cards.map { if (it.id == cardId) it.copy(value = value) else it })
    }
