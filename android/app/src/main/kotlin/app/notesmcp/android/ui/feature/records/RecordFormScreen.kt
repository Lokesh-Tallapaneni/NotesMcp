package app.notesmcp.android.ui.feature.records

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.Names
import app.notesmcp.android.domain.model.RecordFieldDef
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordRef
import app.notesmcp.android.domain.model.RecordSaved
import app.notesmcp.android.domain.record.FieldInput
import app.notesmcp.android.domain.record.RecordForm
import app.notesmcp.android.ui.common.DiscardDialog
import app.notesmcp.android.ui.common.ErrorState
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.PageHeader
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.ActionRow
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.CheckboxRow
import app.notesmcp.android.ui.designsystem.components.Chip
import app.notesmcp.android.ui.designsystem.components.Divider
import app.notesmcp.android.ui.designsystem.components.MenuItem
import app.notesmcp.android.ui.designsystem.components.Panel
import app.notesmcp.android.ui.designsystem.components.listBottomPadding
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** What a field's input needs from the form: the search results and the two things a person can do. */
internal class FormHandle(
    val matches: Map<String, FieldMatches>,
    val edit: (path: List<String>, input: FieldInput) -> Unit,
    val search: (field: String, text: String) -> Unit,
    /** The server's time zone, named under a datetime input. */
    val zone: String
)

/** The form's column, for tests that measure it. */
const val RECORD_FORM_TAG = "record-form"

