package app.notesmcp.android.data.remote.dto

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.Transient
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject

/** The body of POST items: the item with its due date, priority and repeat, stored together or not at all. */
@Serializable
data class CreateItemRequestDto(
    val title: String,
    val body: String = "",
    @SerialName("project_id") val projectId: String? = null,
    val tags: List<String> = emptyList(),
    @SerialName("is_task") val isTask: Boolean,
    @SerialName("idempotency_key") val idempotencyKey: String,
    val due: String? = null,
    val priority: String? = null,
    val repeat: String? = null
)

@Serializable
data class DueRequestDto(val due: String)

/** POST projects: a new project, at the top level when [parentId] is null. */
@Serializable
data class CreateProjectRequestDto(
    val name: String,
    @SerialName("parent_id") val parentId: String? = null,
    @SerialName("idempotency_key") val idempotencyKey: String? = null
)

/** The item fields a merge patch can clear; each is sent as JSON null. */
enum class ClearableField(val wire: String) {
    DUE("due"),
    PROJECT("project_id"),
    SNOOZE("snoozed_until"),
    PRIORITY("priority"),
    PLAN("plan"),
    REPEAT("repeat"),
    ASSIGNEE("assignee")
}

/**
 * Edits to an existing item, sent as a merge patch: a null field is left out, so only what changed is
 * sent, and each field in [clear] is sent as null, which clears it. Encode with [encode], not the serializer.
 */
@Serializable
data class ItemPatchDto(
    val title: String? = null,
    val body: String? = null,
    val due: String? = null,
    @SerialName("project_id") val projectId: String? = null,
    @SerialName("add_tags") val addTags: List<String>? = null,
    @SerialName("remove_tags") val removeTags: List<String>? = null,
    val archived: Boolean? = null,
    val done: Boolean? = null,
    val force: Boolean? = null,
    @SerialName("snoozed_until") val snoozedUntil: String? = null,
    val pinned: Boolean? = null,
    val priority: String? = null,
    val plan: String? = null,
    @SerialName("plan_evening") val planEvening: Boolean? = null,
    val repeat: String? = null,
    val assignee: String? = null,
    @SerialName("expected_updated_at") val expectedUpdatedAt: String? = null,
    @SerialName("add_labels") val addLabels: List<String>? = null,
    @SerialName("remove_labels") val removeLabels: List<String>? = null,
    @Transient val clear: Set<ClearableField> = emptySet()
) {
    fun encode(json: Json): String {
        val set = json.encodeToJsonElement(serializer(), this).jsonObject
        return JsonObject(set + clear.associate { it.wire to JsonNull }).toString()
    }
}

/** Keep all: every waiting change up to [upToId], the newest one shown; a later one stays for review. */
@Serializable
data class AcceptAllRequestDto(@SerialName("up_to_id") val upToId: Long)

@Serializable
data class CommentRequestDto(
    @SerialName("item_id") val itemId: String,
    val body: String,
    @SerialName("idempotency_key") val idempotencyKey: String
)

/** A kept comment's new text. */
@Serializable
data class CommentBodyDto(val body: String)

/** POST comments: a new comment on a record (records take no idempotency key). */
@Serializable
data class RecordCommentRequestDto(@SerialName("record_id") val recordId: String, val body: String)

/** POST tags and PATCH tags/{id}: the tag's name. */
@Serializable
data class TagNameRequestDto(val name: String)

/** POST tags/{id}/merge: the tag the merged one folds into. */
@Serializable
data class MergeTagRequestDto(@SerialName("into_id") val intoId: String)

/** POST links: one typed link from [fromItemId] to [toItemId]. */
@Serializable
data class LinkRequestDto(
    @SerialName("from_item_id") val fromItemId: String,
    @SerialName("to_item_id") val toItemId: String,
    @SerialName("link_type") val linkType: String
)

/** POST dependencies: the edge that makes [blockedId] wait on [blockerId]. */
@Serializable
data class DependencyRequestDto(
    @SerialName("blocker_id") val blockerId: String,
    @SerialName("blocked_id") val blockedId: String
)

@Serializable
data class RuleRequestDto(val enabled: Boolean)

/** Archived items to delete for good, by id (at most 500). */
@Serializable
data class PurgeRequestDto(val ids: List<String>)

/** One sync request: a [source] name, or none for every source. */
@Serializable
data class SyncRequestDto(val source: String? = null)

/** What a sync says about one source: `ok`, `partial`, `running` (still going), `failed`, `not_configured`, ... */
@Serializable
data class SyncResultDto(val outcome: String, val error: String? = null)

/** What a disconnect did; a sign-in set in the server's environment keeps the source connected ([envOverrides]). */
@Serializable
data class DisconnectSourceDto(
    @SerialName("items_purged") val itemsPurged: Int,
    @SerialName("env_overrides") val envOverrides: List<EnvOverrideDto>
)

@Serializable
data class EnvOverrideDto(@SerialName("env_var") val envVar: String)

/** The sync answer: one result per source that was synced, by source name. */
@Serializable
data class SyncResultsDto(val results: Map<String, SyncResultDto> = emptyMap())

/** Ticks one checkbox line of the note as it was read: the server refuses it (409) once the note has changed. */
@Serializable
data class BodyTaskRequestDto(
    val line: Int,
    val checked: Boolean,
    @SerialName("expected_updated_at") val expectedUpdatedAt: String
)

@Serializable
data class AttachmentUploadDto(
    @SerialName("file_name") val fileName: String,
    @SerialName("content_base64") val contentBase64: String,
    @SerialName("idempotency_key") val idempotencyKey: String
)

/** `projects/{id}/restore`: the restored project and whether it went to the top level (its parent was archived). */
@Serializable
data class UnarchivedProjectDto(
    val id: String,
    val name: String,
    @SerialName("moved_to_root") val movedToRoot: Boolean = false
)

/** `settings/me`: the name local tasks are assigned to for "Assigned to me". */
@Serializable
data class MeDto(val name: String = "")

/** `settings/appearance`: the palette every page and the app are drawn in (graphite, paper or console). */
@Serializable
data class AppearanceDto(val palette: String)

/** `settings/phone-tabs`: the phone bar's one to four tabs, in the Menu's order; Menu follows them. */
@Serializable
data class PhoneTabsDto(val tabs: List<String>)

/** One person of a project; [id] is what an assignee write or an `@[Name](person:id)` mention takes. */
@Serializable
data class PersonDto(val id: String, val name: String, val detail: String? = null)

/** `projects/{id}/people`: one bounded page of the project's people and whether its items can be assigned. */
@Serializable
data class ProjectPeopleDto(
    val items: List<PersonDto> = emptyList(),
    val source: String = "local",
    @SerialName("can_assign") val canAssign: Boolean = false,
    @SerialName("can_add") val canAdd: Boolean = false,
    val note: String? = null
)
