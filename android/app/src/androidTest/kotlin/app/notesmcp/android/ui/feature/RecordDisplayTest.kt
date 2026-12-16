package app.notesmcp.android.ui.feature

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.RecordFieldDef
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordTypeDefinition
import app.notesmcp.android.domain.record.RecordFilter
import app.notesmcp.android.domain.record.RecordSort
import app.notesmcp.android.domain.record.RecordTableQuery
import app.notesmcp.android.domain.record.RecordView
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.records.RecordDisplayButton
import app.notesmcp.android.ui.feature.records.RecordDisplaySheet
import app.notesmcp.android.ui.feature.records.RecordLayout
import app.notesmcp.android.ui.feature.records.RecordTableSheet
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A record list's views, layout, sort and filters sit behind one Display button that says what is chosen. */
@RunWith(AndroidJUnit4::class)
class RecordDisplayTest {
    @get:Rule
    val rule = createComposeRule()

    private val job = RecordTypeDefinition(
        "Job",
        listOf(
            RecordFieldDef("title", RecordFieldKind.TEXT, required = true),
            RecordFieldDef("status", RecordFieldKind.ENUM, options = listOf("applied", "offer"))
        ),
        shownFields = listOf("title"),
        filterable = mapOf("status" to listOf("eq")),
        sortable = listOf("title")
    )
    private val applied = RecordTableQuery(filters = listOf(RecordFilter("status", "eq", "applied")))
    private val open = RecordView("v1", "Open", applied)
    private val changed = mutableListOf<RecordTableQuery>()
    private val opened = mutableListOf<RecordTableSheet>()
    private val boards = mutableListOf<Boolean>()

    private fun sheet(query: RecordTableQuery) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            RecordDisplaySheet(
                visible = true,
                views = listOf(open),
                definition = job,
                query = query,
                onChange = { changed += it },
                layout = RecordLayout(onBoard = false, field = null, setBoard = { boards += it }, setField = {}),
                onOpen = { opened += it },
                onDismiss = {}
            )
        }
    }

    @Test
    fun theButtonSaysWhatIsChosen() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                RecordDisplayButton(listOf(open), job, RecordTableQuery(), onBoard = false) {}
            }
        }
        rule.onNodeWithText("Display: All · Table").assertIsDisplayed()
    }

    @Test
    fun aSavedViewAndASortAreNamedOnTheButton() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                RecordDisplayButton(listOf(open), job, open.query.copy(sort = null), onBoard = true) {}
            }
        }
        rule.onNodeWithText("Display: Open · Board").assertIsDisplayed()
    }

    @Test
    fun theSheetPicksAViewAndALayout() {
        sheet(RecordTableQuery())
        rule.onNodeWithText("Open").performClick()
        rule.onNodeWithText("Board").performScrollTo().performClick()
        assertEquals(listOf(open.query), changed)
        assertEquals(listOf(true), boards)
    }

    @Test
    fun theSheetOpensSortAndFilterAndRemovesAFilter() {
        sheet(RecordTableQuery(sort = RecordSort("title", false), filters = open.query.filters))
        rule.onNodeWithText("Title ↑").performScrollTo().performClick()
        rule.onNodeWithText("Add filter").performScrollTo().performClick()
        assertEquals(listOf(RecordTableSheet.SORT, RecordTableSheet.FILTER), opened)
        rule.onNodeWithContentDescription("Remove filter Status is applied").performScrollTo().performClick()
        assertEquals(RecordTableQuery(sort = RecordSort("title", false)), changed.last())
    }
}
