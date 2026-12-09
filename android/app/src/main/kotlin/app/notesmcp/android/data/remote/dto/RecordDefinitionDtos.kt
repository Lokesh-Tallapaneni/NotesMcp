package app.notesmcp.android.data.remote.dto

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/** A record type's full definition, as the record page sends it under `type`.
 *  `shown_fields` are the fields a compact row carries, decided by the server. */
@Serializable
data class RecordTypeDefinitionDto(
    val id: String = "",
    val name: String,
    val fields: List<RecordFieldDefDto> = emptyList(),
    @SerialName("shown_fields") val shownFields: List<String> = emptyList(),
    val filterable: Map<String, List<String>> = emptyMap(),
    val sortable: List<String> = emptyList()
)

@Serializable
data class RecordFieldDefDto(
    val name: String,
    val kind: String,
    val required: Boolean = false,
    val long: Boolean = false,
    val many: Boolean = false,
    val options: List<String> = emptyList(),
    val item: RecordFieldDefDto? = null,
    val fields: List<RecordFieldDefDto> = emptyList(),
    @SerialName("target_type") val targetType: String? = null,
    val currency: String? = null,
    val precision: Int? = null
)
