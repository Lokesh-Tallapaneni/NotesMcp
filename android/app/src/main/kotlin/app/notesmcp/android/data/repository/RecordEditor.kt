package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.mapper.toBoardColumn
import app.notesmcp.android.data.mapper.toBoardColumns
import app.notesmcp.android.data.mapper.toDefinition
import app.notesmcp.android.data.mapper.toRecordBatch
import app.notesmcp.android.data.mapper.toRows
import app.notesmcp.android.data.mapper.toSaved
import app.notesmcp.android.data.remote.RecordsApi
import app.notesmcp.android.domain.model.RecordDetail
import app.notesmcp.android.domain.model.RecordRef
import app.notesmcp.android.domain.model.RecordSaved
import app.notesmcp.android.domain.model.RecordTypeDefinition
import app.notesmcp.android.domain.record.FieldInput
import app.notesmcp.android.domain.record.RecordBatchAction
import app.notesmcp.android.domain.record.RecordBatchResult
import app.notesmcp.android.domain.record.RecordBoard
import app.notesmcp.android.domain.record.RecordBoardColumn
import app.notesmcp.android.domain.record.RecordColumnRead
import app.notesmcp.android.domain.record.RecordFieldChange
import app.notesmcp.android.domain.record.RecordForm
import app.notesmcp.android.domain.record.RecordTableQuery
import java.time.ZoneId
import java.time.ZoneOffset
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull

/** Adding and changing records. Online only, write key required; the server alone judges the values. */
interface RecordEditor {
    suspend fun definition(projectId: String, typeName: String): AppResult<RecordTypeDefinition>

    /** Sends the form's inputs; [editing] is the record being changed, or null for a new one. */
    suspend fun save(
        projectId: String,
        definition: RecordTypeDefinition,
        inputs: Map<String, FieldInput>,
        editing: RecordDetail?
    ): AppResult<RecordSaved>

    suspend fun pick(projectId: String, typeName: String, text: String): AppResult<List<RecordRef>>

    /**
     * Every column of a board grouped by [field] in one read: the first page of each, with the table's [filters]
     * (its own conditions, not a column's); "Other values" already holds only the values outside the options.
     */
    suspend fun board(
        projectId: String,
        definition: RecordTypeDefinition,
        query: RecordTableQuery,
        field: String,
        filters: List<Triple<String, String, Any>>
    ): AppResult<Map<String, RecordBoardColumn>>

    /** One page of a board column: the records [filters] match, with their versions. */
    suspend fun boardColumn(
        projectId: String,
        definition: RecordTypeDefinition,
        query: RecordTableQuery,
        column: RecordColumnRead
    ): AppResult<RecordBoardColumn>

    /** Sets one field of [recordId], refused as a conflict if it changed since [expectedUpdatedAt]; the new version. */
    suspend fun setField(projectId: String, typeName: String, change: RecordFieldChange): AppResult<String?>

    /** One change to the records [ids] of a type, each refused one left whole and named in the result. */
    suspend fun bulk(
        projectId: String,
        typeName: String,
        action: RecordBatchAction,
        ids: List<String>
    ): AppResult<RecordBatchResult>
}

class DefaultRecordEditor(
    private val api: RecordsApi,
    private val canWrite: () -> Boolean,
    private val isOnline: () -> Boolean,
    private val afterSave: suspend (projectId: String, typeName: String, recordId: String) -> Unit,
    private val afterBatch: suspend (projectId: String, typeName: String) -> Unit = { _, _ -> },
    /** The server's zone, in which a board card's datetimes are read. */
    private val zone: () -> ZoneId = { ZoneOffset.UTC }
) : RecordEditor {
    override suspend fun definition(projectId: String, typeName: String) =
        api.definition(projectId, typeName).map { it.toDefinition() }

    override suspend fun save(
        projectId: String,
        definition: RecordTypeDefinition,
        inputs: Map<String, FieldInput>,
        editing: RecordDetail?
    ): AppResult<RecordSaved> {
        refusal()?.let { return AppResult.Failure(it) }
        val values = RecordForm.collect(definition.fields, inputs, editing?.values)
        val result = api.write(projectId, definition.name, values, editing?.id, editing?.updatedAt).map {
            it.toSaved(definition)
        }
        if (result is AppResult.Success) afterSave(projectId, definition.name, result.value.id)
        return result
    }

    override suspend fun pick(projectId: String, typeName: String, text: String): AppResult<List<RecordRef>> =
        api.pick(projectId, typeName, text).map { page -> page.toRows().rows.map { RecordRef(it.id, it.title) } }

    override suspend fun board(
        projectId: String,
        definition: RecordTypeDefinition,
        query: RecordTableQuery,
        field: String,
        filters: List<Triple<String, String, Any>>
    ): AppResult<Map<String, RecordBoardColumn>> = api.board(
        projectId,
        definition.name,
        field,
        query.sort?.field,
        query.sort?.descending == true,
        filters,
        query.text,
        fields = RecordBoard.fields(definition, field),
        perColumn = RecordBoard.PAGE
    ).map { it.toBoardColumns(zone()) }

    override suspend fun boardColumn(
        projectId: String,
        definition: RecordTypeDefinition,
        query: RecordTableQuery,
        column: RecordColumnRead
    ): AppResult<RecordBoardColumn> = api.rows(
        projectId,
        definition.name,
        query.sort?.field,
        query.sort?.descending == true,
        column.filters,
        column.cursor,
        query.text,
        fields = RecordBoard.fields(definition, column.field),
        limit = RecordBoard.PAGE
    ).map { it.toBoardColumn(column.field, zone()) }

    override suspend fun setField(projectId: String, typeName: String, change: RecordFieldChange): AppResult<String?> {
        refusal()?.let { return AppResult.Failure(it) }
        val values = mapOf(change.field to change.value)
        val result = api.write(projectId, typeName, values, change.recordId, change.expectedUpdatedAt)
            .map { (it.record[RecordBoard.VERSION_FIELD] as? JsonPrimitive)?.contentOrNull }
        if (result is AppResult.Success) afterBatch(projectId, typeName)
        return result
    }

    override suspend fun bulk(
        projectId: String,
        typeName: String,
        action: RecordBatchAction,
        ids: List<String>
    ): AppResult<RecordBatchResult> {
        refusal()?.let { return AppResult.Failure(it) }
        val field = (action as? RecordBatchAction.SetField)?.field
        val value = (action as? RecordBatchAction.SetField)?.value
        val result = api.bulk(projectId, typeName, action.wire, ids, field, value).map { it.toRecordBatch() }
        if (result is AppResult.Success && result.value.changed.isNotEmpty()) afterBatch(projectId, typeName)
        return result
    }

    private fun refusal(): AppError? = when {
        !canWrite() -> AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY)
        !isOnline() -> AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE)
        else -> null
    }
}
