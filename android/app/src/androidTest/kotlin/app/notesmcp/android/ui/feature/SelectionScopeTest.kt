package app.notesmcp.android.ui.feature

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.feature.tasks.BatchEvent
import app.notesmcp.android.ui.feature.tasks.ClearSelectionWhenRowsChange
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class SelectionScopeTest {
    @get:Rule
    val rule = createComposeRule()

    private val events = mutableListOf<BatchEvent>()

    @Test
    fun theSelectionIsDroppedWhenTheRowsInViewChange() {
        var filter by mutableIntStateOf(0)
        rule.setContent { ClearSelectionWhenRowsChange(filter, events::add) }
        rule.waitForIdle()
        val afterFirst = events.size
        filter = 1
        rule.waitForIdle()
        assertEquals("one more clear for the new rows", afterFirst + 1, events.size)
        assertTrue(events.all { it == BatchEvent.ClearSelection })
    }

    @Test
    fun theSelectionIsDroppedWhenTheScreenIsLeft() {
        var shown by mutableStateOf(true)
        rule.setContent { if (shown) ClearSelectionWhenRowsChange(Unit, events::add) }
        rule.waitForIdle()
        val whileShown = events.size
        shown = false
        rule.waitForIdle()
        assertEquals(whileShown + 1, events.size)
    }

    @Test
    fun anUnrelatedRecompositionDoesNotDropTheSelection() {
        var unrelated by mutableIntStateOf(0)
        rule.setContent {
            @Suppress("UNUSED_EXPRESSION")
            unrelated
            ClearSelectionWhenRowsChange(Unit, events::add)
        }
        rule.waitForIdle()
        val before = events.size
        unrelated = 5
        rule.waitForIdle()
        assertEquals(before, events.size)
    }
}
