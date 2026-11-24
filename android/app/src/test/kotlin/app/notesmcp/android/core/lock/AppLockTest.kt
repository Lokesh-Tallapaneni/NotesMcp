package app.notesmcp.android.core.lock

import app.notesmcp.android.FixedClock
import java.time.Duration
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AppLockTest {
    private val clock = FixedClock()
    private var enabled = true

    private fun lock() = AppLock(clock) { enabled }

    private fun awayFor(lock: AppLock, duration: Duration) {
        lock.onBackground()
        clock.now = clock.now.plus(duration)
        lock.onForeground()
    }

    @Test
    fun `a cold start is locked when the lock is on and open when it is off`() {
        assertTrue(lock().locked.value)
        enabled = false
        assertFalse(lock().locked.value)
    }

    @Test
    fun `unlocking opens the app`() {
        val lock = lock()
        lock.unlock()
        assertFalse(lock.locked.value)
    }

    @Test
    fun `a short trip away does not lock again but a long one does`() {
        val lock = lock().also { it.unlock() }
        awayFor(lock, Duration.ofSeconds(10))
        assertFalse(lock.locked.value)
        awayFor(lock, LOCK_GRACE)
        assertTrue(lock.locked.value)
    }

    @Test
    fun `with the lock off a long trip away never locks`() {
        val lock = lock().also { it.unlock() }
        enabled = false
        awayFor(lock, Duration.ofHours(2))
        assertFalse(lock.locked.value)
    }

    @Test
    fun `turning the lock off opens a locked app at once`() {
        val lock = lock()
        enabled = false
        lock.onSettingChanged()
        assertFalse(lock.locked.value)
    }

    @Test
    fun `turning the lock on does not lock the screen in use`() {
        enabled = false
        val lock = lock()
        enabled = true
        lock.onSettingChanged()
        assertFalse(lock.locked.value)
    }
}
