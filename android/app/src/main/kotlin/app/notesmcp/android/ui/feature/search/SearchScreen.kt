package app.notesmcp.android.ui.feature.search

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.ImeAction
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.JumpTarget
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.PaletteEntry
import app.notesmcp.android.ui.common.ErrorState
import app.notesmcp.android.ui.common.LoadMoreRow
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.NoteRow
import app.notesmcp.android.ui.common.PageHeader
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.common.openingFrom
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.components.listContentPadding
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.designsystem.tokens.revealFromEnd

@Composable
fun SearchRoute(viewModel: SearchViewModel, onJump: (JumpTarget) -> Unit, modifier: Modifier = Modifier) {
    val text by viewModel.text.collectAsStateWithLifecycle()
    val state by viewModel.state.collectAsStateWithLifecycle()
    val recent by viewModel.recent.collectAsStateWithLifecycle()
    // Back from an item that may have changed: the results are the server's, so ask again.
    LifecycleResumeEffect(viewModel) {
        viewModel.refreshShown()
        onPauseOrDispose { }
    }
    SearchScreen(
        text,
        state,
        viewModel::onTextChanged,
        onJump = {
            viewModel.rememberSearch()
            onJump(it)
        },
        modifier = modifier,
        onRetry = viewModel::retry,
        recent = recent,
        onSearch = viewModel::rememberSearch,
        onMoreRecords = viewModel::showMoreRecords
    )
}

/** Short ways into the screens people look for most, shown while nothing is typed. */
private val QUICK_JUMPS = listOf(
    Triple(R.string.nav_upcoming, R.drawable.ic_upcoming, "/upcoming"),
    Triple(R.string.nav_projects, R.drawable.ic_projects, "/projects"),
    Triple(R.string.nav_map, R.drawable.ic_map, "/map"),
    Triple(R.string.nav_tags, R.drawable.ic_tags, "/tags"),
    Triple(R.string.nav_insights, R.drawable.ic_insights, "/insights")
)

@Composable
fun SearchScreen(
    text: String,
    state: SearchUiState,
    onTextChanged: (String) -> Unit,
    onJump: (JumpTarget) -> Unit,
    modifier: Modifier = Modifier,
    onRetry: () -> Unit = {},
    recent: List<String> = emptyList(),
    onSearch: () -> Unit = {},
    onMoreRecords: () -> Unit = {}
) {
    val focus = remember { FocusRequester() }
    // Search opens ready to type, as on the web.
    LaunchedEffect(Unit) { focus.requestFocus() }
    Box(modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(Modifier.widthIn(max = Sizes.contentMaxWidth).fillMaxSize()) {
            PageHeader(stringResource(R.string.search_title))
            AppTextField(
                value = text,
                onValueChange = onTextChanged,
                modifier = Modifier.revealFromEnd().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                placeholder = stringResource(R.string.search_placeholder),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { onSearch() }),
                focusRequester = focus
            )
            when (state) {
                SearchUiState.Idle -> LazyColumn(Modifier.fillMaxSize(), contentPadding = listContentPadding()) {
                    idleRows(recent, onTextChanged, onJump)
                }
                SearchUiState.Loading -> LoadingRows(rows = 3)
                is SearchUiState.Error -> ErrorState(state.error, onRetry)
                is SearchUiState.Results -> Results(state, onJump, onMoreRecords)
            }
        }
    }
}

/** Nothing typed: recent searches (tap to search again), then a short Jump to list. */
internal fun LazyListScope.idleRows(recent: List<String>, onPick: (String) -> Unit, onJump: (JumpTarget) -> Unit) {
    if (recent.isNotEmpty()) {
        item(key = "recent-title") { SectionHeader(stringResource(R.string.search_recent)) }
        items(recent.size, key = { "recent:${recent[it]}" }, contentType = { "recent" }) { index ->
            ListRow(
                RowContent(recent[index], ItemStatus.NOTE, iconRes = R.drawable.ic_search),
                { onPick(recent[index]) },
                Modifier.padding(horizontal = Spacing.md)
            )
        }
    }
    item(key = "quick-title") { SectionHeader(stringResource(R.string.search_jump)) }
    items(QUICK_JUMPS.size, key = { "quick:${QUICK_JUMPS[it].third}" }, contentType = { "quick" }) { index ->
        val (label, icon, path) = QUICK_JUMPS[index]
        ListRow(
            RowContent(stringResource(label), ItemStatus.NOTE, iconRes = icon),
            { onJump(JumpTarget.Screen(path)) },
            Modifier.padding(horizontal = Spacing.md)
        )
    }
}

@Composable
private fun Results(state: SearchUiState.Results, onJump: (JumpTarget) -> Unit, onMoreRecords: () -> Unit) {
    LazyColumn(Modifier.fillMaxSize(), contentPadding = listContentPadding()) {
        searchRows(state, onJump, onMoreRecords)
    }
}

