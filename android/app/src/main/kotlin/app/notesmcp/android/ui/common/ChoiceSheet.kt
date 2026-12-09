package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.MenuItem
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** The heading of a bottom sheet of choices. */
@Composable
fun SheetTitle(text: String) {
    AppText(text, style = AppTheme.type.dialogTitle, modifier = Modifier.padding(bottom = Spacing.sm))
}

/** One option in a choice sheet: a left-aligned row like a menu's, the current value checked. */
@Composable
fun ChoiceButton(label: String, selected: Boolean = false, onClick: () -> Unit) {
    MenuItem(label, null, onClick, selected = selected)
}
