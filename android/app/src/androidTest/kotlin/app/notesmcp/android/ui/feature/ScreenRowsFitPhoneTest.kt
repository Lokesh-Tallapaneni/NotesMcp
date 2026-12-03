package app.notesmcp.android.ui.feature

import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.format.ChangeGroups
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.Graph
import app.notesmcp.android.domain.model.GraphNode
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.ui.feature.lists.activityRows
import app.notesmcp.android.ui.feature.map.treeRows
import app.notesmcp.android.ui.feature.projects.projectRows
import java.time.ZoneId
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Activity, Projects and Tree rows on a phone: fingertip-sized, with the open count kept. */
@RunWith(AndroidJUnit4::class)
class ScreenRowsFitPhoneTest {
    @get:Rule
    val rule = createComposeRule()

    private val projects = listOf(
        ProjectSummary("p1", "Data", archived = false, openTasks = 2),
        ProjectSummary("p2", "API reliability for the third quarter", archived = false, parentId = "p1", openTasks = 0)
    )

    private fun node(id: String, source: String) =
        GraphNode(id, "Platform handbook $id with a long title", TaskStatus.OPEN, null, null, 0, 0, source)

    @Test
    fun projectRowsFitAPhoneAndKeepTheOpenCount() {
        rule.showRowsOnPhone {
            projectRows(projects, available = true, onCatalog = {}, onCreate = {}, onOpen = {})
        }
        rule.assertClickablesFitAndAreFingerSized()
        rule.onNodeWithText("2 open", substring = true).assertExists()
    }

    @Test
    fun projectRowsStillFitAtDoubleFont() {
        rule.showRowsOnPhone(fontScale = 2f) {
            projectRows(projects, available = true, onCatalog = {}, onCreate = {}, onOpen = {})
        }
        rule.assertClickablesFitAndAreFingerSized()
    }

    @Test
    fun treeRowsWithASourceTagFitAPhone() {
        val graph = Graph(listOf(node("a", "github"), node("b", "local")), emptyList())
        rule.showRowsOnPhone { treeRows(graph, onOpen = {}) }
        rule.assertClickablesFitAndAreFingerSized()
    }

    @Test
    fun treeRowsStillFitAtDoubleFont() {
        val graph = Graph(listOf(node("a", "github"), node("b", "local")), emptyList())
        rule.showRowsOnPhone(fontScale = 2f) { treeRows(graph, onOpen = {}) }
        rule.assertClickablesFitAndAreFingerSized()
    }

    private fun change(id: Long, title: String) = ChangeEntry(
        id, "item-$id", title, "local", "add_item", "You", "2026-11-30T09:00:00Z", emptyList(),
        isAgent = false, review = null, refused = false, needed = null
    )

    private fun activity() = ChangeGroups.group(
        listOf(change(1, "Sanitiser probes with a very long title that must wrap")) +
            (2L..7L).map { change(it, "Item $it") },
        ZoneId.of("UTC")
    )

    @Test
    fun activityRowsFitAPhone() {
        rule.showRowsOnPhone { activityRows(activity(), onOpen = {}) }
        rule.assertClickablesFitAndAreFingerSized()
    }

    @Test
    fun activityRowsStillFitAtDoubleFont() {
        rule.showRowsOnPhone(fontScale = 2f) { activityRows(activity(), onOpen = {}) }
        rule.assertClickablesFitAndAreFingerSized()
    }

    @Test
    fun anEmptyTreeSaysSo() {
        rule.showRowsOnPhone { treeRows(Graph(emptyList(), emptyList()), onOpen = {}) }
        rule.onNodeWithText("No tasks yet.").assertExists()
    }
}
