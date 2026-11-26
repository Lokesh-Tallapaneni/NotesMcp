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

@Serializable
data class PriorityRequestDto(val level: String)

@Serializable
data class PriorityResultDto(val priority: String? = null)

@Serializable
data class RepeatRequestDto(val rule: String)

@Serializable
data class PlanRequestDto(val day: String, val evening: Boolean = false)

/** The server's answer to repeat and plan calls is read for success only. */
@Serializable
data class ChangedDto(
    val repeat: kotlinx.serialization.json.JsonElement? = null,
    val plan: kotlinx.serialization.json.JsonElement? = null
)

@Serializable
data class CreateProjectRequestDto(
    val name: String,
    @SerialName("idempotency_key") val idempotencyKey: String,
    @SerialName("parent_id") val parentId: String? = null
)

@Serializable
data class CreateTagRequestDto(val name: String)

@Serializable
data class TagCreatedDto(val name: String, val created: Boolean = true)

@Serializable
data class DoneRequestDto(val force: Boolean = false)

@Serializable
data class SnoozeRequestDto(val until: String)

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
    @SerialName("expected_updated_at") val expectedUpdatedAt: String? = null
)

@Serializable
data class CommentRequestDto(val body: String)

@Serializable
data class RenameProjectRequestDto(@SerialName("project_id") val projectId: String, val name: String)

/** A null [parentId] is left out of the body, which the server reads as the top level. */
@Serializable
data class MoveProjectRequestDto(
    @SerialName("project_id") val projectId: String,
    @SerialName("parent_id") val parentId: String?
)

@Serializable
data class ProjectIdRequestDto(@SerialName("project_id") val projectId: String)

@Serializable
data class ManageTagRequestDto(
    val action: String,
    val name: String,
    @SerialName("new_name") val newName: String? = null
)

@Serializable
data class LinkRequestDto(
    @SerialName("from_item_id") val fromItemId: String,
    @SerialName("to_item_id") val toItemId: String,
    @SerialName("link_type") val linkType: String
)

@Serializable
data class DependencyRequestDto(
    @SerialName("blocker_id") val blockerId: String,
    @SerialName("blocked_id") val blockedId: String
)

@Serializable
data class RuleRequestDto(val rule: String, val enabled: Boolean)

@Serializable
data class SourceNameRequestDto(val name: String)

/** What `sources/sync-source` says: `ok`, `partial`, `running` (still going), `failed`, `not_configured`, ... */
@Serializable
data class SyncResultDto(val outcome: String, val error: String? = null)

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
