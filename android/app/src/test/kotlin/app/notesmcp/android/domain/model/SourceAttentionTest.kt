package app.notesmcp.android.domain.model

import org.junit.Assert.assertEquals
import org.junit.Test

class SourceAttentionTest {
    private fun source(health: String, error: String? = null, unconfigured: Boolean = false) =
        SourceSummary("todoist", "", true, 0, health, error, unconfigured, null)

    @Test
    fun aProviderNeverConnectedIsOfferedInSettingsAndDoesNotNeedYou() {
        assertEquals(false, source("grey", unconfigured = true).needsAttention)
        assertEquals(false, source("red", "not configured", unconfigured = true).needsAttention)
    }

    @Test
    fun aConnectedSourceThatFailsLagsOrNeverSyncedNeedsYou() {
        listOf("red", "amber", "grey").forEach { assertEquals(it, true, source(it).needsAttention) }
        assertEquals(true, source("green", error = "401").needsAttention)
        assertEquals(false, source("green").needsAttention)
    }
}
