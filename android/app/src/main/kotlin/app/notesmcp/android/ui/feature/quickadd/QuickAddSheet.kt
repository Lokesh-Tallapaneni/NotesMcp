package app.notesmcp.android.ui.feature.quickadd

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.ImeAction
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.project.ProjectTree
import app.notesmcp.android.domain.quickadd.AddedItem
import app.notesmcp.android.domain.quickadd.Recognised
import app.notesmcp.android.ui.common.LocalRecentProjects
import app.notesmcp.android.ui.common.ProjectPicker
import app.notesmcp.android.ui.common.dayText
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.Chip
import app.notesmcp.android.ui.designsystem.components.SegmentedControl
import app.notesmcp.android.ui.designsystem.components.ValueRow
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

private const val TASK = "task"
private const val NOTE = "note"

/**
 * The capture sheet: one line of text, what was recognised in it, task or note, an optional project. The field
 * has the cursor as soon as the sheet opens; [onSaved] hears what was added and whether it was saved offline.
 */
@Composable
fun QuickAddSheet(
    viewModel: QuickAddViewModel,
    visible: Boolean,
    onClose: () -> Unit,
    onSaved: (AddedItem) -> Unit = {}
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    LaunchedEffect(state.saved) {
        if (state.saved) {
            state.added?.let(onSaved)
            onClose()
        }
    }
    var picking by rememberSaveable { mutableStateOf(false) }
    val recent = LocalRecentProjects.current
    BottomSheet(visible = visible, onDismiss = onClose, modifier = Modifier.imePadding()) {
        QuickAddContent(state, viewModel::onEvent, focusNow = visible && !picking) { picking = true }
    }
    ProjectPicker(
        visible = visible && picking,
        title = stringResource(R.string.project_choose_title),
        nodes = ProjectTree.ordered(state.projects),
        recentIds = recent.ids,
        onPick = { id ->
            picking = false
            id?.let(recent.picked)
            viewModel.onEvent(QuickAddEvent.ProjectChosen(id))
        },
        onDismiss = { picking = false },
        noneLabel = stringResource(R.string.quick_add_no_project)
    )
}

@Composable
fun ColumnScope.QuickAddContent(
    state: QuickAddUiState,
    onEvent: (QuickAddEvent) -> Unit,
    focusNow: Boolean = false,
    onPickProject: () -> Unit = {}
) {
    val focus = remember { FocusRequester() }
    LaunchedEffect(focusNow) { if (focusNow) focus.requestFocus() }
    // Opened for one kind, the title then follows the kind chosen in the sheet.
    val title = when {
        state.openedAs == null -> R.string.quick_add_title
        state.isTask -> R.string.quick_add_title_task
        else -> R.string.quick_add_title_note
    }
    AppText(stringResource(title), style = AppTheme.type.dialogTitle)
    AppTextField(
        value = state.text,
        onValueChange = { onEvent(QuickAddEvent.TextChanged(it)) },
        placeholder = stringResource(
            if (state.isTask) R.string.quick_add_placeholder else R.string.quick_add_placeholder_note
        ),
        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
        keyboardActions = KeyboardActions(onDone = { onEvent(QuickAddEvent.Save) }),
        focusRequester = focus
    )
    // What the line understands, as on the web's New item dialog.
    AppText(stringResource(R.string.quick_add_hint), style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
    if (!state.online) {
        AppText(
            stringResource(R.string.quick_add_offline_hint),
            style = AppTheme.type.secondary,
            color = AppTheme.colors.ink3
        )
    }
    Recognitions(state, onEvent)
    SegmentedControl(
        options = listOf(
            TASK to stringResource(R.string.quick_add_task),
            NOTE to stringResource(R.string.quick_add_note)
        ),
        selectedKey = if (state.isTask) TASK else NOTE,
        onSelect = { onEvent(QuickAddEvent.TypeChanged(it == TASK)) }
    )
    // One row, not a chip per project: with many projects the picker searches them by full path.
    if (state.projects.isNotEmpty()) {
        ValueRow(
            stringResource(R.string.quick_add_project),
            onPickProject,
            value = ProjectTree.pathOf(state.effectiveProject()?.id, state.projects)
                ?: stringResource(R.string.quick_add_no_project)
        )
    }
    state.error?.let { AppText(it.message(), style = AppTheme.type.secondary, color = AppTheme.colors.signal) }
    AppButton(
        label = stringResource(R.string.quick_add_save),
        onClick = { onEvent(QuickAddEvent.Save) },
        modifier = Modifier.fillMaxWidth(),
        style = ButtonStyle.PRIMARY,
        enabled = !state.saving && state.parsed.title.isNotBlank(),
        fillWidth = true,
        loading = state.saving
    )
}

/** What was understood in the line. Tapping one keeps that word as plain text in the title. */
@Composable
private fun Recognitions(state: QuickAddUiState, onEvent: (QuickAddEvent) -> Unit) {
    if (state.parsed.recognised.isEmpty()) return
    Row(
        Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        state.parsed.recognised.forEach { word ->
            val due = state.parsed.due
            val project = state.effectiveProject()
            Chip(
                // A date chip shows the day and time it was read as ("Fri 27 Nov, 4:00 PM"), a project chip its path.
                label = when {
                    word.kind == Recognised.Kind.DUE && due != null -> dayText(due, state.parsed.dueTime)
                    word.kind == Recognised.Kind.PROJECT && project != null ->
                        ProjectTree.pathOf(project.id, state.projects) ?: word.text
                    else -> word.text
                },
                onClick = { onEvent(QuickAddEvent.Unrecognise(word.text)) },
                trailing = stringResource(
                    when (word.kind) {
                        Recognised.Kind.TAG -> R.string.quick_add_kind_tag
                        Recognised.Kind.DUE -> R.string.quick_add_kind_due
                        Recognised.Kind.PRIORITY -> R.string.quick_add_kind_priority
                        Recognised.Kind.REPEAT -> R.string.quick_add_kind_repeat
                        Recognised.Kind.PROJECT -> R.string.quick_add_kind_project
                    }
                )
            )
        }
    }
}
