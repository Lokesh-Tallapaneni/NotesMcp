package app.notesmcp.android.ui.common

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import java.util.UUID
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch

/**
 * A dialog's server calls: the form it reads and the one write it sends. They run in the view model, so turning
 * the phone or closing the dialog does not cancel a create the server may already have done (the person would then
 * try again and make two), and the form, the refusal and the answer survive a rotation.
 */
internal class DialogCall<F : Any, R : Any> : ViewModel() {
    var form by mutableStateOf<F?>(null)
        private set
    var error by mutableStateOf<AppError?>(null)
        private set
    var saving by mutableStateOf(false)
        private set
    private var done by mutableStateOf<R?>(null)
    private var reading: Job? = null

    /** Reads the form once; a failed read is tried again the next time the dialog asks (or Retry is pressed). */
    fun load(read: suspend () -> AppResult<F>) {
        if (form != null || reading?.isActive == true) return
        // The old error goes while the new read runs, so the dialog shows it is loading again.
        error = null
        reading = viewModelScope.launch {
            when (val answer = read()) {
                is AppResult.Success -> {
                    form = answer.value
                    error = null
                }
                is AppResult.Failure -> error = answer.error
            }
        }
    }

    /** Sends the write unless one is already on its way. */
    fun submit(write: suspend () -> AppResult<R>) {
        if (saving) return
        saving = true
        error = null
        viewModelScope.launch {
            when (val answer = write()) {
                is AppResult.Success -> done = answer.value
                is AppResult.Failure -> error = answer.error
            }
            saving = false
        }
    }

    /** The form as a write elsewhere left it, so it is not read again. */
    fun keep(value: F) {
        form = value
        error = null
    }

    /** The write's answer, once: the dialog hands it on and closes. */
    fun takeDone(): R? = done.also { done = null }

    internal val pending: R? get() = done
}

/** The [DialogCall] of this opening of a dialog: a new one each time it opens, the same one across a rotation. */
@Composable
internal fun <F : Any, R : Any> rememberDialogCall(name: String): DialogCall<F, R> {
    val opening = rememberSaveable { UUID.randomUUID().toString() }
    return viewModel(key = "dialog:$name:$opening") { DialogCall() }
}

/** Calls [onDone] with the write's answer when it arrives, even if it arrived while the screen was turning. */
@Composable
internal fun <R : Any> DialogCall<*, R>.OnDone(onDone: (R) -> Unit) {
    val answer = pending
    LaunchedEffect(answer) { takeDone()?.let(onDone) }
}
