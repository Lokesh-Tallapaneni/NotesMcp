package app.notesmcp.android.ui.feature

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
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
        destination: Destination = Destination.TASKS,
        connection: ConnectionState = ConnectionState.ONLINE,
        keyRejected: Boolean = false,
        counts: NavCounts? = NavCounts(inbox = 1, tasks = 23, notes = 2, today = 4, sourcesAttention = 0)
    ) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            AppShell(
                state = ShellState(destination, counts, connection, keyRejected),
                onSelect = { selected += it },
                onSignIn = { signIns++ },
                windowSize = size
            ) { AppText("content") }
        }
    }

    @Test
    fun compactBarShowsTheFourMainDestinationsAndMenu() {
        shell(WindowSize.COMPACT)
        listOf("Today", "Inbox", "Tasks", "Notes", "Menu").forEach { rule.onNodeWithText(it).assertIsDisplayed() }
        rule.onNodeWithText("content").assertIsDisplayed()
    }

    @Test
    fun theMenuSheetHoldsEverythingElse() {
        shell(WindowSize.COMPACT)
        rule.onNodeWithText("Menu").performClick()
        listOf("Upcoming", "Projects", "Tags", "Activity", "Agents", "Sources", "Archive", "Search", "Settings")
            .forEach { rule.onNodeWithText(it).performScrollTo().assertIsDisplayed() }
    }

    @Test
    fun choosingFromTheMenuReportsItAndClosesTheSheet() {
        shell(WindowSize.COMPACT)
        rule.onNodeWithText("Menu").performClick()
        rule.onNodeWithText("Archive").performScrollTo().performClick()
        assertEquals(listOf(Destination.ARCHIVE), selected)
    }

    @Test
    fun aScreenOutsideTheBarHighlightsMenu() {
        shell(WindowSize.COMPACT, destination = Destination.ARCHIVE)
        rule.onNodeWithText("Menu").assertIsSelected()
    }

    @Test
    fun mediumRailListsEveryDestination() {
        shell(WindowSize.MEDIUM)
        Destination.entries.forEach { rule.onNodeWithText(label(it)).performScrollTo().assertIsDisplayed() }
        rule.onNodeWithText("content").assertIsDisplayed()
    }

    @Test
    fun expandedSidebarListsEveryDestinationWithTheBrand() {
        shell(WindowSize.EXPANDED)
        rule.onNodeWithText("NotesMCP").assertIsDisplayed()
        Destination.entries.forEach { rule.onNodeWithText(label(it)).performScrollTo().assertIsDisplayed() }
    }

    @Test
    fun compactHasBadgesOnTheBar() {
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
    fun tappingARailDestinationReportsIt() {
        shell(WindowSize.MEDIUM)
        rule.onNodeWithText("Settings").performScrollTo().performClick()
        assertEquals(listOf(Destination.SETTINGS), selected)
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

    private fun label(destination: Destination): String =
        destination.name.lowercase().replaceFirstChar { it.uppercase() }
}
