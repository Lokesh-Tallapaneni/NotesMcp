package app.notesmcp.android.ui.common

import androidx.compose.runtime.staticCompositionLocalOf

/** Opens the quick-add sheet, or null when the key cannot write: empty states offer "Add" only when it works. */
val LocalQuickAdd = staticCompositionLocalOf<(() -> Unit)?> { null }
