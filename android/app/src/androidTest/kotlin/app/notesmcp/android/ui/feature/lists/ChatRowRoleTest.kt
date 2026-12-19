package app.notesmcp.android.ui.feature.lists

import androidx.activity.ComponentActivity
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A card that opens something is a button; one that opens nothing is read as text, never a dead tap (MOB-215). */
@RunWith(AndroidJUnit4::class)
class ChatRowRoleTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private fun show(onOpen: (() -> Unit)?) {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                ChatListRow("Reviewer", false, "Reviewer. Read only", Modifier.testTag("row"), onOpen) {}
            }
        }
    }

    @Test
    fun aRowThatOpensSomethingIsAButton() {
        show {}
        val config = rule.onNodeWithTag("row").fetchSemanticsNode().config
        assertTrue(SemanticsActions.OnClick in config)
        assertEquals(Role.Button, config[SemanticsProperties.Role])
    }

    @Test
    fun aRowThatOpensNothingIsNotAButton() {
        show(null)
        val config = rule.onNodeWithTag("row").fetchSemanticsNode().config
        assertFalse(SemanticsActions.OnClick in config)
        assertFalse(SemanticsProperties.Role in config)
    }
}
