package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.width
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.DiffLine
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A change that touched several fields keeps its further sentences inside its row, under the first one. */
@RunWith(AndroidJUnit4::class)
class ChangeRowLinesTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun aSecondSentenceLinesUpWithTheFirstInsideTheRow() {
        val entry = ChangeEntry(
            id = 1,
            itemId = "i1",
            itemTitle = "Decide on crash reporting",
            source = "local",
            op = "update_item",
            actor = "planner agent",
            at = "2026-12-16T09:00:00Z",
            diff = listOf(
                DiffLine("title", "Crash reporting", "Decide on crash reporting"),
                DiffLine("due", null, "2026-12-19")
            ),
            isAgent = true,
            review = null,
            refused = false,
            needed = null
        )
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                Box(Modifier.width(360.dp)) { ChangeRow(entry, onClick = {}) }
            }
        }
        val title = rule.onNodeWithText("Decide on crash reporting", useUnmergedTree = true).fetchSemanticsNode()
        val second = rule.onNodeWithText("Due changed", substring = true, useUnmergedTree = true).fetchSemanticsNode()
        assertEquals(title.boundsInRoot.left, second.boundsInRoot.left, 1f)
        // It belongs to the row the tap opens, not a line of its own after it.
        val row = rule.onNodeWithText("Decide on crash reporting").fetchSemanticsNode()
        assertTrue(second.boundsInRoot.bottom <= row.boundsInRoot.bottom + 1f)
    }
}
