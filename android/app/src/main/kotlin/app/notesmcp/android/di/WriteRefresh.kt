package app.notesmcp.android.di

import app.notesmcp.android.data.repository.CountsRepository
import app.notesmcp.android.data.sync.SyncScheduler

/**
 * What to read again after an item write, a batch, a queued send or a review: the bar's counts and what is on screen,
 * all at once. Lists not on screen read when next shown ([SyncScheduler.afterLocalWrite]).
 */
internal class WriteRefresh(private val scheduler: SyncScheduler, private val countsRepository: CountsRepository) {
    suspend fun afterWrite() = refreshTogether(
        listOf(
            { countsRepository.refresh() },
            { scheduler.afterLocalWrite() }
        )
    )
}
