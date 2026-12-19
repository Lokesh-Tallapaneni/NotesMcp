package app.notesmcp.android.ui.designsystem

import androidx.activity.ComponentActivity
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.assert
import androidx.compose.ui.test.assertIsOff
import androidx.compose.ui.test.assertIsOn
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.CheckboxRow
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A checkbox with words toggles from the words too and is one TalkBack stop (MOB-217). */
@RunWith(AndroidJUnit4::class)
class CheckboxRowTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    @Test
    fun tappingTheWordsTogglesItAndItIsOneCheckbox() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                var on by remember { mutableStateOf(false) }
                CheckboxRow("Allow http", on, { on = it }, hint = "Only on your own network")
            }
        }
        val checkboxes = SemanticsMatcher.expectValue(SemanticsProperties.Role, Role.Checkbox)
        assertEquals(1, rule.onAllNodes(checkboxes).fetchSemanticsNodes().size)
        rule.onNode(checkboxes).assertIsOff()
        rule.onNodeWithText("Only on your own network", useUnmergedTree = true).performClick()
        rule.onNode(checkboxes).assertIsOn()
        // The words belong to the checkbox itself, so TalkBack has one stop, not the box and then the words.
        assertEquals(1, rule.onAllNodesWithText("Allow http").fetchSemanticsNodes().size)
        rule.onNodeWithText("Allow http").assert(checkboxes)
    }
}
