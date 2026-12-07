package app.notesmcp.android.di

import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch

/**
 * Runs every read at once and returns when all are done: after a write, about one round trip of
 * waiting instead of one per list. A failing read cancels the others and is rethrown.
 */
internal suspend fun refreshTogether(reads: List<suspend () -> Unit>) {
    coroutineScope { reads.forEach { read -> launch { read() } } }
}
