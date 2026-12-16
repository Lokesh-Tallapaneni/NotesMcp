package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.format.matchRanges
import app.notesmcp.android.domain.model.ChatSearchHit
import app.notesmcp.android.ui.common.ErrorState
import app.notesmcp.android.ui.designsystem.components.AppRichText
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import kotlinx.coroutines.delay

/** What the chat list's search needs: the server's search, and opening a chat at one post. */
class ChatSearchInput(
    val search: suspend (String) -> AppResult<List<ChatSearchHit>>,
    val onOpen: (chatId: String, postId: String) -> Unit
)

/** The search box's text and what the server found for it; the text survives rotation. */
@Stable
internal class ChatSearchState(text: MutableState<String>) {
    var query by text
    var hits by mutableStateOf<List<ChatSearchHit>?>(null)
    var error by mutableStateOf<AppError?>(null)
    var busy by mutableStateOf(false)
    var attempt by mutableIntStateOf(0)

    val text: String get() = query.trim()
    val active: Boolean get() = text.length >= SEARCH_MIN
}

/** Searches after a short pause in typing; a shorter text shows the chats again. */
@Composable
internal fun rememberChatSearch(input: ChatSearchInput): ChatSearchState {
    val text = rememberSaveable { mutableStateOf("") }
    val state = remember { ChatSearchState(text) }
    LaunchedEffect(state.text, state.attempt) {
        if (!state.active) {
            state.hits = null
            state.error = null
            state.busy = false
            return@LaunchedEffect
        }
        state.busy = true
        delay(SEARCH_PAUSE_MS)
        when (val result = input.search(state.text)) {
            is AppResult.Success -> {
                state.hits = result.value
                state.error = null
            }
            is AppResult.Failure -> state.error = result.error
        }
        state.busy = false
    }
    return state
}

@Composable
internal fun ChatSearchField(search: ChatSearchState) {
    AppTextField(
        value = search.query,
        onValueChange = { search.query = it },
        modifier = Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.xs),
        placeholder = stringResource(R.string.agents_chat_search),
        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search)
    )
}

/** The posts found, in place of the chats; the old ones dim while the server answers, so the list never jumps. */
internal fun LazyListScope.chatSearchResults(search: ChatSearchState, onOpen: (ChatSearchHit) -> Unit) {
    val error = search.error
    val hits = search.hits
    when {
        error != null -> item(key = "search-error") { ErrorState(error, { search.attempt++ }) }
        hits == null -> Unit
        hits.isEmpty() && !search.busy -> item(key = "search-none") {
            EmptyState(stringResource(R.string.agents_chat_search_none, search.text))
        }
        else -> items(hits.size, key = { "hit:${hits[it].postId}" }, contentType = { "hit" }) { index ->
            HitRow(hits[index], search.text, search.busy) { onOpen(hits[index]) }
        }
    }
}

/** Chat, when, and "Author: …the post…" with each match in bold, as the web's results. */
@Composable
private fun HitRow(hit: ChatSearchHit, query: String, dim: Boolean, onOpen: () -> Unit) {
    Row(
        Modifier.fillMaxWidth()
            .heightIn(min = Sizes.listRow)
            .graphicsLayer { alpha = if (dim) DIM_ALPHA else 1f }
            .clickable(onClick = onOpen)
            .padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        horizontalArrangement = Arrangement.spacedBy(Spacing.md),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(Spacing.xxs)) {
            Row(horizontalArrangement = Arrangement.spacedBy(Spacing.xs)) {
                AppText(
                    hit.chatTitle,
                    Modifier.weight(1f, fill = false),
                    style = AppTheme.type.bodyStrong,
                    maxLines = 1
                )
                if (hit.archived) RowDetail("· " + stringResource(R.string.agents_chats_archived))
            }
            AppRichText(
                highlighted(hit.author + ": ", hit.snippet, query),
                style = AppTheme.type.caption,
                color = AppTheme.colors.ink2,
                maxLines = 2
            )
        }
        RowDetail(postTime(hit.createdAt))
    }
}

private fun highlighted(author: String, snippet: String, query: String): AnnotatedString = buildAnnotatedString {
    pushStyle(SpanStyle(fontWeight = FontWeight.SemiBold))
    append(author)
    pop()
    append(snippet)
    matchRanges(snippet, query).forEach {
        addStyle(SpanStyle(fontWeight = FontWeight.Bold), author.length + it.first, author.length + it.last + 1)
    }
}

private const val SEARCH_MIN = 2
private const val SEARCH_PAUSE_MS = 300L
private const val DIM_ALPHA = 0.55f
