package app.notesmcp.android.ui.feature

import android.view.View
import android.view.ViewGroup
import androidx.activity.ComponentActivity
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.core.view.ViewCompat
import androidx.core.view.accessibility.AccessibilityNodeInfoCompat
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.SwitchRow
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** What TalkBack and uiautomator read: a switch row is checkable and says whether it is on. */
@RunWith(AndroidJUnit4::class)
class SwitchAccessibilityTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private fun nodeInfo(description: String): AccessibilityNodeInfoCompat {
        val id = rule.onNodeWithContentDescription(description).fetchSemanticsNode().id
        val composeView = (rule.activity.findViewById<ViewGroup>(android.R.id.content).getChildAt(0) as ViewGroup)
            .getChildAt(0) as View
        var info: AccessibilityNodeInfoCompat? = null
        rule.runOnIdle {
            val delegate = ViewCompat.getAccessibilityDelegate(composeView)!!
            val provider = delegate.getAccessibilityNodeProvider(composeView)!!
            info = provider.createAccessibilityNodeInfo(id)
        }
        return info!!
    }

    @Test
    fun aSwitchRowIsCheckableAndSaysWhetherItIsOn() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                SwitchRow("Hold agent edits", checked = true, onCheckedChange = {})
                SwitchRow("Hold agent deletes", checked = false, onCheckedChange = {})
            }
        }
        val on = nodeInfo("Hold agent edits")
        assertTrue(on.isCheckable)
        assertTrue(on.isChecked)
        val off = nodeInfo("Hold agent deletes")
        assertTrue(off.isCheckable)
        assertFalse(off.isChecked)
    }
}
