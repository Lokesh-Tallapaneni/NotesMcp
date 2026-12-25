package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.requiredWidth
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotSelected
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.RecordRuleError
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
import app.notesmcp.android.domain.record.RecordTableQuery
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.records.MATCHES_TAG
import app.notesmcp.android.ui.feature.records.RECORD_FORM_TAG
import app.notesmcp.android.ui.feature.records.RecordFormRoute
import app.notesmcp.android.ui.feature.records.RecordFormViewModel
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class RecordFormScreenTest {
    @get:Rule
    val rule = createComposeRule()

    private val job = RecordTypeDefinition(
        "Job",
        listOf(
            RecordFieldDef("title", RecordFieldKind.TEXT, required = true),
            RecordFieldDef("status", RecordFieldKind.ENUM, options = listOf("applied", "offer")),
            RecordFieldDef("company", RecordFieldKind.REFERENCE, targetType = "Company"),
            RecordFieldDef("tags", RecordFieldKind.LIST, item = RecordFieldDef("i", RecordFieldKind.TEXT)),
            RecordFieldDef("applied_on", RecordFieldKind.DATE)
        ),
        shownFields = listOf("title")
    )

    private class FakeEditor(private val definition: RecordTypeDefinition) : RecordEditor {
        var result: AppResult<RecordSaved> = AppResult.Success(RecordSaved("r1", "Backend", true))
        val sent = mutableListOf<Map<String, FieldInput>>()

        override suspend fun definition(projectId: String, typeName: String) = AppResult.Success(definition)

        override suspend fun save(
            projectId: String,
            definition: RecordTypeDefinition,
            inputs: Map<String, FieldInput>,
            editing: RecordDetail?
        ): AppResult<RecordSaved> {
            sent += inputs
            return result
        }

        var matches = emptyList<RecordRef>()

        override suspend fun pick(projectId: String, typeName: String, text: String) = AppResult.Success(matches)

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
        ): AppResult<RecordBatchResult> = AppResult.Failure(AppError.Offline)
    }

    private val editor = FakeEditor(job)
    private val saved = mutableListOf<RecordSaved>()

    private fun show(frame: Modifier = Modifier.fillMaxSize()) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            Box(frame) { form() }
        }
    }

    @Composable
    private fun form() {
        RecordFormRoute(
            viewModel = RecordFormViewModel(editor, "p1", "Job", null) { AppResult.Failure(AppError.NotFound) },
            typeName = "Job",
            onBack = {},
            onSaved = { record, _ -> saved += record }
        )
    }

    @Test
    fun saveAndCancelStayOnScreenUnderALongForm() {
        show(Modifier.width(600.dp).height(360.dp))
        rule.onNodeWithText("Save").assertIsDisplayed()
        rule.onNodeWithText("Cancel").assertIsDisplayed()
    }

    @Test
    fun onAWideScreenTheFormIsNoWiderThanItsColumn() {
        // Wider than the test screen: requiredWidth lays it out at a tablet width all the same.
        show(Modifier.requiredWidth(1000.dp).height(700.dp))
        val bounds = rule.onNodeWithTag(RECORD_FORM_TAG).getUnclippedBoundsInRoot()
        val width = bounds.right - bounds.left
        assertTrue("form is $width wide", width <= 480.dp)
    }

    @Test
    fun everyFieldOfTheTypeGetsAnInputItsKindCallsFor() {
        show()
        rule.onNodeWithText("New job").assertIsDisplayed()
        rule.onNodeWithText("Title *").assertIsDisplayed()
        rule.onNodeWithText("applied").assertExists()
        rule.onNodeWithText("offer").assertExists()
        rule.onNodeWithText("Find company").assertExists()
        rule.onNodeWithText("One per line").assertExists()
        rule.onNodeWithText("YYYY-MM-DD").assertExists()
    }

    @Test
    fun whatIsTypedIsSentUntouchedWhenSaveIsTapped() {
        show()
        rule.onAllNodes(hasSetTextAction())[0].performTextInput("Backend")
        rule.onNodeWithText("offer").performScrollTo().performClick()
        rule.onNodeWithText("Save").performClick()
        rule.waitForIdle()
        assertEquals(FieldInput.Text("Backend"), editor.sent.single()["title"])
        assertEquals(FieldInput.Text("offer"), editor.sent.single()["status"])
        assertEquals(listOf(RecordSaved("r1", "Backend", true)), saved)
    }

    @Test
    fun theChosenOptionSaysItIsSelected() {
        show()
        rule.onNodeWithText("offer").performScrollTo().assertIsNotSelected().performClick()
        rule.waitForIdle()
        rule.onNodeWithText("offer").assertIsSelected()
        rule.onNodeWithText("applied").assertIsNotSelected()
    }

    @Test
    fun anEditCountsAsUnsavedBeforeTheNextFrame() {
        val told = mutableListOf<Boolean>()
        val model = RecordFormViewModel(editor, "p1", "Job", null) { AppResult.Failure(AppError.Offline) }
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                RecordFormRoute(
                    viewModel = model,
                    typeName = "Job",
                    onBack = {},
                    onSaved = { _, _ -> },
                    onUnsaved = { told += it }
                )
            }
        }
        val offer = rule.onNodeWithText("offer")
        offer.performScrollTo()
        rule.waitForIdle()
        rule.mainClock.autoAdvance = false
        offer.performSemanticsAction(SemanticsActions.OnClick)
        assertEquals(true, rule.runOnUiThread { told.lastOrNull() })
    }

    @Test
    fun aStoredChoiceThatLeftTheListIsShownAndCanBeChosenBack() {
        val stored = RecordDetail(
            id = "r1", title = "Backend", projectId = "p1", projectName = "Jobs", typeName = "Job",
            fields = emptyList(), references = emptyList(), referencedBy = emptyList(), links = emptyList(),
            violations = emptyList(), definition = job,
            values = mapOf("title" to "Backend", "status" to "legacy"), picked = emptyMap()
        )
        val model = RecordFormViewModel(editor, "p1", "Job", "r1") { AppResult.Success(stored) }
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                RecordFormRoute(viewModel = model, typeName = "Job", onBack = {}, onSaved = { _, _ -> })
            }
        }
        val old = rule.onNodeWithText("legacy (not an option any more)")
        old.performScrollTo().assertIsSelected()
        rule.onNodeWithText("offer").performClick()
        rule.waitForIdle()
        old.assertIsNotSelected().performClick()
        rule.waitForIdle()
        old.assertIsSelected()
        rule.onNodeWithText("Save").performClick()
        rule.waitForIdle()
        assertEquals(emptyMap<String, FieldInput>(), editor.sent.single())
    }

    @Test
    fun theServersSentenceAppearsUnderTheFieldItRefused() {
        editor.result = AppResult.Failure(
            AppError.RecordRejected(listOf(RecordRuleError("title", "required", null, null, emptyList())))
        )
        show()
        rule.onNodeWithText("Save").performClick()
        rule.waitForIdle()
        rule.onNodeWithText("Title is required.").assertExists()
        assertEquals(emptyList<RecordSaved>(), saved)
    }

    @Test
    fun aLongRefusalAtLargeTextNeverPushesSaveOrCancelOffAShortScreen() {
        // Breaks on fields this form has no place for are said once, above the buttons, joined into one message.
        editor.result = AppResult.Failure(
            AppError.RecordRejected(
                (1..8).map { RecordRuleError("gone_field_$it", "required", null, null, emptyList()) }
            )
        )
        // 360 dp tall is a phone on its side; 200 dp is what is left with the keyboard open. The box takes the real
        // keyboard's room itself, so an emulator that shows a soft keyboard does not shrink the form a second time.
        val height = mutableStateOf(360.dp)
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                CompositionLocalProvider(LocalDensity provides Density(LocalDensity.current.density, fontScale = 2f)) {
                    Box(Modifier.width(600.dp).height(height.value).consumeWindowInsets(WindowInsets.ime)) { form() }
                }
            }
        }
        rule.onAllNodes(hasSetTextAction())[0].performTextInput("Backend")
        rule.onNodeWithText("Save").performClick()
        rule.waitForIdle()
        rule.onNodeWithText("Gone field 1", substring = true).assertExists()
        for (tall in listOf(360.dp, 200.dp)) {
            height.value = tall
            rule.waitForIdle()
            rule.onNodeWithText("Save").assertIsDisplayed()
            rule.onNodeWithText("Cancel").assertIsDisplayed()
        }
    }

    private fun inList(title: String) = hasText(title) and hasAnyAncestor(hasTestTag(MATCHES_TAG))

    private fun match(title: String) = rule.onNode(inList(title))

    private fun listShows(title: String) = rule.onAllNodes(inList(title)).fetchSemanticsNodes().isNotEmpty()

    @Test
    fun aReferenceSearchListsItsMatchesAndChecksTheRecordAlreadyPicked() {
        editor.matches = listOf(RecordRef("c1", "Acme"), RecordRef("c2", "Globex"))
        show()
        val companySearch = rule.onAllNodes(hasSetTextAction())[1]
        companySearch.performScrollTo().performTextInput("o")
        rule.waitUntil(TIMEOUT_MS) { listShows("Globex") }
        match("Acme").assertIsNotSelected().performClick()
        rule.waitForIdle()
        // A pick closes the list; searching again shows it with the pick checked, not offered as new.
        companySearch.performTextInput("o")
        rule.waitUntil(TIMEOUT_MS) { listShows("Globex") }
        match("Acme").assertIsSelected()
        match("Globex").assertIsNotSelected()
    }

    private companion object {
        const val TIMEOUT_MS = 5_000L
    }
}
