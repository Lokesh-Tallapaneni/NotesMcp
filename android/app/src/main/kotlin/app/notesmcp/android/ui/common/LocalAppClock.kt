package app.notesmcp.android.ui.common

import androidx.compose.runtime.staticCompositionLocalOf
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.core.time.SystemAppClock

/**
 * The app's clock for screens: what "now" is for a swipe's "tomorrow" and for a ticking "running for 12 s". The shell
 * provides the container's clock, so tests drive it with a fake one; composables never read the wall clock themselves.
 */
val LocalAppClock = staticCompositionLocalOf<AppClock> { SystemAppClock }
