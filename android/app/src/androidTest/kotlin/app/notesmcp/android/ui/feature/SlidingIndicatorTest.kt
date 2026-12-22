package app.notesmcp.android.ui.feature

import androidx.activity.ComponentActivity
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.getBoundsInRoot
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.height
import androidx.compose.ui.unit.width
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.SEGMENT_THUMB_TAG
import app.notesmcp.android.ui.designsystem.components.SegmentedControl
import app.notesmcp.android.ui.designsystem.components.TAB_INDICATOR_TAG
import app.notesmcp.android.ui.designsystem.components.TabItem
import app.notesmcp.android.ui.designsystem.components.TabStrip
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

private const val TOLERANCE_DP = 1.5f
private const val SNAP_FRAMES = 5

/** The tab indicator and the segment thumb follow the chosen entry: eased when motion is on, at once when it is off. */
@RunWith(AndroidJUnit4::class)
class SlidingIndicatorTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    @After
    fun resumeTheClock() {
        rule.mainClock.autoAdvance = true
    }

    private var selected by mutableStateOf("a")
    private val tabs = listOf(TabItem("a", "Alpha"), TabItem("b", "Beta"), TabItem("c", "Gamma"))
    private val options = listOf("list" to "List", "graph" to "Graph")

    private fun showTabs(reduceMotion: Boolean) {
        selected = "a"
        rule.setContent {
            AppTheme(dark = false, reduceMotion = reduceMotion) {
                TabStrip(tabs, selected, onSelect = { selected = it })
            }
        }
    }

    private fun showSegments(reduceMotion: Boolean) {
        selected = "list"
        rule.setContent {
            AppTheme(dark = false, reduceMotion = reduceMotion) {
                SegmentedControl(options, selected, onSelect = { selected = it })
            }
        }
    }

    private fun indicatorLeft(tag: String): Dp = rule.onNodeWithTag(tag).getBoundsInRoot().left

    private fun labelBounds(text: String) = rule.onNodeWithText(text).getBoundsInRoot()

    private fun assertNear(expected: Dp, actual: Dp, what: String) =
        assertTrue(
            "$what: expected $expected, was $actual",
            kotlin.math.abs(expected.value - actual.value) <= TOLERANCE_DP
        )

    @Test
    fun tabIndicatorStartsUnderTheChosenTabWithoutMoving() {
        showTabs(reduceMotion = false)
        rule.waitForIdle()
        val label = labelBounds("Alpha")
        val ink = rule.onNodeWithTag(TAB_INDICATOR_TAG).getBoundsInRoot()
        assertTrue("indicator is under the tab", ink.left >= label.left - 12.dp && ink.right <= label.right + 12.dp)
    }

    @Test
    fun tabIndicatorTravelsToTheNewTabAndSettlesUnderIt() {
        showTabs(reduceMotion = false)
        rule.waitForIdle()
        val before = indicatorLeft(TAB_INDICATOR_TAG)
        rule.mainClock.autoAdvance = false
        rule.onNodeWithText("Gamma").performClick()
        rule.mainClock.advanceTimeBy(Motion.BASE / 3L)
        val during = indicatorLeft(TAB_INDICATOR_TAG)
        rule.mainClock.autoAdvance = true
        rule.waitForIdle()
        val after = indicatorLeft(TAB_INDICATOR_TAG)
        val target = labelBounds("Gamma")
        assertTrue("moved right: $before -> $after", after > before)
        assertTrue("was in flight: $before < $during < $after", during > before && during < after)
        assertTrue("under Gamma", after >= target.left - 12.dp && after <= target.right)
    }

    @Test
    fun aCountThatWidensTheChosenTabMovesTheInkAtOnce() {
        var count by mutableStateOf<Int?>(null)
        rule.setContent {
            AppTheme(dark = false, reduceMotion = false) {
                TabStrip(listOf(TabItem("a", "Alpha", count), TabItem("b", "Beta")), "a", onSelect = {})
            }
        }
        rule.waitForIdle()
        val before = rule.onNodeWithTag(TAB_INDICATOR_TAG).getBoundsInRoot().width
        rule.mainClock.autoAdvance = false
        count = 12345
        repeat(SNAP_FRAMES) { rule.mainClock.advanceTimeByFrame() }
        val soon = rule.onNodeWithTag(TAB_INDICATOR_TAG).getBoundsInRoot().width
        rule.mainClock.autoAdvance = true
        rule.waitForIdle()
        val settled = rule.onNodeWithTag(TAB_INDICATOR_TAG).getBoundsInRoot().width
        assertTrue("the tab grew: $before -> $settled", settled > before)
        assertNear(settled, soon, "ink width a few frames after the count changed")
    }

    @Test
    fun tabIndicatorSnapsWhenMotionIsReduced() {
        showTabs(reduceMotion = true)
        rule.waitForIdle()
        rule.mainClock.autoAdvance = false
        rule.onNodeWithText("Beta").performClick()
        rule.mainClock.advanceTimeByFrame()
        rule.mainClock.advanceTimeByFrame()
        val target = labelBounds("Beta")
        val ink = indicatorLeft(TAB_INDICATOR_TAG)
        assertTrue("already under Beta after two frames", ink >= target.left - 12.dp && ink <= target.right)
    }

    @Test
    fun segmentThumbSlidesToTheChosenOptionAndSettles() {
        showSegments(reduceMotion = false)
        rule.waitForIdle()
        val before = rule.onNodeWithTag(SEGMENT_THUMB_TAG).getBoundsInRoot()
        rule.mainClock.autoAdvance = false
        rule.onNodeWithText("Graph").performClick()
        rule.mainClock.advanceTimeBy(Motion.BASE / 3L)
        val during = rule.onNodeWithTag(SEGMENT_THUMB_TAG).getBoundsInRoot()
        rule.mainClock.autoAdvance = true
        rule.waitForIdle()
        val after = rule.onNodeWithTag(SEGMENT_THUMB_TAG).getBoundsInRoot()
        assertTrue("moved right", after.left > before.left)
        assertTrue("in flight", during.left > before.left && during.left < after.left)
        val option = labelBounds("Graph")
        assertTrue("ends behind Graph", after.left <= option.left && after.right >= option.right)
        assertEquals("the thumb keeps its height", before.height.value, after.height.value, TOLERANCE_DP)
    }

    @Test
    fun segmentThumbSnapsWhenMotionIsReduced() {
        showSegments(reduceMotion = true)
        rule.waitForIdle()
        rule.mainClock.autoAdvance = false
        rule.onNodeWithText("Graph").performClick()
        // Recompose, measure the new slot, apply it: a few frames, far fewer than the 180 ms an eased move takes.
        repeat(SNAP_FRAMES) { rule.mainClock.advanceTimeByFrame() }
        val thumb = rule.onNodeWithTag(SEGMENT_THUMB_TAG).getBoundsInRoot()
        val option = labelBounds("Graph")
        assertNear(option.left, thumb.left.coerceAtMost(option.left), "thumb left reaches the option")
        assertTrue("behind Graph", thumb.left <= option.left && thumb.right >= option.right)
    }
}
