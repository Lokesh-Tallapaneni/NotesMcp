package app.notesmcp.android.data.local

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import androidx.room.Transaction
import androidx.room.Update
import androidx.room.Upsert
import kotlinx.coroutines.flow.Flow

private const val SQL_VARIABLE_CHUNK = 500

/** One item as a refresh delivers it, before it is split across tables. */
data class SyncedItem(
    val item: ItemEntity,
    val status: ItemStatusEntity?,
    val tags: List<String>,
    /** True when the endpoint carries only id, title and done; other columns of an existing row are kept. */
    val partial: Boolean = false
)

@Dao
abstract class ItemDao {
    @Transaction
    @Query("SELECT * FROM items WHERE pending = 1 ORDER BY syncedAt DESC")
    abstract fun observePending(): Flow<List<ItemWithDetails>>

    @Query("SELECT * FROM items WHERE id = :id")
    abstract suspend fun getItem(id: String): ItemEntity?

    @Query("UPDATE items SET done = :done WHERE id = :id")
    abstract suspend fun setDone(id: String, done: Boolean)

    @Query("UPDATE items SET dueAt = :dueAt WHERE id = :id")
    abstract suspend fun setDue(id: String, dueAt: String?)

    @Query("UPDATE items SET updatedAt = :updatedAt WHERE id = :id")
    abstract suspend fun setUpdatedAt(id: String, updatedAt: String)

    @Query("UPDATE items SET title = :title, updatedAt = :updatedAt WHERE id = :id AND pending = 1")
    abstract suspend fun renamePending(id: String, title: String, updatedAt: String)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    abstract suspend fun insertPending(item: ItemEntity)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    abstract suspend fun insertPendingStatus(row: ItemStatusEntity)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    abstract suspend fun insertPendingTags(rows: List<ItemTagEntity>)

    @Query("DELETE FROM item_tags WHERE itemId = :id")
    abstract suspend fun deleteItemTags(id: String)

    @Query("DELETE FROM item_status WHERE itemId = :id")
    abstract suspend fun deleteItemStatus(id: String)

    @Query("DELETE FROM items WHERE id = :id AND pending = 1")
    abstract suspend fun deletePendingRow(id: String)

    /** Removes a pending item and what hangs off it (tags, status). Never touches a row the server owns. */
    @Transaction
    open suspend fun discardPending(id: String) {
        deleteItemTags(id)
        deleteItemStatus(id)
        deletePendingRow(id)
    }

    /** Writes a pending item with its tags and status in one transaction. */
    @Transaction
    open suspend fun savePending(item: ItemEntity, status: ItemStatusEntity?, tags: List<String>) {
        insertPending(item)
        deleteItemTags(item.id)
        if (tags.isNotEmpty()) insertPendingTags(tags.map { ItemTagEntity(item.id, it) })
        status?.let { insertPendingStatus(it) }
    }

    @Transaction
    @Query(
        "SELECT i.* FROM items i JOIN scope_members m ON m.itemId = i.id " +
            "WHERE m.scope = :scope ORDER BY m.position"
    )
    abstract fun observeScope(scope: String): Flow<List<ItemWithDetails>>

    @Transaction
    @Query(
        "SELECT i.*, m.scope AS scopeName FROM items i JOIN scope_members m ON m.itemId = i.id " +
            "WHERE m.scope IN (:scopes) ORDER BY m.scope, m.position"
    )
    abstract fun observeScopes(scopes: List<String>): Flow<List<ScopedItem>>

    /** Saved items whose title contains [pattern] (a LIKE pattern, already escaped with backslash), newest first. */
    @Query("SELECT * FROM items WHERE title LIKE :pattern ESCAPE '\\' ORDER BY updatedAt DESC LIMIT :limit")
    abstract suspend fun searchTitles(pattern: String, limit: Int): List<ItemEntity>

    @Query("SELECT id FROM items WHERE pending = 1 AND id IN (:ids)")
    protected abstract suspend fun pendingAmong(ids: List<String>): List<String>

    @Upsert
    protected abstract suspend fun upsertItems(items: List<ItemEntity>)

    @Upsert
    protected abstract suspend fun upsertStatuses(rows: List<ItemStatusEntity>)

    @Insert(onConflict = OnConflictStrategy.IGNORE)
    protected abstract suspend fun insertIfAbsent(items: List<ItemEntity>)

    /** A slim row's columns; its ref fills in one a known item lacks (stored before version 10), never clears one. */
    @Query("UPDATE items SET title = :title, done = :done, ref = COALESCE(:ref, ref) WHERE id = :id AND pending = 0")
    protected abstract suspend fun updatePartial(id: String, title: String, done: Boolean, ref: String?)

    @Query("DELETE FROM item_status WHERE itemId IN (:ids)")
    protected abstract suspend fun deleteStatuses(ids: List<String>)

    @Query("DELETE FROM item_tags WHERE itemId IN (:ids)")
    protected abstract suspend fun deleteTags(ids: List<String>)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    protected abstract suspend fun insertTags(rows: List<ItemTagEntity>)

    @Query("DELETE FROM scope_members WHERE scope = :scope")
    protected abstract suspend fun deleteScope(scope: String)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    protected abstract suspend fun insertMembers(rows: List<ScopeMemberEntity>)

