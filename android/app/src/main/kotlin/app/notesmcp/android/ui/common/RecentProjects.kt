package app.notesmcp.android.ui.common

import androidx.compose.runtime.staticCompositionLocalOf

/** Projects picked lately (newest first), so every project picker can offer them first; kept on this phone. */
class RecentProjects(val ids: List<String>, val picked: (String) -> Unit)

val LocalRecentProjects = staticCompositionLocalOf { RecentProjects(emptyList()) {} }
