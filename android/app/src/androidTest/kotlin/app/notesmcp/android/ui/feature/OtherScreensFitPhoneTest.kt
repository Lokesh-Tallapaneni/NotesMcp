package app.notesmcp.android.ui.feature

import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.Graph
import app.notesmcp.android.domain.model.GraphNode
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.model.ReviewContent
import app.notesmcp.android.domain.model.SourceSummary
import app.notesmcp.android.domain.model.TagSummary
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.task.Upcoming
import app.notesmcp.android.ui.feature.lists.archiveRows
import app.notesmcp.android.ui.feature.lists.sourceRows
import app.notesmcp.android.ui.feature.lists.tagRows
import app.notesmcp.android.ui.feature.map.mapRows
import app.notesmcp.android.ui.feature.projects.CatalogUiState
import app.notesmcp.android.ui.feature.projects.archivedRows
import app.notesmcp.android.ui.feature.review.AlsoWaiting
import app.notesmcp.android.ui.feature.review.ReviewActionsUiState
import app.notesmcp.android.ui.feature.review.reviewSections
import app.notesmcp.android.ui.feature.search.idleRows
import app.notesmcp.android.ui.feature.upcoming.upcomingRows
import java.time.LocalDate
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

private const val LONG = "Finalize the regional distributor contract before the end of the quarter"

/** The remaining list screens on a phone: rows are fingertip-sized at normal and double text. */
@RunWith(AndroidJUnit4::class)
class OtherScreensFitPhoneTest {
    @get:Rule
    val rule = createComposeRule()

    private val admin = CatalogUiState(canWrite = true, canAdmin = true)

    private val task = TaskSummary(
        id = "t1",
        title = LONG,
        status = TaskStatus.OVERDUE,
        daysOverdue = 3,
        dueAt = "2026-11-27T09:00:00Z",
        done = false,
        projectName = "Payments revamp",
        source = "github",
        tags = listOf("backend", "ops", "risk"),
        priority = null,
        waitingOn = 1,
        holdsUp = 0,
        pending = false
    )

    private val source = SourceSummary("github", "acme/web", true, 40, "green", null, false, 120)

    private val change = ChangeEntry(
        1, "i1", LONG, "local", "add_item", "You", "2026-11-30T09:00:00Z", emptyList(),
        isAgent = false, review = null, refused = false, needed = null
    )

    private fun show(rows: LazyListScope.() -> Unit) {
        rule.showRowsOnPhone(rows = rows)
        rule.assertClickablesFitAndAreFingerSized()
    }

    private fun showDouble(rows: LazyListScope.() -> Unit) {
        rule.showRowsOnPhone(fontScale = 2f, rows = rows)
        rule.assertClickablesFitAndAreFingerSized()
    }

    private val tags: LazyListScope.() -> Unit = {
        tagRows(listOf(TagSummary("backend", 7), TagSummary(LONG, 12)), newButton = {}, onOpen = {}, onManage = {})
    }

    private val sources: LazyListScope.() -> Unit = {
        sourceRows(listOf(source, source.copy(name = "notion", error = LONG, health = "red")), admin, {})
    }

    private val archive: LazyListScope.() -> Unit = {
        val note = NoteSummary("n1", LONG, "preview", "2026-11-20T09:00:00Z", "local", false, false, true)
        archiveRows(listOf(note, note.copy(id = "n2", isTask = true)), {}, {})
    }

    private val map: LazyListScope.() -> Unit = {
        val blocked = GraphNode("a", LONG, TaskStatus.WAITING, null, null, 0, 1, "github")
        val blocker = GraphNode("b", "Sign it", TaskStatus.OPEN, null, null, 0, 0, "local")
        mapRows(Graph(listOf(blocked, blocker), listOf("b" to "a")), onOpen = {})
    }

    private val upcoming: LazyListScope.() -> Unit = {
        val days = listOf(LocalDate.of(2026, 12, 1) to listOf(task.copy(id = "t2")))
        upcomingRows(Upcoming(listOf(task), days, emptyList()), "Overdue", "Later", { it.toString() }, onOpen = {})
    }

    private val inbox: LazyListScope.() -> Unit = {
        reviewSections(
            ReviewContent(listOf(change)),
            onOpen = {},
            review = ReviewActionsUiState(),
            onReview = {},
            elsewhere = AlsoWaiting(agents = 12, sources = 3)
        )
    }

    @Test
    fun tagRowsFit() = show(tags)

    @Test
    fun tagRowsFitAtDoubleFont() = showDouble(tags)

    @Test
    fun sourceRowsFit() = show(sources)

    @Test
    fun sourceRowsFitAtDoubleFont() = showDouble(sources)

    @Test
    fun archiveRowsFit() = show(archive)

    @Test
    fun archiveRowsFitAtDoubleFont() = showDouble(archive)

    @Test
    fun archivedProjectRowsFit() = show {
        archivedRows(listOf(ProjectSummary("p1", LONG, archived = true)), available = true, onCatalog = {})
    }

    @Test
    fun recentSearchesFit() = show { idleRows(listOf("export", LONG), onPick = {}, onJump = {}) }

    @Test
    fun mapRowsFit() = show(map)

    @Test
    fun mapRowsFitAtDoubleFont() = showDouble(map)

    @Test
    fun upcomingRowsFit() = show(upcoming)

    @Test
    fun upcomingRowsFitAtDoubleFont() = showDouble(upcoming)

    @Test
    fun reviewRowsFit() = show(inbox)

    @Test
    fun reviewRowsFitAtDoubleFont() = showDouble(inbox)
}
