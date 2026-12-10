package app.notesmcp.android.ui.common

import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import app.notesmcp.android.ui.designsystem.tokens.AppTypography
import app.notesmcp.android.ui.designsystem.tokens.MonoFamily
import org.junit.Assert.assertEquals
import org.junit.Test

/** The same roles as the web's .md rules (claudedocs/typography.md), one level below the page title. */
class MarkdownTypeTest {
    private val type = AppTypography()

    @Test
    fun `headings one and two are the heading role, three the subheading, four to six strong body text`() {
        assertEquals(listOf(20, 20, 16, 14, 14, 14), (1..6).map { headingStyle(it, type).fontSize.value.toInt() })
        assertEquals(setOf(FontWeight.Medium), (1..6).map { headingStyle(it, type).fontWeight }.toSet())
    }

    @Test
    fun `a heading is never as large as the title above it`() {
        assertEquals(24.sp, titleStyle(type).fontSize)
        assertEquals(true, (1..6).all { headingStyle(it, type).fontSize < titleStyle(type).fontSize })
    }

    @Test
    fun `code blocks are 14 on 22 and inline code 13, in mono`() {
        assertEquals(14.sp to 22.sp, type.codeBlock.fontSize to type.codeBlock.lineHeight)
        assertEquals(MonoFamily, type.codeBlock.fontFamily)
        assertEquals(13.sp, type.codeInline.fontSize)
    }
}
