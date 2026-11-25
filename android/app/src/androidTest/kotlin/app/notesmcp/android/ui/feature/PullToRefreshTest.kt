package app.notesmcp.android.ui.feature

import androidx.activity.ComponentActivity
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeDown
import androidx.compose.ui.test.swipeUp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.PullToRefreshBox
import app.notesmcp.android.ui.designsystem.components.REFRESH_RING_TAG
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

private const val LIST_TAG = "list"

@RunWith(AndroidJUnit4::class)
class PullToRefreshTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private var refreshes = 0
    private var refreshing by mutableStateOf(false)

    private fun show(onRefresh: () -> Unit) {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = false) {
                PullToRefreshBox(refreshing = refreshing, onRefresh = onRefresh) {
                    LazyColumn(Modifier.testTag(LIST_TAG)) {
                        items((1..30).toList()) { AppText("Row $it") }
                    }
                }
            }
        }
    }

    private fun ringCount() = rule.onAllNodesWithTag(REFRESH_RING_TAG).fetchSemanticsNodes().size

    private fun pullDown() {
        rule.onNodeWithTag(LIST_TAG).performTouchInput { swipeDown(durationMillis = 400) }
    }

    @Test
    fun aRefreshThatFailsBeforeItStartsDoesNotLeaveTheRingOpen() {
        show { refreshes++ }
        pullDown()
        rule.waitUntil(timeoutMillis = 3_000) {
            ringCount() == 0
        }
        assertEquals(1, refreshes)
    }

    @Test
    fun aRefreshInProgressKeepsTheRingUntilItEnds() {
        show {
            refreshes++
            refreshing = true
        }
        pullDown()
        rule.waitForIdle()
        assertEquals(1, ringCount())
        rule.runOnUiThread { refreshing = false }
        rule.waitUntil(timeoutMillis = 3_000) {
            ringCount() == 0
        }
    }

    @Test
    fun aShortPullDoesNotRefresh() {
        show { refreshes++ }
        rule.onNodeWithTag(LIST_TAG).performTouchInput { swipeDown(startY = top + 10f, endY = top + 40f) }
        rule.waitForIdle()
        assertEquals(0, refreshes)
    }

    @Test
    fun aFlingStartsAtOnceWhenTheFingerLifts() {
        lateinit var state: LazyListState
        rule.mainClock.autoAdvance = false
        rule.setContent {
            AppTheme(dark = false, reduceMotion = false) {
                PullToRefreshBox(refreshing = false, onRefresh = {}) {
                    state = rememberLazyListState()
                    LazyColumn(Modifier.testTag(LIST_TAG), state) {
                        items((1..300).toList()) { AppText("Row $it") }
                    }
                }
            }
        }
        rule.onNodeWithTag(LIST_TAG).performTouchInput {
            swipeUp(startY = bottom - 20f, endY = top + 20f, durationMillis = 80)
        }
        val atLift = position(state)
        rule.mainClock.advanceTimeBy(100)
        assertTrue("the list kept moving after the finger lifted", position(state) > atLift)
    }

    private fun position(state: LazyListState) =
        state.firstVisibleItemIndex * ROW_SPAN + state.firstVisibleItemScrollOffset
}

private const val ROW_SPAN = 100_000
