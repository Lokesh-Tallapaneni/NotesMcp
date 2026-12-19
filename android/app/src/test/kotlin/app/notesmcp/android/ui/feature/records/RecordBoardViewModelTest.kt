package app.notesmcp.android.ui.feature.records

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.RecordEditor
import app.notesmcp.android.domain.model.RecordDetail
import app.notesmcp.android.domain.model.RecordFieldDef
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordRef
import app.notesmcp.android.domain.model.RecordSaved
import app.notesmcp.android.domain.model.RecordTypeDefinition
import app.notesmcp.android.domain.record.FieldInput
import app.notesmcp.android.domain.record.RecordBatchAction
import app.notesmcp.android.domain.record.RecordBatchResult
import app.notesmcp.android.domain.record.RecordBoard
import app.notesmcp.android.domain.record.RecordBoardCard
import app.notesmcp.android.domain.record.RecordBoardColumn
import app.notesmcp.android.domain.record.RecordColumnRead
import app.notesmcp.android.domain.record.RecordFieldChange
import app.notesmcp.android.domain.record.RecordFilter
import app.notesmcp.android.domain.record.RecordTableQuery
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class RecordBoardViewModelTest {
    private val deal = RecordTypeDefinition(
        "Deal",
        listOf(
            RecordFieldDef("title", RecordFieldKind.TEXT, required = true),
            RecordFieldDef("stage", RecordFieldKind.ENUM, options = listOf("Lead", "Won"))
        ),
        shownFields = listOf("title")
    )

    private class FakeEditor : RecordEditor {
        val reads = mutableListOf<List<Triple<String, String, Any>>>()
        val writes = mutableListOf<Triple<String, String?, String?>>()
        var columns = mapOf("Lead" to listOf(RecordBoardCard("r1", "Acme", null, "v1")))
        var answer: AppResult<String?> = AppResult.Success("v2")

        /** Lead's cursor to a second page, and what reading that page answers (after [gate], when set). */
        var leadNext: String? = null
        var page: AppResult<List<RecordBoardCard>> = AppResult.Success(emptyList())
        var gate: CompletableDeferred<Unit>? = null

        /** The table's filters each board read sent. */
        val boards = mutableListOf<List<Triple<String, String, Any>>>()

        override suspend fun board(
            projectId: String,
            definition: RecordTypeDefinition,
            query: RecordTableQuery,
            field: String,
            filters: List<Triple<String, String, Any>>
        ): AppResult<Map<String, RecordBoardColumn>> {
            boards += filters
            val keys = listOf("Lead", "Won", RecordBoard.NO_VALUE, RecordBoard.OTHER)
            return AppResult.Success(
                keys.associateWith { key ->
                    val cards = RecordBoard.kept(key, columns[key].orEmpty())
                    RecordBoardColumn(cards.size, cards, leadNext.takeIf { key == "Lead" })
                }
            )
        }

        override suspend fun boardColumn(
            projectId: String,
            definition: RecordTypeDefinition,
            query: RecordTableQuery,
            column: RecordColumnRead
        ): AppResult<RecordBoardColumn> {
            reads += column.filters
            val key = column.filters.last().let {
                when (it.second) {
                    "is_empty" -> RecordBoard.NO_VALUE
                    "ne" -> RecordBoard.OTHER
                    else -> it.third as String
                }
            }
            if (column.cursor != null) {
                gate?.await()
                return when (val next = page) {
                    is AppResult.Success -> AppResult.Success(RecordBoardColumn(next.value.size, next.value, null))
                    is AppResult.Failure -> next
                }
            }
            val cards = columns[key].orEmpty()
            return AppResult.Success(RecordBoardColumn(cards.size, cards, leadNext.takeIf { key == "Lead" }))
        }

        override suspend fun setField(
            projectId: String,
            typeName: String,
            change: RecordFieldChange
        ): AppResult<String?> {
            writes += Triple(change.recordId, change.value, change.expectedUpdatedAt)
            return answer
        }

        override suspend fun definition(projectId: String, typeName: String): AppResult<RecordTypeDefinition> =
            AppResult.Failure(AppError.Offline)

        override suspend fun save(
            projectId: String,
            definition: RecordTypeDefinition,
            inputs: Map<String, FieldInput>,
            editing: RecordDetail?
        ): AppResult<RecordSaved> = AppResult.Failure(AppError.Offline)

        override suspend fun pick(projectId: String, typeName: String, text: String) =
            AppResult.Success(emptyList<RecordRef>())

        override suspend fun bulk(
            projectId: String,
            typeName: String,
            action: RecordBatchAction,
            ids: List<String>
        ): AppResult<RecordBatchResult> = AppResult.Failure(AppError.Offline)
    }

    private val editor = FakeEditor()

    @Before
    fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())

    @After
    fun tearDown() = Dispatchers.resetMain()

    private fun shown(query: RecordTableQuery = RecordTableQuery()) =
        RecordBoardViewModel(editor, "p1").also { it.show(deal, query, null) }

    @Test
    fun `the board is one read with the table's filters and a column's next page adds its own`() {
        editor.leadNext = "c2"
        val model = shown(RecordTableQuery(filters = listOf(RecordFilter("title", "contains", "ac"))))
        assertEquals(listOf(listOf(Triple("title", "contains", "ac"))), editor.boards)
        assertTrue(editor.reads.isEmpty())
        model.loadMore("Lead")
        assertEquals(listOf(Triple("title", "contains", "ac"), Triple("stage", "eq", "Lead")), editor.reads.single())
    }

    @Test
    fun `a move sends the version it read, names the column and Undo moves it back`() {
        val model = shown()
        model.move("r1", "Won")
        assertEquals(Triple("r1", "Won", "v1"), editor.writes.single())
        val moved = model.state.value.notice as RecordBoardNotice.Moved
        assertEquals("Won" to "Lead", moved.to to moved.undoTo)
        assertEquals("r1", model.state.value.columns.getValue("Won").cards.single().id)

        model.undo(moved.id)
        assertEquals(Triple("r1", "Lead", "v2"), editor.writes.last())
        assertEquals(null, (model.state.value.notice as RecordBoardNotice.Moved).undoTo)
    }

    @Test
    fun `a card moved out while the next page loads stays out of its old column`() {
        editor.leadNext = "c2"
        val model = shown()
        val gate = CompletableDeferred<Unit>()
        editor.gate = gate
        editor.page = AppResult.Success(listOf(RecordBoardCard("r2", "Globex", null, "v1")))
        model.loadMore("Lead")
        model.move("r1", "Won")
        gate.complete(Unit)
        val columns = model.state.value.columns
        assertEquals(listOf("r2"), columns.getValue("Lead").cards.map { it.id })
        assertEquals(listOf("r1"), columns.getValue("Won").cards.map { it.id })
    }

    @Test
    fun `a page that cannot be read says so`() {
        editor.leadNext = "c2"
        val model = shown()
        editor.page = AppResult.Failure(AppError.Offline)
        model.loadMore("Lead")
        assertEquals(AppError.Offline, (model.state.value.notice as RecordBoardNotice.MoreFailed).error)
        assertEquals(listOf("r1"), model.state.value.columns.getValue("Lead").cards.map { it.id })
    }

    @Test
    fun `a record changed elsewhere stays and the board is read again`() {
        val model = shown()
        editor.answer = AppResult.Failure(AppError.Conflict("changed"))
        model.move("r1", "")
        assertTrue(model.state.value.notice is RecordBoardNotice.Stale)
        assertEquals(2, editor.boards.size)
        assertEquals("r1", model.state.value.columns.getValue("Lead").cards.single().id)
    }

    @Test
    fun `a refused move puts the card back and says why`() {
        val model = shown()
        editor.answer = AppResult.Failure(AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE))
        model.move("r1", "Won")
        assertTrue(model.state.value.notice is RecordBoardNotice.Failed)
        assertEquals(1, model.state.value.columns.getValue("Lead").total)
        assertTrue(model.state.value.columns.getValue("Won").cards.isEmpty())
    }

    @Test
    fun `a record outside the options shows in Other values and Undo puts its own value back`() {
        val stray = RecordBoardCard("r2", "Beta", null, "v1", value = "Lost")
        val blank = RecordBoardCard("r3", "Gamma", null, "v1", value = null)
        editor.columns = mapOf(
            "Lead" to listOf(RecordBoardCard("r1", "Acme", null, "v1", value = "Lead")),
            RecordBoard.NO_VALUE to listOf(blank),
            RecordBoard.OTHER to listOf(stray, blank)
        )
        val model = shown()
        assertEquals(listOf("Lead", "Won", RecordBoard.NO_VALUE, RecordBoard.OTHER), model.state.value.shown)
        assertEquals(setOf("Lead", "Won", RecordBoard.NO_VALUE), model.state.value.targets)
        assertEquals(listOf(stray), model.state.value.columns.getValue(RecordBoard.OTHER).cards)
        assertEquals(1, model.state.value.columns.getValue(RecordBoard.OTHER).total)

        model.move("r2", "Won")
        val moved = model.state.value.notice as RecordBoardNotice.Moved
        model.undo(moved.id)
        assertEquals(Triple("r2", "Lost", "v2"), editor.writes.last())
    }

    @Test
    fun `a move into Other values is refused before it is sent`() {
        val model = shown()
        assertEquals(listOf("Lead", "Won", RecordBoard.NO_VALUE), model.state.value.shown)
        model.move("r1", RecordBoard.OTHER)
        assertTrue(editor.writes.isEmpty())
        val refused = model.state.value.notice as RecordBoardNotice.Refused
        assertEquals(RecordBoard.Refusal.PICK_AN_OPTION, refused.why)
        assertEquals("r1", model.state.value.columns.getValue("Lead").cards.single().id)
    }
}
