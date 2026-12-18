package app.notesmcp.android.core.connectivity

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ApiRevisionWatchTest {
    private val watch = ApiRevisionWatch(builtFor = 3)

    @Test
    fun `the same revision is in step`() {
        watch.heard("3")
        assertNull(watch.mismatch.value)
    }

    @Test
    fun `a newer server asks to update the app`() {
        watch.heard("4")
        assertEquals(ApiMismatch.APP_IS_OLDER, watch.mismatch.value)
    }

    @Test
    fun `an older server asks to update the server`() {
        watch.heard(" 2 ")
        assertEquals(ApiMismatch.SERVER_IS_OLDER, watch.mismatch.value)
    }

    @Test
    fun `an answer without a readable revision changes nothing`() {
        watch.heard("4")
        watch.heard(null)
        watch.heard("soon")
        assertEquals(ApiMismatch.APP_IS_OLDER, watch.mismatch.value)
    }

    @Test
    fun `a server brought back in step clears the mismatch`() {
        watch.heard("4")
        watch.heard("3")
        assertNull(watch.mismatch.value)
    }
}
