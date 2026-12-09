package app.notesmcp.android.ui.feature

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.task.SectionKey
import app.notesmcp.android.domain.task.TaskSection
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.tasks.BatchUiState
import app.notesmcp.android.ui.feature.tasks.taskSections
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A group header never passes off the loaded part of a cut-off list as the whole group, as on the web. */
@RunWith(AndroidJUnit4::class)
class TaskGroupCountTest {
    @get:Rule
    val rule = createComposeRule()

    private fun task(n: Int) = TaskSummary(
        id = "t$n",
        title = "Task $n",
        status = TaskStatus.OPEN,
        daysOverdue = 0,
        dueAt = null,
        done = false,
        projectName = null,
        source = "local",
        tags = emptyList(),
        priority = null,
        waitingOn = 0,
        holdsUp = 0,
        pending = false
    )

    private fun show(partial: Boolean) = rule.setContent {
        val sections = listOf(TaskSection(SectionKey.Project(null), (1..3).map(::task)))
        AppTheme(dark = false, reduceMotion = true) {
            LazyColumn { taskSections(sections, BatchUiState(), {}, {}, partial = partial) }
        }
    }

    @Test
    fun aWholeListCountsTheGroup() {
        show(partial = false)
        rule.onNodeWithText("3").assertExists()
    }

    @Test
    fun aCutOffListSaysTheCountIsWhatIsLoaded() {
        show(partial = true)
        rule.onNodeWithText("3 loaded").assertExists()
    }
}
