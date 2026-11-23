package app.notesmcp.android.ui.feature

import androidx.activity.ComponentActivity
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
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
        rule.runOnUiThread { rule.activity.onBackPressedDispatcher.onBackPressed() }
        rule.waitForIdle()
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
    fun anOpenSheetClaimsTheBackButton() {
        show(initiallyVisible = true)
        rule.waitForIdle()
        assertTrue(rule.activity.onBackPressedDispatcher.hasEnabledCallbacks())
    }
}
