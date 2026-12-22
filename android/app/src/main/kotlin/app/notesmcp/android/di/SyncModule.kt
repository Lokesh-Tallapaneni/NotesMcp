package app.notesmcp.android.di

import app.notesmcp.android.core.connectivity.ConnectivityMonitor
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.AppDatabase
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.repository.CountsRepository
import app.notesmcp.android.data.repository.DefaultCountsRepository
import app.notesmcp.android.data.repository.DefaultTaskRepository
import app.notesmcp.android.data.repository.DefaultTodayRepository
import app.notesmcp.android.data.repository.SessionRepository
import app.notesmcp.android.data.repository.TaskRepository
import app.notesmcp.android.data.repository.TodayRepository
import app.notesmcp.android.data.sync.SyncEngine
import app.notesmcp.android.data.sync.SyncScheduler
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.StateFlow

/** The lists kept on the phone (Today, tasks, the bar's counts), the engine that fills them and its schedule. */
class SyncModule(
    api: NotesApi,
    database: AppDatabase,
    clock: AppClock,
    connectivity: ConnectivityMonitor,
    session: SessionRepository,
    itemChanges: Flow<Unit>,
    liveConnected: StateFlow<Boolean>
) {
    private val engine = SyncEngine(
        api,
        database.itemDao(),
        database.navCountsDao(),
        database.syncStateDao(),
        database.snapshotDao(),
        clock,
        onUnauthorized = { session.markKeyRejected() }
    )

    val today: TodayRepository = DefaultTodayRepository(
        database.itemDao(),
        database.syncStateDao(),
        database.snapshotDao(),
        engine,
        clock,
        serverTimezone = { session.account.value?.serverTimezone }
    )

    val tasks: TaskRepository =
        DefaultTaskRepository(database.itemDao(), database.syncStateDao(), database.snapshotDao(), engine, api)

    val counts: CountsRepository = DefaultCountsRepository(database.navCountsDao(), engine)

    val scheduler = SyncScheduler(connectivity, today, tasks, counts, session.keyRejected, itemChanges, liveConnected)
}
