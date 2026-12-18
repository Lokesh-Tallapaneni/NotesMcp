package app.notesmcp.android.di

import app.notesmcp.android.data.repository.CountsRepository
import app.notesmcp.android.data.repository.ReadRepository
import app.notesmcp.android.data.repository.TaskRepository
import app.notesmcp.android.data.repository.TodayRepository
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.touchesComments
import app.notesmcp.android.domain.edit.touchesNotes

/** What to read again after an item write, a batch, a queued send or a review, all at once. */
internal class WriteRefresh(
    private val readRepository: ReadRepository,
    private val taskRepository: TaskRepository,
    private val todayRepository: TodayRepository,
    private val countsRepository: CountsRepository
) {
    /** The changed item and every list that shows it, so nothing shows the old state. */
    suspend fun afterEdit(itemId: String, action: ItemAction) = refreshTogether(
        buildList {
            add { readRepository.item(itemId).refresh() }
            add { readRepository.itemHistory(itemId).refresh() }
            if (action.touchesComments()) add { readRepository.itemComments(itemId).refresh() }
            if (action is ItemAction.AddAttachment || action is ItemAction.DeleteAttachment) {
                add { readRepository.itemAttachments(itemId).refresh() }
            }
            add { taskRepository.refresh() }
            add { todayRepository.refresh() }
            add { countsRepository.refresh() }
            add { readRepository.inboxTasks().refresh() }
            if (action.touchesNotes()) add { readRepository.notes().refresh() }
        }
    )

    suspend fun afterBatch() = refreshTogether(
        listOf(
            { taskRepository.refresh() },
            { todayRepository.refresh() },
            { countsRepository.refresh() },
            { readRepository.notes().refresh() },
            { readRepository.inboxTasks().refresh() }
        )
    )

    /** A queued item reached the server: its real row replaces the pending one. */
    suspend fun afterSend() = refreshTogether(
        listOf(
            { taskRepository.refresh() },
            { readRepository.notes().refresh() },
            { readRepository.inboxTasks().refresh() },
            { countsRepository.refresh() }
        )
    )

    suspend fun afterReview(reverted: Boolean) = refreshTogether(
        buildList {
            add { readRepository.pendingChanges().refresh() }
            add { todayRepository.refresh() }
            add { countsRepository.refresh() }
            if (reverted) {
                add { taskRepository.refresh() }
                add { readRepository.notes().refresh() }
            }
        }
    )
}
