package app.notesmcp.android.data.repository

import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Test

class DeviceDataWiperTest {
    @Test
    fun `sign-out clears the database, files, recents and the reminders on screen`() = runTest {
        val done = mutableListOf<String>()
        val wiper = DeviceDataWiper(
            clearDatabase = { done += "database" },
            clearAttachments = { done += "attachments" },
            clearRecents = { done += "recents" },
            clearReminders = { done += "reminders" }
        )
        wiper.wipe()
        assertEquals(listOf("database", "attachments", "recents", "reminders"), done)
    }
}
