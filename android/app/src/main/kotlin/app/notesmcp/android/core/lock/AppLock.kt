package app.notesmcp.android.core.lock

import app.notesmcp.android.core.time.AppClock
import java.time.Duration
import java.time.Instant
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/** How long the app may be out of sight before it asks again. */
val LOCK_GRACE: Duration = Duration.ofSeconds(30)

/**
 * Decides when the optional app lock asks for the screen lock again: on every cold start, and after the app has
 * been out of sight for longer than [LOCK_GRACE]. It holds no secrets and knows nothing about biometrics.
 */
class AppLock(private val clock: AppClock, private val enabled: () -> Boolean) {
    private val mutableLocked = MutableStateFlow(enabled())
    private var leftAt: Instant? = null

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
        if (!enabled()) mutableLocked.value = false
    }
}
