package app.notesmcp.android.ui.feature.records

import androidx.lifecycle.SavedStateHandle
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.RecordRuleError
import app.notesmcp.android.data.repository.RecordEditor
import app.notesmcp.android.domain.format.RecordSentences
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
import app.notesmcp.android.domain.record.RecordTableQuery
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class RecordFormViewModelTest {
    private val job = RecordTypeDefinition(
        "Job",
        listOf(
            RecordFieldDef("title", RecordFieldKind.TEXT, required = true),
            RecordFieldDef("company", RecordFieldKind.REFERENCE, targetType = "Company")
        ),
        shownFields = listOf("title")
    )

    private class FakeEditor(private val definition: AppResult<RecordTypeDefinition>) : RecordEditor {
        var saveResult: AppResult<RecordSaved> = AppResult.Success(RecordSaved("r9", "Backend", true))
        var matches: AppResult<List<RecordRef>> = AppResult.Success(emptyList())
        val searched = mutableListOf<String>()
        val sent = mutableListOf<Pair<Map<String, FieldInput>, RecordDetail?>>()

        var onDefinition: () -> Unit = {}

        override suspend fun definition(projectId: String, typeName: String): AppResult<RecordTypeDefinition> {
            onDefinition()
            return definition
        }

        override suspend fun save(
            projectId: String,
            definition: RecordTypeDefinition,
            inputs: Map<String, FieldInput>,
            editing: RecordDetail?
        ): AppResult<RecordSaved> {
            sent += inputs to editing
            return saveResult
        }

        override suspend fun pick(projectId: String, typeName: String, text: String): AppResult<List<RecordRef>> {
            searched += text
            return matches
        }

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
        ): AppResult<RecordBatchResult> = AppResult.Success(RecordBatchResult(emptyMap(), emptyList()))
    }

    private fun detail() = RecordDetail(
        id = "r1",
        title = "Backend",
        projectId = "p1",
        projectName = "Jobs",
        typeName = "Job",
        fields = emptyList(),
        references = emptyList(),
        referencedBy = emptyList(),
        links = emptyList(),
        violations = emptyList(),
        definition = job,
        values = mapOf("title" to "Backend"),
        picked = mapOf("company" to listOf(RecordRef("c1", "Acme")))
    )

    private val editor = FakeEditor(AppResult.Success(job))
    private val main = UnconfinedTestDispatcher()

    @Before
    fun setUp() = Dispatchers.setMain(main)

    @After
    fun tearDown() = Dispatchers.resetMain()

    private fun model(recordId: String? = null, load: AppResult<RecordDetail> = AppResult.Success(detail())) =
        RecordFormViewModel(editor, "p1", "Job", recordId) { load }

    @Test
    fun `a new record starts with empty inputs for the type's fields`() {
        val state = model().state.value
        assertEquals(job, state.definition)
        assertEquals(FieldInput.Text(""), state.inputs["title"])
        assertEquals(FieldInput.Picked(), state.inputs["company"])
        assertNull(state.editing)
    }

    @Test
    fun `an existing record starts with its stored values and picked records`() {
        val state = model("r1").state.value
        assertEquals(FieldInput.Text("Backend"), state.inputs["title"])
        assertEquals(FieldInput.Picked(listOf(RecordRef("c1", "Acme"))), state.inputs["company"])
        assertEquals("r1", state.editing?.id)
    }

    @Test
    fun `the record is read before its type, so a rename in between makes the save stale`() {
        val reads = mutableListOf<String>()
        editor.onDefinition = { reads += "type" }
        RecordFormViewModel(editor, "p1", "Job", "r1") {
            reads += "record"
            AppResult.Success(detail())
        }

        assertEquals(listOf("record", "type"), reads)
    }

    @Test
    fun `the form counts as changed only once an input differs from how it opened`() {
        val model = model("r1")
        assertFalse(model.state.value.changed)
        model.edit(listOf("title"), FieldInput.Text("Backend lead"))
        assertTrue(model.state.value.changed)
        model.edit(listOf("title"), FieldInput.Text("Backend"))
        assertFalse(model.state.value.changed)
    }

    @Test
    fun `a definition that cannot be read shows the load error and no form`() {
        val failing = FakeEditor(AppResult.Failure(AppError.Offline))
        val model = RecordFormViewModel(failing, "p1", "Job", null) { AppResult.Success(detail()) }
        assertEquals(AppError.Offline, model.state.value.loadError)
        assertNull(model.state.value.definition)
    }

    @Test
    fun `an edit refused because the record changed elsewhere says so in the web's words`() {
        val model = model("r1")
        editor.saveResult = AppResult.Failure(AppError.Conflict("stale"))
        model.submit()
        assertEquals(RecordSentences.STALE_FORM, model.state.value.formMessage)
        assertNull(model.state.value.error)
    }

    @Test
    fun `typing replaces one input and clears that field's error`() {
        val model = model()
        editor.saveResult = AppResult.Failure(
            AppError.RecordRejected(listOf(RecordRuleError("title", "required", null, null, emptyList())))
        )
        model.submit()
        assertEquals("Title is required.", model.state.value.fieldErrors["title"])
        model.edit(listOf("title"), FieldInput.Text("x"))
        assertEquals(FieldInput.Text("x"), model.state.value.inputs["title"])
        assertNull(model.state.value.fieldErrors["title"])
    }

    @Test
    fun `a saved record is reported once and the form stops saving`() {
        val model = model()
        model.edit(listOf("title"), FieldInput.Text("Backend"))
        model.submit()
        assertEquals(RecordSaved("r9", "Backend", true), model.state.value.saved)
        assertFalse(model.state.value.saving)
        model.savedShown()
        assertNull(model.state.value.saved)
    }

    @Test
    fun `empty required fields are pointed out once, and a second save sends the record as it is`() {
        val model = model()
        model.submit()
        assertTrue(editor.sent.isEmpty())
        assertEquals("Title is required.", model.state.value.fieldErrors["title"])
        assertEquals(RecordSentences.MISSING_REQUIRED, model.state.value.formMessage)
        model.submit()
        assertEquals(1, editor.sent.size)
    }

    @Test
    fun `an edit is sent with the record being changed`() {
        val model = model("r1")
        model.submit()
        assertEquals("r1", editor.sent.single().second?.id)
    }

    @Test
    fun `rejections go under their field and the rest reads as one form message`() {
        val model = model()
        model.edit(listOf("title"), FieldInput.Text("a"))
        editor.saveResult = AppResult.Failure(
            AppError.RecordRejected(
                listOf(
                    RecordRuleError("title", "required", null, null, emptyList()),
                    RecordRuleError("title", "min_length", "3", "a", emptyList()),
                    RecordRuleError("surprise", "unknown_field", null, null, emptyList())
                )
            )
        )
        model.submit()
        assertEquals("Title is required. Title needs at least 3 characters.", model.state.value.fieldErrors["title"])
        assertEquals("Surprise is not a field of this type.", model.state.value.formMessage)
        assertNull(model.state.value.saved)
    }

    @Test
    fun `each refused save takes the form to its first field in error, like the web`() {
        val model = model()
        assertEquals(0, model.state.value.refusals)
        model.submit()
        assertEquals(1, model.state.value.refusals)
        assertEquals("title", model.state.value.firstInError)
        editor.saveResult = AppResult.Failure(
            AppError.RecordRejected(listOf(RecordRuleError("title", "min_length", "3", "a", emptyList())))
        )
        model.submit()
        assertEquals(2, model.state.value.refusals)
        assertEquals("title", model.state.value.firstInError)
    }

    @Test
    fun `a refusal with no field in error has nowhere to go`() {
        val model = model("r1")
        editor.saveResult = AppResult.Failure(AppError.Conflict("stale"))
        model.submit()
        assertEquals(1, model.state.value.refusals)
        assertNull(model.state.value.firstInError)
    }

    @Test
    fun `an error that is not about a rule is kept for the form to explain`() {
        val model = model()
        model.edit(listOf("title"), FieldInput.Text("a"))
        editor.saveResult = AppResult.Failure(AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE))
        model.submit()
        assertEquals(AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE), model.state.value.error)
        assertFalse(model.state.value.saving)
    }

    @Test
    fun `searching a reference field lists matches and picking one sets the input`() {
        val model = model()
        editor.matches = AppResult.Success(listOf(RecordRef("c1", "Acme")))
        model.search("company", "ac")
        main.scheduler.advanceUntilIdle()
        assertEquals(FieldMatches(listOf(RecordRef("c1", "Acme"))), model.state.value.matches["company"])
        model.edit(listOf("company"), FieldInput.Picked(listOf(RecordRef("c1", "Acme"))))
        assertNotNull(model.state.value.inputs["company"])
        assertNull(model.state.value.matches["company"])
    }

    @Test
    fun `typing quickly sends one search, for the last text`() {
        val model = model()
        listOf("a", "ac", "acm", "acme").forEach { model.search("company", it) }
        main.scheduler.advanceUntilIdle()
        assertEquals(listOf("acme"), editor.searched)
    }

    @Test
    fun `a search that cannot reach the server says so instead of no matches`() {
        val model = model()
        editor.matches = AppResult.Failure(AppError.Offline)
        model.search("company", "ac")
        main.scheduler.advanceUntilIdle()
        assertEquals(FieldMatches(emptyList(), AppError.Offline), model.state.value.matches["company"])
    }

    @Test
    fun `picking a record drops the search still waiting`() {
        val model = model()
        editor.matches = AppResult.Success(listOf(RecordRef("c1", "Acme")))
        model.search("company", "ac")
        model.edit(listOf("company"), FieldInput.Picked(listOf(RecordRef("c1", "Acme"))))
        main.scheduler.advanceUntilIdle()
        assertTrue(editor.searched.isEmpty())
        assertNull(model.state.value.matches["company"])
    }

    @Test
    fun `a record that already breaks rules opens with each one at its field`() {
        val broken = detail().copy(
            violations = listOf(
                RecordRuleError("title", "max_length", "5", "Backend", emptyList()),
                RecordRuleError("budget", "unknown_field", null, null, emptyList())
            )
        )
        val state = model("r1", AppResult.Success(broken)).state.value
        assertEquals(mapOf("title" to "Title can have at most 5 characters."), state.fieldErrors)
        assertEquals("Budget is not a field of this type.", state.formMessage)
    }

    private fun formIn(handle: SavedStateHandle, load: AppResult<RecordDetail>, from: FakeEditor = editor) =
        RecordFormViewModel(from, "p1", "Job", "r1", savedState = handle) { load }

    /** What the system hands the next process: the same keys and values in a new handle. */
    private fun afterProcessDeath(handle: SavedStateHandle) =
        SavedStateHandle(handle.keys().associateWith { handle.get<Any>(it) })

    @Test
    fun `typed values and picks come back after the app is killed, still counted as unsaved`() {
        val handle = SavedStateHandle()
        val before = formIn(handle, AppResult.Success(detail()))
        before.edit(listOf("title"), FieldInput.Text("Backend lead"))
        before.edit(listOf("company"), FieldInput.Picked(listOf(RecordRef("c2", "Globex"))))
        val after = formIn(afterProcessDeath(handle), AppResult.Success(detail())).state.value
        assertEquals(FieldInput.Text("Backend lead"), after.inputs["title"])
        assertEquals(FieldInput.Picked(listOf(RecordRef("c2", "Globex"))), after.inputs["company"])
        assertTrue(after.changed)
    }

    @Test
    fun `a form brought back keeps the version it was typed on, so a change made meanwhile is a conflict`() {
        val handle = SavedStateHandle()
        formIn(handle, AppResult.Success(detail().copy(updatedAt = "v1")))
            .edit(listOf("title"), FieldInput.Text("Backend lead"))
        val after = formIn(afterProcessDeath(handle), AppResult.Success(detail().copy(updatedAt = "v2")))
        after.submit()
        assertEquals("v1", editor.sent.single().second?.updatedAt)
    }

    @Test
    fun `a form that cannot be read again after the app is killed still counts as unsaved`() {
        val handle = SavedStateHandle()
        formIn(handle, AppResult.Success(detail())).edit(listOf("title"), FieldInput.Text("Backend lead"))
        val after = formIn(afterProcessDeath(handle), AppResult.Failure(AppError.Offline))
        assertTrue(after.state.value.changed)
    }

    @Test
    fun `a saved form leaves nothing typed behind`() {
        val handle = SavedStateHandle()
        val model = formIn(handle, AppResult.Success(detail()))
        model.edit(listOf("title"), FieldInput.Text("Backend lead"))
        model.submit()
        assertFalse(model.state.value.changed)
        assertFalse(formIn(afterProcessDeath(handle), AppResult.Success(detail())).state.value.changed)
    }

    @Test
    fun `an edit sends only the fields the person changed`() {
        val model = model("r1")
        model.edit(listOf("title"), FieldInput.Text("Backend lead"))
        model.submit()
        assertEquals(mapOf("title" to FieldInput.Text("Backend lead")), editor.sent.single().first)
    }

    @Test
    fun `a required field left as it is stored is not called empty`() {
        val model = model("r1")
        model.edit(listOf("company"), FieldInput.Picked())
        model.submit()
        assertEquals(setOf("company"), editor.sent.single().first.keys)
    }
}
