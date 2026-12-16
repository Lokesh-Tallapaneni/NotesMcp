package app.notesmcp.android.ui.feature.projects

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.Fab
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A project's actions sit in one ⋮ menu in its header, and the + on its page says what it adds. */
@RunWith(AndroidJUnit4::class)
class ProjectMenuTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun theMenuListsTheFourActionsAndOpensThePickedOne() {
        val opened = mutableListOf<ProjectDialog>()
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                ProjectMenu(available = true, onUnavailable = {}) { opened += it }
            }
        }
        rule.onNodeWithText("Rename").assertDoesNotExist()
        rule.onNodeWithContentDescription("Project actions").performClick()
        listOf("Rename", "Move", "New sub-project", "Archive").forEach { rule.onNodeWithText(it).assertIsDisplayed() }
        rule.onNodeWithText("Archive").performClick()
        assertEquals(listOf(ProjectDialog.ARCHIVE), opened)
    }

    @Test
    fun theAddButtonCanSayWhatItAdds() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                Fab(app.notesmcp.android.R.drawable.ic_plus, "Add task", {}, label = "Add task")
            }
        }
        rule.onNodeWithText("Add task").assertIsDisplayed()
    }
}
