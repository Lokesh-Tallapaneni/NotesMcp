package app.notesmcp.android.ui.feature

import androidx.activity.ComponentActivity
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.platform.UriHandler
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.click
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.longClick
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.withLink
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.AppRichText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

private const val TAG = "rich"
private const val ADDRESS = "https://example.com/page"

// The system clipboard outlives a test, so each test starts with a marker and reads anything else as a copy.
private const val UNTOUCHED = "nothing copied yet"

/** Holding a link copies its address and does not open it; a quick tap still opens it; plain text copies nothing. */
@RunWith(AndroidJUnit4::class)
class LinkLongPressTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private val opened = mutableListOf<String>()
    private var copied: () -> String? = { null }
    private var clear: () -> Unit = {}

    private fun show(text: AnnotatedString) {
        val handler = object : UriHandler {
            override fun openUri(uri: String) {
                opened += uri
            }
        }
        rule.setContent {
            val clipboard = LocalClipboardManager.current
            copied = { clipboard.getText()?.text.takeUnless { it == UNTOUCHED } }
            clear = { clipboard.setText(AnnotatedString(UNTOUCHED)) }
            AppTheme(dark = false, reduceMotion = true) {
                CompositionLocalProvider(LocalUriHandler provides handler) {
                    AppRichText(text, Modifier.testTag(TAG))
                }
            }
        }
        rule.runOnIdle { clear() }
    }

    private val linkOnly =
        buildAnnotatedString { withLink(LinkAnnotation.Url(ADDRESS)) { append("example page link") } }
    private val plainThenLink = buildAnnotatedString {
        append("a long run of plain words before ")
        withLink(LinkAnnotation.Url(ADDRESS)) { append("the link") }
    }

    @Test
    fun holdingALinkCopiesItsAddressAndDoesNotOpenIt() {
        show(linkOnly)
        rule.onNodeWithTag(TAG).performTouchInput { longClick(center) }
        rule.waitForIdle()
        assertEquals(ADDRESS, copied())
        assertEquals(emptyList<String>(), opened)
    }

    @Test
    fun aQuickTapStillOpensTheLink() {
        show(linkOnly)
        rule.onNodeWithTag(TAG).performTouchInput { click(center) }
        rule.waitForIdle()
        assertEquals(listOf(ADDRESS), opened)
        assertNull(copied())
    }

    @Test
    fun holdingPlainTextCopiesNothing() {
        show(plainThenLink)
        rule.onNodeWithTag(TAG).performTouchInput { longClick(Offset(8f, centerY)) }
        rule.waitForIdle()
        assertNull(copied())
        assertEquals(emptyList<String>(), opened)
    }
}
