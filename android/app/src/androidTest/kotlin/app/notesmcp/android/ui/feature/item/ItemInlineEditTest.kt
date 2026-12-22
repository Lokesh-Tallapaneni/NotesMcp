package app.notesmcp.android.ui.feature.item

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertWidthIsAtLeast
import androidx.compose.ui.test.getBoundsInRoot
import androidx.compose.ui.test.hasScrollAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.performTextReplacement
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.width
import androidx.test.espresso.Espresso
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.model.ItemDetail
import app.notesmcp.android.ui.common.Checklist
import app.notesmcp.android.ui.common.CommentThreadActions
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * The item page edits in place: a tag opens its tasks and its x removes it, and a tap on the title or the notes
 * turns them into a field with Save and Cancel.
 */
@RunWith(AndroidJUnit4::class)
class ItemInlineEditTest {
    @get:Rule
    val rule = createComposeRule()

    private val stamp = "2026-12-01T09:00:00Z"
    private val task = ItemDetail(
        id = "item1", title = "Pay rent", body = "Bank transfer", bodyTruncated = false, isTask = true, done = false,
        status = null, daysOverdue = 0, priority = null, dueAt = null, snoozedUntil = null, projectId = null,
        projectName = null, tags = listOf("urgent"), source = "local", externalUrl = "", createdAt = stamp,
        updatedAt = stamp, archived = false, placeholder = false, lastChange = null, children = emptyList(),
        waitsOn = emptyList(), holdsUp = emptyList(), progress = null, links = emptyList(), backlinks = emptyList()
    )
    private val opened = mutableListOf<String>()
    private val removed = mutableListOf<String>()
    private val saved = mutableListOf<ItemAction>()

    private fun show(detail: ItemDetail = task, available: Boolean = true) {
        var editing by mutableStateOf<EditField?>(null)
        rule.setContent {
            val extras = ItemExtras(
                history = emptyList(),
                comments = emptyList(),
                checklist = Checklist(available, {}, { _, _ -> }),
                relations = RelationEdits({}, {}, { removed += it }),
                commentActions = CommentThreadActions(available, {}, {}, {}, {}),
                files = AttachmentEdits(emptyList(), {}, {}),
                onOpenTag = { opened += it },
                edits = InlineEdits(
                    editing = editing,
                    available = available,
                    onStart = { editing = it },
                    onCancel = { editing = null },
                    onSave = {
                        saved += it
                        editing = null
                    }
                )
            )
            AppTheme(dark = false, reduceMotion = true) {
                LazyColumn { itemContent(detail, {}, {}, extras) }
            }
        }
    }

    @Test
    fun aTagOpensItsTasksAndOnlyItsXRemovesIt() {
        show()
        rule.onNodeWithText("#urgent").performClick()
        assertEquals(listOf("urgent"), opened)
        assertEquals(emptyList<String>(), removed)
        rule.onNodeWithContentDescription("Remove tag #urgent")
            .assertWidthIsAtLeast(48.dp)
            .assertHeightIsAtLeast(48.dp)
            .performClick()
        assertEquals(listOf("urgent"), removed)
    }

    @Test
    fun withoutWriteAccessATagStillOpensButHasNoX() {
        show(available = false)
        rule.onNodeWithText("#urgent").performClick()
        assertEquals(listOf("urgent"), opened)
        rule.onAllNodesWithContentDescription("Remove tag #urgent").assertCountEquals(0)
    }

    @Test
    fun tappingTheTitleEditsItInPlace() {
        show()
        rule.onNodeWithText("Pay rent").performClick()
        rule.onNodeWithContentDescription("Title").performTextReplacement("Pay March rent")
        rule.onNodeWithText("Save").performClick()
        assertEquals(listOf<ItemAction>(ItemAction.Rename("Pay March rent", stamp)), saved)
        rule.onNodeWithText("Pay rent").assertIsDisplayed()
    }

    @Test
    fun tappingTheNotesEditsThemAndCancelKeepsThem() {
        show()
        rule.onNodeWithText("Bank transfer").performClick()
        rule.onNodeWithContentDescription("Notes").performTextReplacement("Cash")
        rule.onNodeWithText("Cancel").performClick()
        assertEquals(emptyList<ItemAction>(), saved)
        rule.onNodeWithText("Bank transfer").assertIsDisplayed()
    }

    @Test
    fun backAsksBeforeDroppingChangedNotesAndKeepEditingKeepsThem() {
        show()
        rule.onNodeWithText("Bank transfer").performClick()
        rule.onNodeWithContentDescription("Notes").performTextReplacement("Cash")
        Espresso.closeSoftKeyboard()
        Espresso.pressBack()
        rule.onNodeWithText("Discard your changes?").assertIsDisplayed()
        rule.onNodeWithText("Keep editing").performClick()
        rule.onNodeWithText("Cash").assertIsDisplayed()
        Espresso.pressBack()
        rule.onNodeWithText("Discard").performClick()
        assertEquals(emptyList<ItemAction>(), saved)
        rule.onNodeWithText("Bank transfer").assertIsDisplayed()
    }

