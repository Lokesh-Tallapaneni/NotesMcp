package app.notesmcp.android.ui.feature.lists

import androidx.activity.ComponentActivity
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onLast
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.remote.ErrorMapper
import app.notesmcp.android.domain.model.NewAgentForm
import app.notesmcp.android.domain.model.RuntimeChoice
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * An agent a phone may not create (a runtime that runs commands without asking, or full access) is refused by the
 * server with 403 local_only; the dialog shows the server's own sentence, not a generic error.
 */
@RunWith(AndroidJUnit4::class)
class NewAgentLocalOnlyTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private val form = NewAgentForm(
        runtimes = listOf(RuntimeChoice("hermes", "Hermes", true, null, listOf("read-only", "edit"))),
        fullHere = false,
        workdirs = emptyList(),
        workdirExample = "/srv/project"
    )

    @Test
    fun aLocalOnlyRefusalShowsTheServersSentence() {
        val sentence = "Hermes runs commands without asking, so only this computer can create it."
        val refusal = ErrorMapper.fromResponse(
            403,
            """{"code":"local_only","message":"$sentence","details":{}}""",
            null
        )
        val input = NewAgentInput(form = { AppResult.Success(form) }, create = { AppResult.Failure(refusal) })
        rule.setContent { AppTheme(dark = false, reduceMotion = true) { NewAgentDialog(input, {}, {}) } }
        rule.waitUntil(TIMEOUT) { rule.onAllNodesWithText("Hermes").fetchSemanticsNodes().isNotEmpty() }
        // The first text field is the name and the last the working folder.
        val fields = rule.onAllNodes(hasSetTextAction())
        fields.onFirst().performTextInput("Runner")
        fields.onLast().performTextInput("/srv/project")
        rule.onNodeWithText("Create agent").performClick()
        rule.waitUntil(TIMEOUT) { rule.onAllNodesWithText(sentence).fetchSemanticsNodes().isNotEmpty() }
    }

    private companion object {
        const val TIMEOUT = 5_000L
    }
}
