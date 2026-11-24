package app.notesmcp.android.ui.common

import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow

private const val TICK_MS = 30_000L

/** Emits now and every 30 s, so "Updated 3 min ago" keeps counting while a screen is open. */
fun minuteTicker(): Flow<Unit> = flow {
    while (true) {
        emit(Unit)
        delay(TICK_MS)
    }
}
