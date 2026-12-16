package app.notesmcp.android.ui.feature.notes

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.NotesPage
import app.notesmcp.android.domain.note.NoteGroup
import app.notesmcp.android.domain.note.NoteGroups
import app.notesmcp.android.ui.common.HeaderIconButton
import app.notesmcp.android.ui.common.LoadMoreRow
import app.notesmcp.android.ui.common.LocalQuickAdd
import app.notesmcp.android.ui.common.LocalSearchFor
import app.notesmcp.android.ui.common.LocalServerZone
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.NoteRow
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.openingFrom
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.time.LocalDate
import java.time.ZoneId
import kotlinx.coroutines.launch

/** Notes grouped by how recently they changed; the funnel opens a filter box, as on Tasks. Tapping opens the reader. */
@Composable
fun NotesRoute(
    viewModel: ResourceViewModel<NotesPage>,
    today: LocalDate,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier,
    onLoadMore: suspend () -> Unit = {}
) {
    var filter by rememberSaveable { mutableStateOf("") }
    var filtering by rememberSaveable { mutableStateOf(false) }
    // Back closes the box and clears it, so a hidden filter never narrows the list.
    BackHandler(enabled = filtering || filter.isNotEmpty()) {
        filter = ""
        filtering = false
    }
    var loading by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val zone = LocalServerZone.current
    ResourceRoute(
        viewModel,
        stringResource(R.string.notes_title),
        modifier,
        headerEnd = {
            HeaderIconButton(
                R.drawable.ic_filter,
                stringResource(R.string.notes_filter_open),
                { filtering = !filtering }
            )
        }
    ) { page ->
        notesContent(
            page.notes,
            today,
            filter,
            { filter = it },
            onOpen,
            zone,
            more = page.left,
            filtering = filtering
        )
        if (page.left > 0) {
            item(key = "load-more", contentType = "load-more") {
                LoadMoreRow(page.left, loading) {
                    scope.launch {
                        loading = true
                        try {
                            onLoadMore()
                        } finally {
                            loading = false
                        }
                    }
                }
            }
        }
    }
}

fun LazyListScope.notesContent(
    notes: List<NoteSummary>,
    today: LocalDate,
    filter: String,
    onFilter: (String) -> Unit,
    onOpen: (String) -> Unit,
    zone: ZoneId? = null,
    /** Notes the server holds that are not loaded yet: the filter then reads only part of them. */
    more: Int = 0,
    /** The funnel is open; a filter in use shows its box either way. */
    filtering: Boolean = false
) {
    if (filtering || filter.isNotEmpty()) item(key = "filter", contentType = "filter") { FilterBox(filter, onFilter) }
    val shown = NoteGroups.filter(notes, filter)
    if (shown.isEmpty()) {
        item(key = "empty", contentType = "empty") {
            if (notes.isEmpty()) {
                EmptyState(
                    stringResource(R.string.notes_empty),
                    actionLabel = stringResource(R.string.empty_add_note),
                    onAction = LocalQuickAdd.current?.let { add -> { add.open(asTask = false) } }
                )
            } else {
                MutedText(stringResource(R.string.notes_no_match))
            }
        }
        searchedOnlyLoaded(notes.size, filter, more)
        return
    }
    val groups = NoteGroups.group(shown, today, zone)
    val ids = groups.flatMap { (_, inGroup) -> inGroup.map { it.id } }
    groups.forEach { (group, inGroup) ->
        item(key = "group-$group", contentType = "section") {
            SectionHeader(stringResource(group.label()), count = inGroup.size.toString())
        }
        items(inGroup.size, key = { "${group.name}:${inGroup[it].id}" }, contentType = { "note" }) { index ->
            val open = openingFrom(ids, onOpen)
            NoteRow(inGroup[index], onClick = { open(inGroup[index].id) })
        }
    }
    searchedOnlyLoaded(notes.size, filter, more)
}

@Composable
private fun FilterBox(filter: String, onFilter: (String) -> Unit) {
    val focus = remember { FocusRequester() }
    // Opened empty means the person tapped the funnel to type, so the cursor goes there.
    LaunchedEffect(Unit) { if (filter.isEmpty()) focus.requestFocus() }
    AppTextField(
        value = filter,
        onValueChange = onFilter,
        modifier = Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        placeholder = stringResource(R.string.notes_filter_placeholder),
        focusRequester = focus
    )
}

/** Below the list, as on the web: a filter read only the [loaded] notes, so offer the search over all of them. */
private fun LazyListScope.searchedOnlyLoaded(loaded: Int, filter: String, more: Int) {
    val text = filter.trim()
    if (text.isEmpty() || more <= 0) return
    item(key = "searched-loaded", contentType = "notice") {
        Column {
            MutedText(stringResource(R.string.notes_searched_loaded, loaded))
            LocalSearchFor.current?.let { searchFor ->
                AppButton(
                    stringResource(R.string.notes_search_all),
                    { searchFor(text) },
                    modifier = Modifier.padding(horizontal = Spacing.lg),
                    style = ButtonStyle.QUIET
                )
            }
        }
    }
}

private fun NoteGroup.label(): Int = when (this) {
    NoteGroup.PINNED -> R.string.notes_group_pinned
    NoteGroup.TODAY -> R.string.notes_group_today
    NoteGroup.THIS_WEEK -> R.string.notes_group_week
    NoteGroup.EARLIER -> R.string.notes_group_earlier
}
