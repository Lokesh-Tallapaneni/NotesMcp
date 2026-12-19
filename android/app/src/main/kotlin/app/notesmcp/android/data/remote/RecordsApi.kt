package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.remote.dto.BulkResultDto
import app.notesmcp.android.data.remote.dto.RecordBoardDto
import app.notesmcp.android.data.remote.dto.RecordPageDto
import app.notesmcp.android.data.remote.dto.RecordRowsDto
import app.notesmcp.android.data.remote.dto.RecordSearchDto
import app.notesmcp.android.data.remote.dto.RecordTypeDefinitionDto
import app.notesmcp.android.data.remote.dto.RecordWriteDto
import app.notesmcp.android.data.remote.dto.RecordsOverviewDto
import app.notesmcp.android.data.remote.dto.SavedViewsDto
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonObjectBuilder
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** Reads of the user-defined record types and their records (the web Records pages' calls). */
class RecordsApi(private val client: ApiClient) {
    suspend fun overview(): AppResult<RecordsOverviewDto> =
        client.get(Endpoints.RECORD_TYPES_OVERVIEW, strategy = RecordsOverviewDto.serializer())

    /**
     * One page of [ROWS_PAGE] records of one type (the server's largest page), or as many of them as fit the server's
     * response size cap when their summary fields are long; [orderBy] and [filters] (field, operator, value) narrow it.
     */
    suspend fun rows(
        projectId: String,
        typeName: String,
        orderBy: String? = null,
        descending: Boolean = false,
        filters: List<Triple<String, String, Any>> = emptyList(),
        cursor: String? = null,
        text: String = "",
        fields: List<String>? = null,
        limit: Int = ROWS_PAGE,
        withViolations: Boolean = false
    ): AppResult<RecordRowsDto> {
        val body = buildJsonObject {
            put("project_id", projectId)
            put("type_name", typeName)
            put("limit", limit)
            fields?.let { put("fields", JsonArray(it.map(::JsonPrimitive))) }
            put("fit", true)
            if (withViolations) put("include", JsonArray(listOf(JsonPrimitive("violations"))))
            cursor?.let { put("cursor", it) }
            putQuery(orderBy, descending, filters, text)
        }
        return client.post(Endpoints.RECORDS_FIND, body.toString(), strategy = RecordRowsDto.serializer())
    }

    /**
     * A board of one type grouped by the enum [field]: the first [perColumn] records of every column, with the
     * table's sort, [filters] and [text]; a column's next page is [rows] with its cursor and the column's filters.
     */
    suspend fun board(
        projectId: String,
        typeName: String,
        field: String,
        orderBy: String? = null,
        descending: Boolean = false,
        filters: List<Triple<String, String, Any>> = emptyList(),
        text: String = "",
        fields: List<String> = emptyList(),
        perColumn: Int = ROWS_PAGE
    ): AppResult<RecordBoardDto> {
        val body = buildJsonObject {
            put("project_id", projectId)
            put("type_name", typeName)
            put("field", field)
            put("fields", JsonArray(fields.map(::JsonPrimitive)))
            put("per_column", perColumn)
            putQuery(orderBy, descending, filters, text)
        }
        return client.post(Endpoints.RECORDS_BOARD, body.toString(), strategy = RecordBoardDto.serializer())
    }

    /** The table's search, sort and conditions, sent the same way by a page and by a board. */
    private fun JsonObjectBuilder.putQuery(
        orderBy: String?,
        descending: Boolean,
        filters: List<Triple<String, String, Any>>,
        text: String
    ) {
        if (text.isNotBlank()) put("q", text.trim())
        orderBy?.let {
            put("order_by", it)
            put("order", if (descending) "desc" else "asc")
        }
        if (filters.isNotEmpty()) {
            put(
                "filters",
                JsonArray(
                    filters.map { (field, op, value) ->
                        buildJsonObject {
                            put("field", field)
                            put("op", op)
                            put("value", jsonOf(value))
                        }
                    }
                )
            )
        }
    }

    /** One type's full definition: its fields and rules, the shape of the form. */
    suspend fun definition(projectId: String, typeName: String): AppResult<RecordTypeDefinitionDto> =
        client.get(Endpoints.recordType(projectId, typeName), strategy = RecordTypeDefinitionDto.serializer())

    /** The views saved on the web for one record type (scope record_type:<id>). */
    suspend fun views(typeId: String): AppResult<SavedViewsDto> =
        client.get(Endpoints.SAVED_VIEWS, mapOf("scope" to "record_type:$typeId"), SavedViewsDto.serializer())

    suspend fun page(id: String): AppResult<RecordPageDto> =
        client.get(Endpoints.record(id), strategy = RecordPageDto.serializer())

    suspend fun search(text: String, cursor: String? = null): AppResult<RecordSearchDto> =
        client.get(
            Endpoints.RECORD_SEARCH,
            mapOf("q" to text) + listOfNotNull(cursor?.let { "cursor" to it }),
            RecordSearchDto.serializer()
        )

    /**
     * Creates a record, or changes [recordId]; the server checks every value, the phone only sends them. With
     * [expectedUpdatedAt] the server refuses the change (a conflict) if the record changed since it was read.
     */
    suspend fun write(
        projectId: String,
        typeName: String,
        values: Map<String, Any?>,
        recordId: String?,
        expectedUpdatedAt: String? = null
    ): AppResult<RecordWriteDto> {
        val body = buildJsonObject {
            put("project_id", projectId)
            put("type_name", typeName)
            recordId?.let { put("record_id", it) }
            expectedUpdatedAt?.let { put("expected_updated_at", it) }
            put("values", JsonObject(values.mapValues { (_, value) -> jsonOf(value) }))
        }
        return client.post(Endpoints.RECORDS, body.toString(), strategy = RecordWriteDto.serializer())
    }

    /** One change to the records [ids] of a type; a result per record, the refused ones left as they were. */
    suspend fun bulk(
        projectId: String,
        typeName: String,
        action: String,
        ids: List<String>,
        field: String? = null,
        value: Any? = null
    ): AppResult<BulkResultDto> {
        val body = buildJsonObject {
            put("project_id", projectId)
            put("type_name", typeName)
            put("action", action)
            put("ids", JsonArray(ids.map(::JsonPrimitive)))
            field?.let {
                put("field", it)
                put("value", jsonOf(value))
            }
        }
        return client.post(Endpoints.RECORDS_BULK, body.toString(), strategy = BulkResultDto.serializer())
    }

    /** A few records of one type matching [text], for a reference field's picker. */
    suspend fun pick(projectId: String, typeName: String, text: String): AppResult<RecordRowsDto> {
        val body = buildJsonObject {
            put("project_id", projectId)
            put("type_name", typeName)
            put("q", text)
            put("limit", PICK_PAGE)
            put("fit", true)
        }
        return client.post(Endpoints.RECORDS_FIND, body.toString(), strategy = RecordRowsDto.serializer())
    }

    private fun jsonOf(value: Any?): JsonElement = when (value) {
        null -> JsonNull
        is Boolean -> JsonPrimitive(value)
        is Number -> JsonPrimitive(value)
        is String -> JsonPrimitive(value)
        is List<*> -> JsonArray(value.map(::jsonOf))
        is Map<*, *> -> JsonObject(value.entries.associate { (key, inner) -> key.toString() to jsonOf(inner) })
        else -> error("Cannot send ${value::class.simpleName} in a record")
    }

    private companion object {
        const val ROWS_PAGE = 100
        const val PICK_PAGE = 8
    }
}
