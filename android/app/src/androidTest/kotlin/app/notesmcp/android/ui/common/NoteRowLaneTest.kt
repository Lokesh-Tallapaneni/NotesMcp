package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Where notes follow tasks (a project page) the note's title starts where the tasks' titles start. */
@RunWith(AndroidJUnit4::class)
class NoteRowLaneTest {
    @get:Rule
    val rule = createComposeRule()

    private val note = NoteSummary("n1", "Launch notes", "", "2026-12-22T10:00:00Z", "local", false, false, false)

    private fun show(lane: Boolean) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            Column {
                ListRow(
                    RowContent("Ship the release", ItemStatus.OPEN),
                    {},
                    Modifier.padding(horizontal = Spacing.md),
                    completeLane = true
                )
                NoteRow(note, {}, lane = lane)
            }
        }
    }

    private fun left(text: String) = rule.onNodeWithText(text, useUnmergedTree = true).getUnclippedBoundsInRoot().left

    @Test
    fun aNoteInTheTaskLaneStartsItsTitleWithTheTasks() {
        show(lane = true)
        assertEquals(left("Ship the release"), left("Launch notes"))
    }

    @Test
    fun aNoteOnItsOwnKeepsTheShorterInset() {
        show(lane = false)
        assertTrue(left("Launch notes") < left("Ship the release"))
    }
}