/** The form that adds a record or changes one: one input per field of the type, built from its definition. */
@Composable
fun RecordFormRoute(
    viewModel: RecordFormViewModel,
    typeName: String,
    onBack: () -> Unit,
    onSaved: (saved: RecordSaved, edited: Boolean) -> Unit,
    modifier: Modifier = Modifier,
    /** Told whether leaving now would lose typed values, for the exits that are not the form's own (tabs, Menu). */
    onUnsaved: (Boolean) -> Unit = {}
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val edited = state.editing != null
    LaunchedEffect(state.saved) {
        state.saved?.let {
            onSaved(it, edited)
            viewModel.savedShown()
        }
    }
    LaunchedEffect(state.changed) { onUnsaved(state.changed) }
    val title = if (edited) R.string.record_edit_title else R.string.record_new_title
    // Back, the header arrow and Cancel all ask first when something typed would be lost, as the item editor does.
    var askDiscard by rememberSaveable { mutableStateOf(false) }
    val leave = { if (state.changed) askDiscard = true else onBack() }
    BackHandler(enabled = state.changed) { leave() }
    if (askDiscard) {
        DiscardDialog(
            onDiscard = {
                askDiscard = false
                onBack()
            },
            onKeep = { askDiscard = false }
        )
    }
    // A form reads best in one column of a set width, so on a tablet it sits centred rather than edge to edge.
    Box(modifier.fillMaxSize().imePadding(), contentAlignment = Alignment.TopCenter) {
        Column(Modifier.widthIn(max = Sizes.formMaxWidth).fillMaxSize().testTag(RECORD_FORM_TAG)) {
            PageHeader(stringResource(title, Names.midSentence(typeName)), onBack = leave)
            val loadError = state.loadError
            val definition = state.definition
            when {
                loadError != null -> ErrorState(loadError, viewModel::load)
                definition == null -> LoadingRows(Modifier.padding(top = Spacing.lg))
                else -> RecordFormBody(state, definition.fields, viewModel, leave, onUnsaved)
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun RecordFormBody(
    state: RecordFormState,
    fields: List<RecordFieldDef>,
    viewModel: RecordFormViewModel,
    onBack: () -> Unit,
    onUnsaved: (Boolean) -> Unit
) {
    // Told with the edit itself: a link that arrives before the next frame must already find the form unsaved.
    val edit = { path: List<String>, input: FieldInput ->
        viewModel.edit(path, input)
        onUnsaved(viewModel.state.value.changed)
    }
    val form = FormHandle(state.matches, edit, viewModel::search, state.zone)
    // A refused save brings the first field in error into view, as the web's form scrolls to it.
    val goTo = remember(fields) { fields.associate { it.name to BringIntoViewRequester() } }
    LaunchedEffect(state.refusals) {
        if (state.refusals > 0) state.firstInError?.let { goTo[it]?.bringIntoView() }
    }
    Column(Modifier.fillMaxSize()) {
        Column(
            Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()).padding(Spacing.lg),
            verticalArrangement = Arrangement.spacedBy(Spacing.lg)
        ) {
            fields.forEach { field ->
                Box(Modifier.bringIntoViewRequester(goTo.getValue(field.name))) {
                    FieldEditor(
                        field,
                        listOf(field.name),
                        state.inputs[field.name],
                        form,
                        state.fieldErrors[field.name]
                    )
                }
            }
        }
        FormActions(state.formMessage ?: state.error?.message(), state.saving, viewModel::submit, onBack)
    }
}

/**
 * Cancel and Save, pinned under the fields so a long form never hides them; Save last, where the eye ends. Why a save
 * failed sits just above them, in view when Save is tapped (a field's own error sits under that field). That message
 * shares the height left with the fields, so a long one (several rules, large text, the keyboard open) takes at most
 * half of it and scrolls, and never pushes Save or Cancel off the screen.
 */
@Composable
private fun ColumnScope.FormActions(message: String?, saving: Boolean, onSave: () -> Unit, onCancel: () -> Unit) {
    Box(Modifier.fillMaxWidth().height(Sizes.hairline).background(AppTheme.colors.line))
    message?.let {
        Box(
            Modifier.weight(1f, fill = false).fillMaxWidth().background(AppTheme.colors.bg)
                .verticalScroll(rememberScrollState())
                .padding(start = Spacing.lg, end = Spacing.lg, top = Spacing.md)
        ) { FieldError(it) }
    }
    Column(Modifier.fillMaxWidth().background(AppTheme.colors.bg)) {
        ActionRow(
            // The bar is the bottom of the page, so it keeps the room the + button, the offline chip or a toast need.
            Modifier.padding(start = Spacing.lg, end = Spacing.lg, top = Spacing.md)
                .padding(bottom = listBottomPadding())
        ) {
            AppButton(stringResource(R.string.action_cancel), onCancel, style = ButtonStyle.QUIET)
            AppButton(stringResource(R.string.action_save), onSave, style = ButtonStyle.PRIMARY, loading = saving)
        }
    }
}

/** One field's input, chosen by the field's kind; [path] is where the input sits (inside a group, deeper). */
@Composable
internal fun FieldEditor(
    field: RecordFieldDef,
    path: List<String>,
    input: FieldInput?,
    form: FormHandle,
    error: String?
) {
    val label = fieldLabel(field.name) + if (field.required) " *" else ""
    when {
        field.picksRecords -> RecordPicker(field, label, path, input, form, error)
        field.kind == RecordFieldKind.BOOLEAN -> Flag(label, path, input, form, error)
        field.kind == RecordFieldKind.ENUM -> EnumChoice(field, label, path, input, form, error)
        field.kind == RecordFieldKind.OBJECT -> Group(field, label, path, input, form, error)
        field.kind == RecordFieldKind.MONEY -> MoneyEditor(field, label, path, input, form, error)
        else -> TextEditor(field, label, path, input, form, error)
    }
}

@Composable
private fun TextEditor(
    field: RecordFieldDef,
    label: String,
    path: List<String>,
    input: FieldInput?,
    form: FormHandle,
    error: String?
) {
    val multiLine = field.long || field.kind == RecordFieldKind.LIST
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        AppTextField(
            value = (input as? FieldInput.Text)?.value.orEmpty(),
            onValueChange = { form.edit(path, FieldInput.Text(it)) },
            label = if (field.kind == RecordFieldKind.PERCENT) "$label (%)" else label,
            placeholder = placeholderOf(field.kind),
            error = error,
            announceError = true,
            singleLine = !multiLine,
            keyboardOptions = KeyboardOptions(keyboardType = keyboardOf(field.kind))
        )
        if (field.kind == RecordFieldKind.DATETIME) {
            AppText(
                stringResource(R.string.record_datetime_help, form.zone),
                style = AppTheme.type.secondary,
                color = AppTheme.colors.ink3
            )
        }
    }
}

@Composable
private fun placeholderOf(kind: RecordFieldKind): String = when (kind) {
    RecordFieldKind.LIST -> stringResource(R.string.record_one_per_line)
    RecordFieldKind.DATE -> stringResource(R.string.record_date_hint)
    RecordFieldKind.DATETIME -> stringResource(R.string.record_datetime_hint)
    RecordFieldKind.URL -> stringResource(R.string.record_url_hint)
    RecordFieldKind.EMAIL -> stringResource(R.string.record_email_hint)
    else -> ""
}

private fun keyboardOf(kind: RecordFieldKind): KeyboardType = when (kind) {
    RecordFieldKind.NUMBER, RecordFieldKind.PERCENT -> KeyboardType.Decimal
    RecordFieldKind.URL -> KeyboardType.Uri
    RecordFieldKind.EMAIL -> KeyboardType.Email
    else -> KeyboardType.Text
}

/** A money field: the amount, and beside it the currency unless the field fixes one (then it is in the label). */
@Composable
private fun MoneyEditor(
    field: RecordFieldDef,
    label: String,
    path: List<String>,
    input: FieldInput?,
    form: FormHandle,
    error: String?
) {
    val parts = (input as? FieldInput.Group)?.fields.orEmpty()
    fun part(name: String) = (parts[name] as? FieldInput.Text)?.value.orEmpty()
    fun change(name: String, value: String) =
        form.edit(path, FieldInput.Group(parts + (name to FieldInput.Text(value))))
    val fixed = field.currency
    Row(horizontalArrangement = Arrangement.spacedBy(Spacing.sm)) {
        AppTextField(
            value = part(RecordForm.AMOUNT),
            onValueChange = { change(RecordForm.AMOUNT, it) },
            modifier = Modifier.weight(1f),
            label = if (fixed != null) "$label ($fixed)" else label,
            placeholder = stringResource(R.string.record_amount_hint),
            error = error,
            announceError = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal)
        )
        if (fixed == null) {
            AppTextField(
                value = part(RecordForm.CURRENCY),
                onValueChange = { change(RecordForm.CURRENCY, it.take(CURRENCY_CODE_LENGTH).uppercase()) },
                modifier = Modifier.width(Sizes.currencyField),
                label = stringResource(R.string.record_currency),
                placeholder = stringResource(R.string.record_currency_hint),
                keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Characters)
            )
        }
    }
}

