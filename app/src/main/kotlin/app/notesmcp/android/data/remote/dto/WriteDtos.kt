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
data class CreateProjectRequestDto(val name: String, @SerialName("idempotency_key") val idempotencyKey: String)

@Serializable
data class CreateTagRequestDto(val name: String)

@Serializable
data class TagCreatedDto(val name: String, val created: Boolean = true)
