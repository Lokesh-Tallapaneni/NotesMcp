package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.model.ProjectDetail
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.projects.CatalogEvent
import app.notesmcp.android.ui.feature.projects.archivedProject
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** An archived project's items are hidden, so its screen says so and offers Restore instead of figures reading 0. */
@RunWith(AndroidJUnit4::class)
class ArchivedProjectTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun anArchivedProjectSaysItsItemsAreHiddenAndRestores() {
        val sent = mutableListOf<CatalogEvent>()
        val project = ProjectDetail(
            "p1", "Shelved", archived = true, done = 0, total = 0, overdue = 0, waiting = 0, health = null,
            healthReported = false, targetAt = null, daysToTarget = null, updates = emptyList(),
            tasks = emptyList(), notes = emptyList()
        )
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                Box(Modifier.width(360.dp)) {
                    LazyColumn { archivedProject(project, available = true) { sent += it } }
                }
            }
        }
        rule.onNodeWithText("Archived. Its tasks and notes are hidden until you restore it.").assertExists()
        rule.onNodeWithText("0 of 0", substring = true).assertDoesNotExist()
        rule.onNodeWithText("Restore").performClick()
        assertEquals(listOf(CatalogEvent.Run(CatalogAction.UnarchiveProject("p1", "Shelved"))), sent)
    }
}
