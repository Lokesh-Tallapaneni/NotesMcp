package app.notesmcp.android.ui.feature.projects

import app.notesmcp.android.R
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** A project's health reads as on the web ("Off track"), not as the wire value ("off track"). */
class HealthLabelTest {
    @Test
    fun everyHealthTheServerSendsHasTheWebsWords() {
        assertEquals(R.string.project_health_on_track, healthLabel("on_track"))
        assertEquals(R.string.project_health_at_risk, healthLabel("at_risk"))
        assertEquals(R.string.project_health_off_track, healthLabel("off_track"))
    }

    @Test
    fun aHealthThisBuildDoesNotKnowIsShownAsSent() {
        assertNull(healthLabel("paused"))
    }
}
