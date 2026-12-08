package app.notesmcp.android.ui.feature

import android.view.accessibility.AccessibilityNodeInfo
import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.Column
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import app.notesmcp.android.ui.designsystem.components.SwitchRow
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** What TalkBack and uiautomator read: a switch row is checkable, says whether it is on, and carries its label. */
@RunWith(AndroidJUnit4::class)
class SwitchAccessibilityTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    /** The checkable node an accessibility service focuses for [label], read through UiAutomation. */
    private fun switchFor(label: String): AccessibilityNodeInfo {
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        repeat(ATTEMPTS) {
            rule.waitForIdle()
            find(automation.rootInActiveWindow, label)?.let { return it }
            Thread.sleep(WAIT_MS)
        }
        error("No checkable node says \"$label\" in:\n" + dump(automation.rootInActiveWindow))
    }

    // Compose keeps a merged node's label on a child that TalkBack reads with the focused switch.
    private fun find(node: AccessibilityNodeInfo?, label: String): AccessibilityNodeInfo? = when {
        node == null -> null
        node.isCheckable && says(node, label) -> node
        else -> (0 until node.childCount).firstNotNullOfOrNull { find(node.getChild(it), label) }
    }

    private fun says(node: AccessibilityNodeInfo?, label: String): Boolean = node != null &&
        (
            node.contentDescription?.toString() == label ||
                node.text?.toString() == label ||
                (0 until node.childCount).any { says(node.getChild(it), label) }
            )

    private fun dump(node: AccessibilityNodeInfo?, depth: Int = 0): String {
        if (node == null) return ""
        val line = "  ".repeat(depth) + "${node.className} text=${node.text} desc=${node.contentDescription} " +
            "checkable=${node.isCheckable}\n"
        return line + (0 until node.childCount).joinToString("") { dump(node.getChild(it), depth + 1) }
    }

    @Test
    fun aSwitchRowIsCheckableAndSaysWhetherItIsOn() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                Column {
                    SwitchRow("Hold agent edits", checked = true, onCheckedChange = {})
                    SwitchRow("Hold agent deletes", checked = false, onCheckedChange = {})
                }
            }
        }
        val on = switchFor("Hold agent edits")
        assertTrue(on.isChecked)
        val off = switchFor("Hold agent deletes")
        assertTrue(off.isCheckable)
        assertFalse(off.isChecked)
    }

    private companion object {
        const val ATTEMPTS = 20
        const val WAIT_MS = 100L
    }
}
