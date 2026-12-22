package app.notesmcp.android.data.remote

import app.notesmcp.android.core.settings.PhoneTabs
import app.notesmcp.android.domain.attachment.AttachmentKinds
import app.notesmcp.android.domain.task.TaskTab
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import org.junit.Assert.assertEquals
import org.junit.Test

/** The values the server decides that the app holds too; the server and web check the same file. */
class SharedLimitsTest {
    private val shared: JsonObject by lazy {
        val text = checkNotNull(javaClass.classLoader?.getResource("shared_limits.json")).readText()
        Json.parseToJsonElement(text).jsonObject
    }

    private fun words(key: String) = shared.getValue(key).jsonArray.map { it.jsonPrimitive.content }

    @Test
    fun `the attachment limit is the server's`() {
        assertEquals(shared.getValue("max_attachment_bytes").jsonPrimitive.long, AttachmentKinds.MAX_BYTES)
    }

    @Test
    fun `the default phone tabs are the server's`() {
        assertEquals(words("phone_tabs_default"), PhoneTabs.DEFAULT)
    }

    @Test
    fun `the task tabs are the ones the server counts`() {
        assertEquals(words("task_tabs"), TaskTab.entries.map { it.wire })
    }

    @Test
    fun `emptying the archive sends the server's confirmation`() {
        assertEquals(shared.getValue("empty_archive_confirm").jsonPrimitive.content, EMPTY_ARCHIVE_CONFIRM)
    }
}
