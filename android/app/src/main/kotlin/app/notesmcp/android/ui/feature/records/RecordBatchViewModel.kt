package app.notesmcp.android.ui.feature.records

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.RecordEditor
import app.notesmcp.android.domain.model.RecordFieldDef
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordTypeDefinition
import app.notesmcp.android.domain.record.FieldInput
import app.notesmcp.android.domain.record.RecordBatch
import app.notesmcp.android.domain.record.RecordBatchAction
import app.notesmcp.android.domain.record.RecordBatchResult
import app.notesmcp.android.domain.record.RecordForm
import java.time.ZoneId
import java.time.ZoneOffset
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/** The field a Set field sheet changes and what has been typed for it. */
data class RecordSetting(
    val field: RecordFieldDef,
    val inputs: Map<String, FieldInput>,
    val matches: Map<String, FieldMatches> = emptyMap()
)

/** What a batch said once it was done. */
sealed interface RecordBatchNotice {
    val id: Long

    /** [title] names the record when one was changed; [refusal] is why the first refused one was left alone. */
    data class Done(
        override val id: Long,
        val action: RecordBatchAction,
        val fieldName: String?,
        /** The value a set field wrote, as typed; null when it cleared the field or set yes/no (the UI words that). */
        val shown: String?,
        val count: Int,
        val title: String?,
        val refused: Int,
        val refusal: String?,
        val canUndo: Boolean
    ) : RecordBatchNotice

    data class Failed(override val id: Long, val error: AppError) : RecordBatchNotice

    data class Nothing(override val id: Long) : RecordBatchNotice
}

data class RecordBatchState(
    val selected: Set<String> = emptySet(),
    val busy: Boolean = false,
    val notice: RecordBatchNotice? = null,
    val setting: RecordSetting? = null,
    val confirmingDelete: Boolean = false,
    /** The server's time zone, named under a datetime input. */
    val zone: String = "UTC"
) {
    val selecting: Boolean get() = selected.isNotEmpty()
}

/**
 * Picking records of one type and changing them in one call: set a field, archive or delete. A refused record stays
 * picked, so the person can see which ones are left; Undo puts back what each changed record had.
 */
