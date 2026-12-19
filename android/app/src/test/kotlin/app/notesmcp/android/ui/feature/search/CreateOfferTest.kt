package app.notesmcp.android.ui.feature.search

import app.notesmcp.android.ui.common.QuickAddLauncher
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class CreateOfferTest {
    private val opened = mutableListOf<Triple<Boolean?, String?, String?>>()
    private val launcher = QuickAddLauncher { asTask, projectId, text -> opened += Triple(asTask, projectId, text) }

    @Test
    fun `plain words are offered as a task that opens quick add with them typed`() {
        val offer = createOffer("  Call Sam fri ", launcher)!!
        assertEquals("Call Sam fri", offer.text)
        offer.onCreate()
        assertEquals(listOf(Triple(true, null, "Call Sam fri")), opened)
    }

    @Test
    fun `a tag or a time later in the words is quick-add syntax and still offered`() {
        assertEquals("Pay rent #bills tomorrow 16:00", createOffer("Pay rent #bills tomorrow 16:00", launcher)?.text)
    }

    @Test
    fun `a filter query, nothing typed or a key that cannot write offers nothing`() {
        assertNull(createOffer("tag:urgent", launcher))
        assertNull(createOffer("#12", launcher))
        assertNull(createOffer("@sam", launcher))
        assertNull(createOffer("report source:github", launcher))
        assertNull(createOffer("   ", launcher))
        assertNull(createOffer("Call Sam", null))
    }
}
