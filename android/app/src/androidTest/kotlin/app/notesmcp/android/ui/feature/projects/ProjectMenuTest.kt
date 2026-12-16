package app.notesmcp.android.ui.feature.projects

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.common.PageHeader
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
                HeaderWithMenu { opened += it }
            }
        }
        rule.onNodeWithText("Rename").assertDoesNotExist()
        rule.onNodeWithContentDescription("Project actions").performClick()
        listOf("Rename", "Move", "New sub-project", "Archive").forEach { rule.onNodeWithText(it).assertIsDisplayed() }
        rule.onNodeWithText("Archive").performClick()
        assertEquals(listOf(ProjectDialog.ARCHIVE), opened)
    }

    @Test
    fun theMenuOpensFromTheHeaderOfALoadedProject() {
        val opened = mutableListOf<ProjectDialog>()
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                HeaderWithMenu { opened += it }
            }
        }
        rule.onNodeWithContentDescription("Project actions").performClick()
        rule.onNodeWithText("Rename").performClick()
        assertEquals(listOf(ProjectDialog.RENAME), opened)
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

/** As the project page draws it: the ⋮ in the header row of a loaded list, its sheet outside the list. */
@Composable
private fun HeaderWithMenu(open: (ProjectDialog) -> Unit) {
    var shown by remember { mutableStateOf(false) }
    Box {
        LazyColumn { item { PageHeader("Ledger", end = { ProjectMenuButton { shown = true } }) } }
        ProjectMenu(shown, available = true, onUnavailable = {}, close = { shown = false }, open = open)
    }
}
