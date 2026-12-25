package app.notesmcp.android.ui.common

import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog

/** Asked before a form's typed values are lost, whichever way it is left. */
@Composable
fun DiscardDialog(onDiscard: () -> Unit, onKeep: () -> Unit) {
    ConfirmDialog(
        title = stringResource(R.string.edit_discard_title),
        message = stringResource(R.string.edit_discard_message),
        confirmLabel = stringResource(R.string.edit_discard_confirm),
        onConfirm = onDiscard,
        onDismiss = onKeep,
        cancelLabel = stringResource(R.string.edit_discard_keep)
    )
}
