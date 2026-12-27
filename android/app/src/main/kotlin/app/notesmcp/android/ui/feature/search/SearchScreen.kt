package app.notesmcp.android.ui.feature.search

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.ImeAction
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.JumpTarget
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.PaletteEntry
import app.notesmcp.android.domain.model.SearchResults
import app.notesmcp.android.ui.common.ErrorState
import app.notesmcp.android.ui.common.LoadMoreRow
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.LocalQuickAdd
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.NoteRow
import app.notesmcp.android.ui.common.PageHeader
import app.notesmcp.android.ui.common.QuickAddLauncher
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.common.openingFrom
import app.notesmcp.android.ui.designsystem.components.AppIcon
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.components.Spinner
import app.notesmcp.android.ui.designsystem.components.TabItem
import app.notesmcp.android.ui.designsystem.components.TabStrip
import app.notesmcp.android.ui.designsystem.components.TouchTarget
import app.notesmcp.android.ui.designsystem.components.listContentPadding
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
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

/** What the results are narrowed to, as the web's "Search in" tabs; Records shows only when some match. */
enum class SearchScope(val label: Int) {
    ALL(R.string.search_in_everything),
    TASKS(R.string.search_in_tasks),
    NOTES(R.string.search_in_notes),
    RECORDS(R.string.search_in_records)
}

