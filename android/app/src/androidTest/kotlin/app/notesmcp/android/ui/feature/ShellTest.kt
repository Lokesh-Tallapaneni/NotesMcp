package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.getBoundsInRoot
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.width
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.domain.model.NavCounts
import app.notesmcp.android.ui.common.WindowSize
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.navigation.AppShell
import app.notesmcp.android.ui.navigation.Destination
import app.notesmcp.android.ui.navigation.ShellState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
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
        counts: NavCounts? = NavCounts(inbox = 1, tasks = 23, notes = 2, today = 4, sourcesAttention = 0),
        sideInsets: WindowInsets = WindowInsets(0.dp, 0.dp, 0.dp, 0.dp)
    ) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            AppShell(
                state = ShellState(destination, counts, connection, keyRejected),
                onSelect = { selected += it },
                onSignIn = { signIns++ },
                windowSize = size,
                onQuickAdd = {},
                sideInsets = sideInsets
            ) { AppText("content") }
        }
    }

    @Test
    fun compactBarShowsTodayInboxTasksNotesAndMenu() {
        shell(WindowSize.COMPACT)
        listOf("Today", "Inbox", "Tasks", "Notes", "Menu").forEach {
            rule.onNodeWithText(it).assertIsDisplayed()
        }
        rule.onNodeWithText("content").assertIsDisplayed()
    }

    @Test
    fun theMenuSheetHoldsEverythingElse() {
        shell(WindowSize.COMPACT)
        rule.onNodeWithText("Menu").performClick()
        listOf("Upcoming", "Search", "Map", "Projects", "Tags", "Activity", "Agents", "Sources", "Archive", "Settings")
            .forEach { rule.onNodeWithText(it).performScrollTo().assertIsDisplayed() }
    }

    @Test
    fun theMenuIsGroupedAndSettingsNeedsNoScrolling() {
        shell(WindowSize.COMPACT)
        rule.onNodeWithText("Menu").performClick()
        rule.onNodeWithText("Workspace").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("System").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("Settings").assertIsDisplayed()
    }

    private val cutout = WindowInsets(left = 48.dp, top = 0.dp, right = 48.dp, bottom = 0.dp)

    @Test
    fun contentAndThePlusButtonStayClearOfASideCutout() {
        shell(WindowSize.COMPACT, sideInsets = cutout)
        val root = rule.onRoot().getUnclippedBoundsInRoot()
        val content = rule.onNodeWithText("content").getUnclippedBoundsInRoot()
        val plus = rule.onNodeWithContentDescription("New item").getUnclippedBoundsInRoot()
        assertTrue("content starts after the left cutout", content.left >= 48.dp)
        assertTrue("the + button ends before the right cutout", plus.right <= root.width - 48.dp)
    }

    @Test
    fun withoutAnyInsetsTheContentStartsAtTheEdge() {
        shell(WindowSize.COMPACT)
        val root = rule.onRoot().getUnclippedBoundsInRoot()
        val content = rule.onNodeWithText("content").getUnclippedBoundsInRoot()
        val plus = rule.onNodeWithContentDescription("New item").getUnclippedBoundsInRoot()
        assertTrue(content.left < 48.dp)
        assertTrue(plus.right > root.width - 48.dp)
    }

    @Test
    fun theMapIsOnlyInTheMenuAndAppearsThereOnce() {
        shell(WindowSize.COMPACT)
        rule.onNodeWithText("Menu").performClick()
        rule.onAllNodesWithText("Map").assertCountEquals(1)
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
    fun mediumRailIsThePhoneBarAndItsMenuOpensTheRest() {
        shell(WindowSize.MEDIUM)
        listOf("Today", "Inbox", "Tasks", "Notes", "Menu").forEach { rule.onNodeWithText(it).assertIsDisplayed() }
        rule.onNodeWithText("Archive").assertDoesNotExist()
        rule.onNodeWithText("Menu").performClick()
        rule.onNodeWithText("Workspace").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("Archive").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("content").assertIsDisplayed()
    }

    @Test
    fun expandedSidebarListsEveryDestinationWithTheBrand() {
        shell(WindowSize.EXPANDED)
        rule.onNodeWithText("NotesMCP").assertIsDisplayed()
        Destination.entries.forEach { rule.onNodeWithText(label(it)).performScrollTo().assertIsDisplayed() }
        // Grouped as the phone's Menu and the web sidebar are.
        rule.onNodeWithText("Workspace").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("System").performScrollTo().assertIsDisplayed()
    }

    @Test
    fun compactHasBadgesOnTheBar() {
        shell(WindowSize.COMPACT)
        rule.onNodeWithText("1").assertIsDisplayed()
        rule.onNodeWithText("4").assertIsDisplayed()
    }

    @Test
    fun tasksAndNotesCarryNoBadge() {
        shell(WindowSize.COMPACT)
        rule.onNodeWithText("23").assertDoesNotExist()
        rule.onNodeWithText("2").assertDoesNotExist()
        rule.onNodeWithContentDescription("23 open tasks").assertDoesNotExist()
        rule.onNodeWithContentDescription("2 notes").assertDoesNotExist()
    }

    @Test
    fun aToastSitsAboveThePlusButton() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                AppShell(
                    state = ShellState(Destination.TODAY, null, ConnectionState.ONLINE, false),
                    onSelect = {},
                    onSignIn = {},
                    windowSize = WindowSize.COMPACT,
                    onQuickAdd = {},
                    sideInsets = WindowInsets(0.dp, 0.dp, 0.dp, 0.dp)
                ) {
                    Box(Modifier.fillMaxSize()) {
                        ToastHost(ToastMessage(1, "Completed: Call Sam"), {}, Modifier.align(Alignment.BottomCenter))
                    }
                }
            }
        }
        val toast = rule.onNodeWithText("Completed: Call Sam").getUnclippedBoundsInRoot()
        val plus = rule.onNodeWithContentDescription("New item").getUnclippedBoundsInRoot()
        assertTrue("the toast ends above the + button", toast.bottom <= plus.top)
    }

    @Test
    fun barBadgesAreNotClippedByTheSelectedPill() {
        shell(WindowSize.COMPACT, destination = Destination.TODAY)
        val badge = rule.onNodeWithContentDescription("4 need action", useUnmergedTree = true)
        assertEquals(badge.getUnclippedBoundsInRoot(), badge.getBoundsInRoot())
    }

    @Test
    fun badgesSayWhatTheyCount() {
        shell(WindowSize.COMPACT)
        rule.onNodeWithContentDescription("4 need action").assertExists()
        rule.onNodeWithContentDescription("1 to sort").assertExists()
    }

    @Test
    fun theCurrentDestinationIsSelected() {
        shell(WindowSize.COMPACT, destination = Destination.INBOX)
        rule.onNodeWithText("Inbox").assertIsSelected()
    }

    @Test
    fun tappingARailDestinationReportsIt() {
        shell(WindowSize.MEDIUM)
        // The rail is the phone's bar: the chosen tabs and Menu.
        rule.onNodeWithText("Inbox").performClick()
        assertEquals(listOf(Destination.INBOX), selected)
    }

    @Test
    fun onlineWithAGoodKeyShowsNoBanner() {
        shell(WindowSize.COMPACT)
        rule.onNodeWithText("offline", substring = true).assertDoesNotExist()
        rule.onNodeWithText("rejected", substring = true).assertDoesNotExist()
    }

    @Test
    fun withoutAPlusButtonTheOfflineChipKeepsAllItsWords() {
        // A page without the + button (an item or a record) after one whose button named what it adds.
        var adding by mutableStateOf(true)
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                Box(Modifier.width(411.dp)) {
                    AppShell(
                        state = ShellState(Destination.RECORDS, null, ConnectionState.OFFLINE, false),
                        onSelect = {},
                        onSignIn = {},
                        windowSize = WindowSize.COMPACT,
                        onQuickAdd = {}.takeIf { adding },
                        addLabel = "Add customer"
                    ) { AppText("content") }
                }
            }
        }
        rule.waitForIdle()
        adding = false
        val layouts = mutableListOf<TextLayoutResult>()
        rule.onNodeWithText("You're offline. Showing what was saved.")
            .performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        assertFalse(layouts.single().isLineEllipsized(0))
    }

    @Test
    fun offlineShowsTheBanner() {
        shell(WindowSize.COMPACT, connection = ConnectionState.OFFLINE)
        rule.onNodeWithText("You're offline. Showing what was saved.").assertIsDisplayed()
    }

    @Test
    fun goingOfflineDoesNotMoveThePage() {
        var connection by mutableStateOf(ConnectionState.ONLINE)
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                AppShell(
                    state = ShellState(Destination.TODAY, null, connection, false),
                    onSelect = {},
                    onSignIn = {},
                    windowSize = WindowSize.COMPACT,
                    onQuickAdd = {},
                    sideInsets = WindowInsets(0.dp, 0.dp, 0.dp, 0.dp)
                ) { AppText("content") }
            }
        }
        val online = rule.onNodeWithText("content").getUnclippedBoundsInRoot().top
        connection = ConnectionState.OFFLINE
        rule.waitForIdle()
        rule.onNodeWithText("You're offline. Showing what was saved.").assertIsDisplayed()
        assertEquals(online, rule.onNodeWithText("content").getUnclippedBoundsInRoot().top)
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
