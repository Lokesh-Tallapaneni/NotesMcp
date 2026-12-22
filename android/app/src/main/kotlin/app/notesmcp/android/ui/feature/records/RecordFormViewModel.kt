package app.notesmcp.android.ui.feature.records

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.RecordEditor
import app.notesmcp.android.domain.format.RecordBreaks
import app.notesmcp.android.domain.format.RecordSentences
import app.notesmcp.android.domain.model.RecordDetail
import app.notesmcp.android.domain.model.RecordSaved
import app.notesmcp.android.domain.model.RecordTypeDefinition
import app.notesmcp.android.domain.record.FieldInput
import app.notesmcp.android.domain.record.RecordForm
import java.time.ZoneId
import java.time.ZoneOffset
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/** Everything the record form shows. The phone keeps no rules of its own: errors here are the server's. */
data class RecordFormState(
    val definition: RecordTypeDefinition? = null,
    val editing: RecordDetail? = null,
    val inputs: Map<String, FieldInput> = emptyMap(),
    /** The inputs as the form opened, so leaving it can ask before typed changes are lost. */
    val openedWith: Map<String, FieldInput> = emptyMap(),
    /** The server's sentences for each field it refused, keyed by field name. */
    val fieldErrors: Map<String, String> = emptyMap(),
    /** Rule breaks that are not about one of the form's fields. */
    val formMessage: String? = null,
    /** A failure that is not a rule break (offline, view-only key, server trouble). */
    val error: AppError? = null,
    val loadError: AppError? = null,
    val saving: Boolean = false,
    val saved: RecordSaved? = null,
    /** How many saves were refused; each one takes the form to [firstInError], as the web's form does. */
    val refusals: Int = 0,
    /** The records a reference field's search found, by field name. */
    val matches: Map<String, FieldMatches> = emptyMap(),
    /** Empty required fields were pointed out once; the next Save sends the record as it is. */
    val warnedMissing: Boolean = false,
    /** The server's time zone: a datetime is typed and shown on its clock. */
    val zone: String = "UTC"
) {
    val loading: Boolean get() = definition == null && loadError == null
    val changed: Boolean get() = inputs != openedWith

    /** The first field, in the type's order, that the last refusal named; null when none did. */
    val firstInError: String? get() = definition?.fields?.firstOrNull { it.name in fieldErrors }?.name
}

/** Asks for each field of a record type, sends what was typed and shows what the server says back. */
class RecordFormViewModel(
    private val editor: RecordEditor,
    private val projectId: String,
    private val typeName: String,
    private val recordId: String?,
    private val zone: ZoneId = ZoneOffset.UTC,
    private val loadRecord: suspend (String) -> AppResult<RecordDetail>
) : ViewModel() {
    private val mutableState = MutableStateFlow(RecordFormState(zone = zone.id))
    val state: StateFlow<RecordFormState> = mutableState.asStateFlow()

    init {
        load()
    }

    fun load() {
        mutableState.update { it.copy(loadError = null) }
        viewModelScope.launch {
            val definition = when (val result = editor.definition(projectId, typeName)) {
                is AppResult.Success -> result.value
                is AppResult.Failure -> return@launch fail(result.error)
            }
            val record = recordId?.let { id ->
                when (val result = loadRecord(id)) {
                    is AppResult.Success -> result.value
                    is AppResult.Failure -> return@launch fail(result.error)
                }
            }
            mutableState.update {
                val inputs = RecordForm.initial(
                    definition.fields,
                    record?.values.orEmpty(),
                    record?.picked.orEmpty(),
                    zone
                )
                // A record stored breaking rules (report mode) opens with each one at its field, as the web does.
                val names = definition.fields.map { field -> field.name }.toSet()
                val breaks = RecordBreaks.split(record?.violations.orEmpty(), names)
                it.copy(
                    definition = definition,
                    editing = record,
                    inputs = inputs,
                    openedWith = inputs,
                    fieldErrors = breaks.byField,
                    formMessage = breaks.loose
                )
            }
        }
    }

    fun edit(path: List<String>, input: FieldInput) {
        val field = path.first()
        if (input is FieldInput.Picked) references.stop(field)
        mutableState.update {
            it.copy(
                inputs = RecordForm.set(it.inputs, path, input),
                fieldErrors = it.fieldErrors - field,
                matches = if (input is FieldInput.Picked) it.matches - field else it.matches
            )
        }
    }

    private val references = ReferenceSearch(viewModelScope, { target, text -> editor.pick(projectId, target, text) }) {
            field,
            found
        ->
        mutableState.update { it.copy(matches = it.matches + (field to found)) }
    }

    fun search(field: String, text: String) {
        val target = mutableState.value.definition?.fields?.firstOrNull { it.name == field }?.referenceTarget ?: return
        references.typed(field, target, text)
    }

    fun submit() {
        val current = mutableState.value
        val definition = current.definition ?: return
        if (current.saving) return
        val missing = RecordForm.missingRequired(definition.fields, current.inputs, current.editing?.values)
        if (missing.isNotEmpty() && !current.warnedMissing) {
            mutableState.update {
                it.copy(
                    warnedMissing = true,
                    refusals = it.refusals + 1,
                    fieldErrors = missing.associateWith(RecordSentences::required),
                    formMessage = RecordSentences.MISSING_REQUIRED
                )
            }
            return
        }
        mutableState.update { it.copy(saving = true, error = null, formMessage = null, fieldErrors = emptyMap()) }
        viewModelScope.launch {
            when (val result = editor.save(projectId, definition, current.inputs, current.editing)) {
                is AppResult.Success -> mutableState.update { it.copy(saving = false, saved = result.value) }
                is AppResult.Failure -> rejected(definition, result.error)
            }
        }
    }

    /** The screen has reacted to [RecordFormState.saved]; it is not reported again. */
    fun savedShown() = mutableState.update { it.copy(saved = null) }

    private fun fail(error: AppError) = mutableState.update { it.copy(loadError = error) }

    private fun rejected(definition: RecordTypeDefinition, error: AppError) {
        if (error is AppError.Conflict) {
            mutableState.update {
                it.copy(saving = false, formMessage = RecordSentences.STALE_FORM, refusals = it.refusals + 1)
            }
            return
        }
        if (error !is AppError.RecordRejected) {
            mutableState.update { it.copy(saving = false, error = error) }
            return
        }
        val breaks = RecordBreaks.split(error.errors, definition.fields.map { it.name }.toSet())
        mutableState.update {
            it.copy(
                saving = false,
                fieldErrors = breaks.byField,
                formMessage = breaks.loose,
                refusals = it.refusals + 1
            )
        }
    }
}
