package app.notesmcp.android.core.lock

import app.notesmcp.android.FixedClock
import java.time.Duration
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AppPinTest {
    private val clock = FixedClock()
    private val store = object : PinStore {
        var record: PinRecord? = null

        override fun read(): PinRecord? = record

        override fun write(record: PinRecord?) {
            this.record = record
        }
    }
    private val pin = AppPin(store, clock)

    @Test
    fun `only the hash is kept, never the PIN`() {
        pin.set("4821")
        val kept = store.record!!
        assertFalse(kept.hash.contains("4821"))
        assertNotEquals("4821", kept.hash)
        assertTrue(pin.isSet)
    }

    @Test
    fun `the right PIN opens and the wrong one counts down the free tries`() {
        pin.set("4821")
        assertEquals(PinCheck.Wrong(PIN_FREE_TRIES - 1), pin.check("0000"))
        assertEquals(PinCheck.Right, pin.check("4821"))
        assertEquals(PinCheck.Wrong(PIN_FREE_TRIES - 1), pin.check("0000")) // the right PIN reset the count
    }

    @Test
    fun `after the free tries each wrong try waits longer, and the wait holds even for the right PIN`() {
        pin.set("4821")
        repeat(PIN_FREE_TRIES) { pin.check("0000") }
        val first = pin.check("0000") as PinCheck.Wait
        assertEquals(clock.now.plus(Duration.ofSeconds(30)), first.until)
        assertEquals(PinCheck.Wait(first.until), pin.check("4821"))
        clock.now = first.until
        val second = pin.check("0000") as PinCheck.Wait
        assertEquals(clock.now.plus(Duration.ofSeconds(60)), second.until)
        clock.now = second.until
        assertEquals(PinCheck.Right, pin.check("4821"))
        assertEquals(null, pin.waitUntil())
    }

    @Test
    fun `a PIN is four to eight digits`() {
        assertTrue(isValidPin("1234") && isValidPin("12345678"))
        assertFalse(isValidPin("123") || isValidPin("123456789") || isValidPin("12a4"))
    }

    @Test
    fun `clearing removes the PIN`() {
        pin.set("4821")
        pin.clear()
        assertFalse(pin.isSet)
    }
}
