package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.ui.common.PageHeader
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Delete for good names what goes, and a key that cannot use it is told before it confirms anything. */
@RunWith(AndroidJUnit4::class)
class ArchiveDeleteTest {
    @get:Rule
    val rule = createComposeRule()

    private val note = NoteSummary("n1", "[Ops] Old plan", "", "2026-11-20T09:00:00Z", "local", false, false, true)

    @Test
    fun deletingOneItemNamesTheCountAndTheItem() {
        rule.setContent { AppTheme(dark = false, reduceMotion = true) { DeleteDialog(note.title, 5, {}, {}) } }
        rule.onNodeWithText("Delete 1 item for good?").assertExists()
        rule.onNodeWithText("\"[Ops] Old plan\" is removed from every device. This cannot be undone.").assertExists()
    }

    @Test
    fun everyMessageThatQuotesANameKeepsTheQuotes() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        listOf(R.string.archive_delete_message, R.string.attachment_delete_message)
            .forEach { assertTrue(context.getString(it, "Ops").startsWith("\"Ops\" ")) }
    }

    @Test
    fun archivingAProjectAndDeletingATagNameHowManyTheyTouch() {
        val res = InstrumentationRegistry.getInstrumentation().targetContext.resources
        assertEquals(
            "Archive Ops with 6 open tasks?",
            res.getQuantityString(R.plurals.project_archive_with_open, 6, "Ops", 6)
        )
        assertEquals(
            "Delete #urgent from 14 items?",
            res.getQuantityString(R.plurals.tag_delete_from, 14, "urgent", 14)
        )
        assertEquals(
            "Its tasks and notes are hidden until you restore it.",
            res.getString(R.string.project_archive_message)
        )
    }

    @Test
    fun emptyingTheArchiveNamesHowManyGo() {
        rule.setContent { AppTheme(dark = false, reduceMotion = true) { DeleteDialog(null, 5, {}, {}) } }
        rule.onNodeWithText("Empty the archive: delete 5 items for good?").assertExists()
        // As on the web: emptying keeps items synced from a source, and says so.
        rule.onNodeWithText("Archived items synced from a source are kept", substring = true).assertExists()
    }

    @Test
    fun aKeyWithoutAdminIsToldBeforeConfirming() {
        var deletes = 0
        var explained = 0
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                ArchiveRowMenu(note, adminAvailable = false, {}, {}, { deletes++ }, { explained++ })
            }
        }
        rule.onNodeWithText("Delete for good").assertIsNotEnabled().performClick()
        assertEquals(0, deletes)
        assertEquals(1, explained)
    }

    @Test
    fun emptyTheArchiveIsInTheHeaderMenuNotAtopTheList() {
        var asked = 0
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { HeaderWithMenu(adminAvailable = true, {}) { asked++ } }
        }
        rule.onNodeWithText("Empty the archive").assertDoesNotExist()
        rule.onNodeWithContentDescription("Archive actions").performClick()
        rule.onNodeWithText("Empty the archive").performClick()
        assertEquals(1, asked)
    }

    @Test
    fun theMenuOpensFromTheHeaderOfALoadedList() {
        var asked = 0
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                HeaderWithMenu(adminAvailable = true, {}) { asked++ }
            }
        }
        rule.onNodeWithContentDescription("Archive actions").performClick()
        rule.onNodeWithText("Empty the archive").performClick()
        assertEquals(1, asked)
    }

    @Test
    fun aKeyWithoutAdminIsToldInsteadOfEmptying() {
        var asked = 0
        var explained = 0
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                HeaderWithMenu(adminAvailable = false, { explained++ }) { asked++ }
            }
        }
        rule.onNodeWithContentDescription("Archive actions").performClick()
        rule.onNodeWithText("Empty the archive").performClick()
        assertEquals(0, asked)
        assertEquals(1, explained)
    }
}

/** As the Archive screen draws it: the ⋯ in the header row of a loaded list, its sheet outside the list. */
@Composable
private fun HeaderWithMenu(adminAvailable: Boolean, onAdminOnly: () -> Unit, onEmpty: () -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        LazyColumn { item { PageHeader("Archive", end = { ArchiveMenuButton { open = true } }) } }
        ArchiveMenu(open, adminAvailable, onAdminOnly, { open = false }, onEmpty)
    }
}
