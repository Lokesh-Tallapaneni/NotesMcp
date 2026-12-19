package app.notesmcp.android.ui.feature.projects

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.ProjectDetail
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** On a project's own page its task rows leave out the project's name, which the title already says. */
@RunWith(AndroidJUnit4::class)
class ProjectTaskRowsTest {
    @get:Rule
    val rule = createComposeRule()

    private val task = TaskSummary(
        id = "t1",
        title = "Book the electrician",
        status = TaskStatus.OPEN,
        daysOverdue = 0,
        dueAt = null,
        done = false,
        projectName = "Home renovation",
        source = "local",
        tags = listOf("errand"),
        priority = null,
        waitingOn = 1,
        holdsUp = 0,
        pending = false
    )

    private val project = ProjectDetail(
        id = "p1", name = "Home renovation", archived = false, done = 0, total = 1, overdue = 0, waiting = 1,
        health = null, healthReported = false, targetAt = null, daysToTarget = null, updates = emptyList(),
        tasks = listOf(task), notes = emptyList()
    )

    @Test
    fun aTaskRowOnItsProjectsPageDoesNotNameTheProject() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                LazyColumn { projectTasks(project, onOpenItem = {}, selection = null) }
            }
        }
        assertEquals(0, rule.onAllNodesWithText("Home renovation", substring = true).fetchSemanticsNodes().size)
        rule.onNodeWithText("waits on 1 · #errand", substring = true, useUnmergedTree = true).assertExists()
    }
}
