package app.notesmcp.android.ui.common

import android.graphics.Bitmap
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class MarkdownViewTest {
    @get:Rule
    val rule = createComposeRule()

    private val opened = mutableListOf<String>()

    private fun show(body: String) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            CompositionLocalProvider(LocalWikiLinks provides { opened += it }) { MarkdownView(body) }
        }
    }

    @Test
    fun aCodeBlockCopiesItsTextWithOneTap() {
        show("Run:\n\n```\nnpm run build\nnpm test\n```")
        rule.onNodeWithContentDescription("Copy code").performClick()
        val clip = androidx.test.platform.app.InstrumentationRegistry.getInstrumentation().targetContext
            .getSystemService(android.content.ClipboardManager::class.java)
        rule.runOnIdle {
            assertEquals("npm run build\nnpm test", clip.primaryClip?.getItemAt(0)?.text.toString())
        }
    }

    @Test
    fun aTableShowsItsHeaderAndCells() {
        show("| Name | Owner |\n|---|---|\n| Ledger | Asha |")
        rule.onNodeWithText("Name").assertIsDisplayed()
        rule.onNodeWithText("Asha").assertIsDisplayed()
    }

    @Test
    fun footnotesAreListedAtTheEnd() {
        show("Fact[^1].\n\n[^1]: The source.")
        rule.onNodeWithText("The source.").assertIsDisplayed()
    }

    @Test
    fun aWikiLinkOpensTheTitleItNames() {
        show("See [[Release plan|the plan]] today.")
        rule.onNodeWithText("See the plan today.").performClick()
        // The tap lands mid-text, on the link, which is the only clickable part.
        assertEquals(listOf("Release plan"), opened)
    }

    private fun showWith(body: String, loader: NoteImageLoader) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            CompositionLocalProvider(LocalNoteImages provides loader) { MarkdownView(body) }
        }
    }

    @Test
    fun aPictureOnItsOwnLineIsDrawnWithItsDescription() {
        val loaded = mutableListOf<String>()
        showWith("![Architecture](https://example.com/a.png)") { url ->
            loaded += url
            Bitmap.createBitmap(40, 20, Bitmap.Config.ARGB_8888)
        }
        rule.waitUntil(timeoutMillis = 5_000) { loaded.isNotEmpty() }
        rule.onNodeWithContentDescription("Architecture").assertIsDisplayed()
        assertEquals(listOf("https://example.com/a.png"), loaded)
    }

    @Test
    fun aPictureThatCannotLoadBecomesALinkNamedByItsDescription() {
        showWith("![Architecture](https://example.com/a.png)") { null }
        rule.waitUntil(timeoutMillis = 5_000) {
            rule.onAllNodesWithText("Architecture").fetchSemanticsNodes().isNotEmpty()
        }
        rule.onNodeWithText("Architecture").assertIsDisplayed()
    }

    @Test
    fun anAttachmentLinkOpensTheFileItNames() {
        val files = mutableListOf<Pair<String, String>>()
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                CompositionLocalProvider(LocalAttachmentLinks provides { id, name -> files += id to name }) {
                    MarkdownView("Read [spec.pdf](attachment:01ABCDEFGHJKMNPQRSTVWXYZ12) first")
                }
            }
        }
        rule.onNodeWithText("Read spec.pdf first").performClick()
        assertEquals(listOf("01ABCDEFGHJKMNPQRSTVWXYZ12" to "spec.pdf"), files)
    }
}