internal fun LazyListScope.searchRows(
    state: SearchUiState.Results,
    onJump: (JumpTarget) -> Unit,
    onMoreRecords: () -> Unit = {}
) {
    val results = state.results
    val jump = results.jump.mapNotNull { entry -> JumpTarget.from(entry)?.let { entry to it } }
    if (results.fromSavedData) {
        item(key = "saved") { MutedText(stringResource(R.string.search_from_saved)) }
    }
    if (jump.isNotEmpty()) {
        item(key = "jump-title") { SectionHeader(stringResource(R.string.search_jump)) }
        items(jump.size, key = { "jump:$it" }, contentType = { "jump" }) { index ->
            val (entry, target) = jump[index]
            JumpRow(entry.rowContent(results.items)) { onJump(target) }
        }
    }
    recordRows(state, onJump, onMoreRecords)
    // A search that found only records shows no empty Results section.
    if (results.items.isEmpty() && results.records.isNotEmpty()) return
    item(key = "results-title") {
        SectionHeader(stringResource(R.string.search_results), count = results.items.size.toString())
    }
    if (results.items.isEmpty()) item(key = "none") { MutedText(stringResource(R.string.search_none)) }
    if (results.items.isEmpty() && results.hiddenMatches > 0) {
        item(key = "hidden") { MutedText(hiddenMatchesLine(results.hiddenMatches)) }
    }
    val ids = results.items.map { it.id }
    items(results.items.size, key = { "result:${results.items[it].id}" }, contentType = { "result" }) { index ->
        val open = openingFrom(ids) { onJump(JumpTarget.Item(it)) }
        NoteRow(results.items[index], onClick = { open(results.items[index].id) })
    }
}

private fun LazyListScope.recordRows(
    state: SearchUiState.Results,
    onJump: (JumpTarget) -> Unit,
    onMore: () -> Unit
) {
    val records = state.results.records
    val total = state.results.recordsTotal
    if (records.isEmpty()) return
    item(key = "records-title") {
        SectionHeader(stringResource(R.string.search_records), count = total.toString())
    }
    items(records.size, key = { "record:${records[it].id}" }, contentType = { "record" }) { index ->
        val hit = records[index]
        ListRow(
            RowContent(
                hit.title,
                ItemStatus.NOTE,
                listOf(hit.typeName, hit.projectName),
                iconRes = R.drawable.ic_records
            ),
            { onJump(JumpTarget.Record(hit.id)) },
            Modifier.padding(horizontal = Spacing.md)
        )
    }
    if (total > records.size) {
        item(key = "records-shown") {
            MutedText(
                stringResource(R.string.search_records_shown, records.size, total),
                Modifier.padding(horizontal = Spacing.md)
            )
        }
    }
    // As on the web's "Show more records": the next page comes in below, the rows above stay put.
    if (state.results.recordsCursor != null) {
        state.moreError?.let { error ->
            item(key = "records-more-error") {
                AppText(error.message(), Modifier.padding(horizontal = Spacing.lg), color = AppTheme.colors.signal)
            }
        }
        item(key = "records-more") { LoadMoreRow(total - records.size, state.loadingMore, onMore) }
    }
}

@Composable
private fun JumpRow(content: RowContent, onClick: () -> Unit) {
    ListRow(content, onClick, Modifier.padding(horizontal = Spacing.md))
}

/**
 * A Jump entry as a row: a task with its status (done when the results say so, else open, as the web palette shows
 * it), a note as a note, and anything else (project, tag, person) with its own icon instead of an item status.
 */
internal fun PaletteEntry.rowContent(results: List<NoteSummary>): RowContent {
    // An item's sub is its source: a tag the row shows only with two or more sources, like every other row.
    val source = sub.takeIf { it.isNotBlank() }
    return when (kind) {
        "item" -> {
            val done = results.firstOrNull { it.id == id }?.done == true
            RowContent(label, if (done) ItemStatus.DONE else ItemStatus.OPEN, source = source, done = done)
        }
        "note" -> RowContent(label, ItemStatus.NOTE, source = source)
        else -> RowContent(label, ItemStatus.NOTE, listOfNotNull(source), iconRes = kindIcon(kind))
    }
}

private fun kindIcon(kind: String): Int = when (kind) {
    "project" -> R.drawable.ic_projects
    "tag" -> R.drawable.ic_tags
    else -> R.drawable.ic_search
}

/** The server counts hidden matches up to [HIDDEN_MATCHES_CAP]; at the cap the count reads "100+". */
@Composable
private fun hiddenMatchesLine(count: Int): String =
    pluralStringResource(
        R.plurals.search_hidden_matches,
        count,
        if (count >= HIDDEN_MATCHES_CAP) "$count+" else count.toString()
    )

private const val HIDDEN_MATCHES_CAP = 100
