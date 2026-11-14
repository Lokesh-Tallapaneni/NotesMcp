package app.notesmcp.android.ui.feature

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.domain.model.NavCounts
import app.notesmcp.android.ui.common.WindowSize
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.navigation.AppShell
import app.notesmcp.android.ui.navigation.Destination
import app.notesmcp.android.ui.navigation.ShellState
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ShellTest {
    @get:Rule
    val rule = createComposeRule()

    private val selected = mutableListOf<Destination>()
    private var signIns = 0

    private fun shell(
        size: WindowSize,
        connection: ConnectionState = ConnectionState.ONLINE,
        keyRejected: Boolean = false,
        counts: NavCounts? = NavCounts(inbox = 1, tasks = 23, notes = 2, today = 4, sourcesAttention = 0)
    ) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            AppShell(
                state = ShellState(Destination.TASKS, counts, connection, keyRejected),
                onSelect = { selected += it },
                onSignIn = { signIns++ },
                windowSize = size
            ) { AppText("content") }
        }
    }

    private fun assertAllDestinationsAndContent(size: WindowSize) {
        shell(size)
        rule.onNodeWithText("Today").assertIsDisplayed()
        rule.onNodeWithText("Tasks").assertIsDisplayed()
        rule.onNodeWithText("Settings").assertIsDisplayed()
        rule.onNodeWithText("content").assertIsDisplayed()
    }

    @Test
    fun compactShowsEveryDestination() = assertAllDestinationsAndContent(WindowSize.COMPACT)

    @Test
    fun mediumShowsEveryDestination() = assertAllDestinationsAndContent(WindowSize.MEDIUM)

    @Test
    fun expandedShowsEveryDestination() = assertAllDestinationsAndContent(WindowSize.EXPANDED)

    @Test
    fun compactHasTheBottomBarWithBadges() {
        shell(WindowSize.COMPACT)
        rule.onNodeWithText("23").assertIsDisplayed()
        rule.onNodeWithText("4").assertIsDisplayed()
    }

    @Test
    fun theCurrentDestinationIsSelected() {
        shell(WindowSize.COMPACT)
        rule.onNodeWithText("Tasks").assertIsSelected()
    }

    @Test
    fun tappingADestinationReportsIt() {
        shell(WindowSize.MEDIUM)
        rule.onNodeWithText("Settings").performClick()
        assertEquals(listOf(Destination.SETTINGS), selected)
    }

    @Test
    fun expandedShowsTheBrandAndCountsInTheSidebar() {
        shell(WindowSize.EXPANDED)
        rule.onNodeWithText("NotesMCP").assertIsDisplayed()
        rule.onNodeWithText("23").assertIsDisplayed()
    }

    @Test
    fun onlineWithAGoodKeyShowsNoBanner() {
        shell(WindowSize.COMPACT)
        rule.onNodeWithText("offline", substring = true).assertDoesNotExist()
        rule.onNodeWithText("rejected", substring = true).assertDoesNotExist()
    }

    @Test
    fun offlineShowsTheBanner() {
        shell(WindowSize.COMPACT, connection = ConnectionState.OFFLINE)
        rule.onNodeWithText("You're offline. Showing what was saved.").assertIsDisplayed()
    }

    @Test
    fun serverTroubleShowsItsOwnBanner() {
        shell(WindowSize.COMPACT, connection = ConnectionState.SERVER_ERROR)
        rule.onNodeWithText("The server isn't responding. Showing saved data.").assertIsDisplayed()
    }

    @Test
    fun aRejectedKeyOffersSignIn() {
        shell(WindowSize.COMPACT, keyRejected = true)
        rule.onNodeWithText("Your key was rejected. Sign in again.").assertIsDisplayed()
        rule.onNodeWithText("Sign in").performClick()
        assertEquals(1, signIns)
    }

    @Test
    fun zeroCountsDrawNoBadge() {
        shell(WindowSize.COMPACT, counts = NavCounts(0, 0, 0, 0, 0))
        rule.onNodeWithText("0").assertDoesNotExist()
    }
}
