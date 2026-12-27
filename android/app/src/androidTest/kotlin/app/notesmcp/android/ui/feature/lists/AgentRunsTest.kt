package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.runtime.Composable
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.domain.model.AgentRun
import app.notesmcp.android.domain.model.RunGroup
import app.notesmcp.android.domain.model.RunPage
import app.notesmcp.android.domain.model.RunStatus
import app.notesmcp.android.domain.model.RunsView
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

internal val noRunLinks = RunLinks({}, {}, {}, {}, { error("not asked") })
internal val noRunActions = RunListActions({}, {}, {}, { AppResult.Success(Unit) })

/** Runs of automations: the rows that open a run or its chat, and the page that starts or skips one. */
@RunWith(AndroidJUnit4::class)
class AgentRunsTest {
    @get:Rule
    val rule = createComposeRule()

    private val now = Instant.now()
    private val waiting = AgentRun(
        "r1", "a1", "Login fails", RunStatus.WAITING, "Waits for you", "Triage bot", null, null, null, 0, null, now
    )
    private val done = waiting.copy(
        id = "r2",
        title = "Typo",
        status = RunStatus.DONE,
        statusText = "Done, 2 changes",
        chatId = "c2"
    )

    private fun show(content: @Composable () -> Unit) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true, content = content)
    }

    @Test
    fun aWaitingRunOpensItsPageAndAStartedOneItsChat() {
        val opened = mutableListOf<String>()
        val actions = RunListActions(
            { opened += "chat $it" },
            { opened += "run $it" },
            { opened += "automation $it" },
            { AppResult.Success(Unit) }
        )
        val view = RunsView(listOf(RunGroup("a1", "Triage", true, 1, 2, null, listOf(waiting, done), 0)), 1)
        val state = ResourceState.Content(view, Freshness.of(now, now), refreshing = false, refreshError = null)
        show { LazyColumn { runList(state, actions) {} } }
        rule.onNodeWithText("2 runs this week").assertIsDisplayed()
        rule.onNodeWithContentDescription("Login fails. Waits for you. Triage bot", substring = true).performClick()
        rule.onNodeWithContentDescription("Typo. Done, 2 changes", substring = true).performClick()
        rule.onNodeWithText("Triage").performClick()
        assertEquals(listOf("run r1", "chat c2", "automation a1"), opened)
    }

    @Test
    fun runAndSkipNameTheRun() {
        val sent = mutableListOf<CatalogAction>()
        val page = RunPage(waiting, "Triage", "Look at it", "", now, now.plusSeconds(23 * 3_600 + 60))
        show { RunAnswer(page, enabled = true) { sent += it } }
        rule.onNodeWithText("Skipped in 23 h if you don't answer").assertIsDisplayed()
        rule.onNodeWithText("Skip").performClick()
        rule.onNodeWithText("Run").performClick()
        assertEquals(
            listOf(CatalogAction.SkipRun("r1", "Login fails"), CatalogAction.StartRun("r1", "Login fails")),
            sent
        )
    }

    @Test
    fun aRunThatNeverStartedRunsAgain() {
        val failed = waiting.copy(status = RunStatus.FAILED, statusText = "Failed: no room")
        var again = 0
        show { RunAnswer(RunPage(failed, "Triage", "Look at it", "", now, null), true, { again++ }) {} }
        rule.onNodeWithText("Failed: no room").assertIsDisplayed()
        rule.onNodeWithText("Run again").performClick()
        assertEquals(1, again)
    }

    @Test
    fun aRunThatEndedHasNothingToAnswer() {
        val skipped = waiting.copy(status = RunStatus.SKIPPED, statusText = "Skipped by you")
        show { RunAnswer(RunPage(skipped, "Triage", "Look at it", "", now, null), enabled = true) {} }
        rule.onNodeWithText("Skipped by you").assertIsDisplayed()
        rule.onNodeWithText("Run").assertDoesNotExist()
    }
}
