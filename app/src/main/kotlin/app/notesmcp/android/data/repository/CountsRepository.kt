package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.local.NavCountsDao
import app.notesmcp.android.data.mapper.toDomain
import app.notesmcp.android.data.sync.SyncEngine
import app.notesmcp.android.domain.model.NavCounts
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map

interface CountsRepository {
    /** The navigation badges, or null before the first refresh. */
    fun observe(): Flow<NavCounts?>

    suspend fun refresh(): AppResult<Unit>
}

class DefaultCountsRepository(private val counts: NavCountsDao, private val sync: SyncEngine) : CountsRepository {
    override fun observe(): Flow<NavCounts?> = counts.observe().map { it?.toDomain() }

    override suspend fun refresh(): AppResult<Unit> = sync.refreshCounts()
}
