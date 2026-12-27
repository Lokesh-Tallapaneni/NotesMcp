package app.notesmcp.android.ui.navigation

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.outbox.CaptureUndo
import app.notesmcp.android.di.AccountContainer
import app.notesmcp.android.di.SharedDraft
import app.notesmcp.android.di.quickAddFactory
import app.notesmcp.android.domain.format.Names
import app.notesmcp.android.domain.model.RecordNotice
import app.notesmcp.android.domain.quickadd.AddedItem
import app.notesmcp.android.domain.quickadd.AddedPlace
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.feature.quickadd.QuickAddEvent
import app.notesmcp.android.ui.feature.quickadd.QuickAddSheet
import app.notesmcp.android.ui.feature.quickadd.QuickAddViewModel
import app.notesmcp.android.ui.feature.quickadd.SavesTo
import kotlinx.coroutines.flow.MutableStateFlow

@Composable
internal fun QuickAdd(
    container: AccountContainer,
    scope: String,
    visible: Boolean,
    opening: QuickAddOpening,
    onSaved: (AddedItem) -> Unit,
    onClose: (keepDraft: Boolean) -> Unit
) {
    val shared by container.phone.sharedText.collectAsStateWithLifecycle()
    val viewModel: QuickAddViewModel =
        viewModel(key = "quickadd:$scope", factory = container.quickAddFactory())
    val projects by remember(container) { container.readRepository.projects().observe() }
        .collectAsStateWithLifecycle(initialValue = null)
    LaunchedEffect(projects) { projects?.let { viewModel.setProjects(it.value) } }
    val tags by remember(container) { container.readRepository.tags().observe() }
        .collectAsStateWithLifecycle(initialValue = null)
    LaunchedEffect(tags) { tags?.let { viewModel.setTags(it.value) } }
    LaunchedEffect(visible) {
        if (visible) viewModel.onEvent(QuickAddEvent.Opened(opening.asTask, opening.projectId))
    }
    // Handed over once, then cleared, so a rotation cannot add the same text twice to the draft.
    LaunchedEffect(shared, visible) {
        val draft = shared?.takeIf { it.isFor(container.id) } ?: return@LaunchedEffect
        if (!visible) return@LaunchedEffect
        viewModel.onEvent(QuickAddEvent.Shared(draft.text.take(MAX_SHARED_TEXT), draft.details))
        draft.asTask?.let { viewModel.onEvent(QuickAddEvent.TypeChanged(it)) }
        container.phone.sharedText.value = null
    }
    QuickAddSheet(viewModel, visible, onClose, onSaved, savesTo(container, onClose))
}

/**
 * Which account the sheet saves to, once there are several. Choosing another opens it with the draft moved there;
 * a project chosen here stays behind, since it belongs to this account.
 */
@Composable
private fun savesTo(container: AccountContainer, onClose: (keepDraft: Boolean) -> Unit): SavesTo? {
    val phone = container.phone
    val rows = accountSwitch(phone).rows.takeIf { it.size > 1 } ?: return null
    return SavesTo(
        rows.filter {
            it.canWrite || it.open
        }.map { SavesTo.Account(it.id, it.name) },
        container.id
    ) { id, draft ->
        onClose(false)
        phone.sharedText.value = SharedDraft(draft.text, draft.details, draft.isTask, id)
        phone.accounts.switchTo(id)
    }
}

private const val MAX_SHARED_TEXT = 2000

/** How the sheet was opened: the kind the screen lists, and the project whose page it was opened from. */
internal data class QuickAddOpening(val asTask: Boolean?, val projectId: String?)

/** Names what was captured and where it went ("Added to Inbox: Buy milk"), with Undo; offline it says not sent. */
@Composable
internal fun AddedToast(item: AddedItem?, onUndo: (AddedItem) -> Unit, onDone: () -> Unit) {
    val text = item?.let { addedText(it) }
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.BottomCenter) {
        ToastHost(
            // Keyed by the item, so each of several added from one sheet (Add another) gets its own toast.
            message = item?.let { added ->
                ToastMessage(added.localRef.hashCode().toLong(), text.orEmpty(), undo = { onUndo(added) })
            },
            onDismiss = { onDone() }
        )
    }
}

/** Says why a capture could not be taken back; the item stays where it is. */
@Composable
internal fun UndoFailedToast(error: AppError?, onDone: () -> Unit) {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.BottomCenter) {
        ToastHost(message = error?.let { ToastMessage(UNDO_FAILED_TOAST_ID, it.message()) }, onDismiss = { onDone() })
    }
}

private const val UNDO_FAILED_TOAST_ID = -1L
private const val RECORD_SAVED_TOAST_ID = -2L

/**
 * "Added Job: Backend" / "Saved Job: Backend": the page the form came back to says what was stored. A record stored
 * breaking rules (report mode) adds "· breaks 2 rules" and, when the form was not opened from its own page, Open.
 */
@Composable
internal fun RecordSavedToast(notice: MutableStateFlow<RecordNotice?>, onOpenRecord: (String) -> Unit) {
    val saved by notice.collectAsStateWithLifecycle()
    val message = saved?.let {
        val said = if (it.edited) R.string.record_saved else R.string.record_added
        val text = stringResource(said, Names.human(it.typeName), it.title)
        if (it.breaks == 0) return@let ToastMessage(RECORD_SAVED_TOAST_ID, text)
        val breaks = pluralStringResource(R.plurals.record_breaks_rules, it.breaks, it.breaks)
        val recordId = it.recordId
        val open: (() -> Unit)? = if (it.edited) null else ({ onOpenRecord(recordId) })
        val label = open?.let { stringResource(R.string.action_open) }
        ToastMessage(RECORD_SAVED_TOAST_ID, "$text · $breaks", open, label)
    }
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.BottomCenter) {
        ToastHost(message = message, onDismiss = { notice.value = null })
    }
}

@Composable
private fun addedText(item: AddedItem): String = when {
    item.offline -> stringResource(R.string.quick_add_added_offline, item.title)
    else -> when (val place = item.place) {
        is AddedPlace.InProject -> stringResource(R.string.quick_add_added_to, place.name, item.title)
        AddedPlace.Notes -> stringResource(R.string.quick_add_added_to, stringResource(R.string.nav_notes), item.title)
        AddedPlace.Inbox -> stringResource(R.string.quick_add_added_to, stringResource(R.string.nav_inbox), item.title)
        AddedPlace.Elsewhere -> stringResource(R.string.quick_add_added, item.title)
    }
}

/** Takes the capture back, whether it was queued, being sent or already on the server, as on the web. */
internal suspend fun undoAdded(container: AccountContainer, item: AddedItem): AppResult<Unit> =
    CaptureUndo(container.outbox.repository, container.editing.items).undo(item.localRef)