    @Test
    fun aSyncedItemLinksToItsSourcePageInsteadOfShowingTheAddress() {
        show(task.copy(source = "github", externalUrl = "https://github.com/o/r/issues/42"))
        rule.onNodeWithText("Open in github").assertIsDisplayed()
        rule.onAllNodesWithText("https://github.com/o/r/issues/42").assertCountEquals(0)
    }

    @Test
    fun backLeavesUnchangedNotesWithoutAsking() {
        show()
        rule.onNodeWithText("Bank transfer").performClick()
        Espresso.closeSoftKeyboard()
        Espresso.pressBack()
        rule.onAllNodesWithText("Discard your changes?").assertCountEquals(0)
        rule.onNodeWithText("Bank transfer").assertIsDisplayed()
    }

    @Test
    fun reopeningTheNotesAfterCancelShowsTheStoredNotesNotTheDroppedDraft() {
        show()
        rule.onNodeWithText("Bank transfer").performClick()
        rule.onNodeWithContentDescription("Notes").performTextReplacement("Cash")
        rule.onNodeWithText("Cancel").performClick()
        rule.onNodeWithText("Bank transfer").performClick()
        rule.onNodeWithText("Save").performClick()
        // Nothing changed, so Save only closes the field: the dropped "Cash" draft is gone.
        assertEquals(emptyList<ItemAction>(), saved)
        rule.onAllNodesWithText("Cash").assertCountEquals(0)
    }

    @Test
    fun aLongNoteKeepsCancelAndSaveInViewOnTheRight() {
        val long = (1..60).joinToString("\n\n") { "Line $it" }
        show(task.copy(body = long, blocks = Markdown.blocks(long)))
        rule.onNodeWithText("Line 1").performClick()
        rule.onNodeWithText("Save").assertIsDisplayed()
        val width = rule.onRoot().getBoundsInRoot().width
        val cancel = rule.onNodeWithText("Cancel").getBoundsInRoot()
        val save = rule.onNodeWithText("Save").getBoundsInRoot()
        assertTrue("Cancel sits on the right", cancel.left > width / 2)
        assertTrue("Save comes last", save.left > cancel.right)
    }

    @Test
    fun emptyNotesOfferAPlaceToStart() {
        show(task.copy(body = ""))
        rule.onNodeWithText("Add notes…").performClick()
        rule.onNodeWithContentDescription("Notes").performTextReplacement("Bank transfer")
        rule.onNodeWithText("Save").performClick()
        assertEquals(listOf<ItemAction>(ItemAction.EditBody("Bank transfer", stamp)), saved)
    }

    @Test
    fun withoutWriteAccessTheTitleAndNotesStayText() {
        show(task.copy(body = ""), available = false)
        rule.onNodeWithText("Pay rent").performClick()
        rule.onAllNodesWithText("Save").assertCountEquals(0)
        rule.onAllNodesWithText("Add notes…").assertCountEquals(0)
    }

    @Test
    fun removingATagSaysWhichTagAndWhichItemWithUndo() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                ActionToast(ActionNotice.Done(1, ItemAction.RemoveTag("urgent")), "Pay rent", onEvent = {})
            }
        }
        rule.onNodeWithText("Untagged #urgent: Pay rent").assertIsDisplayed()
        rule.onNodeWithText("Undo").assertIsDisplayed()
    }

    @Test
    fun withNoFilesOrCommentsThereAreTwoButtonsNotTwoEmptyHeadings() {
        show()
        rule.onNode(hasScrollAction()).performScrollToNode(hasText("Add a comment"))
        rule.onAllNodesWithText("Attachments").assertCountEquals(0)
        rule.onAllNodesWithText("Comments").assertCountEquals(0)
        val attach = rule.onNodeWithText("Attach a file").getBoundsInRoot()
        assertEquals(attach.top, rule.onNodeWithText("Add a comment").getBoundsInRoot().top)
    }

    @Test
    fun anItemNeverChangedSaysWhenItWasCreatedOnlyOnce() {
        show()
        rule.onNode(hasScrollAction()).performScrollToNode(hasText("Created"))
        rule.onNodeWithText("Created").assertIsDisplayed()
        rule.onAllNodesWithText("Updated").assertCountEquals(0)
    }

    @Test
    fun anItemChangedLaterSaysBoth() {
        show(task.copy(updatedAt = "2026-12-03T09:00:00Z"))
        rule.onNode(hasScrollAction()).performScrollToNode(hasText("Updated"))
        rule.onNodeWithText("Updated").assertIsDisplayed()
    }
}
