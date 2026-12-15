package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.width
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.test.assertWidthIsAtLeast
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.FlatListRow
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * A task row starts with a circle: one tap completes it, in a 48 dp target, apart from opening the row. The circle's
 * lane keeps its width when it cannot be tapped (while selecting) and on done rows, so titles never shift.
 */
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
    fun theTitleKeepsItsPlaceWhenTheCircleCannotBeTappedOrTheTaskIsDone() {
        val rows = listOf(
            "Pay rent" to { c: RowContent -> c },
            "While selecting" to { c: RowContent -> c.copy(title = "While selecting") },
            "Done task" to { c: RowContent -> c.copy(title = "Done task", status = ItemStatus.DONE, done = true) }
        )
        show {
            androidx.compose.foundation.layout.Column {
                rows.forEachIndexed { i, (_, make) ->
                    val action: (() -> Unit)? = if (i == 0) ({}) else null
                    ListRow(make(open), {}, Modifier.width(320.dp), onComplete = action, completeLane = true)
                    FlatListRow(make(open), {}, Modifier.width(320.dp), onComplete = action, completeLane = true)
                }
            }
        }
        // A FlatListRow draws its text, so its title has no node of its own: compare the ListRows' titles.
        val lefts = rows.map { (title, _) ->
            rule.onAllNodes(hasText(title), useUnmergedTree = true)[0].getUnclippedBoundsInRoot().left
        }
        assertEquals(lefts.first(), lefts[1])
        assertEquals(lefts.first(), lefts[2])
        rule.onAllNodesWithContentDescription("Complete: While selecting").assertCountEquals(0)
        rule.onAllNodesWithContentDescription("Complete: Done task").assertCountEquals(0)
    }

    @Test
    fun aDoneTaskOrARowWithoutTheActionHasNoCircle() {
        show {
            ListRow(open.copy(status = ItemStatus.DONE, done = true), {}, onComplete = {})
            FlatListRow(open, {})
        }
        rule.onAllNodesWithContentDescription(circle).assertCountEquals(0)
    }

    @Test
    fun rightToLeftTheCircleTargetSitsOverTheGlyphItCompletes() {
        var signal = androidx.compose.ui.graphics.Color.Unspecified
        var density = 1f
        show {
            signal = app.notesmcp.android.ui.designsystem.theme.AppTheme.colors.signal
            density = androidx.compose.ui.platform.LocalDensity.current.density
            androidx.compose.runtime.CompositionLocalProvider(
                androidx.compose.ui.platform.LocalLayoutDirection provides androidx.compose.ui.unit.LayoutDirection.Rtl
            ) {
                FlatListRow(
                    open.copy(status = ItemStatus.OVERDUE),
                    {},
                    Modifier.width(320.dp).testTag("row"),
                    onComplete = {}
                )
            }
        }
        val target = rule.onNodeWithContentDescription(circle).getUnclippedBoundsInRoot()
        val pixels = rule.onNodeWithTag("row").captureToImage().toPixelMap()
        // The overdue glyph is the only thing drawn in the signal colour: where it is drawn is where it shows.
        val xs = (0 until pixels.width).filter { x -> (0 until pixels.height).any { y -> near(pixels[x, y], signal) } }
        val glyphCentre = (xs.first() + xs.last()) / 2f / density
        assertTrue(
            "glyph at ${glyphCentre}dp, target ${target.left}..${target.right}",
            glyphCentre in target.left.value..target.right.value
        )
    }

    private fun near(a: androidx.compose.ui.graphics.Color, b: androidx.compose.ui.graphics.Color) =
        kotlin.math.abs(a.red - b.red) < 0.08f &&
            kotlin.math.abs(a.green - b.green) < 0.08f &&
            kotlin.math.abs(a.blue - b.blue) < 0.08f
}
