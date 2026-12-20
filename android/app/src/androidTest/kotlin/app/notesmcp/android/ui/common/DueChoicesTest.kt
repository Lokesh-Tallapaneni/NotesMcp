package app.notesmcp.android.ui.common

import android.content.res.Configuration
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performTextInput
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import java.time.Instant
import java.time.ZoneId
import java.util.Locale
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** The "Due …" button names the typed day and time as the reader's language writes them. */
@RunWith(AndroidJUnit4::class)
class DueChoicesTest {
    @get:Rule
    val rule = createComposeRule()

    private val morning = Instant.parse("2026-11-25T09:00:00Z")

    private fun show(locale: Locale) = rule.setContent {
        val config = Configuration(LocalConfiguration.current).apply { setLocale(locale) }
        CompositionLocalProvider(LocalConfiguration provides config) {
            AppTheme(dark = false, reduceMotion = true) { DueChoices(morning, ZoneId.of("UTC"), false) {} }
        }
    }

    @Test
    fun aTypedTimeIsShownInTheReadersClock() {
        show(Locale.US)
        rule.onNode(hasSetTextAction()).performTextInput("4pm")
        // The space before PM is plain or narrow no-break depending on the formatter and Android version.
        rule.onNode(textWithSpaces("4:00 PM")).assertExists()
        rule.onNodeWithText("16:00", substring = true).assertDoesNotExist()
    }

    private fun textWithSpaces(part: String) = SemanticsMatcher("text contains $part") { node ->
        node.config.getOrElse(SemanticsProperties.Text) { emptyList() }
            .any { it.text.replace(Regex("[\\u00a0\\u202f]"), " ").contains(part) }
    }

    @Test
    fun aDayWithoutATimeShowsOnlyTheDay() {
        show(Locale.UK)
        rule.onNode(hasSetTextAction()).performTextInput("tomorrow")
        rule.onNodeWithText("Due Thu 26 Nov", substring = false).assertExists()
    }

    @Test
    fun aDayCanBeChosenOnACalendar() {
        show(Locale.UK)
        rule.onNodeWithText("Choose on calendar…").assertExists()
    }
}
