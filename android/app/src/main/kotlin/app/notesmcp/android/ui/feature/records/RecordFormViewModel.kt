package app.notesmcp.android.ui.feature.records

import androidx.lifecycle.SavedStateHandle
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
import app.notesmcp.android.ui.feature.item.SAVED_DRAFT_MAX_CHARS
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
    val zone: String = "UTC",
    /** Typed values from before the app was killed wait for the form to be read again. */
    val restoring: Boolean = false
) {
    val loading: Boolean get() = definition == null && loadError == null
    val changed: Boolean get() = restoring || inputs != openedWith

    /** The first field, in the type's order, that the last refusal named; null when none did. */
    val firstInError: String? get() = definition?.fields?.firstOrNull { it.name in fieldErrors }?.name
}

private const val DRAFT_KEY = "draft"

/**
 * Asks for each field of a record type, sends what was typed and shows what the server says back. What was typed is
 * kept in [savedState], so it survives the app being killed.
 */
class RecordFormViewModel(
    private val editor: RecordEditor,
    private val projectId: String,
    private val typeName: String,
    private val recordId: String?,
    private val zone: ZoneId = ZoneOffset.UTC,
    private val savedState: SavedStateHandle = SavedStateHandle(),
    private val loadRecord: suspend (String) -> AppResult<RecordDetail>
) : ViewModel() {
    private val mutableState = MutableStateFlow(
        RecordFormState(zone = zone.id, restoring = savedState.contains(DRAFT_KEY))
    )
    val state: StateFlow<RecordFormState> = mutableState.asStateFlow()

    init {
        load()
    }

    fun load() {
        mutableState.update { it.copy(loadError = null) }
        viewModelScope.launch {
            // The record first: a rename between the two reads then leaves its version behind, and the save is refused.
            val record = recordId?.let { id ->
                when (val result = loadRecord(id)) {
                    is AppResult.Success -> result.value
                    is AppResult.Failure -> return@launch fail(result.error)
                }
            }
            val definition = when (val result = editor.definition(projectId, typeName)) {
                is AppResult.Success -> result.value
                is AppResult.Failure -> return@launch fail(result.error)
            }
            val draft = savedState.get<String>(DRAFT_KEY)?.let(RecordDraft::decode)
            mutableState.update {
                val opened = RecordForm.initial(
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
                    editing = if (draft == null) record else record?.copy(updatedAt = draft.version),
                    inputs = opened + draft?.typed.orEmpty().filter { (name, input) ->
                        // A field removed, or turned into another kind, since then has nowhere to show what was typed.
                        opened[name]?.let { now -> now::class == input::class } == true
                    },
                    openedWith = opened,
                    restoring = false,
                    fieldErrors = breaks.byField,
                    formMessage = breaks.loose
                )
            }
            if (draft != null) keepDraft()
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
        keepDraft()
    }

    /** Keeps what was typed for the next process while it is small enough for the system's saved state. */
    private fun keepDraft() {
        val current = mutableState.value
        val typed = current.inputs.filter { (name, input) -> input != current.openedWith[name] }
        val draft = RecordDraft(typed, current.editing?.updatedAt).encode()
        if (typed.isEmpty() || draft.length > SAVED_DRAFT_MAX_CHARS) {
            savedState.remove<String>(DRAFT_KEY)
        } else {
            savedState[DRAFT_KEY] = draft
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
        val sent = if (current.editing == null) {
            current.inputs
        } else {
            RecordForm.changed(definition.fields, current.inputs, current.openedWith)
        }
        val missing = RecordForm.missingRequired(definition.fields, sent, current.editing?.values)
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
            when (val result = editor.save(projectId, definition, sent, current.editing)) {
                is AppResult.Success -> {
                    mutableState.update { it.copy(saving = false, saved = result.value, openedWith = it.inputs) }
                    keepDraft()
                }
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
