package app.notesmcp.android.ui.navigation

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import app.notesmcp.android.ui.designsystem.components.AppIcon
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.NavEntry
import app.notesmcp.android.ui.designsystem.components.TouchTarget
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

private val SHEET_MAX_HEIGHT = 480.dp

/** The phone's Menu: every destination that is not on the bottom bar, in one scrollable list. */
@Composable
fun ColumnScope.MenuSheetContent(entries: List<NavEntry>, selectedKey: String, onSelect: (String) -> Unit) {
    val colors = AppTheme.colors
    Column(
        Modifier.fillMaxWidth().heightIn(max = SHEET_MAX_HEIGHT).verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(Spacing.xs)
    ) {
        entries.forEach { entry ->
            val selected = entry.key == selectedKey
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
                        .background(if (selected) colors.selected else colors.surface)
                        .padding(horizontal = Spacing.md),
                    horizontalArrangement = Arrangement.spacedBy(Spacing.md),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    AppIcon(entry.iconRes, tint = colors.ink2)
                    AppText(entry.label, modifier = Modifier.weight(1f))
                    if (entry.count >
                        0
                    ) {
                        AppText(entry.count.toString(), style = AppTheme.type.number, color = colors.ink3)
                    }
                }
            }
        }
    }
}
