package app.notesmcp.android.ui.feature.projects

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
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** A dialog with one text field and Cancel / Save, used to rename a project or tag and to name a merge target. */
@Composable
fun NameDialog(
    title: String,
    label: String,
    initial: String,
    onSave: (String) -> Unit,
    onDismiss: () -> Unit,
    maxLength: Int? = null,
    extra: @Composable () -> Unit = {}
) {
    var text by rememberSaveable(initial) { mutableStateOf(initial) }
    val tooLong = maxLength != null && text.trim().length > maxLength
    AppDialog(title, onDismiss) {
        AppTextField(
            text,
            { text = it },
            label = label,
            error = if (tooLong) stringResource(R.string.name_too_long, maxLength ?: 0, text.trim().length) else null
        )
        extra()
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Spacing.sm)) {
            AppButton(stringResource(R.string.action_cancel), onDismiss, style = ButtonStyle.QUIET)
            AppButton(
                stringResource(R.string.action_save),
                { onSave(text) },
                style = ButtonStyle.PRIMARY,
                enabled = text.isNotBlank() && text != initial && !tooLong
            )
        }
    }
}

/** The message after a rename, archive or merge: what happened, or why it did not. */
@Composable
fun CatalogToast(notice: CatalogNotice?, onEvent: (CatalogEvent) -> Unit, modifier: Modifier = Modifier) {
    val text = when (notice) {
        null -> ""
        is CatalogNotice.Done ->
            stringResource(if (notice.stillRunning) R.string.notice_sync_running else notice.action.doneLabel())
        is CatalogNotice.Failed -> notice.error.message()
        is CatalogNotice.NeedsAdmin -> stringResource(R.string.error_admin_only)
        is CatalogNotice.Unavailable ->
            stringResource(if (notice.offline) R.string.error_needs_connection else R.string.error_view_only_key)
    }
    ToastHost(
        message = notice?.let { ToastMessage(it.id, text) },
        onDismiss = { id -> onEvent(CatalogEvent.DismissNotice(id)) },
        modifier = modifier
    )
}

private fun CatalogAction.doneLabel(): Int = when (this) {
    is CatalogAction.CreateProject, is CatalogAction.CreateTag -> R.string.notice_done_created
    is CatalogAction.RenameProject, is CatalogAction.RenameTag -> R.string.notice_done_renamed
    is CatalogAction.ArchiveProject -> R.string.notice_done_archive
    is CatalogAction.MoveProject -> R.string.notice_done_moved
    is CatalogAction.MergeTag -> R.string.notice_done_merged
    is CatalogAction.DeleteTag, is CatalogAction.DeleteView -> R.string.notice_done_deleted
    is CatalogAction.SaveView -> R.string.notice_done_view_saved
    is CatalogAction.SetRule -> R.string.notice_done_saved
    is CatalogAction.DeleteForever, CatalogAction.EmptyArchive -> R.string.notice_done_deleted
    is CatalogAction.SyncSource, CatalogAction.SyncAll -> R.string.notice_done_synced
}
