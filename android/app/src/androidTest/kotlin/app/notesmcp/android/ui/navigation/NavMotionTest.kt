package app.notesmcp.android.ui.navigation

import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.getBoundsInRoot
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollToIndex
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BottomNavBar
import app.notesmcp.android.ui.designsystem.components.NAV_PILL_TAG
import app.notesmcp.android.ui.designsystem.components.NavEntry
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import org.junit.After
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

private const val LIST = "list"
private const val SNAP_FRAMES = 5

/** The bottom bar's pill slides to the chosen place, and each screen keeps where it was scrolled to. */
@RunWith(AndroidJUnit4::class)
class NavMotionTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    @After
    fun resumeTheClock() {
        rule.mainClock.autoAdvance = true
    }

    private var selected by mutableStateOf("TODAY")
    private var destination by mutableStateOf(Destination.TASKS)

    private val entries = listOf(
        NavEntry("TODAY", "Today", R.drawable.ic_today),
        NavEntry("INBOX", "Inbox", R.drawable.ic_inbox),
        NavEntry("TASKS", "Tasks", R.drawable.ic_tasks),
        NavEntry("NOTES", "Notes", R.drawable.ic_notes)
    )

    private fun showBar(reduceMotion: Boolean) {
        selected = "TODAY"
        rule.setContent {
            AppTheme(dark = false, reduceMotion = reduceMotion) {
                BottomNavBar(entries, selected, onSelect = { selected = it })
            }
        }
    }

    private fun pillLeft() = rule.onNodeWithTag(NAV_PILL_TAG).getBoundsInRoot().left

    @Test
    fun thePillSlidesFromTheOldPlaceToTheNewOne() {
        showBar(reduceMotion = false)
        rule.waitForIdle()
        val before = pillLeft()
        rule.mainClock.autoAdvance = false
        rule.onNodeWithText("Tasks").performClick()
        rule.mainClock.advanceTimeBy(Motion.BASE / 3L)
        val during = pillLeft()
        rule.mainClock.autoAdvance = true
        rule.waitForIdle()
        val after = pillLeft()
        assertTrue("moved right: $before -> $after", after > before)
        assertTrue("in flight: $before < $during < $after", during > before && during < after)
    }

    @Test
    fun thePillSnapsWhenMotionIsReduced() {
        showBar(reduceMotion = true)
        rule.waitForIdle()
        val before = pillLeft()
        rule.mainClock.autoAdvance = false
        rule.onNodeWithText("Notes").performClick()
        repeat(SNAP_FRAMES) { rule.mainClock.advanceTimeByFrame() }
        val settled = pillLeft()
        rule.mainClock.autoAdvance = true
        rule.waitForIdle()
        assertTrue("already there after $SNAP_FRAMES frames: $before -> $settled", settled > before)
        assertTrue("and it stays: $settled", kotlin.math.abs(pillLeft().value - settled.value) < 1f)
    }

    @Test
    fun aScreenKeepsItsScrollPositionWhileAnotherIsShown() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                val saveable = rememberSaveableStateHolder()
                TopLevelHost(destination, reduced = true, saveable = saveable) { shown ->
                    if (shown == Destination.TASKS) {
                        Box(Modifier.height(300.dp)) {
                            LazyColumn(Modifier.testTag(LIST)) { items((0 until ROWS).toList()) { AppText("row $it") } }
                        }
                    } else {
                        AppText("another screen")
                    }
                }
            }
        }
        rule.onNodeWithTag(LIST).performScrollToIndex(FAR_ROW)
        rule.waitForIdle()
        rule.onNodeWithText("row $FAR_ROW").assertIsDisplayed()
        destination = Destination.TODAY
        rule.waitForIdle()
        rule.onNodeWithText("another screen").assertIsDisplayed()
        destination = Destination.TASKS
        rule.waitForIdle()
        rule.onNodeWithText("row $FAR_ROW").assertIsDisplayed()
        rule.onNodeWithText("row 0").assertDoesNotExist()
    }
}

private const val ROWS = 100
private const val FAR_ROW = 60
