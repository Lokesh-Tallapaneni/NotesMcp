package app.notesmcp.android.domain.freshness

import java.time.Duration
import java.time.Instant

/** How old the data on a screen is, in the units the footer shows (spec 7.4). */
sealed interface Freshness {
    data object Never : Freshness

    data object JustNow : Freshness

    data class MinutesAgo(val minutes: Int) : Freshness

    data class HoursAgo(val hours: Int) : Freshness

    data class DaysAgo(val days: Int) : Freshness

    /** Older than a day: shown with a stronger note when offline. */
    val isStale: Boolean get() = this is DaysAgo || (this is HoursAgo && hours >= STALE_HOURS)

    companion object {
        private const val STALE_HOURS = 24

        fun of(lastUpdated: Instant?, now: Instant): Freshness {
            if (lastUpdated == null) return Never
            val age = Duration.between(lastUpdated, now).coerceAtLeast(Duration.ZERO)
            return when {
                age < Duration.ofMinutes(1) -> JustNow
                age < Duration.ofHours(1) -> MinutesAgo(age.toMinutes().toInt())
                age < Duration.ofDays(1) -> HoursAgo(age.toHours().toInt())
                else -> DaysAgo(age.toDays().toInt())
            }
        }
    }
}
