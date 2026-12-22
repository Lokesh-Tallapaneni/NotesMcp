package app.notesmcp.android.ui.feature.settings

import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.settings.Palette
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

    private fun show(
        palette: PaletteChoice? = null,
        tabs: TabsChoice? = null,
        state: SettingsUiState = SettingsUiState(account = account)
    ) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            SettingsScreen(
                state,
                {},
                local = LocalSettingsUiState(),
                onLocal = { events += it },
                palette = palette,
                tabs = tabs
            )
        }
    }

    private fun top(text: String): Float =
        rule.onNodeWithText(text).performScrollTo().fetchSemanticsNode().boundsInRoot.top

    @Test
    fun signingOutOfflineSaysTheKeyKeepsWorking() {
        show(state = SettingsUiState(account = account, confirmingSignOut = true, offline = true))
        rule.onNodeWithText("this phone's key will keep working", substring = true).assertExists()
        rule.onNodeWithText("This ends this phone's key", substring = true).assertDoesNotExist()
    }

    @Test
    fun signingOutOnlineSaysTheKeyEnds() {
        show(state = SettingsUiState(account = account, confirmingSignOut = true))
        rule.onNodeWithText("This ends this phone's key", substring = true).assertExists()
    }

    @Test
    fun yourSettingsComeBeforeTheConnection() {
        show()
        val reminders = top("Notifications")
        val lock = top("Security")
        val connection = top("Connection")
        assertTrue("$reminders < $lock < $connection", reminders < lock && lock < connection)
    }

    @Test
    fun theServerZoneLinesUpWithTheRestOfTheConnectionCard() {
        show()
        val zone = rule.onNodeWithText("Server time zone").performScrollTo().fetchSemanticsNode().boundsInRoot.left
        val title = rule.onNodeWithText("Connection").fetchSemanticsNode().boundsInRoot.left
        assertEquals(title, zone, 1f)
    }

    @Test
    fun aPaletteOrTabsThatCannotChangeNowLineUpWithTheirHeading() {
        show(
            palette = PaletteChoice(Palette.GRAPHITE, choose = null),
            tabs = TabsChoice(listOf("today" to "Today"), listOf("today"), choose = null)
        )
        val heading = rule.onNodeWithText("Appearance").performScrollTo().fetchSemanticsNode().boundsInRoot.left
        val palette = rule.onNodeWithText("Palette").fetchSemanticsNode().boundsInRoot.left
        assertEquals(heading, palette, 1f)
        val bar = rule.onAllNodesWithText("Bottom bar")
        bar[1].performScrollTo()
        assertEquals(bar[0].fetchSemanticsNode().boundsInRoot.left, bar[1].fetchSemanticsNode().boundsInRoot.left, 1f)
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
