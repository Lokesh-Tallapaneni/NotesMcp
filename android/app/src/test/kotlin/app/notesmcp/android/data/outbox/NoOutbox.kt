package app.notesmcp.android.data.outbox

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.outbox.CheckOutcome
import app.notesmcp.android.domain.outbox.NewItem
import app.notesmcp.android.domain.outbox.OutboxAction
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flowOf

/** An outbox that only records the item it was asked to create; other calls are not used by its tests. */
class NoOutbox : OutboxRepository {
    var created: NewItem? = null
    val discarded = mutableListOf<Long>()

    override val actions: Flow<List<OutboxAction>> = flowOf(emptyList())
    override val openCount: Flow<Int> = flowOf(0)

    override suspend fun createItem(item: NewItem): AppResult<String> {
        created = item
        return AppResult.Success("local:1")
    }

    override suspend fun createProject(name: String): AppResult<String> = error("not used")

    override suspend fun createTag(name: String): AppResult<Unit> = error("not used")

    override suspend fun queueChange(itemId: String, action: ItemAction): AppResult<Unit> = error("not used")

    override suspend fun renamePending(localRef: String, title: String): AppResult<Unit> = error("not used")

    override suspend fun withdrawCreate(localRef: String): AppResult<Withdrawal> =
        AppResult.Success(Withdrawal.Dropped)

    override suspend fun discard(id: Long) {
        discarded += id
    }

    override suspend fun retry(id: Long) = Unit

    override suspend fun sendAnyway(id: Long) = Unit

    override suspend fun completeAnyway(id: Long) = Unit
    override suspend fun applyAnyway(id: Long) = Unit

    override suspend fun createWithoutProject(id: Long) = Unit

    override suspend fun check(id: Long): AppResult<CheckOutcome> = error("not used")
}
