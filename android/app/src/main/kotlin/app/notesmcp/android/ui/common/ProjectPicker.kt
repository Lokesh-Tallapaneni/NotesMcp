package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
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
 * first row for "no project" (or "top level"), picked as null. The list shows at most [MAX_SHOWN] matches.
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
    val shown = remember(nodes, query, recentIds) { ProjectTree.search(nodes, query, recentIds).take(MAX_SHOWN) }
    val focus = LocalFocusManager.current
    // A field under the sheet (the capture title) may still hold the keyboard; typing must never land there unseen.
    LaunchedEffect(visible) { if (visible) focus.clearFocus() }
    BottomSheet(visible = visible, onDismiss = onDismiss) {
        AppText(title, style = AppTheme.type.dialogTitle)
        error?.let { AppText(it, style = AppTheme.type.secondary, color = AppTheme.colors.signal) }
        AppTextField(query, { query = it }, placeholder = stringResource(R.string.project_picker_search))
        Column(Modifier.fillMaxWidth().heightIn(max = Sizes.sheetList).verticalScroll(rememberScrollState())) {
            if (noneLabel != null && query.isBlank()) MenuItem(noneLabel, R.drawable.ic_close, { onPick(null) })
            shown.forEach { node -> MenuItem(node.path, R.drawable.ic_projects, { onPick(node.project.id) }) }
            if (shown.isEmpty()) MutedText(stringResource(R.string.project_picker_none))
        }
    }
}

private const val MAX_SHOWN = 200
