package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.project.ProjectNode
import app.notesmcp.android.domain.project.ProjectTree
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.MenuItem
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes

/**
 * Choose a project by its full path, with a search box and recently picked projects first. [noneLabel] adds a
 * first row for "no project" (or "top level"), picked as null. Rows are composed as they scroll into view, so a
 * workspace with hundreds of projects opens and filters without composing them all.
 */
@Composable
fun ProjectPicker(
    visible: Boolean,
    title: String,
    nodes: List<ProjectNode>,
    recentIds: List<String>,
    onPick: (String?) -> Unit,
    onDismiss: () -> Unit,
    noneLabel: String? = null,
    /** Why the last pick was refused (a same-named project is already there); shown under the title. */
    error: String? = null
) {
    var query by rememberSaveable(visible) { mutableStateOf("") }
    val shown = remember(nodes, query, recentIds) { ProjectTree.search(nodes, query, recentIds) }
    val focus = LocalFocusManager.current
    // A field under the sheet (the capture title) may still hold the keyboard; typing must never land there unseen.
    LaunchedEffect(visible) { if (visible) focus.clearFocus() }
    BottomSheet(visible = visible, onDismiss = onDismiss) {
        AppText(title, style = AppTheme.type.dialogTitle)
        error?.let { AppText(it, style = AppTheme.type.secondary, color = AppTheme.colors.signal) }
        AppTextField(query, { query = it }, placeholder = stringResource(R.string.project_picker_search))
        // Bounded by sheetList, so it can be lazy inside the sheet's own scrolling column.
        LazyColumn(Modifier.fillMaxWidth().heightIn(max = Sizes.sheetList).testTag(PROJECT_PICKER_LIST)) {
            if (noneLabel != null && query.isBlank()) {
                item(key = "none") { MenuItem(noneLabel, R.drawable.ic_close, { onPick(null) }) }
            }
            items(shown, key = { it.project.id }) { node ->
                MenuItem(node.path, R.drawable.ic_projects, { onPick(node.project.id) })
            }
            if (shown.isEmpty()) item(key = "empty") { MutedText(stringResource(R.string.project_picker_none)) }
        }
    }
}

/** The picker's list, for tests that scroll it. */
const val PROJECT_PICKER_LIST = "project-picker-list"
