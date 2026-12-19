package app.notesmcp.android.ui.common

import androidx.activity.ComponentActivity
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollToNode
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.project.ProjectTree
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** The picker composes only the rows in view, and every project can still be reached (MOB-011). */
@RunWith(AndroidJUnit4::class)
class ProjectPickerTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private val picked = mutableListOf<String?>()

    private fun show(count: Int) {
        val projects = List(count) { ProjectSummary("p$it", "Project ${it.toString().padStart(3, '0')}", false) }
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                ProjectPicker(
                    visible = true,
                    title = "Move to",
                    nodes = ProjectTree.ordered(projects),
                    recentIds = emptyList(),
                    onPick = { picked += it },
                    onDismiss = {}
                )
            }
        }
    }

    @Test
    fun aLongListComposesOnlyWhatIsInView() {
        show(PROJECTS)
        rule.onNodeWithText("Project 000").assertExists()
        rule.onNodeWithText("Project 499").assertDoesNotExist()
    }

    @Test
    fun theLastProjectIsReachedByScrollingAndPicked() {
        show(PROJECTS)
        rule.onNodeWithTag(PROJECT_PICKER_LIST).performScrollToNode(hasText("Project 499"))
        rule.onNodeWithText("Project 499").performClick()
        rule.waitForIdle()
        assertEquals(listOf<String?>("p499"), picked)
    }

    private companion object {
        const val PROJECTS = 500
    }
}
