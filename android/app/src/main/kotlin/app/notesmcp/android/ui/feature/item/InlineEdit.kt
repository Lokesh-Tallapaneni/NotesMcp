package app.notesmcp.android.ui.feature.item

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.Saver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.model.ItemDetail
import app.notesmcp.android.ui.common.MentionSuggestions
import app.notesmcp.android.ui.designsystem.components.ActionRow
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** The part of an item that is being edited where it is shown. */
enum class EditField { TITLE, BODY }

/**
 * Editing the title or the notes in place, as on the web's item page. [editing] is the open field. When [available]
 * is false (a view-only key, no connection, an item kept by its source, an archived one) the title and notes are
 * plain text: reading them is not a try at editing, and More › Edit says why it cannot.
 */
class InlineEdits(
    val editing: EditField? = null,
    val available: Boolean = false,
    val onStart: (EditField) -> Unit = {},
    val onCancel: () -> Unit = {},
    val onSave: (ItemAction) -> Unit = {}
) {
    /** Saves what changed; with nothing changed it only closes the field. */
    fun finish(detail: ItemDetail, title: String, body: String) {
        if (title == detail.title && body == detail.body) onCancel() else onSave(editFor(detail, title, body))
    }
}

/** The title as a field: Done on the keyboard or Save keeps it, Cancel leaves it as it was (Back asks first). */
@Composable
internal fun TitleEditor(detail: ItemDetail, edits: InlineEdits) {
    var title by rememberSaveable(detail.id) { mutableStateOf(detail.title) }
    val save = { if (title.isNotBlank()) edits.finish(detail, title, detail.body) }
    val cancel = {
        title = detail.title
        edits.onCancel()
    }
    InPlaceEditor(cancel, title.isNotBlank(), save, changed = title != detail.title) { focus ->
        AppTextField(
            title,
            { title = it },
            label = stringResource(R.string.edit_title_label),
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
            keyboardActions = KeyboardActions(onDone = { save() }),
            focusRequester = focus
        )
    }
}

/** The notes as one field, with the same @ suggestions as a comment; Save keeps them, Cancel does not (Back asks). */
@Composable
internal fun BodyEditor(detail: ItemDetail, edits: InlineEdits) {
    // A note can be hundreds of KB, more than the saved-state Bundle may hold (about 1 MB, crashing the app when it
    // stops). The draft lives in a view model across a rotation; the saved state keeps it for process death only
    // while it is small.
    val draft: BodyDraft =
        viewModel(key = "body-draft:${detail.id}", factory = viewModelFactory { initializer { BodyDraft() } })
    var restored by rememberSaveable(detail.id, stateSaver = SmallDraft) { mutableStateOf<String?>(null) }
    val body = draft.text ?: restored ?: detail.body
    val edit: (String) -> Unit = {
        draft.text = it
        restored = it
    }
    // The field is its own list item and a list keeps a gone item's saved state, so Cancel drops the draft itself.
    val cancel = {
        draft.text = null
        restored = null
        edits.onCancel()
    }
    InPlaceEditor(
        cancel,
        canSave = true,
        onSave = { edits.finish(detail, detail.title, body) },
        changed = body != detail.body
    ) { focus ->
        AppTextField(
            body,
            edit,
            // A long note scrolls inside the field, so Cancel and Save under it stay above the keyboard.
            Modifier.heightIn(max = notesMaxHeight()),
            label = stringResource(R.string.edit_body_label),
            singleLine = false,
            focusRequester = focus
        )
        MentionSuggestions(body, detail.projectId, edit)
    }
}

/** The tallest the notes field may grow: the window above the keyboard, less the page header and the buttons. */
@Composable
private fun notesMaxHeight(): Dp {
    val window = LocalConfiguration.current.screenHeightDp.dp
    val keyboard = WindowInsets.ime.asPaddingValues().calculateBottomPadding()
    return (window - keyboard - EDITOR_RESERVE).coerceAtLeast(EDITOR_MIN)
}

/**
 * A field with Cancel and Save under it; it takes the cursor on arrival. Back cancels, but once the text is [changed]
 * it asks first: Back is also how a keyboard is put away, so one press too many must not lose an edit. When the
 * keyboard opens or closes, the whole editor is brought into view, so the buttons are never left under the keyboard.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun InPlaceEditor(
    onCancel: () -> Unit,
    canSave: Boolean,
    onSave: () -> Unit,
    changed: Boolean,
    field: @Composable (FocusRequester) -> Unit
) {
    val focus = remember { FocusRequester() }
    val whole = remember { BringIntoViewRequester() }
    val keyboard = WindowInsets.ime.asPaddingValues().calculateBottomPadding()
    LaunchedEffect(Unit) { focus.requestFocus() }
    LaunchedEffect(keyboard) { whole.bringIntoView() }
    var askDiscard by rememberSaveable { mutableStateOf(false) }
    BackHandler { if (changed) askDiscard = true else onCancel() }
    if (askDiscard) {
        ConfirmDialog(
            title = stringResource(R.string.edit_discard_title),
            message = stringResource(R.string.edit_discard_message),
            confirmLabel = stringResource(R.string.edit_discard_confirm),
            onConfirm = {
                askDiscard = false
                onCancel()
            },
            onDismiss = { askDiscard = false },
            cancelLabel = stringResource(R.string.edit_discard_keep),
            danger = true
        )
    }
    Column(
        Modifier.fillMaxWidth().bringIntoViewRequester(whole).padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        field(focus)
        ActionRow {
            AppButton(stringResource(R.string.action_cancel), onCancel, style = ButtonStyle.QUIET)
            AppButton(stringResource(R.string.action_save), onSave, style = ButtonStyle.PRIMARY, enabled = canSave)
        }
    }
}

/** The notes being edited, kept while the item page is open (a rotation included), whatever their size. */
internal class BodyDraft : ViewModel() {
    var text by mutableStateOf<String?>(null)
}

/** Characters of a draft the saved state keeps (UTF-16, so about 100 KB of the Bundle's 1 MB); a longer one is not. */
internal const val SAVED_DRAFT_MAX_CHARS = 50_000

/** Saves a draft only while it is at most [SAVED_DRAFT_MAX_CHARS] long. */
internal val SmallDraft: Saver<String?, String> = Saver(
    save = { it?.takeIf { text -> text.length <= SAVED_DRAFT_MAX_CHARS } },
    restore = { it }
)

private val EDITOR_RESERVE = 220.dp
private val EDITOR_MIN = 120.dp

/** Only what changed is sent; a changed title and body travel together so neither is dropped. */
internal fun editFor(detail: ItemDetail, title: String, body: String): ItemAction {
    val bodyChanged = body != detail.body && !detail.bodyTruncated
    val titleChanged = title != detail.title
    return when {
        bodyChanged && titleChanged -> ItemAction.EditTitleAndBody(title, body, detail.updatedAt)
        bodyChanged -> ItemAction.EditBody(body, detail.updatedAt)
        else -> ItemAction.Rename(title, detail.updatedAt)
    }
}
