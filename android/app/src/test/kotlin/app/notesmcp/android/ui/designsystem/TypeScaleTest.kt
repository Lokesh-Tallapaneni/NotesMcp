package app.notesmcp.android.ui.designsystem

import app.notesmcp.android.ui.designsystem.tokens.AppTypography
import org.junit.Assert.assertEquals
import org.junit.Test

/** Every interface role sits on the one scale, 12 / 13 / 14 / 16 / 20 / 28 sp, as the web's ds.css does. */
class TypeScaleTest {
    private val type = AppTypography()
    private val scale = setOf(12, 13, 14, 16, 20, 28)

    @Test
    fun `no role is set outside the scale`() {
        val roles = mapOf(
            "pageTitle" to type.pageTitle, "sectionTitle" to type.sectionTitle, "dialogTitle" to type.dialogTitle,
            "reading" to type.reading, "body" to type.body, "bodyStrong" to type.bodyStrong, "button" to type.button,
            "tabSelected" to type.tabSelected, "secondary" to type.secondary, "caption" to type.caption,
            "captionLabel" to type.captionLabel, "heading" to type.heading, "subheading" to type.subheading,
            "stat" to type.stat, "number" to type.number, "mono" to type.mono, "codeBlock" to type.codeBlock,
            "codeInline" to type.codeInline
        )
        val off = roles.filterValues { it.fontSize.value.toInt() !in scale }.keys
        assertEquals(emptySet<String>(), off)
    }

    @Test
    fun `a chosen tab is 500, never the 600 that put weight on every screen`() {
        assertEquals(androidx.compose.ui.text.font.FontWeight.Medium, type.tabSelected.fontWeight)
    }

    @Test
    fun `a dialog title is 20 on 28, between the page title and body text`() {
        assertEquals(20f to 28f, type.dialogTitle.fontSize.value to type.dialogTitle.lineHeight.value)
    }
}
