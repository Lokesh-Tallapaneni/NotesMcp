package app.notesmcp.android.ui.feature.records

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.Names
import app.notesmcp.android.domain.model.RecordFieldDef
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordTypeDefinition
import app.notesmcp.android.domain.record.RecordBoard
import app.notesmcp.android.domain.record.RecordFilter
import app.notesmcp.android.domain.record.RecordFilterValue
import app.notesmcp.android.domain.record.RecordSort
import app.notesmcp.android.domain.record.RecordTableQuery
import app.notesmcp.android.domain.record.RecordView
import app.notesmcp.android.ui.common.ChoiceButton
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.SheetTitle
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.Chip
import app.notesmcp.android.ui.designsystem.components.SegmentedControl
import app.notesmcp.android.ui.designsystem.components.TabItem
import app.notesmcp.android.ui.designsystem.components.TabStrip
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.time.ZoneOffset

enum class RecordTableSheet { SORT, FILTER }

/** "Due on" for "due_on", as the web names a field. */
internal fun fieldLabel(name: String): String = Names.human(name)

/** The fields the phone can filter: what the server offers, less references (picking a record is the web's). */
internal fun filterFields(definition: RecordTypeDefinition): List<Pair<RecordFieldDef, List<String>>> =
    definition.filterable.mapNotNull { (name, ops) ->
        definition.field(name)?.takeIf { !it.picksRecords && ops.isNotEmpty() }?.let { it to ops }
    }

/** No tab is selected when the list matches neither All nor a view (a sort or filter chosen on the phone). */
private const val NO_VIEW = "custom"

/**
 * "All", then the views saved on the web, as tabs; choosing one lists the records its way. The tab whose settings
 * match the list is the selected one, so a view and the chips never disagree.
 */
@Composable
fun RecordViewTabs(
    views: List<RecordView>,
    definition: RecordTypeDefinition,
    query: RecordTableQuery,
    onChange: (RecordTableQuery) -> Unit
) {
    if (views.isEmpty()) return
    val current = views.firstOrNull { it.query.keepOffered(definition) == query }
    val selected = current?.id ?: if (query.isDefault) "" else NO_VIEW
    TabStrip(
        listOf(TabItem("", stringResource(R.string.record_views_all))) + views.map { TabItem(it.id, it.name) },
        selected,
        { key -> onChange(views.firstOrNull { it.id == key }?.query?.keepOffered(definition) ?: RecordTableQuery()) },
        Modifier.padding(horizontal = Spacing.lg)
    )
    if (current != null && current.dropped > 0) {
        MutedText(
            pluralStringResource(R.plurals.record_view_dropped, current.dropped, current.dropped),
            Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.xs)
        )
    }
}

/** Sort and Filter chips, then one chip per active filter that removes it. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun RecordTableControls(
    definition: RecordTypeDefinition,
    query: RecordTableQuery,
    onChange: (RecordTableQuery) -> Unit,
    onOpen: (RecordTableSheet) -> Unit
) {
    val canFilter = filterFields(definition).isNotEmpty()
    if (definition.sortable.isEmpty() && !canFilter && query.isDefault) return
    FlowRow(
        Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        if (definition.sortable.isNotEmpty()) {
            Chip(
                query.sort?.let { sortLabel(it) } ?: stringResource(R.string.record_sort),
                selected = query.sort != null,
                onClick = { onOpen(RecordTableSheet.SORT) }
            )
        }
        if (canFilter) {
            val count = query.filters.size
            Chip(
                if (count >
                    0
                ) {
                    stringResource(R.string.record_filter_count, count)
                } else {
                    stringResource(R.string.record_filter)
                },
                selected = count > 0,
                onClick = { onOpen(RecordTableSheet.FILTER) }
            )
        }
        query.filters.forEach { filter ->
            val sentence = filterSentence(definition, filter)
            Chip(
                sentence,
                trailing = "×",
                description = stringResource(R.string.record_filter_remove, sentence),
                onClick = { onChange(query.without(filter)) }
            )
        }
    }
}

@Composable
private fun sortLabel(sort: RecordSort): String =
    stringResource(if (sort.descending) R.string.record_sort_desc else R.string.record_sort_asc, fieldLabel(sort.field))

/** "Stage is Won", in the web's words. */
@Composable
private fun filterSentence(definition: RecordTypeDefinition, filter: RecordFilter): String {
    val kind = definition.field(filter.field)?.kind
    val value = when (kind) {
        RecordFieldKind.BOOLEAN -> stringResource(
            if (filter.value ==
                "true"
            ) {
                R.string.record_yes
            } else {
                R.string.record_no
            }
        )
        RecordFieldKind.PERCENT -> filter.value + "%"
        else -> filter.value
    }
    return fieldLabel(filter.field) + " " + opWord(filter.op) + " " + value
}

@Composable
private fun opWord(op: String): String = when (op) {
    "eq" -> stringResource(R.string.record_op_eq)
    "ne" -> stringResource(R.string.record_op_ne)
    "lt" -> stringResource(R.string.record_op_lt)
    "lte" -> stringResource(R.string.record_op_lte)
    "gt" -> stringResource(R.string.record_op_gt)
    "gte" -> stringResource(R.string.record_op_gte)
    "contains" -> stringResource(R.string.record_op_contains)
    else -> op
}

