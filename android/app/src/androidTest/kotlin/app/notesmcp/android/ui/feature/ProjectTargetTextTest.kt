package app.notesmcp.android.ui.feature

import androidx.compose.foundation.text.BasicText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.projects.targetText
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A project's target is a day, written as the web writes it: "30 Jan (45 days left)", "(today)", "(3 days past)". */
@RunWith(AndroidJUnit4::class)
class ProjectTargetTextTest {
    @get:Rule
    val rule = createComposeRule()

    private fun show(days: Int?) {
        rule.setContent { AppTheme(dark = false, reduceMotion = true) { BasicText(targetText(TARGET, days)) } }
    }

    @Test
    fun aTargetAheadIsTheDayAndTheDaysLeftWithNoClockTime() {
        show(45)
        rule.onNodeWithText("30 Jan (45 days left)", substring = true).assertExists()
        rule.onNodeWithText(":00", substring = true).assertDoesNotExist()
    }

    @Test
    fun aTargetThatIsTodaySaysToday() {
        show(0)
        rule.onNodeWithText("30 Jan (today)", substring = true).assertExists()
    }

    @Test
    fun aTargetThatHasPassedCountsTheDaysPast() {
        show(-3)
        rule.onNodeWithText("30 Jan (3 days past)", substring = true).assertExists()
    }

    private companion object {
        const val TARGET = "2027-01-30T12:00:00Z"
    }
}
