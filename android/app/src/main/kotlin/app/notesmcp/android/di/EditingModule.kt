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

/** Every write the screens make, and the lists each kind of write reads again afterwards. */
class EditingModule(
    client: ApiClient,
    api: NotesApi,
    session: SessionRepository,
    connectivity: ConnectivityMonitor,
    reads: ReadRepository,
    sync: SyncModule,
    outbox: () -> OutboxRepository
) {
    internal val refresh = WriteRefresh(reads, sync.tasks, sync.today, sync.counts)

    private val canWrite = { session.account.value?.canWrite == true }
    private val isOnline = { connectivity.isOnline }

    val items: ItemEditor = DefaultItemEditor(
        api = api,
        people = PeopleApi(client),
        canWrite = canWrite,
        isOnline = isOnline,
        afterWrite = { id, action -> refresh.afterEdit(id, action) },
        queue = { id, action -> outbox().queueChange(id, action) }
    )

    val reviewer: ChangeReviewer = DefaultChangeReviewer(
        api = api,
        canWrite = canWrite,
        isOnline = isOnline,
        afterReview = { reverted -> refresh.afterReview(reverted) }
    )

    val catalog: CatalogEditor = DefaultCatalogEditor(
        api = api,
        projects = ProjectsApi(client),
        canWrite = canWrite,
        isOnline = isOnline,
        afterWrite = { action -> CatalogRefresh(reads, sync.tasks, sync.today, sync.counts).after(action) },
        canAdmin = { session.account.value?.canAdmin == true }
    )

    val batch: BatchEditor = DefaultBatchEditor(items, api.bulk) { refresh.afterBatch() }
}
