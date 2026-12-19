package app.notesmcp.android.ui.common

import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.domain.time.ServerDay
import java.time.LocalDate
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.map

private const val TICK_MS = 30_000L

/** Emits now and every 30 s, so "Updated 3 min ago" keeps counting while a screen is open. */
fun minuteTicker(): Flow<Unit> = flow {
    while (true) {
        emit(Unit)
        delay(TICK_MS)
    }
}

/** The server's date, emitted again when it turns, so a screen left open over midnight moves "Today" on. */
fun serverDays(clock: AppClock, timezone: String?): Flow<LocalDate> =
    minuteTicker().map { ServerDay.today(clock.now(), timezone) }.distinctUntilChanged()
