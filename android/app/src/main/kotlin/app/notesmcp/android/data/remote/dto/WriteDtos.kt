package app.notesmcp.android.data.remote.dto

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/** The body of POST items. Due date and priority are not accepted here; they are separate follow-up calls. */
@Serializable
data class CreateItemRequestDto(
    val title: String,
    val body: String = "",
    @SerialName("project_id") val projectId: String? = null,
    val tags: List<String> = emptyList(),
    @SerialName("is_task") val isTask: Boolean,
    @SerialName("idempotency_key") val idempotencyKey: String
)

@Serializable
data class DueRequestDto(val due: String)

/** One project change for projects/manage: [action] (create, rename, move or archive) says which fields apply. */
@Serializable
data class ManageProjectRequestDto(
    val action: String,
    @SerialName("project_id") val projectId: String? = null,
    val name: String? = null,
    @SerialName("parent_id") val parentId: String? = null,
    @SerialName("idempotency_key") val idempotencyKey: String? = null
)

/** Edits to an existing item. A null field is left out of the request, so only what changed is sent. */
@Serializable
data class ItemPatchDto(
    val title: String? = null,
    val body: String? = null,
    val due: String? = null,
    @SerialName("clear_due") val clearDue: Boolean? = null,
    @SerialName("project_id") val projectId: String? = null,
    @SerialName("clear_project") val clearProject: Boolean? = null,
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
    @SerialName("expected_updated_at") val expectedUpdatedAt: String? = null
)

@Serializable
data class CommentRequestDto(val body: String)

@Serializable
data class ProjectIdRequestDto(@SerialName("project_id") val projectId: String)

@Serializable
data class ManageTagRequestDto(
    val action: String,
    val name: String,
    @SerialName("new_name") val newName: String? = null
)

/** Adds or removes ([action]) one typed link from [fromItemId] to [toItemId]. */
@Serializable
data class ManageLinkRequestDto(
    val action: String,
    @SerialName("from_item_id") val fromItemId: String,
    @SerialName("to_item_id") val toItemId: String,
    @SerialName("link_type") val linkType: String
)

/** Adds or removes ([action]) the edge that makes [blockedId] wait on [blockerId]. */
@Serializable
data class ManageDependencyRequestDto(
    val action: String,
    @SerialName("blocker_id") val blockerId: String,
    @SerialName("blocked_id") val blockedId: String
)

@Serializable
data class RuleRequestDto(val rule: String, val enabled: Boolean)

/** One sync request: a [source] name, or none for every source. */
@Serializable
data class SyncRequestDto(val source: String? = null)

/** What a sync says about one source: `ok`, `partial`, `running` (still going), `failed`, `not_configured`, ... */
@Serializable
data class SyncResultDto(val outcome: String, val error: String? = null)

/** The sync answer: one result per source that was synced, by source name. */
@Serializable
data class SyncResultsDto(val results: Map<String, SyncResultDto> = emptyMap())

@Serializable
data class BodyTaskRequestDto(val line: Int, val checked: Boolean)

@Serializable
data class DeleteForeverRequestDto(val ids: List<String>)

@Serializable
data class EmptyArchiveRequestDto(val confirm: String)

@Serializable
data class AttachmentUploadDto(
    @SerialName("file_name") val fileName: String,
    @SerialName("content_base64") val contentBase64: String
)

/** `projects/unarchive`: the restored project and whether it went to the top level (its parent was archived). */
@Serializable
data class UnarchivedProjectDto(
    val id: String,
    val name: String,
    @SerialName("moved_to_root") val movedToRoot: Boolean = false
)

/** `items/{id}/assignee`: a name, or null (left out of the body) to clear. */
@Serializable
data class AssigneeRequestDto(val assignee: String?)

/** `settings/me`: the name local tasks are assigned to for "Assigned to me". */
@Serializable
data class MeDto(val name: String = "")

/** `queries/assignees`: recent local assignee names, newest first. */
@Serializable
data class AssigneesDto(val assignees: List<String> = emptyList())
