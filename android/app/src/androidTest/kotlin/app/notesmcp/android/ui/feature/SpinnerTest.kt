package app.notesmcp.android.ui.feature

import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class SpinnerTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun aButtonWhoseActionIsRunningShowsASpinnerAndIgnoresTaps() {
        var taps = 0
        rule.setContent {
            AppTheme(dark = false, reduceMotion = false) { AppButton("Complete", { taps++ }, loading = true) }
        }
        rule.onNodeWithContentDescription("Working").assertExists()
        rule.onNodeWithText("Complete").performClick()
        assertEquals(0, taps)
    }

    @Test
    fun aButtonThatIsNotBusyHasNoSpinnerAndWorks() {
        var taps = 0
        rule.setContent { AppTheme(dark = false, reduceMotion = false) { AppButton("Complete", { taps++ }) } }
        rule.onNodeWithContentDescription("Working").assertDoesNotExist()
        rule.onNodeWithText("Complete").performClick()
        assertEquals(1, taps)
    }

    @Test
    fun theSpinnerStillShowsWhenAnimationsAreRemoved() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { AppButton("Save", {}, loading = true) }
        }
        rule.onNodeWithContentDescription("Working").assertExists()
    }
}
