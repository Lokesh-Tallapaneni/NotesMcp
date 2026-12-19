package app.notesmcp.android.data.remote.dto

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject

/** Every project that has record types, as the record-types overview route sends it. */
@Serializable
data class RecordsOverviewDto(val projects: List<RecordProjectDto>)

@Serializable
data class RecordProjectDto(val id: String, val name: String, val types: List<RecordTypeDto>)

@Serializable
data class RecordTypeDto(
    val name: String,
    val purpose: String = "",
    val records: Int = 0,
    @SerialName("points_to") val pointsTo: List<String> = emptyList(),
    val violations: Int = 0,
    val mode: String = "enforce"
)

/** A board of one type grouped by an enum [field]: every column's first page, read together. */
@Serializable
data class RecordBoardDto(val field: String, val columns: List<RecordBoardColumnDto>)

/** One board column: [key] is an option, "" for "No value", or null for "Other values". */
@Serializable
data class RecordBoardColumnDto(
    val key: String?,
    val total: Int,
    @SerialName("next_cursor") val nextCursor: String?,
    val items: List<JsonObject>
)

/** One page of compact rows from `records/find`; each row holds its id and the type's summary values. */
@Serializable
data class RecordRowsDto(
    val total: Int,
    @SerialName("next_cursor") val nextCursor: String? = null,
    @SerialName("items") val rows: List<JsonObject> = emptyList(),
    /** Asked for with `include=violations`: what each broken row breaks, by record id. */
    val violations: Map<String, List<JsonObject>> = emptyMap()
)

/** One record with its type, resolved references, referrers, linked items and rule breaks. */
@Serializable
data class RecordPageDto(
    val id: String,
    val project: RecordProjectRefDto,
    val type: RecordTypeInfoDto,
    val title: String,
    val record: JsonObject,
    val references: Map<String, List<RecordRefDto>> = emptyMap(),
    @SerialName("referenced_by") val referencedBy: List<RecordReferrersDto> = emptyList(),
    val links: List<RecordLinkDto> = emptyList(),
    val violations: List<JsonObject> = emptyList()
)

@Serializable
data class RecordProjectRefDto(val id: String, val name: String)

@Serializable
data class RecordTypeInfoDto(
    val name: String,
    val mode: String = "enforce",
    val fields: List<RecordFieldDefDto>,
    @SerialName("shown_fields") val shownFields: List<String> = emptyList()
)

/** What a record write answers: the stored record, whether it was newly made and the rules it breaks (report mode). */
@Serializable
data class RecordWriteDto(
    val record: JsonObject,
    val created: Boolean = false,
    val violations: List<JsonObject> = emptyList()
)

@Serializable
data class RecordRefDto(val id: String, val title: String, val type: String = "", val archived: Boolean = false)

@Serializable
data class RecordReferrersDto(
    val type: String,
    val field: String,
    val count: Int,
    val items: List<RecordRefDto> = emptyList()
)

@Serializable
data class RecordLinkDto(
    @SerialName("item_id") val itemId: String,
    val title: String,
    @SerialName("link_type") val linkType: String = ""
)

/** Matches of the record-search route. */
@Serializable
data class RecordSearchDto(
    val total: Int = 0,
    @SerialName("next_cursor") val nextCursor: String? = null,
    @SerialName("items") val rows: List<RecordHitDto> = emptyList()
)

@Serializable
data class RecordHitDto(val id: String, val title: String, val type: String, val project: RecordProjectRefDto)