class RecordBatchViewModel(
    private val editor: RecordEditor,
    private val projectId: String,
    private val typeName: String,
    private val zone: ZoneId = ZoneOffset.UTC
) : ViewModel() {
    private val mutableState = MutableStateFlow(RecordBatchState(zone = zone.id))
    val state: StateFlow<RecordBatchState> = mutableState.asStateFlow()

    private val titles = mutableMapOf<String, String>()
    private val undos = mutableMapOf<Long, List<Pair<RecordBatchAction, List<String>>>>()
    private var nextNotice = 1L
    private var lastShown: String? = null

    fun toggle(id: String, title: String) {
        titles[id] = title
        mutableState.update { it.copy(selected = if (id in it.selected) it.selected - id else it.selected + id) }
    }

    fun clear() = mutableState.update { it.copy(selected = emptySet(), setting = null, confirmingDelete = false) }

    fun openSetField(definition: RecordTypeDefinition) {
        settable(definition).firstOrNull()?.let { choose(it) }
    }

    fun choose(field: RecordFieldDef) = mutableState.update {
        it.copy(setting = RecordSetting(field, RecordForm.initial(listOf(field), emptyMap(), emptyMap(), zone)))
    }

    fun edit(path: List<String>, input: FieldInput) {
        if (input is FieldInput.Picked) references.stop(path.first())
        mutableState.update { state -> state.withInput(path, input) }
    }

    private fun RecordBatchState.withInput(path: List<String>, input: FieldInput): RecordBatchState {
        val setting = setting ?: return this
        val matches = if (input is FieldInput.Picked) setting.matches - path.first() else setting.matches
        return copy(setting = setting.copy(inputs = RecordForm.set(setting.inputs, path, input), matches = matches))
    }

    private val references = ReferenceSearch(viewModelScope, { target, text -> editor.pick(projectId, target, text) }) {
            field,
            found
        ->
        mutableState.update { state ->
            state.copy(setting = state.setting?.let { it.copy(matches = it.matches + (field to found)) })
        }
    }

    fun search(field: String, text: String) {
        val target = mutableState.value.setting?.field?.takeIf { it.name == field }?.referenceTarget ?: return
        references.typed(field, target, text)
    }

    fun closeSetField() = mutableState.update { it.copy(setting = null) }

    /** Sends what the sheet holds; an empty input clears the field on every picked record. */
    fun applySetField() {
        val setting = mutableState.value.setting ?: return
        val field = setting.field
        // The field counts as filled before, so an empty input is sent as null (clear) rather than left out.
        val value = RecordForm.collect(listOf(field), setting.inputs, mapOf(field.name to true))[field.name]
        lastShown = value?.let { shownOf(setting.inputs[field.name]) }
        mutableState.update { it.copy(setting = null) }
        run(RecordBatchAction.SetField(field.name, value))
    }

    fun askDelete() = mutableState.update { it.copy(confirmingDelete = true) }

    fun cancelDelete() = mutableState.update { it.copy(confirmingDelete = false) }

    fun run(action: RecordBatchAction) {
        val current = mutableState.value
        if (current.busy || current.selected.isEmpty()) return
        val ids = current.selected.toList()
        mutableState.update { it.copy(busy = true, confirmingDelete = false) }
        viewModelScope.launch {
            when (val result = editor.bulk(projectId, typeName, action, ids)) {
                is AppResult.Success -> done(action, result.value)
                is AppResult.Failure -> mutableState.update {
                    it.copy(busy = false, notice = RecordBatchNotice.Failed(nextNotice++, result.error))
                }
            }
        }
    }

    fun undo(noticeId: Long) {
        val calls = undos.remove(noticeId) ?: return
        viewModelScope.launch {
            for ((action, ids) in calls) {
                val result = editor.bulk(projectId, typeName, action, ids)
                if (result is AppResult.Failure) {
                    mutableState.update { it.copy(notice = RecordBatchNotice.Failed(nextNotice++, result.error)) }
                    return@launch
                }
            }
        }
    }

    fun dismiss(noticeId: Long) = mutableState.update { state ->
        state.copy(notice = state.notice?.takeIf { it.id != noticeId })
    }

    private fun done(action: RecordBatchAction, result: RecordBatchResult) {
        val id = nextNotice++
        val undo = RecordBatch.undo(action, result)
        if (undo.isNotEmpty()) undos[id] = undo
        val notice = if (result.matched == 0) {
            RecordBatchNotice.Nothing(id)
        } else {
            RecordBatchNotice.Done(
                id = id,
                action = action,
                fieldName = (action as? RecordBatchAction.SetField)?.field,
                shown = lastShown.takeIf { action is RecordBatchAction.SetField },
                count = result.changed.size,
                title = result.changed.keys.singleOrNull()?.let(titles::get),
                refused = result.refused.size,
                refusal = result.refused.firstOrNull()?.message,
                canUndo = undo.isNotEmpty()
            )
        }
        mutableState.update {
            it.copy(busy = false, selected = result.refused.map { refused -> refused.id }.toSet(), notice = notice)
        }
    }

    // A yes/no value is worded by the screen, in the reader's language, from the action's own value.
    private fun shownOf(input: FieldInput?): String? = when (input) {
        is FieldInput.Text -> input.value.trim()
        is FieldInput.Flag -> null
        is FieldInput.Picked -> input.records.joinToString(", ") { it.title }
        is FieldInput.Group -> input.fields.values.mapNotNull { shownOf(it) }.joinToString(" ").trim()
        null -> ""
    }

    companion object {
        /** A batch sets one value per record: not a list, an object or several references. */
        fun settable(definition: RecordTypeDefinition): List<RecordFieldDef> = definition.fields.filter {
            it.kind != RecordFieldKind.LIST && it.kind != RecordFieldKind.OBJECT && !it.many
        }
    }
}
