package app.notesmcp.android.di

import app.notesmcp.android.data.repository.CountsRepository
import app.notesmcp.android.data.repository.ReadRepository
import app.notesmcp.android.data.repository.TaskRepository
import app.notesmcp.android.data.repository.TodayRepository
import app.notesmcp.android.domain.edit.CatalogAction

/** What to read again after a project, tag, view, rule, archive or source change, so every screen agrees. */
internal class CatalogRefresh(
    private val readRepository: ReadRepository,
    private val taskRepository: TaskRepository,
    private val todayRepository: TodayRepository,
    private val countsRepository: CountsRepository,
    /** Corrects the notification that names how many runs wait. */
    private val runsAnswered: () -> Unit
) {
    suspend fun after(action: CatalogAction) {
        // The badge counts runs that wait; the run screens read again when their action is done.
        if (action is CatalogAction.StartRun || action is CatalogAction.SkipRun) {
            runsAnswered()
            countsRepository.refresh()
            return
        }
        // The chat list follows the server's live chat events; nothing else depends on a chat.
        if (action.isChatOnly()) return
        // A star changes only the sidebar list, which rides on the counts.
        if (action is CatalogAction.StarProject) {
            countsRepository.refresh()
            return
        }
        refreshTogether(reads(action))
    }

    private fun CatalogAction.isChatOnly() = this is CatalogAction.ArchiveChat ||
        this is CatalogAction.RestoreChat ||
        this is CatalogAction.RestoreGroup ||
        this is CatalogAction.SendHeld ||
        this is CatalogAction.DeclineHeld

    private fun reads(action: CatalogAction): List<suspend () -> Unit> = buildList {
        when (action) {
            is CatalogAction.CreateProject -> add { readRepository.refreshProjects() }
            is CatalogAction.MoveProject -> {
                add { readRepository.refreshProjects() }
                add { readRepository.project(action.projectId).refresh() }
            }
            is CatalogAction.RenameProject, is CatalogAction.ArchiveProject, is CatalogAction.UnarchiveProject -> {
                add { readRepository.refreshProjects() }
                if (action is CatalogAction.RenameProject) add { readRepository.project(action.projectId).refresh() }
                add { todayRepository.refresh() }
            }
            is CatalogAction.SetProjectTarget -> {
                add { readRepository.refreshProjects() }
                add { readRepository.project(action.projectId).refresh() }
            }
            is CatalogAction.SaveView, is CatalogAction.RenameView, is CatalogAction.DeleteView ->
                add { readRepository.savedViews().refresh() }
            is CatalogAction.SetRule, is CatalogAction.RunAgent ->
                add { readRepository.agents().refresh() }
            is CatalogAction.DeleteForever, is CatalogAction.EmptyArchive -> {
                add { readRepository.archive().refresh() }
                add { countsRepository.refresh() }
            }
            is CatalogAction.SyncSource, CatalogAction.SyncAll, is CatalogAction.DisconnectSource -> {
                add { readRepository.sources().refresh() }
                // Deleting a source's items changes the counts every list shows; a refresh is cheap either way.
                add { countsRepository.refresh() }
            }
            else -> add { readRepository.tags().refresh() }
        }
        add { taskRepository.refresh() }
    }
}
