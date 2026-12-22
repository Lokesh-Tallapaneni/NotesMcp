package app.notesmcp.android.ui.lock

import androidx.activity.ComponentActivity
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.assertIsFocused
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.junit4.StateRestorationTester
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performImeAction
import androidx.compose.ui.test.performTextInput
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.lock.PinCheck
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** The lock's PIN field: focused on entry, Done unlocks, and the PIN never goes into saved state (MOB-022). */
@RunWith(AndroidJUnit4::class)
class LockPinEntryTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private val checked = mutableListOf<String>()

    private fun pinField() = rule.onNode(hasSetTextAction())

    @Test
    fun theFieldIsFocusedAndDoneOnTheKeyboardChecksThePin() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                LockScreen(LockMode.ENTER_PIN, onUnlock = {}, onCheckPin = {
                    checked += it
                    PinCheck.Wrong(triesLeft = 2)
                })
            }
        }
        pinField().assertIsFocused()
        pinField().performTextInput("4821")
        pinField().performImeAction()
        rule.waitForIdle()
        assertEquals(listOf("4821"), checked)
        rule.onNodeWithText("Wrong PIN", substring = true).assertExists()
    }

    @Test
    fun aTypedPinIsNotRestoredAfterTheActivityIsRecreated() {
        val restore = StateRestorationTester(rule)
        restore.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                LockScreen(LockMode.ENTER_PIN, onUnlock = {}, onCheckPin = { PinCheck.Right })
            }
        }
        pinField().performTextInput("4821")
        restore.emulateSavedInstanceStateRestore()
        val text = pinField().fetchSemanticsNode().config[SemanticsProperties.EditableText].text
        assertEquals("", text)
    }
}
