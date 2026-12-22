package app.notesmcp.android.ui.common

import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeLeft
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.settings.SwipeAction
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.SnoozeChoice
import app.notesmcp.android.domain.edit.SnoozeChoices
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import java.time.Instant
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A swipe's "tomorrow" comes from the app's clock, the one the Snooze and Due sheets use (MOB-020). */
@RunWith(AndroidJUnit4::class)
class SwipeUsesAppClockTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private val zone = ZoneId.of("Europe/London")
    private val serverNow = Instant.parse("2026-03-10T09:00:00Z")

    @Test
    fun snoozingTomorrowBySwipeCountsFromTheAppClock() {
        val ran = mutableListOf<ItemAction>()
        rule.setContent {
            CompositionLocalProvider(
                LocalSwipeConfig provides SwipeConfig(SwipeAction.COMPLETE, SwipeAction.SNOOZE_TOMORROW),
                LocalAppClock provides AppClock { serverNow },
                LocalServerZone provides zone
            ) {
                AppTheme(dark = false, reduceMotion = true) {
                    SwipeableTaskRow(enabled = true, run = { ran += it }) {
                        AppText("Call Sam", Modifier.fillMaxWidth().testTag("row"))
                    }
                }
            }
        }
        rule.onNodeWithTag("row").performTouchInput { swipeLeft() }
        rule.waitForIdle()
        assertEquals(listOf(ItemAction.Snooze(SnoozeChoices.until(SnoozeChoice.TOMORROW, serverNow, zone))), ran)
    }
}
