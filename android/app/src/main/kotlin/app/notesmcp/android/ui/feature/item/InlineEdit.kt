package app.notesmcp.android.ui.feature.item

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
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
import app.notesmcp.android.domain.model.ItemDetail
import app.notesmcp.android.ui.common.MentionSuggestions
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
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

/** The title as a field: Done on the keyboard or Save keeps it, Cancel or Back leaves it as it was. */
@Composable
internal fun TitleEditor(detail: ItemDetail, edits: InlineEdits) {
    var title by rememberSaveable(detail.id) { mutableStateOf(detail.title) }
    val save = { if (title.isNotBlank()) edits.finish(detail, title, detail.body) }
    val cancel = {
        title = detail.title
        edits.onCancel()
    }
    InPlaceEditor(cancel, title.isNotBlank(), save) { focus ->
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

/** The notes as one field, with the same @ suggestions as a comment; Save keeps them, Cancel or Back does not. */
@Composable
internal fun BodyEditor(detail: ItemDetail, edits: InlineEdits) {
    var body by rememberSaveable(detail.id) { mutableStateOf(detail.body) }
    // The field is its own list item and a list keeps a gone item's saved state, so Cancel drops the draft itself.
    val cancel = {
        body = detail.body
        edits.onCancel()
    }
    InPlaceEditor(cancel, canSave = true, onSave = { edits.finish(detail, detail.title, body) }) { focus ->
        AppTextField(
            body,
            { body = it },
            label = stringResource(R.string.edit_body_label),
            singleLine = false,
            focusRequester = focus
        )
        MentionSuggestions(body, detail.projectId) { body = it }
    }
}

/** A field with Cancel and Save under it; it takes the cursor on arrival, and Back cancels. */
@Composable
private fun InPlaceEditor(
    onCancel: () -> Unit,
    canSave: Boolean,
    onSave: () -> Unit,
    field: @Composable (FocusRequester) -> Unit
) {
    val focus = remember { FocusRequester() }
    LaunchedEffect(Unit) { focus.requestFocus() }
    BackHandler(onBack = onCancel)
    Column(
        Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        field(focus)
        Row(horizontalArrangement = Arrangement.spacedBy(Spacing.sm)) {
            AppButton(stringResource(R.string.action_cancel), onCancel, style = ButtonStyle.QUIET)
            AppButton(stringResource(R.string.action_save), onSave, style = ButtonStyle.PRIMARY, enabled = canSave)
        }
    }
}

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
