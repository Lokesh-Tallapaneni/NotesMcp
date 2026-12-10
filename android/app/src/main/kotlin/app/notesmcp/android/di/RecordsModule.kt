package app.notesmcp.android.di

import app.notesmcp.android.core.connectivity.ConnectivityMonitor
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.CommentsApi
import app.notesmcp.android.data.remote.RecordsApi
import app.notesmcp.android.data.repository.DefaultRecordComments
import app.notesmcp.android.data.repository.DefaultRecordEditor
import app.notesmcp.android.data.repository.RecordComments
import app.notesmcp.android.data.repository.RecordEditor
import app.notesmcp.android.data.repository.RecordsRepository
import app.notesmcp.android.data.repository.SessionRepository
import app.notesmcp.android.domain.model.RecordNotice
import app.notesmcp.android.domain.time.ServerDay
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.flow.MutableStateFlow

/** The record screens' pieces: the saved reads, the editor behind the form, and the toast a save leaves. */
class RecordsModule(
    client: ApiClient,
    snapshots: SnapshotDao,
    clock: AppClock,
    work: CoroutineDispatcher,
    session: SessionRepository,
    connectivity: ConnectivityMonitor
) {
    private val api = RecordsApi(client)

    val repository = RecordsRepository(api, snapshots, clock, work, { session.account.value?.serverTimezone })

    val editor: RecordEditor = DefaultRecordEditor(
        api,
        canWrite = { session.account.value?.canWrite == true },
        isOnline = { connectivity.isOnline },
        afterSave = repository::refreshAfterWrite,
        afterBatch = repository::refreshType,
        zone = { ServerDay.zoneOf(session.account.value?.serverTimezone) }
    )

    val comments: RecordComments = DefaultRecordComments(
        CommentsApi(client),
        canWrite = { session.account.value?.canWrite == true },
        isOnline = { connectivity.isOnline }
    )

    /** What the page after the record form says once ("Added Job: Backend"). */
    val notice = MutableStateFlow<RecordNotice?>(null)
}
