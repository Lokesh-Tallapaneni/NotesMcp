package app.notesmcp.android.ui.feature.search

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.ImeAction
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.JumpTarget
import app.notesmcp.android.domain.model.PaletteEntry
import app.notesmcp.android.ui.common.ErrorState
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.NoteRow
import app.notesmcp.android.ui.common.PageHeader
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

@Composable
fun SearchRoute(viewModel: SearchViewModel, onJump: (JumpTarget) -> Unit, modifier: Modifier = Modifier) {
    val text by viewModel.text.collectAsStateWithLifecycle()
    val state by viewModel.state.collectAsStateWithLifecycle()
    SearchScreen(text, state, viewModel::onTextChanged, onJump, modifier, viewModel::retry)
}

@Composable
fun SearchScreen(
    text: String,
    state: SearchUiState,
    onTextChanged: (String) -> Unit,
    onJump: (JumpTarget) -> Unit,
    modifier: Modifier = Modifier,
    onRetry: () -> Unit = {}
) {
    Box(modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(Modifier.widthIn(max = Sizes.contentMaxWidth).fillMaxSize()) {
            PageHeader(stringResource(R.string.search_title))
            AppTextField(
                value = text,
                onValueChange = onTextChanged,
                modifier = Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                placeholder = stringResource(R.string.search_placeholder),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search)
            )
            when (state) {
                SearchUiState.Idle -> MutedText(stringResource(R.string.search_hint))
                SearchUiState.Loading -> LoadingRows(rows = 3)
                is SearchUiState.Error -> ErrorState(state.error, onRetry)
                is SearchUiState.Results -> Results(state, onJump)
            }
        }
    }
}

@Composable
private fun Results(state: SearchUiState.Results, onJump: (JumpTarget) -> Unit) {
    LazyColumn(Modifier.fillMaxSize()) { searchRows(state, onJump) }
}

internal fun LazyListScope.searchRows(state: SearchUiState.Results, onJump: (JumpTarget) -> Unit) {
    val results = state.results
    val jump = results.jump.mapNotNull { entry -> JumpTarget.from(entry)?.let { entry to it } }
    if (results.fromSavedData) {
        item(key = "saved") { MutedText(stringResource(R.string.search_from_saved)) }
    }
    if (jump.isNotEmpty()) {
        item(key = "jump-title") { SectionHeader(stringResource(R.string.search_jump)) }
        items(jump.size, key = { "jump:$it" }, contentType = { "jump" }) { index ->
            val (entry, target) = jump[index]
            JumpRow(entry) { onJump(target) }
        }
    }
    item(key = "results-title") {
        SectionHeader(stringResource(R.string.search_results), count = results.items.size.toString())
    }
    if (results.items.isEmpty()) item(key = "none") { MutedText(stringResource(R.string.search_none)) }
    items(results.items.size, key = { "result:${results.items[it].id}" }, contentType = { "result" }) { index ->
        NoteRow(results.items[index], onClick = { onJump(JumpTarget.Item(results.items[index].id)) })
    }
}

@Composable
private fun JumpRow(entry: PaletteEntry, onClick: () -> Unit) {
    ListRow(
        RowContent(entry.label, ItemStatus.NOTE, listOfNotNull(entry.sub.takeIf { it.isNotBlank() })),
        onClick,
        Modifier.padding(horizontal = Spacing.md)
    )
}
