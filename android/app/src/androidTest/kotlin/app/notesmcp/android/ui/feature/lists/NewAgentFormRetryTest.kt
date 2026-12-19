package app.notesmcp.android.ui.feature.lists

import androidx.activity.ComponentActivity
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.model.NewAgentForm
import app.notesmcp.android.domain.model.RuntimeChoice
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A New agent form that failed to load is read again with Retry, not by closing the dialog (MOB-212). */
@RunWith(AndroidJUnit4::class)
class NewAgentFormRetryTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private val form = NewAgentForm(
        runtimes = listOf(RuntimeChoice("claude", "Claude Code", true, null, listOf("read-only", "edit"))),
        fullHere = false,
        workdirs = emptyList(),
        workdirExample = "/srv/project"
    )

    @Test
    fun retryReadsTheFormAgain() {
        var reads = 0
        val input = NewAgentInput(
            form = {
                reads++
                if (reads == 1) AppResult.Failure(AppError.ServerNotAnswering) else AppResult.Success(form)
            },
            create = { AppResult.Success("a1") }
        )
        rule.setContent { AppTheme(dark = false, reduceMotion = true) { NewAgentDialog(input, {}, {}) } }
        rule.onNodeWithText("Retry").performClick()
        rule.waitUntil(TIMEOUT) { rule.onAllNodesWithText("Claude Code").fetchSemanticsNodes().isNotEmpty() }
        assertEquals(2, reads)
        rule.onNodeWithText("Create agent").assertIsEnabled()
        assertEquals(0, rule.onAllNodesWithText("Retry").fetchSemanticsNodes().size)
    }

    private companion object {
        const val TIMEOUT = 5_000L
    }
}
