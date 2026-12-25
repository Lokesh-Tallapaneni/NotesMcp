package app.notesmcp.android.core.lock

import app.notesmcp.android.FixedClock
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * A key that runs agents makes the lock required. Adopting one closes the app at once when the lock was off, so the
 * key is never used before the first unlock or PIN. Losing it never opens a locked app: a revoked key (a lost phone)
 * must not show the cached notes.
 */
@OptIn(ExperimentalCoroutinesApi::class)
class LockRequirementTest {
    private var chosen = false
    private var required = false
    private val runsAgents = MutableStateFlow(false)

    private fun TestScope.follow(lock: AppLock) {
        backgroundScope.launch { followLockRequirement(runsAgents, { required = it }, lock) }
        runCurrent()
    }

    @Test
    fun `adopting a key that runs agents locks an open app at once`() = runTest {
        val lock = AppLock(FixedClock()) { chosen || required }
        follow(lock)
        runsAgents.value = true
        runCurrent()
        assertTrue(lock.locked.value)
    }

    @Test
    fun `a key that stops running agents leaves a locked app locked until it is unlocked`() = runTest {
        required = true
        runsAgents.value = true
        val lock = AppLock(FixedClock()) { chosen || required }
        follow(lock)
        runsAgents.value = false
        runCurrent()
        assertTrue(lock.locked.value)
        lock.unlock()
        assertFalse(lock.locked.value)
    }

    @Test
    fun `after the key stops running agents, an unlocked app is not asked again`() = runTest {
        required = true
        runsAgents.value = true
        val lock = AppLock(FixedClock()) { chosen || required }.also { it.unlock() }
        follow(lock)
        runsAgents.value = false
        runCurrent()
        lock.onBackground()
        lock.onForeground()
        assertFalse(lock.locked.value)
    }

    @Test
    fun `with the chosen lock already on and opened, adopting the key asks nothing more`() = runTest {
        chosen = true
        val lock = AppLock(FixedClock()) { chosen || required }.also { it.unlock() }
        follow(lock)
        runsAgents.value = true
        runCurrent()
        assertFalse(lock.locked.value)
    }

    @Test
    fun `a key that stops running agents keeps the chosen lock closed`() = runTest {
        chosen = true
        required = true
        runsAgents.value = true
        val lock = AppLock(FixedClock()) { chosen || required }
        follow(lock)
        runsAgents.value = false
        runCurrent()
        assertTrue(lock.locked.value)
    }
}
