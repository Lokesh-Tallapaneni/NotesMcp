package app.notesmcp.android.ui.feature.quickadd

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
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
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.ui.common.ChoiceButton
import app.notesmcp.android.ui.common.DueChoices
import app.notesmcp.android.ui.common.PriorityChoices
import app.notesmcp.android.ui.common.SheetTitle
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.Chip
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.item.ClockContext

/** Which picker over the Quick add sheet is open. */
enum class QuickAddPicker { PROJECT, DUE, PRIORITY, TAG, ACCOUNT }

/** The accounts a new item can go to, and the [open] one it goes to now; [move] takes the draft to another. */
class SavesTo(val accounts: List<Account>, val open: String, val move: (id: String, draft: QuickAddUiState) -> Unit) {
    class Account(val id: String, val name: String)
}

@Composable
internal fun AccountPicker(visible: Boolean, savesTo: SavesTo, draft: QuickAddUiState, onClose: () -> Unit) {
    BottomSheet(visible = visible, onDismiss = onClose) {
        SheetTitle(stringResource(R.string.quick_add_account_title))
        savesTo.accounts.forEach { account ->
            ChoiceButton(account.name, selected = account.id == savesTo.open) {
                onClose()
                if (account.id != savesTo.open) savesTo.move(account.id, draft)
            }
        }
    }
}

/**
 * Buttons under the line for what a typed code sets: a date and a priority (tasks only), a tag, and Add details.
 * A pick is written into the line as its code, so the chips above show it and tapping a chip takes it back.
 */
@Composable
internal fun QuickAddTools(
    state: QuickAddUiState,
    detailsOpen: Boolean,
    onOpen: (QuickAddPicker) -> Unit,
    onDetails: () -> Unit
) {
    Row(
        Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        if (state.isTask) {
            Chip(
                stringResource(R.string.quick_add_date),
                selected = state.parsed.due != null,
                onClick = { onOpen(QuickAddPicker.DUE) }
            )
            Chip(
                stringResource(R.string.quick_add_priority),
                selected = state.parsed.priority != null,
                onClick = { onOpen(QuickAddPicker.PRIORITY) }
            )
        }
        Chip(
            stringResource(R.string.quick_add_tag),
            selected = state.parsed.tags.isNotEmpty(),
            onClick = { onOpen(QuickAddPicker.TAG) }
        )
        if (!detailsOpen) Chip(stringResource(R.string.quick_add_details), onClick = onDetails)
    }
}

/** The Date, Priority and Tag sheets; each closes once it has written its pick into the line. */
@Composable
internal fun QuickAddPickers(
    picker: QuickAddPicker?,
    state: QuickAddUiState,
    now: () -> ClockContext,
    onEvent: (QuickAddEvent) -> Unit,
    onClose: () -> Unit
) {
    BottomSheet(visible = picker == QuickAddPicker.DUE, onDismiss = onClose) {
        val clock = now()
        // The same choices as an item's due date; Clear comes back as no due.
        DueChoices(clock.now, clock.zone, canClear = state.parsed.due != null) { action ->
            onEvent(QuickAddEvent.SetDue((action as? ItemAction.SetDue)?.due))
            onClose()
        }
    }
    BottomSheet(visible = picker == QuickAddPicker.PRIORITY, onDismiss = onClose) {
        val current = state.parsed.priority
        PriorityChoices(stringResource(R.string.quick_add_priority), current, canClear = current != null) {
            onEvent(QuickAddEvent.SetPriority(it))
            onClose()
        }
    }
    BottomSheet(visible = picker == QuickAddPicker.TAG, onDismiss = onClose) {
        TagChoices(state) { name ->
            onEvent(QuickAddEvent.AddTag(name))
            onClose()
        }
    }
}

/** A tag typed or picked from the known ones, most used first; the list narrows as you type. */
@Composable
private fun ColumnScope.TagChoices(state: QuickAddUiState, onPick: (String) -> Unit) {
    var typed by rememberSaveable { mutableStateOf("") }
    val focus = remember { FocusRequester() }
    LaunchedEffect(Unit) { focus.requestFocus() }
    val pick = { name: String ->
        typed = ""
        onPick(name)
    }
    SheetTitle(stringResource(R.string.quick_add_tag_title))
    AppTextField(
        typed,
        { typed = it },
        placeholder = stringResource(R.string.quick_add_tag_hint),
        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
        keyboardActions = KeyboardActions(onDone = { if (typed.isNotBlank()) pick(typed) }),
        focusRequester = focus
    )
    val suggestions = tagSuggestions(state.knownTags, typed, state.parsed.tags)
    if (suggestions.isNotEmpty()) {
        Row(
            Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm)
        ) {
            suggestions.forEach { name -> Chip("#$name", onClick = { pick(name) }) }
        }
    }
}
