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
    private val countsRepository: CountsRepository
) {
    suspend fun after(action: CatalogAction) {
        when (action) {
            is CatalogAction.CreateProject -> readRepository.refreshProjects()
            is CatalogAction.MoveProject -> {
                readRepository.refreshProjects()
                readRepository.project(action.projectId).refresh()
            }
            is CatalogAction.RenameProject, is CatalogAction.ArchiveProject, is CatalogAction.UnarchiveProject -> {
                readRepository.refreshProjects()
                if (action is CatalogAction.RenameProject) readRepository.project(action.projectId).refresh()
                todayRepository.refresh()
            }
            is CatalogAction.SaveView, is CatalogAction.DeleteView -> readRepository.savedViews().refresh()
            is CatalogAction.SetRule -> readRepository.agents().refresh()
            is CatalogAction.DeleteForever, CatalogAction.EmptyArchive -> {
                readRepository.archive().refresh()
                countsRepository.refresh()
            }
            is CatalogAction.SyncSource, CatalogAction.SyncAll -> {
                readRepository.sources().refresh()
                taskRepository.refresh()
            }
            else -> readRepository.tags().refresh()
        }
        taskRepository.refresh()
    }
}
