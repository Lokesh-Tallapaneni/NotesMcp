package app.notesmcp.android.ui.feature

import androidx.compose.ui.test.assertIsNotSelected
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.model.ItemDetail
import app.notesmcp.android.domain.model.Priority
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.item.ClockContext
import app.notesmcp.android.ui.feature.item.ItemActionSheets
import app.notesmcp.android.ui.feature.item.ItemActionsEvent
import app.notesmcp.android.ui.feature.item.ItemActionsUiState
import app.notesmcp.android.ui.feature.item.ItemSheet
import java.time.Instant
import java.time.ZoneOffset
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A choice sheet reads like the web's open dropdown: one row per option, the current value checked. */
@RunWith(AndroidJUnit4::class)
class ChoiceSheetTest {
    @get:Rule
    val rule = createComposeRule()

    private val stamp = "2026-12-01T09:00:00Z"
    private val task = ItemDetail(
        id = "item1", title = "Title", body = "", bodyTruncated = false, isTask = true, done = false,
        status = null, daysOverdue = 0, priority = Priority.LOW, dueAt = null, snoozedUntil = null, projectId = null,
        projectName = null, tags = emptyList(), source = "local", externalUrl = "", createdAt = stamp,
        updatedAt = stamp, archived = false, placeholder = false, lastChange = null, children = emptyList(),
        waitsOn = emptyList(), holdsUp = emptyList(), progress = null, links = emptyList(), backlinks = emptyList()
    )
    private val events = mutableListOf<ItemActionsEvent>()

    @Test
    fun thePrioritySheetChecksTheTasksPriorityAndSendsTheOneTapped() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                ItemActionSheets(
                    task,
                    ItemActionsUiState(canWrite = true),
                    ClockContext(Instant.parse(stamp), ZoneOffset.UTC),
                    ItemSheet.PRIORITY,
                    open = {},
                    onEvent = { events += it }
                )
            }
        }
        rule.onNodeWithText("Low").assertIsSelected()
        rule.onNodeWithText("High").assertIsNotSelected().performClick()
        rule.waitForIdle()
        val high = ItemAction.SetPriority(Priority.HIGH, undo = ItemAction.SetPriority(Priority.LOW))
        assertEquals(listOf<ItemActionsEvent>(ItemActionsEvent.Run(high)), events)
    }

    @Test
    fun aTaskThatDoesNotRepeatHasDoesNotRepeatChecked() {
        showRepeat(task)
        rule.onNodeWithText("Does not repeat").assertIsSelected()
        rule.onNodeWithText("Repeat daily").assertIsNotSelected()
    }

    @Test
    fun aRuleNotInTheListIsShownCheckedAndKeepingItSendsNothing() {
        showRepeat(task.copy(repeatRule = "days:3", repeatLabel = "Every 3 days"))
        rule.onNodeWithText("Does not repeat").assertIsNotSelected()
        rule.onNodeWithText("Every 3 days").assertIsSelected().performClick()
        rule.waitForIdle()
        assertEquals(emptyList<ItemActionsEvent>(), events)
    }

    private fun showRepeat(detail: ItemDetail) {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                ItemActionSheets(
                    detail,
                    ItemActionsUiState(canWrite = true),
                    ClockContext(Instant.parse(stamp), ZoneOffset.UTC),
                    ItemSheet.REPEAT,
                    open = {},
                    onEvent = { events += it }
                )
            }
        }
    }
}
