package app.notesmcp.android.ui.feature.queue

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.PageHeader
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/**
 * An item that exists only on this phone. It is the one thing that can be edited with no connection: change the
 * title, or throw it away. Once its create has been sent the title can no longer be changed here.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun PendingItemRoute(viewModel: QueueViewModel, localRef: String, onBack: () -> Unit, modifier: Modifier = Modifier) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val action = state.actions.firstOrNull { it.localRef == localRef }
    var title by rememberSaveable(localRef) { mutableStateOf("") }
    var loaded by rememberSaveable(localRef) { mutableStateOf(false) }
    LaunchedEffect(action?.id) {
        if (action != null && !loaded) {
            title = action.title
            loaded = true
        }
    }
    Box(modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(Modifier.widthIn(max = Sizes.contentMaxWidth).fillMaxSize()) {
            PageHeader(stringResource(R.string.pending_item_title), onBack = onBack)
            if (action == null) {
                val discardedHere = state.discarded?.localRef == localRef
                val why = if (discardedHere) R.string.pending_item_discarded else R.string.pending_item_gone
                MutedText(stringResource(why))
            } else {
                Column(Modifier.padding(Spacing.lg), verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
                    AppTextField(title, {
                        title = it
                    }, label = stringResource(R.string.pending_item_name), enabled = !action.sentBefore)
                    if (action.sentBefore) MutedText(stringResource(R.string.pending_item_locked))
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
                        verticalArrangement = Arrangement.spacedBy(Spacing.sm)
                    ) {
                        AppButton(
                            stringResource(R.string.pending_item_save),
                            { viewModel.onEvent(QueueEvent.Rename(localRef, title)) },
                            style = ButtonStyle.PRIMARY,
                            enabled = !action.sentBefore && title.isNotBlank() && title != action.title
                        )
                        AppButton(
                            stringResource(R.string.queue_discard),
                            { viewModel.onEvent(QueueEvent.Discard(action.id)) },
                            style = ButtonStyle.DANGER
                        )
                    }
                }
            }
        }
        QueueToast(state, viewModel::onEvent, Modifier.align(Alignment.BottomCenter))
    }
}
