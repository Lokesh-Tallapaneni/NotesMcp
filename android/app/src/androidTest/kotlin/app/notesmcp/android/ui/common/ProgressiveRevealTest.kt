package app.notesmcp.android.ui.common

import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ProgressiveRevealTest {
    @get:Rule
    val rule = createComposeRule()

    @Composable
    private fun Probe(key: Int, seen: MutableList<Int>) {
        seen += progressiveRowLimit(key)
    }

    @Test
    fun aNewFilterIsLimitedInTheFrameThatAppliesItAndThenGrowsToEverything() {
        val seen = mutableListOf<Int>()
        var key by mutableIntStateOf(0)
        rule.setContent { AppTheme(dark = false, reduceMotion = false) { Probe(key, seen) } }
        rule.waitForIdle()
        assertEquals(Int.MAX_VALUE, seen.last())
        seen.clear()
        key = 1
        rule.waitUntil(timeoutMillis = 5_000) { seen.size > 3 && seen.last() == Int.MAX_VALUE }
        assertEquals("the first composition after the change is already limited", REVEAL_FIRST, seen.first())
        assertTrue(seen.dropLast(1).all { it <= REVEAL_SCREEN })
    }

    @Test
    fun reducedMotionShowsEverythingAtOnce() {
        val seen = mutableListOf<Int>()
        var key by mutableIntStateOf(0)
        rule.setContent { AppTheme(dark = false, reduceMotion = true) { Probe(key, seen) } }
        rule.waitForIdle()
        seen.clear()
        key = 1
        rule.waitForIdle()
        assertTrue(seen.all { it == Int.MAX_VALUE })
    }
}