    @Query("DELETE FROM items WHERE pending = 0 AND id NOT IN (SELECT itemId FROM scope_members)")
    protected abstract suspend fun deleteOrphanItems()

    @Query("DELETE FROM item_status WHERE itemId NOT IN (SELECT id FROM items)")
    protected abstract suspend fun deleteOrphanStatuses()

    @Query("DELETE FROM item_tags WHERE itemId NOT IN (SELECT id FROM items)")
    protected abstract suspend fun deleteOrphanTags()

    /**
     * Replaces everything the given scopes cover in one transaction (spec 7.3), so a screen never sees half a
     * refresh. Pending rows are never changed, only listed in their scope. Rows no scope returns any more are
     * deleted at the end.
     */
    @Transaction
    open suspend fun replaceScopes(scopes: Map<String, List<SyncedItem>>) {
        val all = scopes.values.flatten()
        val pending = all.map { it.item.id }.distinct().chunked(SQL_VARIABLE_CHUNK).flatMap { pendingAmong(it) }.toSet()
        val (partialRows, fullRows) = all.filter { it.item.id !in pending }.partition { it.partial }
        fullRows.distinctBy { it.item.id }.chunked(SQL_VARIABLE_CHUNK).forEach { chunk -> storeFull(chunk) }
        insertIfAbsent(partialRows.map { it.item })
        partialRows.forEach { updatePartial(it.item.id, it.item.title, it.item.done, it.item.ref) }
        scopes.forEach { (scope, rows) ->
            deleteScope(scope)
            insertMembers(rows.mapIndexed { position, row -> ScopeMemberEntity(scope, row.item.id, position) })
        }
        deleteOrphanItems()
        deleteOrphanStatuses()
        deleteOrphanTags()
    }

    private suspend fun storeFull(chunk: List<SyncedItem>) {
        val ids = chunk.map { it.item.id }
        upsertItems(chunk.map { it.item })
        deleteStatuses(ids)
        deleteTags(ids)
        upsertStatuses(chunk.mapNotNull { it.status })
        insertTags(chunk.flatMap { row -> row.tags.map { ItemTagEntity(row.item.id, it) } })
    }
}

@Dao
interface NavCountsDao {
    @Query("SELECT * FROM nav_counts WHERE id = 0")
    fun observe(): Flow<NavCountsEntity?>

    @Upsert
    suspend fun save(row: NavCountsEntity)
}

@Dao
interface SyncStateDao {
    @Query("SELECT * FROM sync_state WHERE scope = :scope")
    fun observe(scope: String): Flow<SyncStateEntity?>

    @Query("SELECT * FROM sync_state WHERE scope = :scope")
    suspend fun get(scope: String): SyncStateEntity?

    @Upsert
    suspend fun save(row: SyncStateEntity)
}

private const val KEPT_ITEM_SNAPSHOTS = 200

@Dao
interface SnapshotDao {
    @Query("SELECT * FROM snapshots WHERE cacheKey = :cacheKey")
    fun observe(cacheKey: String): Flow<SnapshotEntity?>

    @Upsert
    suspend fun save(row: SnapshotEntity)

    @Query("DELETE FROM snapshots WHERE cacheKey = :cacheKey")
    suspend fun delete(cacheKey: String)

    /** Opened items are cached one by one; only the most recent ones are kept so the cache stays small. */
    @Query(
        "DELETE FROM snapshots WHERE cacheKey LIKE 'item:%' AND cacheKey NOT IN " +
            "(SELECT cacheKey FROM snapshots WHERE cacheKey LIKE 'item:%' " +
            "ORDER BY fetchedAt DESC LIMIT $KEPT_ITEM_SNAPSHOTS)"
    )
    suspend fun trimItemSnapshots()
}

@Dao
interface OutboxDao {
    @Insert
    suspend fun insert(row: OutboxEntity): Long

    @Query("SELECT * FROM outbox WHERE state != 'DONE' ORDER BY id")
    fun observeOpen(): Flow<List<OutboxEntity>>

    @Query("SELECT COUNT(*) FROM outbox WHERE state != 'DONE'")
    fun observeOpenCount(): Flow<Int>

    @Query("SELECT * FROM outbox WHERE state = 'PENDING' ORDER BY id")
    suspend fun pendingInOrder(): List<OutboxEntity>

    @Query("SELECT * FROM outbox WHERE id = :id")
    suspend fun get(id: Long): OutboxEntity?

    @Query("SELECT * FROM outbox WHERE localRef = :localRef")
    suspend fun byLocalRef(localRef: String): OutboxEntity?

    @Update
    suspend fun update(row: OutboxEntity)

    @Query("DELETE FROM outbox WHERE id = :id")
    suspend fun delete(id: Long)

    @Query("DELETE FROM outbox WHERE state = 'DONE'")
    suspend fun deleteDone()

    /** A crash or kill while sending leaves SENDING rows; they are safe to try again (same key). */
    @Query("UPDATE outbox SET state = 'PENDING' WHERE state = 'SENDING'")
    suspend fun resetSending()

    @Query("SELECT * FROM outbox WHERE payload LIKE :pattern")
    suspend fun payloadsLike(pattern: String): List<OutboxEntity>
}
