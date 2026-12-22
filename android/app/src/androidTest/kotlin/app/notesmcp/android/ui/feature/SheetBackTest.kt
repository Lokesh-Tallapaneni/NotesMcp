package app.notesmcp.android.ui.feature

import androidx.activity.ComponentActivity
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.semantics.getOrNull
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.isRoot
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.espresso.Espresso
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class SheetBackTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private var dismissals = 0

    private fun show(initiallyVisible: Boolean): (Boolean) -> Unit {
        lateinit var setVisible: (Boolean) -> Unit
        rule.setContent {
            var visible by remember { mutableStateOf(initiallyVisible) }
            setVisible = { visible = it }
            AppTheme(dark = false, reduceMotion = true) {
                BottomSheet(visible = visible, onDismiss = { dismissals++ }) { AppText("Sheet content") }
            }
        }
        return setVisible
    }

    @Test
    fun theBackButtonDismissesAnOpenSheet() {
        show(initiallyVisible = true)
        rule.onNodeWithText("Sheet content").assertExists()
        Espresso.pressBack()
        rule.waitForIdle()
        assertEquals(1, dismissals)
    }

    @Test
    fun anOpenSheetIsAPaneOfItsOwnAndItsScrimSaysItCloses() {
        show(initiallyVisible = true)
        rule.onNode(SemanticsMatcher.expectValue(SemanticsProperties.PaneTitle, "Bottom sheet")).assertExists()
        rule.onNode(
            hasClickAction() and SemanticsMatcher("labelled Close sheet") {
                it.config.getOrNull(SemanticsActions.OnClick)?.label == "Close sheet"
            }
        ).performClick()
        assertEquals(1, dismissals)
    }

    @Test
    fun aClosedSheetLeavesBackToTheScreenBehindIt() {
        show(initiallyVisible = false)
        rule.waitForIdle()
        assertFalse(rule.activity.onBackPressedDispatcher.hasEnabledCallbacks())
        assertEquals(0, dismissals)
    }

    @Test
    fun anOpenSheetSitsInItsOwnWindowSoTheScreenBehindIsOutOfReach() {
        show(initiallyVisible = true)
        rule.waitForIdle()
        // Back and TalkBack go to the sheet's window, so the activity's own dispatcher is left alone.
        assertFalse(rule.activity.onBackPressedDispatcher.hasEnabledCallbacks())
        assertEquals(2, rule.onAllNodes(isRoot()).fetchSemanticsNodes().size)
    }
}