/** Palette kinds that are places to go; tasks and notes are listed once, under Results. */
private val PLACE_KINDS = setOf("project", "tag", "scope")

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
    var scope by rememberSaveable { mutableStateOf(SearchScope.ALL) }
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
                focusRequester = focus,
                trailing = {
                    // A refined search keeps the rows; the turning ring in the box says a newer answer is coming.
                    if ((state as? SearchUiState.Results)?.searching ==
                        true
                    ) {
                        Spinner(Modifier.padding(end = Spacing.sm))
                    }
                    ClearButton(text.isNotEmpty()) {
                        onTextChanged("")
                        focus.requestFocus()
                    }
                }
            )
            when (state) {
                SearchUiState.Idle -> LazyColumn(Modifier.fillMaxSize(), contentPadding = listContentPadding()) {
                    idleRows(recent, onTextChanged, onJump)
                }
                SearchUiState.Loading -> LoadingRows(rows = 3)
                is SearchUiState.Error -> ErrorState(state.error, onRetry)
                is SearchUiState.Results -> Results(
                    state,
                    onJump,
                    onMoreRecords,
                    scope,
                    { scope = it },
                    onTextChanged,
                    createOffer(text, LocalQuickAdd.current)
                )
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

/** Clears the box; its slot stays when empty so the box keeps its height as typing starts. */
@Composable
private fun ClearButton(shown: Boolean, onClear: () -> Unit) {
    if (!shown) {
        Spacer(Modifier.size(Sizes.touchTarget))
        return
    }
    TouchTarget(onClear, description = stringResource(R.string.search_clear)) {
        AppIcon(R.drawable.ic_close, tint = AppTheme.colors.ink3, size = Spacing.lg)
    }
}

@Composable
private fun Results(
    state: SearchUiState.Results,
    onJump: (JumpTarget) -> Unit,
    onMoreRecords: () -> Unit,
    scope: SearchScope,
    onScope: (SearchScope) -> Unit,
    onSuggest: (String) -> Unit,
    create: CreateOffer?
) {
    // The rows dim in place while a newer query is asked for; they are not tapped by mistake as stale ones.
    val dim by animateFloatAsState(if (state.searching) SEARCHING_ALPHA else 1f, Motion.feedback(), label = "searching")
    val dimmed = Modifier.fillMaxSize().graphicsLayer { alpha = dim }
    LazyColumn(dimmed, contentPadding = listContentPadding()) {
        searchRows(state, onJump, onMoreRecords, scope, onScope, onSuggest, create)
    }
}

/** What a search that found nothing offers to create: the typed words as a task, through quick add. */
internal class CreateOffer(val text: String, val onCreate: () -> Unit)

/**
 * Offered unless the words are a search: a filter (tag:x, source:github) or a leading #, @ or >. A #tag or a time
 * later in the words is quick-add syntax. The web's quickAdd.offers uses the same rule.
 */
internal fun createOffer(text: String, add: QuickAddLauncher?): CreateOffer? {
    val typed = text.trim()
    if (add == null || typed.isEmpty() || SEARCH_SYNTAX.containsMatchIn(typed)) return null
    return CreateOffer(typed) { add.open(asTask = true, projectId = null, text = typed) }
}

private val SEARCH_SYNTAX = Regex(
    """^[#@>]|\b(source|project|is|assignee|type|state|due|tag|done|assigned|mention):\S""",
    RegexOption.IGNORE_CASE
)
private const val OFFER_CHARS = 40

internal fun LazyListScope.searchRows(
    state: SearchUiState.Results,
    onJump: (JumpTarget) -> Unit,
    onMoreRecords: () -> Unit = {},
    scope: SearchScope = SearchScope.ALL,
    onScope: (SearchScope) -> Unit = {},
    onSuggest: (String) -> Unit = {},
    create: CreateOffer? = null
) {
    val results = state.results
    val shownScope = scopeFor(scope, results)
    val jump = places(results, shownScope)
    if (results.fromSavedData) {
        item(key = "saved") { MutedText(stringResource(R.string.search_from_saved)) }
    }
    if (results.items.isNotEmpty() || results.records.isNotEmpty()) {
        item(key = "scopes", contentType = "scopes") { ScopeTabs(results, shownScope, onScope) }
    }
    if (jump.isNotEmpty()) {
        item(key = "jump-title") { SectionHeader(stringResource(R.string.search_jump)) }
        items(jump.size, key = { "jump:$it" }, contentType = { "jump" }) { index ->
            val (entry, target) = jump[index]
            JumpRow(entry.rowContent(results.items)) { onJump(target) }
        }
    }
    if (shownScope == SearchScope.ALL || shownScope == SearchScope.RECORDS) recordRows(state, onJump, onMoreRecords)
    if (showsItems(shownScope, results)) {
        itemRows(results, results.items.filter { it.matches(shownScope) }, onJump, onSuggest, create)
    }
}

/** Records is offered only while some match; picked before they went, it reads as Everything. */
private fun scopeFor(scope: SearchScope, results: SearchResults): SearchScope =
    if (scope == SearchScope.RECORDS && results.records.isEmpty()) SearchScope.ALL else scope

/** Jump to under Everything: places only, since every task and note is listed once under Results. */
private fun places(results: SearchResults, scope: SearchScope): List<Pair<PaletteEntry, JumpTarget>> {
    if (scope != SearchScope.ALL) return emptyList()
    return results.jump
        .filter { it.kind in PLACE_KINDS }
        .mapNotNull { entry -> JumpTarget.from(entry)?.let { entry to it } }
}

/** A search that found only records shows no empty Results section, nor does the Records tab. */
private fun showsItems(scope: SearchScope, results: SearchResults): Boolean =
    scope != SearchScope.RECORDS && !(results.items.isEmpty() && results.records.isNotEmpty())

private fun NoteSummary.matches(scope: SearchScope): Boolean = when (scope) {
    SearchScope.TASKS -> isTask
    SearchScope.NOTES -> !isTask
    else -> true
}

private fun LazyListScope.itemRows(
    results: SearchResults,
    shown: List<NoteSummary>,
    onJump: (JumpTarget) -> Unit,
    onSuggest: (String) -> Unit,
    create: CreateOffer?
) {
    // Nothing found is one empty state, never a "Results 0" heading above it.
    if (shown.isNotEmpty()) {
        item(key = "results-title") {
            SectionHeader(stringResource(R.string.search_results), count = shown.size.toString())
        }
    } else {
        item(key = "none") {
            EmptyState(
                stringResource(R.string.search_none),
                actionLabel = create?.let { stringResource(R.string.search_create_task, shortened(it.text)) },
                onAction = create?.onCreate
            )
        }
    }
    didYouMeanRow(results, onSuggest)
    if (results.items.isEmpty() && results.hiddenMatches > 0) {
        item(key = "hidden") { MutedText(hiddenMatchesLine(results.hiddenMatches)) }
    }
    val ids = shown.map { it.id }
    items(shown.size, key = { "result:${shown[it].id}" }, contentType = { "result" }) { index ->
        val open = openingFrom(ids) { onJump(JumpTarget.Item(it)) }
        NoteRow(shown[index], onClick = { open(shown[index].id) })
    }
}

/** "Everything 12, Tasks 8, Notes 4, Records 3": the web's "Search in" tabs, with the same counts. */
@Composable
private fun ScopeTabs(results: SearchResults, scope: SearchScope, onScope: (SearchScope) -> Unit) {
    val tasks = results.items.count { it.isTask }
    val counts = listOfNotNull(
        SearchScope.ALL to results.items.size + results.recordsTotal,
        SearchScope.TASKS to tasks,
        SearchScope.NOTES to results.items.size - tasks,
        (SearchScope.RECORDS to results.recordsTotal).takeIf { results.records.isNotEmpty() }
    )
    TabStrip(
        tabs = counts.map { (key, count) -> TabItem(key.name, stringResource(key.label), count) },
        selectedKey = scope.name,
        onSelect = { onScope(SearchScope.valueOf(it)) },
        modifier = Modifier.padding(horizontal = Spacing.lg)
    )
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
        item(key = "records-more") { LoadMoreRow(total - records.size, state.loadingMore, onLoad = onMore) }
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

/** An empty search offers the server's close spelling; a tap searches it, like a recent search. */
private fun LazyListScope.didYouMeanRow(results: SearchResults, onSuggest: (String) -> Unit) {
    val suggestion = results.didYouMean ?: return
    if (results.items.isNotEmpty()) return
    item(key = "did-you-mean") {
        ListRow(
            RowContent(
                didYouMeanLine(suggestion, results.didYouMeanCount),
                ItemStatus.NOTE,
                iconRes = R.drawable.ic_search
            ),
            { onSuggest(suggestion) },
            Modifier.padding(horizontal = Spacing.md)
        )
    }
}

/** "Did you mean osprey? 2 results.", as the web words it. */
@Composable
private fun didYouMeanLine(suggestion: String, count: Int): String =
    pluralStringResource(R.plurals.search_did_you_mean, count, suggestion, count)

/** The server counts hidden matches up to [HIDDEN_MATCHES_CAP]; at the cap the count reads "100+". */
@Composable
private fun hiddenMatchesLine(count: Int): String =
    pluralStringResource(
        R.plurals.search_hidden_matches,
        count,
        if (count >= HIDDEN_MATCHES_CAP) "$count+" else count.toString()
    )

private const val HIDDEN_MATCHES_CAP = 100
private const val SEARCHING_ALPHA = 0.55f

private fun shortened(text: String): String = if (text.length <= OFFER_CHARS) text else text.take(OFFER_CHARS) + "…"
