package app.notesmcp.android.ui.common

import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.sp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** An item page's header word is 20 sp, so the item's own 28 sp title is the page's one big heading. */
@RunWith(AndroidJUnit4::class)
class PageHeaderSizeTest {
    @get:Rule
    val rule = createComposeRule()

    private fun size(text: String): Float {
        val layouts = mutableListOf<TextLayoutResult>()
        rule.onNodeWithText(text).performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        return layouts.first().layoutInput.style.fontSize.value
    }

    @Test
    fun aPageTitleIs28Sp() {
        rule.setContent { AppTheme(dark = false, reduceMotion = true) { PageHeader("Projects") } }
        assertEquals(28.sp.value, size("Projects"))
    }

    @Test
    fun anItemPagesHeaderWordIs20Sp() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                PageHeader("Task", onBack = {}, titleStyle = AppTheme.type.sectionTitle)
            }
        }
        assertEquals(20.sp.value, size("Task"))
    }
}