/** An error under a field or the form, read aloud when it appears, like the web form's role="alert". */
@Composable
private fun FieldError(text: String) {
    AppText(text, Modifier.semantics { liveRegion = LiveRegionMode.Polite }, color = AppTheme.colors.signal)
}

private const val CURRENCY_CODE_LENGTH = 3

@Composable
private fun Flag(label: String, path: List<String>, input: FieldInput?, form: FormHandle, error: String?) {
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        CheckboxRow(label, (input as? FieldInput.Flag)?.checked == true, { form.edit(path, FieldInput.Flag(it)) })
        error?.let { FieldError(it) }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun EnumChoice(
    field: RecordFieldDef,
    label: String,
    path: List<String>,
    input: FieldInput?,
    form: FormHandle,
    error: String?
) {
    val chosen = (input as? FieldInput.Text)?.value.orEmpty()
    // A stored value that left the list stays choosable while the form is open, as on the web.
    val gone = rememberSaveable { if (chosen in field.options) "" else chosen }
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        AppText(label, style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
        FlowRow(
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
            verticalArrangement = Arrangement.spacedBy(Spacing.sm)
        ) {
            (field.options + listOf(gone).filter(String::isNotEmpty)).forEach { option ->
                Chip(
                    if (option == gone) stringResource(R.string.record_choice_gone, option) else option,
                    selected = option == chosen,
                    onClick = { form.edit(path, FieldInput.Text(if (option == chosen) "" else option)) }
                )
            }
        }
        error?.let { FieldError(it) }
    }
}

@Composable
private fun Group(
    field: RecordFieldDef,
    label: String,
    path: List<String>,
    input: FieldInput?,
    form: FormHandle,
    error: String?
) {
    val inner = (input as? FieldInput.Group)?.fields.orEmpty()
    Column(Modifier.padding(start = Spacing.md), verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
        AppText(label, style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
        field.fields.forEach { sub -> FieldEditor(sub, path + sub.name, inner[sub.name], form, null) }
        error?.let { FieldError(it) }
    }
}

/** A reference field: the records already picked (tap to remove) and a search that adds more. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun RecordPicker(
    field: RecordFieldDef,
    label: String,
    path: List<String>,
    input: FieldInput?,
    form: FormHandle,
    error: String?
) {
    val picked = (input as? FieldInput.Picked)?.records.orEmpty()
    val name = path.first()
    val search = rememberSaveable(name) { mutableStateOf("") }
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.sm)) {
        AppText(label, style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
        FlowRow(
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
            verticalArrangement = Arrangement.spacedBy(Spacing.sm)
        ) {
            picked.forEach { ref ->
                Chip(
                    ref.title,
                    trailing = "×",
                    description = stringResource(R.string.record_remove, ref.title),
                    onClick = { form.edit(path, FieldInput.Picked(picked - ref)) }
                )
            }
        }
        AppTextField(
            value = search.value,
            onValueChange = {
                search.value = it
                form.search(name, it)
            },
            placeholder = stringResource(R.string.record_find, Names.midSentence(field.referenceTarget.orEmpty())),
            error = error,
            announceError = true
        )
        Matches(form.matches[name], picked, field.picksMany) { ref ->
            form.edit(path, FieldInput.Picked(if (field.picksMany) picked + ref else listOf(ref)))
            search.value = ""
        }
    }
}

/**
 * What a reference search found, as a list under the field like the web's open dropdown. A field that holds one
 * record shows its current pick checked; one that holds many leaves out the records already picked.
 */
@Composable
private fun Matches(matches: FieldMatches?, picked: List<RecordRef>, many: Boolean, onPick: (RecordRef) -> Unit) {
    if (matches == null) return
    matches.problem?.let {
        AppText(it.message(), color = AppTheme.colors.ink3)
        return
    }
    val pickedIds = picked.map { it.id }.toSet()
    val open = matches.found.filter { !many || it.id !in pickedIds }
    if (open.isEmpty()) {
        AppText(stringResource(R.string.record_no_match), color = AppTheme.colors.ink3)
        return
    }
    Panel(Modifier.fillMaxWidth().testTag(MATCHES_TAG), padding = PaddingValues(Spacing.xs)) {
        open.forEachIndexed { index, ref ->
            if (index > 0) Divider()
            MenuItem(ref.title, R.drawable.ic_records, { onPick(ref) }, selected = !many && ref.id in pickedIds)
        }
    }
}

/** The list a reference search draws its matches in (tests find it by this tag). */
const val MATCHES_TAG = "record-matches"
