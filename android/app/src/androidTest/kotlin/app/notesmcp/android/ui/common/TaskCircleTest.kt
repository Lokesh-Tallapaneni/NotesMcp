package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.width
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.test.assertWidthIsAtLeast
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.FlatListRow
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A task row starts with a circle: one tap completes it, in a 48 dp target, apart from opening the row. */
@RunWith(AndroidJUnit4::class)
class TaskCircleTest {
    @get:Rule
    val rule = createComposeRule()

    private val open = RowContent("Pay rent", ItemStatus.OPEN)
    private val circle = "Complete: Pay rent"

    private fun show(row: @Composable () -> Unit) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) { row() }
    }

    @Test
    fun theCircleOnAListRowCompletesWithoutOpeningTheTask() {
        var completed = 0
        var opened = 0
        show { ListRow(open, { opened++ }, Modifier.width(320.dp), onComplete = { completed++ }) }
        rule.onNodeWithContentDescription(circle).assertWidthIsAtLeast(48.dp).assertHeightIsAtLeast(48.dp)
            .performClick()
        assertEquals(1, completed)
        assertEquals(0, opened)
    }

    @Test
    fun theCircleOnAFlatRowCompletesWithoutOpeningTheTask() {
        var completed = 0
        var opened = 0
        show { FlatListRow(open, { opened++ }, Modifier.width(320.dp), onComplete = { completed++ }) }
        rule.onNodeWithContentDescription(circle).assertWidthIsAtLeast(48.dp).assertHeightIsAtLeast(48.dp)
            .performClick()
        assertEquals(1, completed)
        assertEquals(0, opened)
    }

    @Test
    fun aDoneTaskOrARowWithoutTheActionHasNoCircle() {
        show {
            ListRow(open.copy(status = ItemStatus.DONE, done = true), {}, onComplete = {})
            FlatListRow(open, {})
        }
        rule.onAllNodesWithContentDescription(circle).assertCountEquals(0)
    }
}
