package app.notesmcp.android.ui.feature

import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.isToggleable
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import androidx.test.ext.junit.runners.AndroidJUnit4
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
import app.notesmcp.android.domain.record.RecordTableQuery
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.records.RecordFormRoute
import app.notesmcp.android.ui.feature.records.RecordFormViewModel
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class RecordFormInputsTest {
    @get:Rule
    val rule = createComposeRule()

    private val trip = RecordTypeDefinition(
        "Trip",
        listOf(
            RecordFieldDef("remote", RecordFieldKind.BOOLEAN),
            RecordFieldDef("starts_on", RecordFieldKind.DATE),
            RecordFieldDef("stops", RecordFieldKind.LIST, item = RecordFieldDef("i", RecordFieldKind.TEXT))
        ),
        shownFields = emptyList()
    )

    private val sent = mutableListOf<Map<String, FieldInput>>()

    private val editor = object : RecordEditor {
        override suspend fun definition(projectId: String, typeName: String) = AppResult.Success(trip)

        override suspend fun save(
            projectId: String,
            definition: RecordTypeDefinition,
            inputs: Map<String, FieldInput>,
            editing: RecordDetail?
        ): AppResult<RecordSaved> {
            sent += inputs
            return AppResult.Success(RecordSaved("t1", "Trip", true))
        }

        override suspend fun pick(projectId: String, typeName: String, text: String) =
            AppResult.Success(emptyList<RecordRef>())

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

    @Test
    fun aYesNoADateAndAListAreSentAsTheyWereEntered() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                RecordFormRoute(
                    viewModel = RecordFormViewModel(editor, "p1", "Trip", null) {
                        AppResult.Failure(AppError.NotFound)
                    },
                    typeName = "Trip",
                    onBack = {},
                    onSaved = { _, _ -> }
                )
            }
        }
        rule.onNode(isToggleable()).performScrollTo().performClick()
        val typed = rule.onAllNodes(hasSetTextAction())
        typed[0].performTextInput("2026-12-03")
        typed[1].performTextInput("Lisbon")
        rule.onNodeWithText("Save").performClick()
        rule.waitForIdle()
        val inputs = sent.single()
        assertEquals(FieldInput.Flag(true), inputs["remote"])
        assertEquals(FieldInput.Text("2026-12-03"), inputs["starts_on"])
        assertEquals(FieldInput.Text("Lisbon"), inputs["stops"])
    }
}
