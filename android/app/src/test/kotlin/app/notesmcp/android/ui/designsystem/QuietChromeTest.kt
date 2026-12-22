package app.notesmcp.android.ui.designsystem

import java.io.File
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Badges share one shape, tags sit on the 4 dp grid, and colour (not weight) marks a mention or unread chat. */
class QuietChromeTest {
    private val ui = File("src/main/kotlin/app/notesmcp/android/ui")

    private fun read(file: String) = File(ui, file).readText().replace("\r\n", "\n")

    private fun body(file: String, start: String): String {
        val text = read(file)
        return text.substring(text.indexOf(start)).substringBefore("\n}\n")
    }

    @Test
    fun `the needs-you badge has the small corners every other badge has`() {
        val badge = body("feature/lists/AgentChatsScreen.kt", "internal fun NeedsYouBadge(")
        assertTrue(badge.contains("Radii.small"))
        assertFalse(badge.contains("Radii.full"))
    }

    @Test
    fun `source tags have 4 dp sides on the composed and the drawn row alike`() {
        assertFalse(read("designsystem/components/SourceTag.kt").contains("horizontal = 5.dp"))
        assertTrue(read("designsystem/components/FlatListRow.kt").contains("TAG_PADDING_X = Spacing.xs"))
    }

    @Test
    fun `an unread chat title and a mention keep the text's weight`() {
        assertFalse(read("feature/lists/AgentChatsScreen.kt").contains("FontWeight.SemiBold"))
        val mention = read("common/MarkdownView.kt").substringAfter("span.mention != null ->")
            .substringBefore("append(span.text)")
        assertFalse(mention.contains("fontWeight"))
    }
}
