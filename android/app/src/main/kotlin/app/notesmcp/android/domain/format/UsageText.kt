package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.Usage
import kotlin.math.roundToInt

/**
 * Memory as the web words it: under 1 GB in whole MB (at least 1), above it in GB with one decimal.
 * Paired with the CPU percent in `agents_usage` ("CPU 12% · 210 MB").
 */
fun memoryText(bytes: Long): String {
    val mb = bytes / BYTES_PER_MB
    return if (mb >= MB_PER_GB) {
        "%.1f GB".format(java.util.Locale.ROOT, mb / MB_PER_GB)
    } else {
        "${maxOf(1, mb.roundToInt())} MB"
    }
}

private const val BYTES_PER_MB = 1024.0 * 1024.0
private const val MB_PER_GB = 1024.0

/** CPU rounded to a whole percent of one core. */
fun cpuPercent(usage: Usage): Int = usage.cpuPercent.roundToInt()
