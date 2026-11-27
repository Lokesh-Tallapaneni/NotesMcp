package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.MenuItem
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.util.Locale

/** Assignee names used lately on this server, newest first, for suggestions. */
val LocalRecentAssignees = staticCompositionLocalOf<List<String>> { emptyList() }

/** The longest assignee the server keeps. */
const val MAX_ASSIGNEE = 100

private const val SUGGESTIONS = 5

/**
 * Free-text assignee with recent names to pick from. [current] is the assignee now (null: nobody); Save sends the
 * trimmed text, Clear sends null.
 */
@Composable
fun AssigneeDialog(title: String, current: String?, onSave: (String?) -> Unit, onDismiss: () -> Unit) {
    var text by rememberSaveable { mutableStateOf(current.orEmpty()) }
    val tooLong = text.trim().length > MAX_ASSIGNEE
    val typed = text.trim().lowercase(Locale.ROOT)
    val suggestions = LocalRecentAssignees.current
        .filter { it.lowercase(Locale.ROOT).contains(typed) && !it.equals(text.trim(), ignoreCase = true) }
        .take(SUGGESTIONS)
    AppDialog(title, onDismiss) {
        AppTextField(
            text,
            { text = it },
            label = stringResource(R.string.item_assignee),
            placeholder = stringResource(R.string.item_assignee_nobody),
            error = if (tooLong) stringResource(R.string.name_too_long, MAX_ASSIGNEE, text.trim().length) else null
        )
        suggestions.forEach { name -> MenuItem(name, R.drawable.ic_tasks, { text = name }) }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Spacing.sm)) {
            AppButton(stringResource(R.string.action_cancel), onDismiss, style = ButtonStyle.QUIET)
            if (current != null) {
                AppButton(stringResource(R.string.item_assignee_clear), { onSave(null) }, style = ButtonStyle.QUIET)
            }
            AppButton(
                stringResource(R.string.action_save),
                { onSave(text.trim()) },
                style = ButtonStyle.PRIMARY,
                enabled = text.isNotBlank() && !tooLong && text.trim() != current
            )
        }
    }
}
