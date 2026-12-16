package app.notesmcp.android.ui.feature.settings

import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.settings.SwipeAction
import app.notesmcp.android.domain.model.Account
import app.notesmcp.android.domain.model.KeyScope
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Settings opens on what people change, one topic per section, with the server details last. */
@RunWith(AndroidJUnit4::class)
class SettingsSectionsTest {
    @get:Rule
    val rule = createComposeRule()

    private val events = mutableListOf<LocalSettingsEvent>()
    private val account = Account("https://notes.example", "nm_abc", null, KeyScope.WRITE, null, "UTC")

    private fun show() = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            SettingsScreen(
                SettingsUiState(account = account),
                {},
                local = LocalSettingsUiState(),
                onLocal = { events += it }
            )
        }
    }

    private fun top(text: String): Float =
        rule.onNodeWithText(text).performScrollTo().fetchSemanticsNode().boundsInRoot.top

    @Test
    fun yourSettingsComeBeforeTheConnection() {
        show()
        val reminders = top("Notifications")
        val lock = top("Security")
        val connection = top("Connection")
        assertTrue("$reminders < $lock < $connection", reminders < lock && lock < connection)
    }

    @Test
    fun aSwipeRowListsItsChoicesAndSetsThePickedOne() {
        show()
        rule.onNodeWithText("Swipe right").performScrollTo().performClick()
        rule.onNodeWithText("Nothing").assertExists()
        rule.onNodeWithText("Archive").performClick()
        assertEquals(listOf<LocalSettingsEvent>(LocalSettingsEvent.SetSwipeStart(SwipeAction.ARCHIVE)), events)
    }
}