/**
 * Table or Board, for a type with an enum field; on the board, which enum field makes the columns when there are
 * several. The words are the web's ("Table", "Board", "By Stage").
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun RecordLayoutControls(
    definition: RecordTypeDefinition,
    onBoard: Boolean,
    field: String?,
    onLayout: (Boolean) -> Unit,
    onField: (String) -> Unit
) {
    val fields = RecordBoard.groupable(definition)
    if (fields.isEmpty()) return
    FlowRow(
        Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        SegmentedControl(
            listOf(TABLE to stringResource(R.string.board_table), BOARD to stringResource(R.string.board_board)),
            if (onBoard) BOARD else TABLE,
            { onLayout(it == BOARD) }
        )
        if (onBoard && fields.size > 1) {
            fields.forEach {
                Chip(stringResource(R.string.board_by, fieldLabel(it.name)), selected = it.name == field, onClick = {
                    onField(it.name)
                })
            }
        }
    }
}

private const val TABLE = "table"
private const val BOARD = "board"

/** The sort sheet: no sort, or each sortable field up or down. */
@Composable
fun RecordSortSheet(
    visible: Boolean,
    definition: RecordTypeDefinition,
    query: RecordTableQuery,
    onChange: (RecordTableQuery) -> Unit,
    onDismiss: () -> Unit
) {
    BottomSheet(visible = visible, onDismiss = onDismiss) {
        SheetTitle(stringResource(R.string.record_sort))
        ChoiceButton(stringResource(R.string.record_sort_none), selected = query.sort == null) {
            onChange(query.copy(sort = null))
            onDismiss()
        }
        definition.sortable.forEach { name ->
            listOf(false, true).forEach { descending ->
                val sort = RecordSort(name, descending)
                ChoiceButton(sortLabel(sort), selected = query.sort == sort) {
                    onChange(query.copy(sort = sort))
                    onDismiss()
                }
            }
        }
    }
}

/** Adds one filter: a field, a condition its kind offers, and a value checked before Apply turns on. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun RecordFilterSheet(
    visible: Boolean,
    definition: RecordTypeDefinition,
    query: RecordTableQuery,
    onChange: (RecordTableQuery) -> Unit,
    onDismiss: () -> Unit
) {
    val fields = filterFields(definition)
    var fieldName by rememberSaveable { mutableStateOf("") }
    var op by rememberSaveable { mutableStateOf("") }
    var value by rememberSaveable { mutableStateOf("") }
    BottomSheet(visible = visible, onDismiss = onDismiss) {
        val (field, ops) = fields.firstOrNull { it.first.name == fieldName } ?: fields.firstOrNull()
            ?: return@BottomSheet
        val chosenOp = op.takeIf { it in ops } ?: ops.first()
        SheetTitle(stringResource(R.string.record_filter_title))
        Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
            ChipChoice(fields.map { it.first.name }, field.name, { fieldLabel(it) }) {
                fieldName = it
                op = ""
                value = ""
            }
            ChipChoice(ops, chosenOp, { opWord(it) }) { op = it }
            FilterValueInput(field, value) { value = it }
            AppButton(
                stringResource(R.string.record_filter_apply),
                {
                    onChange(query.copy(filters = query.filters + RecordFilter(field.name, chosenOp, value.trim())))
                    value = ""
                    onDismiss()
                },
                style = ButtonStyle.PRIMARY,
                enabled = RecordFilterValue.of(field, value, ZoneOffset.UTC) != null,
                fillWidth = true
            )
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun ChipChoice(
    choices: List<String>,
    chosen: String,
    label: @Composable (String) -> String,
    onChoose: (String) -> Unit
) {
    FlowRow(
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        choices.forEach { choice -> Chip(label(choice), selected = choice == chosen, onClick = { onChoose(choice) }) }
    }
}

@Composable
private fun FilterValueInput(field: RecordFieldDef, value: String, onValue: (String) -> Unit) {
    val title = stringResource(R.string.record_filter_value)
    when (field.kind) {
        RecordFieldKind.ENUM -> Labelled(title) { ChipChoice(field.options, value, { it }, onValue) }
        RecordFieldKind.BOOLEAN -> Labelled(title) {
            ChipChoice(listOf("true", "false"), value, {
                stringResource(if (it == "true") R.string.record_yes else R.string.record_no)
            }, onValue)
        }
        else -> AppTextField(
            value = value,
            onValueChange = onValue,
            label = if (field.kind == RecordFieldKind.PERCENT) "$title (%)" else title,
            placeholder = when (field.kind) {
                RecordFieldKind.DATE -> stringResource(R.string.record_date_hint)
                RecordFieldKind.DATETIME -> "2026-12-09 09:30"
                RecordFieldKind.MONEY -> stringResource(R.string.record_amount_hint)
                else -> ""
            },
            keyboardOptions = KeyboardOptions(
                keyboardType = when (field.kind) {
                    RecordFieldKind.NUMBER, RecordFieldKind.MONEY, RecordFieldKind.PERCENT -> KeyboardType.Decimal
                    RecordFieldKind.EMAIL -> KeyboardType.Email
                    RecordFieldKind.URL -> KeyboardType.Uri
                    else -> KeyboardType.Text
                }
            )
        )
    }
}

@Composable
private fun Labelled(label: String, content: @Composable () -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        AppText(label, style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
        content()
    }
}
