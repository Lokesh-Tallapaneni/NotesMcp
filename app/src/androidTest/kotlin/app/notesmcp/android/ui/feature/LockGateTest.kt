package app.notesmcp.android.ui.feature

import androidx.activity.ComponentActivity
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.lock.LockGate
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class LockGateTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private var locked by mutableStateOf(false)
    private val screenChanges = mutableIntStateOf(0)

    private fun show() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                LockGate(
                    locked = locked,
                    lockScreen = { AppText("Locked") },
                    app = {
                        var screen by rememberSaveable { mutableStateOf("Today") }
                        AppText("On $screen")
                        AppButton("Go to Tasks", {
                            screen = "Tasks"
                            screenChanges.intValue++
                        })
                    }
                )
            }
        }
    }

    @Test
    fun unlockingReturnsToTheScreenTheUserWasOn() {
        show()
        rule.onNodeWithText("Go to Tasks").performClick()
        rule.onNodeWithText("On Tasks").assertExists()
        rule.runOnUiThread { locked = true }
        rule.onNodeWithText("Locked").assertExists()
        rule.runOnUiThread { locked = false }
        rule.onNodeWithText("On Tasks").assertExists()
    }

    @Test
    fun theAppIsNotShownWhileLocked() {
        locked = true
        show()
        rule.onNodeWithText("Locked").assertExists()
        rule.onNodeWithText("On Today").assertDoesNotExist()
    }

    @Test
    fun aFreshStartWithoutTheLockOpensOnToday() {
        show()
        rule.onNodeWithText("On Today").assertExists()
    }
}
