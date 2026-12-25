package app.notesmcp.android.core.lock

import java.io.IOException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

/** An earlier version's plain PIN record moves into the encrypted store once; a failed move never drops the PIN. */
class PinStoreMoveTest {
    private class Store(var record: PinRecord? = null, private val fails: Boolean = false) : PinStore {
        override fun read(): PinRecord? = record

        override fun write(record: PinRecord?) {
            if (fails) throw IOException("disk full")
            this.record = record
        }
    }

    private val kept = PinRecord(hash = "h", salt = "s")

    @Test
    fun `the old record moves and the old file goes`() {
        val old = Store(kept)
        val secure = Store()
        var dropped = false
        val used = pinStoreAfterMove(old, secure) { dropped = true }
        assertSame(secure, used)
        assertEquals(kept, secure.record)
        assertTrue(dropped)
    }

    @Test
    fun `a move that cannot be saved keeps the old record guarding the app`() {
        val old = Store(kept)
        var dropped = false
        val used = pinStoreAfterMove(old, Store(fails = true)) { dropped = true }
        assertSame(old, used)
        assertEquals(kept, used.read())
        assertFalse(dropped)
    }

    @Test
    fun `with nothing to move the encrypted store is used`() {
        val secure = Store()
        assertSame(secure, pinStoreAfterMove(Store(), secure) { error("nothing to drop") })
    }
}
