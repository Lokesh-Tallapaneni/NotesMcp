package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.SourceSummary
import app.notesmcp.android.ui.designsystem.components.sourceMarkTag
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.projects.CatalogUiState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A source starts with its own mark and says its state in words; a tap opens it. */
@RunWith(AndroidJUnit4::class)
class SourcesScreenTest {
    @get:Rule
    val rule = createComposeRule()

    private val github = SourceSummary("github", "acme/web", true, 40, "green", null, false, 120, "GitHub", "GH")
    private val notion = SourceSummary("notion", "", true, 0, "grey", null, true, null, "Notion", "NO")
    private val admin = CatalogUiState(canWrite = true, canAdmin = true)

    @Test
    fun rowsShowTheSourceMarkNotATaskStateAndGroupThoseNotSetUp() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { LazyColumn { sourceRows(listOf(notion, github), admin, {}) } }
        }
        rule.onNodeWithTag(sourceMarkTag("GH"), useUnmergedTree = true).assertIsDisplayed()
        rule.onNodeWithContentDescription("Overdue").assertDoesNotExist()
        rule.onNodeWithText("Not connected", substring = true).assertIsDisplayed()
        val github = rule.onNodeWithText("GitHub").fetchSemanticsNode().boundsInRoot.top
        val heading = rule.onNodeWithText("Sources you can connect").fetchSemanticsNode().boundsInRoot.top
        val notion = rule.onNodeWithText("Notion").fetchSemanticsNode().boundsInRoot.top
        assertTrue("$github < $heading < $notion", github < heading && heading < notion)
    }

    @Test
    fun syncAllWaitsForAConnectedSource() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { LazyColumn { sourceRows(listOf(notion), admin, {}) } }
        }
        rule.onNodeWithText("Notion").assertIsDisplayed()
        rule.onNodeWithText("Sync all sources").assertDoesNotExist()
    }

    @Test
    fun aTapOpensTheSourceWithSyncNowAndItsItems() {
        val opened = mutableListOf<String>()
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                LazyColumn { sourceRows(listOf(github), admin, {}) { opened += it } }
            }
        }
        rule.onNodeWithText("GitHub").performClick()
        assertEquals(listOf("github"), opened)
    }

    @Test
    fun theSourceSheetSaysItsStateAndOffersSyncAndItsItems() {
        val events = mutableListOf<String>()
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                SourceSheet(github, admin, onSync = { events += "sync" }, onShowItems = { events += it }, close = {})
            }
        }
        rule.onNodeWithText("Synced 2 min ago").assertIsDisplayed()
        rule.onNodeWithText("40 items", substring = true).assertIsDisplayed()
        rule.onNodeWithText("Sync now").performClick()
        rule.onNodeWithText("Show its items").performClick()
        assertEquals(listOf("sync", "source:github"), events)
    }
}
