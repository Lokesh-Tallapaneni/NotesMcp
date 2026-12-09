package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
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
import app.notesmcp.android.domain.record.RecordForm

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
    private val afterBatch: suspend (projectId: String, typeName: String) -> Unit = { _, _ -> }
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
        val result = api.write(projectId, definition.name, values, editing?.id).map { it.toSaved(definition) }
        if (result is AppResult.Success) afterSave(projectId, definition.name, result.value.id)
        return result
    }

    override suspend fun pick(projectId: String, typeName: String, text: String): AppResult<List<RecordRef>> =
        api.pick(projectId, typeName, text).map { page -> page.toRows().rows.map { RecordRef(it.id, it.title) } }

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
