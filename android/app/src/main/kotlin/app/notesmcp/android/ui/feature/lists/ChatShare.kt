package app.notesmcp.android.ui.feature.lists

import android.content.Intent
import androidx.compose.runtime.Composable
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.platform.LocalContext
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.ui.common.handOver
import java.io.File
import kotlinx.coroutines.launch

/** Reads the chat as Markdown from the server and opens the share sheet with it; a failure goes to [onFailed]. */
@Composable
internal fun rememberChatShare(export: suspend (Chat) -> AppResult<File>, onFailed: () -> Unit): (Chat) -> Unit {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    return { chat ->
        scope.launch {
            when (val result = export(chat)) {
                is AppResult.Success -> handOver(context, result.value, MARKDOWN, Intent.ACTION_SEND)
                is AppResult.Failure -> onFailed()
            }
        }
    }
}

private const val MARKDOWN = "text/markdown"
