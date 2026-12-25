package app.notesmcp.android.core.lock

import app.notesmcp.android.core.time.AppClock
import java.time.Duration
import java.time.Instant
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.distinctUntilChanged

/** How long the app may be out of sight before it asks again. */
val LOCK_GRACE: Duration = Duration.ofSeconds(30)

/**
 * Decides when the optional app lock asks for the screen lock again: on every cold start, and after the app has
 * been out of sight for longer than [LOCK_GRACE]. It holds no secrets and knows nothing about biometrics.
 */
class AppLock(private val clock: AppClock, private val enabled: () -> Boolean) {
    private val mutableLocked = MutableStateFlow(enabled())
    private var leftAt: Instant? = null

    /** Whether the lock was on at the last change, so a lock that only now became required can close at once. */
    private var wasEnabled = enabled()

    val locked: StateFlow<Boolean> = mutableLocked

    fun onBackground() {
        leftAt = clock.now()
    }

    fun onForeground() {
        val away = leftAt?.let { Duration.between(it, clock.now()) }
        if (enabled() && away != null && away >= LOCK_GRACE) mutableLocked.value = true
        leftAt = null
    }

    fun unlock() {
        mutableLocked.value = false
    }

    /** Turning the lock off opens the app at once; turning it on does not lock the screen being used. */
    fun onSettingChanged() {
        wasEnabled = enabled()
        if (!wasEnabled) mutableLocked.value = false
    }

    /**
     * The signed-in key started or stopped requiring the lock. One that starts while the lock was off closes the app
     * at once, so a key that runs agents is never used before the first unlock or PIN. One that stops never opens it:
     * the key may have been narrowed or revoked (a lost phone), and only [unlock] opens a locked app.
     */
    fun onRequirementChanged() {
        val now = enabled()
        if (now && !wasEnabled) mutableLocked.value = true
        wasEnabled = now
    }
}

/** Keeps [setRequired] in step with [required] (the signed-in key runs agents) and [lock] with both. */
suspend fun followLockRequirement(required: Flow<Boolean>, setRequired: (Boolean) -> Unit, lock: AppLock) {
    required.distinctUntilChanged().collect {
        setRequired(it)
        lock.onRequirementChanged()
    }
}
