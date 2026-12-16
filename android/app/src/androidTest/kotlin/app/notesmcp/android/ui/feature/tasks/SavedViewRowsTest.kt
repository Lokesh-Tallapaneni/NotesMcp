package app.notesmcp.android.ui.feature.tasks

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.task.SavedView
import app.notesmcp.android.domain.task.TaskGroup
import app.notesmcp.android.domain.task.TaskQuery
import app.notesmcp.android.domain.task.TaskTab
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.projects.CatalogEvent
import app.notesmcp.android.ui.feature.projects.CatalogUiState
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Saved views are rows that say what they do, the one in use is ticked, and Rename and Delete sit behind ⋮. */
@RunWith(AndroidJUnit4::class)
class SavedViewRowsTest {
    @get:Rule
    val rule = createComposeRule()

    private val overdue = TaskQuery(tab = TaskTab.OVERDUE, group = TaskGroup.PROJECT)
    private val late = SavedView("v1", "Late work", overdue)
    private val mine = SavedView("v2", "Mine", TaskQuery(mine = true))
    private val events = mutableListOf<TasksUiEvent>()
    private val catalog = mutableListOf<CatalogEvent>()
    private val renamed = mutableListOf<SavedView>()

    private fun show() = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            TaskViewSheet(
                visible = true,
                state = TaskViewSheetState(overdue, listOf(late, mine), CatalogUiState(canWrite = true)),
                onEvent = { events += it },
                onCatalog = { catalog += it },
                onSaveCurrent = {},
                onRename = { renamed += it },
                onClose = {}
            )
        }
    }

    @Test
    fun eachViewSaysWhatItDoesAndTheOneInUseIsTicked() {
        show()
        rule.onNodeWithText("Overdue · Group by: Project").assertIsDisplayed()
        rule.onNodeWithContentDescription("In use: Late work").assertIsDisplayed()
        rule.onNodeWithContentDescription("In use: Mine").assertDoesNotExist()
        rule.onNodeWithText("Delete").assertDoesNotExist()
    }

    @Test
    fun tappingAViewAppliesIt() {
        show()
        rule.onNodeWithText("Mine").performClick()
        assertEquals(TasksUiEvent.ViewApplied(mine.query), events.last())
    }

    @Test
    fun renameIsBehindTheViewsMenu() {
        show()
        rule.onNodeWithContentDescription("Actions for Mine").performClick()
        rule.onNodeWithText("Rename").performClick()
        assertEquals(listOf(mine), renamed)
    }

    @Test
    fun deleteIsBehindTheViewsMenu() {
        show()
        rule.onNodeWithContentDescription("Actions for Late work").performClick()
        rule.onNodeWithText("Delete").performClick()
        assertEquals(CatalogEvent.Run(CatalogAction.DeleteView("v1", "Late work", overdue)), catalog.last())
    }
}
