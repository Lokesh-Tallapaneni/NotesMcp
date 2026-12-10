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
import app.notesmcp.android.domain.record.RecordBoardCard
import app.notesmcp.android.domain.record.RecordBoardColumn
import app.notesmcp.android.domain.record.RecordColumnRead
import app.notesmcp.android.domain.record.RecordFieldChange
import app.notesmcp.android.domain.record.RecordFilter
import app.notesmcp.android.domain.record.RecordTableQuery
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

        override suspend fun boardColumn(
            projectId: String,
            definition: RecordTypeDefinition,
            query: RecordTableQuery,
            column: RecordColumnRead
        ): AppResult<RecordBoardColumn> {
            reads += column.filters
            val key = column.filters.last().let { if (it.second == "is_empty") "" else it.third as String }
            val cards = columns[key].orEmpty()
            return AppResult.Success(RecordBoardColumn(cards.size, cards, null))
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
    fun `each column is read with the table's filters plus its own value`() {
        shown(RecordTableQuery(filters = listOf(RecordFilter("title", "contains", "ac"))))
        assertEquals(3, editor.reads.size)
        assertTrue(editor.reads.all { it.first() == Triple("title", "contains", "ac") })
        assertEquals(listOf("eq", "eq", "is_empty"), editor.reads.map { it.last().second })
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
    fun `a record changed elsewhere stays and the board is read again`() {
        val model = shown()
        editor.answer = AppResult.Failure(AppError.Conflict("changed"))
        model.move("r1", "")
        assertTrue(model.state.value.notice is RecordBoardNotice.Stale)
        assertEquals(6, editor.reads.size)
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
}
