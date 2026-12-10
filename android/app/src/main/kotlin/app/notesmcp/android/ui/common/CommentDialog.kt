package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** Writes a comment, or edits one when [initial] is its text; typing `@` offers the people of [projectId]. */
@Composable
fun CommentDialog(
    projectId: String?,
    onSave: (String) -> Unit,
    onDismiss: () -> Unit,
    initial: String = "",
    title: String = stringResource(R.string.item_add_comment)
) {
    var text by rememberSaveable { mutableStateOf(initial) }
    AppDialog(title, onDismiss) {
        AppTextField(text, { text = it }, label = stringResource(R.string.item_comment_label), singleLine = false)
        MentionSuggestions(text, projectId) { text = it }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Spacing.sm)) {
            AppButton(stringResource(R.string.action_cancel), onDismiss, style = ButtonStyle.QUIET)
            AppButton(
                stringResource(R.string.action_save),
                { onSave(text.trim()) },
                style = ButtonStyle.PRIMARY,
                enabled = text.isNotBlank()
            )
        }
    }
}
