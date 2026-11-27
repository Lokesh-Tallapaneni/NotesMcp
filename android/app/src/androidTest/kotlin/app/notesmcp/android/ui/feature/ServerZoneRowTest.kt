package app.notesmcp.android.ui.feature

import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.ui.common.LocalServerZone
import app.notesmcp.android.ui.common.toRowContent
import java.time.ZoneId
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ServerZoneRowTest {
    @get:Rule
    val rule = createComposeRule()

    private val task = TaskSummary(
        id = "t",
        title = "Late call",
        status = TaskStatus.OPEN,
        daysOverdue = 0,
        dueAt = "2026-11-23T20:00:00+00:00",
        done = false,
        projectName = null,
        source = "local",
        tags = emptyList(),
        priority = null,
        waitingOn = 0,
        holdsUp = 0,
        pending = false
    )

    private fun metaIn(zone: ZoneId?): List<String> {
        var meta = emptyList<String>()
        rule.setContent {
            CompositionLocalProvider(LocalServerZone provides zone) {
                meta = task.toRowContent().let { listOfNotNull(it.due) + it.meta }
            }
        }
        rule.waitForIdle()
        return meta
    }

    @Test
    fun theDueLabelShowsTheServersDay() {
        assertTrue(metaIn(ZoneId.of("Asia/Kolkata")).any { it.contains("24") })
    }

    @Test
    fun withoutAServerZoneTheDayIsTheOneTheTimeWasWrittenIn() {
        assertTrue(metaIn(null).any { it.contains("23") })
    }
}
