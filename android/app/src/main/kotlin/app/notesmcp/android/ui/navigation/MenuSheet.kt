package app.notesmcp.android.ui.navigation

import androidx.annotation.StringRes
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import app.notesmcp.android.domain.project.ProjectTree
import app.notesmcp.android.ui.designsystem.components.AppIcon
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.CountText
import app.notesmcp.android.ui.designsystem.components.FoldedText
import app.notesmcp.android.ui.designsystem.components.NavEntry
import app.notesmcp.android.ui.designsystem.components.TouchTarget
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.MENU_SHEET_SHARE
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** One group of the Menu sheet as drawn: an optional heading and its entries. */
data class MenuSection(@StringRes val title: Int?, val entries: List<NavEntry>)

/**
 * The phone's Menu: every destination that is not on the bottom bar, grouped like the web sidebar (Workspace,
 * System). The list scrolls, with a fade at the bottom while more is below; [pinned] (Settings) stays under it.
 */
@Composable
fun ColumnScope.MenuSheetContent(
    groups: List<MenuSection>,
    pinned: NavEntry,
    selectedKey: String,
    onSelect: (String) -> Unit,
    header: @Composable () -> Unit = {}
) {
    header()
    val scroll = rememberScrollState()
    // A share of the window, so a phone on its side or a large font still shows the sheet's end.
    val window = LocalConfiguration.current.screenHeightDp.dp
    Box(Modifier.fillMaxWidth()) {
        Column(
            Modifier.fillMaxWidth().heightIn(
                max = minOf(Sizes.menuSheetMax, window * MENU_SHEET_SHARE)
            ).verticalScroll(scroll),
            verticalArrangement = Arrangement.spacedBy(Spacing.xs)
        ) {
            groups.forEach { group ->
                group.title?.let { MenuHeading(stringResource(it)) }
                group.entries.forEach { MenuRow(it, it.key == selectedKey, onSelect) }
            }
        }
        if (scroll.canScrollForward) ScrollCue(Modifier.align(Alignment.BottomCenter))
    }
    MenuRow(pinned, pinned.key == selectedKey, onSelect)
}

@Composable
private fun MenuHeading(text: String) {
    AppText(
        text,
        modifier = Modifier.padding(start = Spacing.md, top = Spacing.sm).semantics { heading() },
        style = AppTheme.type.secondary,
        color = AppTheme.colors.ink3
    )
}

/** A fade over the last rows that says the list goes on. */
@Composable
private fun ScrollCue(modifier: Modifier) {
    val bg = AppTheme.colors.surface
    Box(
        modifier
            .fillMaxWidth()
            .height(Sizes.touchTarget)
            .background(Brush.verticalGradient(listOf(bg.copy(alpha = 0f), bg)))
    )
}

@Composable
private fun MenuRow(entry: NavEntry, selected: Boolean, onSelect: (String) -> Unit) {
    val colors = AppTheme.colors
    // A project sits under Projects, indented and quieter, as on the web sidebar.
    val nested = MenuProjects.projectIdOf(entry.key) != null
    TouchTarget(
        onClick = { onSelect(entry.key) },
        role = Role.Button,
        modifier = Modifier.fillMaxWidth().semantics { this.selected = selected }
    ) {
        Row(
            Modifier
                .fillMaxWidth()
                .heightIn(min = Sizes.control)
                .clip(Radii.control)
                // Transparent when not chosen, so TouchTarget's pressed tint behind the row shows through.
                .background(if (selected) colors.selected else Color.Transparent)
                .padding(start = if (nested) Spacing.md + Spacing.xl else Spacing.md, end = Spacing.md),
            horizontalArrangement = Arrangement.spacedBy(Spacing.md),
            verticalAlignment = Alignment.CenterVertically
        ) {
            AppIcon(entry.iconRes, tint = if (nested) colors.ink3 else colors.ink2)
            if (nested) {
                // A project's full path: a long one folds its middle so its own name stays on the line.
                FoldedText(entry.label, ProjectTree.SEPARATOR, Modifier.weight(1f))
            } else {
                AppText(entry.label, modifier = Modifier.weight(1f), maxLines = 1)
            }
            if (entry.count > 0) CountText(entry)
        }
    }
}
