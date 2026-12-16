package app.notesmcp.android.ui.feature

import android.graphics.Bitmap
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.requiredWidth
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.domain.attachment.AttachmentKind
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.attachment.AttachmentPreview
import app.notesmcp.android.ui.feature.attachment.AttachmentScreen
import app.notesmcp.android.ui.feature.attachment.AttachmentUiState
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class AttachmentScreenTest {
    @get:Rule
    val rule = createComposeRule()

    private val file = File("/dev/null")
    private val tabletPane = 1200.dp
    private val wholePane = 0.95f
    private var retries = 0
    private val opened = mutableListOf<File>()

    private fun show(name: String, kind: AttachmentKind, state: AttachmentUiState) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            AttachmentScreen(name, kind, state, onBack = {
            }, onRetry = { retries++ }, onOpenWith = { opened += it }, onShare = {})
        }
    }

    @Test
    fun downloadingSaysSo() {
        show("spec.pdf", AttachmentKind.PDF, AttachmentUiState.Downloading(0.4f))
        rule.onNodeWithContentDescription("Downloading…").assertIsDisplayed()
    }

    @Test
    fun aFailedDownloadOffersTryAgain() {
        show("spec.pdf", AttachmentKind.PDF, AttachmentUiState.Failed(AppError.Offline))
        rule.onNodeWithText("Try again").performClick()
        assertEquals(1, retries)
    }

    @Test
    fun htmlIsShownAsTextWithAWarningAndNeverRendered() {
        val html = AttachmentPreview.Text(listOf("<script>alert(1)</script>"), truncated = false, markup = true)
        show("page.html", AttachmentKind.MARKUP, AttachmentUiState.Ready(file, html))
        rule.onNodeWithText("Shown as text", substring = true).assertIsDisplayed()
        rule.onNodeWithText("<script>alert(1)</script>").assertIsDisplayed()
    }

    @Test
    fun aFileWithoutAPreviewOffersOpenWithAndShare() {
        show("report.docx", AttachmentKind.OTHER, AttachmentUiState.Ready(file, AttachmentPreview.Card()))
        rule.onNodeWithText("No preview for this kind of file.").assertIsDisplayed()
        rule.onNodeWithContentDescription("Share").assertIsDisplayed()
        rule.onNodeWithText("Open with").performClick()
        assertEquals(listOf(file), opened)
    }

    @Test
    fun openWithAndShareSitInTheHeaderSoAPreviewKeepsItsHeight() {
        val text = AttachmentPreview.Text(listOf("id,name"), truncated = false, markup = false)
        show("data.csv", AttachmentKind.TEXT, AttachmentUiState.Ready(file, text))
        rule.onNodeWithText("Open with").assertDoesNotExist()
        rule.onNodeWithContentDescription("Share").assertIsDisplayed()
        rule.onNodeWithContentDescription("Open with").performClick()
        assertEquals(listOf(file), opened)
    }

    @Test
    fun anImageUsesTheWholePaneOnATablet() {
        val image = AttachmentPreview.Image(Bitmap.createBitmap(400, 300, Bitmap.Config.ARGB_8888))
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                Box(Modifier.requiredWidth(tabletPane)) {
                    AttachmentScreen(
                        "photo.png",
                        AttachmentKind.IMAGE,
                        AttachmentUiState.Ready(file, image),
                        onBack = {},
                        onRetry = {},
                        onOpenWith = {},
                        onShare = {}
                    )
                }
            }
        }
        val picture = rule.onNodeWithContentDescription("Attached image. Pinch to zoom.")
        val width = picture.fetchSemanticsNode().boundsInRoot.width
        val pane = with(rule.density) { tabletPane.toPx() }
        assertTrue("$width of $pane", width > pane * wholePane)
    }

    @Test
    fun aCutTextFileSaysOnlyTheStartIsShown() {
        val text = AttachmentPreview.Text(listOf("id,name", "1,alpha"), truncated = true, markup = false)
        show("data.csv", AttachmentKind.TEXT, AttachmentUiState.Ready(file, text))
        rule.onNodeWithText("Showing the first 256 KB", substring = true).assertIsDisplayed()
    }
}
