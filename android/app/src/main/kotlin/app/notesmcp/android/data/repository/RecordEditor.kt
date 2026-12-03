package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.mapper.toDefinition
import app.notesmcp.android.data.mapper.toRows
import app.notesmcp.android.data.mapper.toSaved
import app.notesmcp.android.data.remote.RecordsApi
import app.notesmcp.android.domain.model.RecordDetail
import app.notesmcp.android.domain.model.RecordRef
import app.notesmcp.android.domain.model.RecordSaved
import app.notesmcp.android.domain.model.RecordTypeDefinition
import app.notesmcp.android.domain.record.FieldInput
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
}

class DefaultRecordEditor(
    private val api: RecordsApi,
    private val canWrite: () -> Boolean,
    private val isOnline: () -> Boolean,
    private val afterSave: suspend (projectId: String, typeName: String, recordId: String) -> Unit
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

    private fun refusal(): AppError? = when {
        !canWrite() -> AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY)
        !isOnline() -> AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE)
        else -> null
    }
}
