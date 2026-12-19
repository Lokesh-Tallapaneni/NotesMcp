package app.notesmcp.android.ui.common

import android.content.res.Configuration
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performTextInput
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import java.time.Instant
import java.time.LocalTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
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
        // The platform's own short time (its space before PM varies by version), never the 24-hour "16:00".
        val clock = DateTimeFormatter.ofLocalizedTime(
            FormatStyle.SHORT
        ).withLocale(Locale.US).format(LocalTime.of(16, 0))
        rule.onNodeWithText(clock, substring = true).assertExists()
        rule.onNodeWithText("16:00", substring = true).assertDoesNotExist()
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
