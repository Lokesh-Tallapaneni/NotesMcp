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
import app.notesmcp.android.domain.record.RecordBoardColumn
import app.notesmcp.android.domain.record.RecordColumnRead
import app.notesmcp.android.domain.record.RecordFieldChange
import app.notesmcp.android.domain.record.RecordRefusal
import app.notesmcp.android.domain.record.RecordTableQuery
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class RecordBatchViewModelTest {
    private val deal = RecordTypeDefinition(
        "Deal",
        listOf(
            RecordFieldDef("title", RecordFieldKind.TEXT, required = true),
            RecordFieldDef("stage", RecordFieldKind.ENUM, options = listOf("Lead", "Won")),
            RecordFieldDef("tags", RecordFieldKind.LIST, item = RecordFieldDef("tag", RecordFieldKind.TEXT)),
            RecordFieldDef("owners", RecordFieldKind.REFERENCE, many = true, targetType = "Person")
        ),
        shownFields = listOf("title")
    )

    private class FakeEditor : RecordEditor {
        val calls = mutableListOf<Pair<RecordBatchAction, List<String>>>()
        var answer: (RecordBatchAction, List<String>) -> AppResult<RecordBatchResult> = { action, ids ->
            AppResult.Success(RecordBatchResult(ids.associateWith { previousFor(action) }, emptyList()))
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
            AppResult.Success(listOf(RecordRef("p1", "Ann")))

        override suspend fun board(
            projectId: String,
            definition: RecordTypeDefinition,
            query: RecordTableQuery,
            field: String,
            filters: List<Triple<String, String, Any>>
        ): AppResult<Map<String, RecordBoardColumn>> = AppResult.Failure(AppError.Offline)

        override suspend fun boardColumn(
            projectId: String,
            definition: RecordTypeDefinition,
            query: RecordTableQuery,
            column: RecordColumnRead
        ): AppResult<RecordBoardColumn> = AppResult.Failure(AppError.Offline)

        override suspend fun setField(projectId: String, typeName: String, change: RecordFieldChange) =
            AppResult.Failure(AppError.Offline)

        override suspend fun bulk(
            projectId: String,
            typeName: String,
            action: RecordBatchAction,
            ids: List<String>
        ): AppResult<RecordBatchResult> {
            calls += action to ids
            return answer(action, ids)
        }

        private fun previousFor(action: RecordBatchAction): Map<String, Any?> = when (action) {
            is RecordBatchAction.SetField -> mapOf(action.field to "Lead")
            RecordBatchAction.Archive -> mapOf("archived" to false)
            else -> emptyMap()
        }
    }

    private val editor = FakeEditor()

    @Before
    fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())

    @After
    fun tearDown() = Dispatchers.resetMain()

    private fun model() = RecordBatchViewModel(editor, "p1", "Deal")

    @Test
    fun `a long press picks a record and a second one unpicks it`() {
        val model = model()
        model.toggle("r1", "Acme")
        assertTrue(model.state.value.selecting)
        model.toggle("r1", "Acme")
        assertFalse(model.state.value.selecting)
    }

    @Test
    fun `archiving one record names it, clears the pick and Undo restores it`() {
        val model = model()
        model.toggle("r1", "Acme")
        model.run(RecordBatchAction.Archive)
        val notice = model.state.value.notice as RecordBatchNotice.Done
        assertEquals("Acme", notice.title)
        assertEquals(1, notice.count)
        assertTrue(notice.canUndo)
        assertFalse(model.state.value.selecting)
        model.undo(notice.id)
        assertEquals(RecordBatchAction.Restore to listOf("r1"), editor.calls.last())
    }

    @Test
    fun `a refused record stays picked and the notice says why`() {
        editor.answer = { _, ids ->
            AppResult.Success(
                RecordBatchResult(mapOf(ids.first() to emptyMap()), listOf(RecordRefusal(ids.last(), "In use.")))
            )
        }
        val model = model()
        model.toggle("r1", "Acme")
        model.toggle("r2", "Bolt")
        model.askDelete()
        assertTrue(model.state.value.confirmingDelete)
        model.run(RecordBatchAction.Delete)
        val notice = model.state.value.notice as RecordBatchNotice.Done
        assertEquals(1, notice.refused)
        assertEquals("In use.", notice.refusal)
        assertFalse(notice.canUndo)
        assertEquals(setOf("r2"), model.state.value.selected)
        assertFalse(model.state.value.confirmingDelete)
    }

    @Test
    fun `a failed call keeps the pick and shows the error`() {
        editor.answer = { _, _ -> AppResult.Failure(AppError.Offline) }
        val model = model()
        model.toggle("r1", "Acme")
        model.run(RecordBatchAction.Archive)
        assertEquals(RecordBatchNotice.Failed(1, AppError.Offline), model.state.value.notice)
        assertEquals(setOf("r1"), model.state.value.selected)
        assertFalse(model.state.value.busy)
    }

    @Test
    fun `set field offers single-value fields only and an empty input clears the field`() {
        assertEquals(listOf("title", "stage"), RecordBatchViewModel.settable(deal).map { it.name })
        val model = model()
        model.toggle("r1", "Acme")
        model.openSetField(deal)
        model.choose(deal.fields[1])
        model.applySetField()
        assertEquals(RecordBatchAction.SetField("stage", null) to listOf("r1"), editor.calls.single())
        assertNull(model.state.value.setting)
    }

    @Test
    fun `set field sends the typed value and Undo puts the old one back`() {
        val model = model()
        model.toggle("r1", "Acme")
        model.toggle("r2", "Bolt")
        model.openSetField(deal)
        model.edit(listOf("title"), FieldInput.Text("Renamed"))
        model.applySetField()
        assertEquals(RecordBatchAction.SetField("title", "Renamed"), editor.calls.single().first)
        val notice = model.state.value.notice as RecordBatchNotice.Done
        assertNull(notice.title)
        assertEquals("Renamed", notice.shown)
        assertEquals(2, notice.count)
        model.undo(notice.id)
        assertEquals(RecordBatchAction.SetField("title", "Lead") to listOf("r1", "r2"), editor.calls.last())
    }

    @Test
    fun `nothing matched says so`() {
        editor.answer = { _, _ -> AppResult.Success(RecordBatchResult(emptyMap(), emptyList())) }
        val model = model()
        model.toggle("r1", "Acme")
        model.run(RecordBatchAction.Archive)
        assertTrue(model.state.value.notice is RecordBatchNotice.Nothing)
    }
}
