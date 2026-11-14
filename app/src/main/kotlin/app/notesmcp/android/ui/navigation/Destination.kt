package app.notesmcp.android.ui.navigation

import androidx.annotation.DrawableRes
import androidx.annotation.StringRes
import app.notesmcp.android.R

/** The top-level screens reachable from the bar, rail or sidebar. */
enum class Destination(@StringRes val label: Int, @DrawableRes val icon: Int) {
    TODAY(R.string.nav_today, R.drawable.ic_today),
    TASKS(R.string.nav_tasks, R.drawable.ic_tasks),
    SETTINGS(R.string.nav_settings, R.drawable.ic_settings);

    companion object {
        fun fromKey(key: String): Destination = entries.firstOrNull { it.name == key } ?: TODAY
    }
}
