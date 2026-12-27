package app.notesmcp.android.di

import app.notesmcp.android.core.connectivity.ConnectivityMonitor
import app.notesmcp.android.data.outbox.OutboxRepository
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.remote.PeopleApi
import app.notesmcp.android.data.remote.ProjectsApi
import app.notesmcp.android.data.repository.BatchEditor
import app.notesmcp.android.data.repository.CatalogEditor
import app.notesmcp.android.data.repository.ChangeReviewer
import app.notesmcp.android.data.repository.DefaultBatchEditor
import app.notesmcp.android.data.repository.DefaultCatalogEditor
import app.notesmcp.android.data.repository.DefaultChangeReviewer
import app.notesmcp.android.data.repository.DefaultItemEditor
import app.notesmcp.android.data.repository.ItemEditor
import app.notesmcp.android.data.repository.ReadRepository
import app.notesmcp.android.data.repository.SessionRepository

/** What a write reaches outside this module, looked up when it happens. */
class EditingCalls(
    /** A run was started or skipped, so the notification that counts the waiting ones is corrected. */
    val runsAnswered: () -> Unit,
    val outbox: () -> OutboxRepository
)

/** Every write the screens make, and the lists each kind of write reads again afterwards. */
class EditingModule(
    client: ApiClient,
    api: NotesApi,
    session: SessionRepository,
    connectivity: ConnectivityMonitor,
    reads: ReadRepository,
    sync: SyncModule,
    calls: EditingCalls
) {
    internal val refresh = WriteRefresh(sync.scheduler, sync.counts)

    private val canWrite = { session.account.value?.canWrite == true }
    private val isOnline = { connectivity.isOnline }

    val items: ItemEditor = DefaultItemEditor(
        api = api,
        people = PeopleApi(client),
        canWrite = canWrite,
        isOnline = isOnline,
        afterWrite = { _, _ -> refresh.afterWrite() },
        queue = { id, action -> calls.outbox().queueChange(id, action) }
    )

    val reviewer: ChangeReviewer = DefaultChangeReviewer(
        api = api,
        canWrite = canWrite,
        isOnline = isOnline,
        afterReview = { _ -> refresh.afterWrite() }
    )

    val catalog: CatalogEditor = DefaultCatalogEditor(
        api = api,
        projects = ProjectsApi(client),
        canWrite = canWrite,
        isOnline = isOnline,
        afterWrite = { action ->
            CatalogRefresh(reads, sync.tasks, sync.today, sync.counts, calls.runsAnswered).after(action)
        },
        canAdmin = { session.account.value?.canAdmin == true }
    )

    val batch: BatchEditor = DefaultBatchEditor(items, api.bulk) { refresh.afterWrite() }
}
