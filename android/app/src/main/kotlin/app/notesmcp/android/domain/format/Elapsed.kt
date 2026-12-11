package app.notesmcp.android.domain.format

private const val SECONDS_PER_MINUTE = 60L
private const val SECONDS_PER_HOUR = 3_600L

/** A duration as the web writes it: "0:07", "12:30", "1:02:05". A negative duration (clock skew) is 0:00. */
fun elapsedText(seconds: Long): String {
    val total = seconds.coerceAtLeast(0)
    val hours = total / SECONDS_PER_HOUR
    val minutes = total % SECONDS_PER_HOUR / SECONDS_PER_MINUTE
    val secs = total % SECONDS_PER_MINUTE
    val tail = "%02d".format(secs)
    return if (hours > 0) "$hours:${"%02d".format(minutes)}:$tail" else "$minutes:$tail"
}
