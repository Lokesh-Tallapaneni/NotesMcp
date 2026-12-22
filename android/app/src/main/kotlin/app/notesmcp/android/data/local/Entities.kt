package app.notesmcp.android.data.local

import androidx.room.ColumnInfo
import androidx.room.Embedded
import androidx.room.Entity
import androidx.room.Index
import androidx.room.PrimaryKey
import androidx.room.Relation

/** An item known locally. [pending] rows were created on the phone and not sent yet; refreshes never touch them. */
@Entity(tableName = "items")
data class ItemEntity(
    @PrimaryKey val id: String,
    val title: String,
    val isTask: Boolean,
    val done: Boolean,
    val dueAt: String?,
    val projectName: String?,
    val source: String,
    val priority: String?,
    val updatedAt: String,
    val pending: Boolean,
    val syncedAt: Long,
    /** Whether the server says this task is assigned to the signed-in key's person. */
    val assignedToMe: Boolean = false,
    /** The local assignee's name, free text (synced tasks use [assignedToMe]). */
    val assignee: String? = null,
    /** How people quote the item: "#123", or its source's own number ("repo#42"); null until the server says. */
    val ref: String? = null
)

@Entity(tableName = "item_status")
data class ItemStatusEntity(
    @PrimaryKey val itemId: String,
    val status: String,
    val daysOverdue: Int,
    val waitingOn: Int,
    val holdsUp: Int
)

@Entity(tableName = "item_tags", primaryKeys = ["itemId", "tagName"], indices = [Index("itemId")])
data class ItemTagEntity(val itemId: String, val tagName: String)

/** Which items a screen's endpoint returned, in server order. Replaced wholesale on each refresh of that scope. */
@Entity(tableName = "scope_members", primaryKeys = ["scope", "itemId"], indices = [Index("itemId")])
data class ScopeMemberEntity(val scope: String, val itemId: String, val position: Int)

@Entity(tableName = "nav_counts")
data class NavCountsEntity(
    @PrimaryKey val id: Int = 0,
    val inbox: Int,
    val tasks: Int,
    val notes: Int,
    val today: Int,
    val sourcesAttention: Int,
    val timezone: String?,
    /** Agent changes waiting for review: what the web badges on Menu. */
    val review: Int = 0,
    /** Agents' messages waiting for your approval: what the Agents entry badges. */
    val agents: Int = 0,
    /** Comma-separated screens in use (review, agents, records); null until a server has said. */
    val pagesInUse: String? = null,
    /** The sidebar's projects as the server's JSON list ([NavProjectDto]); null until a server has sent them. */
    val projects: String? = null
)

@Entity(tableName = "sync_state")
data class SyncStateEntity(
    @PrimaryKey val scope: String,
    val lastSuccessAt: Long?,
    val lastAttemptAt: Long,
    val lastError: String?
)

/** An item with its status row and tag names, as the list screens read it. */
data class ItemWithDetails(
    @Embedded val item: ItemEntity,
    @Relation(parentColumn = "id", entityColumn = "itemId") val status: ItemStatusEntity?,
    @Relation(parentColumn = "id", entityColumn = "itemId") val tags: List<ItemTagEntity>
)

/** An item plus the scope it was listed under, for screens that show several groups from one query. */
data class ScopedItem(
    @ColumnInfo(name = "scopeName") val scope: String,
    @Embedded val item: ItemEntity,
    @Relation(parentColumn = "id", entityColumn = "itemId") val status: ItemStatusEntity?,
    @Relation(parentColumn = "id", entityColumn = "itemId") val tags: List<ItemTagEntity>
)

/**
 * The last answer of a read-only endpoint, kept as the server's JSON so the screen can be drawn offline.
 * [cacheKey] names the endpoint and its arguments, for example "notes" or "item:01ABC".
 */
@Entity(tableName = "snapshots")
data class SnapshotEntity(@PrimaryKey val cacheKey: String, val json: String, val fetchedAt: Long)

/** What an outbox action does. */
enum class OutboxType { CREATE_ITEM, CREATE_PROJECT, CREATE_TAG, ITEM_ACTION, AGENT_POST }

/** Where an outbox action is. NEEDS_ATTENTION is never retried until the user decides. */
enum class OutboxState { PENDING, SENDING, DONE, NEEDS_ATTENTION }

/**
 * One create the user made that has not been confirmed by the server (spec 7.5). Written before anything is sent.
 * [payload] and [followUps] are JSON text; [localRef] is the temporary id the screens use until [serverId] exists.
 */
@Entity(tableName = "outbox")
data class OutboxEntity(
    @PrimaryKey(autoGenerate = true) val id: Long = 0,
    val type: String,
    val payload: String,
    val idempotencyKey: String,
    val state: String,
    val attempts: Int,
    val nextAttemptAt: Long?,
    val lastError: String?,
    val firstSentAt: Long?,
    val serverId: String?,
    val localRef: String,
    val followUps: String,
    val createdAt: Long
)
