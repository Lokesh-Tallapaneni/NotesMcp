package app.notesmcp.android.ui.common

import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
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
}
