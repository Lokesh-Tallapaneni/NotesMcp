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

/**
 * What a list's search needs: the server's search of the text [within] a tab or a page ("agents", "groups",
 * "agent:<id>", "group:<id>"), and opening a chat at one post.
 */
class ChatSearchInput(
    val search: suspend (String, String?) -> AppResult<List<ChatSearchHit>>,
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

    /** Where the shown [hits] and [error] were searched; another scope's are never left to tap. */
    private var searchedWithin: String? = null

    val text: String get() = query.trim()
    val active: Boolean get() = text.length >= SEARCH_MIN

    /** One search of the current text [within] a tab or page, after a short pause in typing. */
    suspend fun run(within: String?, search: suspend (String, String?) -> AppResult<List<ChatSearchHit>>) {
        if (!active) {
            hits = null
            error = null
            busy = false
            return
        }
        if (within != searchedWithin) {
            hits = null
            error = null
            searchedWithin = within
        }
        busy = true
        delay(SEARCH_PAUSE_MS)
        when (val result = search(text, within)) {
            is AppResult.Success -> {
                hits = result.value
                error = null
            }
            is AppResult.Failure -> error = result.error
        }
        busy = false
    }
}

/** Searches after a short pause in typing, and again when [within] changes; a shorter text shows the list again. */
@Composable
internal fun rememberChatSearch(input: ChatSearchInput, within: String?): ChatSearchState {
    val text = rememberSaveable { mutableStateOf("") }
    val state = remember { ChatSearchState(text) }
    LaunchedEffect(state.text, state.attempt, within) { state.run(within, input.search) }
    return state
}

/** The search box; [placeholder] says what it looks in ("Search agents", "Search Planner's conversations"). */
@Composable
internal fun ChatSearchField(search: ChatSearchState, placeholder: String, modifier: Modifier = Modifier) {
    AppTextField(
        value = search.query,
        onValueChange = { search.query = it },
        modifier = modifier,
        placeholder = placeholder,
        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search)
    )
}

/**
 * What matches, in place of the list: the agents, groups or conversations whose names match ([names] draws
 * them and answers how many), then the messages found. The old rows dim while the server answers.
 */
internal fun LazyListScope.chatSearchResults(
    search: ChatSearchState,
    names: LazyListScope.() -> Int,
    onOpen: (ChatSearchHit) -> Unit
) {
    val named = names()
    val error = search.error
    val hits = search.hits
    when {
        error != null -> item(key = "search-error") { ErrorState(error, { search.attempt++ }) }
        hits == null -> Unit
        hits.isEmpty() && !search.busy -> if (named == 0) {
            item(key = "search-none") { EmptyState(stringResource(R.string.agents_chat_search_none, search.text)) }
        }
        else -> {
            item(key = "search-messages") { MatchLabel(stringResource(R.string.agents_search_messages), hits.size) }
            items(hits.size, key = { "hit:${hits[it].postId}" }, contentType = { "hit" }) { index ->
                HitRow(hits[index], search.text, search.busy) { onOpen(hits[index]) }
            }
        }
    }
}

/** "Agents · 2", "Messages · 5": what kind of match follows and how many. */
@Composable
internal fun MatchLabel(kind: String, count: Int) {
    AppText(
        stringResource(R.string.agents_search_matches, kind, count),
        Modifier.padding(start = Spacing.lg, end = Spacing.lg, top = Spacing.md, bottom = Spacing.xs),
        style = AppTheme.type.captionLabel,
        color = AppTheme.colors.ink2
    )
}

/** Whether [query] is in any of [texts], as the web's name match (any case). */
internal fun nameMatches(query: String, vararg texts: String?): Boolean =
    texts.any { it != null && it.contains(query, ignoreCase = true) }

/** Chat, when, and "Author: …the post…" with each match tinted, as the web's results. */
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
                highlighted(
                    hit.author + ": ",
                    hit.snippet,
                    query,
                    SpanStyle(background = AppTheme.colors.accentSoft, color = AppTheme.colors.ink)
                ),
                style = AppTheme.type.caption,
                color = AppTheme.colors.ink2,
                maxLines = 2
            )
        }
        RowDetail(postTime(hit.createdAt))
    }
}

/** The author in the line's medium weight, then the snippet with each match drawn in [match] (a tint, not bold). */
internal fun highlighted(author: String, snippet: String, query: String, match: SpanStyle): AnnotatedString =
    buildAnnotatedString {
        pushStyle(SpanStyle(fontWeight = FontWeight.Medium))
        append(author)
        pop()
        append(snippet)
        matchRanges(snippet, query).forEach {
            addStyle(match, author.length + it.first, author.length + it.last + 1)
        }
    }

private const val SEARCH_MIN = 2
private const val SEARCH_PAUSE_MS = 300L
private const val DIM_ALPHA = 0.55f
