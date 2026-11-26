package app.notesmcp.android.ui.feature.attachment

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.attachment.AttachmentKind
import app.notesmcp.android.domain.attachment.AttachmentKinds
import app.notesmcp.android.domain.model.ItemAttachment
import java.io.File
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** Everything the attachment viewer can be showing. */
sealed interface AttachmentUiState {
    /** [fraction] is null while the size is unknown. */
    data class Downloading(val fraction: Float?) : AttachmentUiState

    data class Failed(val error: AppError) : AttachmentUiState

    data class Ready(val file: File, val preview: AttachmentPreview) : AttachmentUiState
}

/** Loads one attachment: the cached copy or a download, then the preview for its kind, all off the main thread. */
class AttachmentViewModel(
    val attachment: ItemAttachment,
    private val fetch: suspend (ItemAttachment, (Long, Long?) -> Unit) -> AppResult<File>,
    private val work: CoroutineDispatcher,
    private val read: (File, AttachmentKind) -> AttachmentPreview = ::previewOf
) : ViewModel() {
    val kind: AttachmentKind = AttachmentKinds.of(attachment.name, attachment.mimeType)

    private val mutable = MutableStateFlow<AttachmentUiState>(AttachmentUiState.Downloading(null))
    val state: StateFlow<AttachmentUiState> = mutable

    init {
        load()
    }

    /** Try again after a failure. */
    fun retry() {
        if (mutable.value is AttachmentUiState.Failed) load()
    }

    private fun load() {
        mutable.value = AttachmentUiState.Downloading(null)
        viewModelScope.launch {
            val result = fetch(attachment) { done, total ->
                mutable.value = AttachmentUiState.Downloading(total?.let { done.toFloat() / it.coerceAtLeast(1) })
            }
            mutable.value = when (result) {
                is AppResult.Failure -> AttachmentUiState.Failed(result.error)
                is AppResult.Success -> AttachmentUiState.Ready(
                    result.value,
                    withContext(work) { read(result.value, kind) }
                )
            }
        }
    }
}
