package app.notesmcp.android.ui.feature

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.hasScrollAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollToNode
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.domain.model.DayCount
import app.notesmcp.android.domain.model.PinnedNote
import app.notesmcp.android.domain.model.ProjectLoad
import app.notesmcp.android.domain.model.RecentChange
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.model.TodayExtras
import app.notesmcp.android.domain.model.WeekNumbers
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.today.TodayScreen
import app.notesmcp.android.ui.feature.today.TodayUiState
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class TodayExtrasTest {
    @get:Rule
    val rule = createComposeRule()

    private fun task(id: String, title: String) = TaskSummary(
        id = id,
        title = title,
        status = TaskStatus.OPEN,
        daysOverdue = 0,
        dueAt = null,
        done = false,
        projectName = "Getting Started",
        source = "todoist",
        tags = emptyList(),
        priority = null,
        waitingOn = 0,
        holdsUp = 0,
        pending = false
    )

    private fun content(
        holdingUp: List<TaskSummary>,
        withExtras: TodayExtras? = null,
        upcoming: Int = 0
    ) = TodayUiState.Content(
        date = LocalDate.of(2026, 11, 23),
        actNow = listOf(task("a", "Act now task")),
        holdingUp = holdingUp,
        backFromSnooze = emptyList(),
        freshness = Freshness.MinutesAgo(1),
        refreshing = false,
        refreshError = null,
        extras = withExtras,
        upcomingCount = upcoming
    )

    private val extras = TodayExtras(
        byProject = listOf(
            ProjectLoad("Getting Started", open = 14, overdue = 14, waiting = 0, done = 0, projectId = "p1")
        ),
        days = listOf(DayCount("2026-11-22", created = 2, done = 1), DayCount("2026-11-23", created = 3, done = 0)),
        week = WeekNumbers(done = 1, doneLastWeek = 0, overdue = 14, open = 14),
        recent = listOf(RecentChange("edited", "x1", "Recent edit", "2026-11-23T10:00:00+00:00")),
        pinned = listOf(PinnedNote("n1", "Pinned note"))
    )

    private var upcomingOpened = 0
    private var insightsOpened = 0
    private val projectsOpened = mutableListOf<String>()

    private fun show(holdingUp: List<TaskSummary>, withExtras: TodayExtras? = extras, upcoming: Int = 0) =
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                TodayScreen(
                    content(holdingUp, withExtras, upcoming),
                    onEvent = {},
                    onOpenUpcoming = { upcomingOpened++ },
                    onOpenInsights = { insightsOpened++ },
                    onOpenProject = { projectsOpened += it }
                )
            }
        }

    @Test
    fun aGroupWithRowsIsShownWithTheExtrasBelowIt() {
        show(listOf(task("w1", "Waiting on a supplier")))
        rule.onNodeWithText("What's holding things up", substring = true).assertIsDisplayed()
        rule.onNodeWithText("Waiting on a supplier").assertIsDisplayed()
    }

    @Test
    fun anEmptyGroupIsNotDrawnAndTheWeekIsOneTapAway() {
        show(emptyList(), upcoming = 3)
        rule.onNodeWithText("What's holding things up", substring = true).assertDoesNotExist()
        rule.onNodeWithText("Rest of this week").assertDoesNotExist()
        rule.onNodeWithText("See upcoming: 3 due in the next 7 days").performClick()
        assertEquals(1, upcomingOpened)
    }

    @Test
    fun withNothingDueThisWeekThereIsNoSeeUpcoming() {
        show(emptyList())
        rule.onNodeWithText("See upcoming", substring = true).assertDoesNotExist()
    }

    @Test
    fun pinnedNotesAndRecentChangesStayOnNotesAndActivity() {
        show(listOf(task("w1", "Waiting on a supplier")))
        rule.onAllNodes(hasScrollAction()).onFirst().performScrollToNode(hasText("See insights"))
        rule.onNodeWithText("Pinned note").assertDoesNotExist()
        rule.onNodeWithText("Recent edit").assertDoesNotExist()
    }

    @Test
    fun aProjectRowOpensThatProject() {
        show(listOf(task("w1", "Waiting on a supplier")))
        rule.onAllNodes(hasScrollAction()).onFirst().performScrollToNode(hasText("14 open · 14 overdue"))
        rule.onNodeWithText("14 open · 14 overdue").performClick()
        assertEquals(listOf("p1"), projectsOpened)
    }

    @Test
    fun theExtrasAreReachableByScrolling() {
        show(listOf(task("w1", "Waiting on a supplier")))
        rule.onAllNodes(hasScrollAction()).onFirst().performScrollToNode(hasText("See insights"))
        rule.onNodeWithText("See insights").assertIsDisplayed()
    }

    @Test
    fun theChartAndTheWeekLiveOnInsightsNotOnToday() {
        show(listOf(task("w1", "Waiting on a supplier")))
        rule.onAllNodes(hasScrollAction()).onFirst().performScrollToNode(hasText("See insights"))
        rule.onNodeWithText("This week").assertDoesNotExist()
        rule.onNodeWithText("Created vs done", substring = true).assertDoesNotExist()
    }

    @Test
    fun aProjectLoadNamesOnlyTheCountsThatAreNotZero() {
        show(listOf(task("w1", "Waiting on a supplier")))
        rule.onAllNodes(hasScrollAction()).onFirst().performScrollToNode(hasText("See insights"))
        rule.onNodeWithText("14 open · 14 overdue").assertIsDisplayed()
        rule.onNodeWithText("0 waiting", substring = true).assertDoesNotExist()
    }

    @Test
    fun seeInsightsOpensInsights() {
        show(listOf(task("w1", "Waiting on a supplier")))
        rule.onAllNodes(hasScrollAction()).onFirst().performScrollToNode(hasText("See insights"))
        rule.onNodeWithText("See insights").performClick()
        assertEquals(1, insightsOpened)
    }

    @Test
    fun todayWithoutTheExtrasStillShowsItsLists() {
        show(listOf(task("w1", "Waiting on a supplier")), withExtras = null)
        rule.onNodeWithText("Act now task").assertIsDisplayed()
    }

    @Test
    fun listsFromAnEarlierDaySaySo() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                TodayScreen(content(emptyList()).copy(fromEarlierDay = true), onEvent = {})
            }
        }
        rule.onNodeWithText("These lists are from an earlier day", substring = true).assertIsDisplayed()
    }

    @Test
    fun todaysListsHaveNoEarlierDayNotice() {
        show(emptyList())
        rule.onNodeWithText("These lists are from an earlier day", substring = true).assertDoesNotExist()
    }
}
