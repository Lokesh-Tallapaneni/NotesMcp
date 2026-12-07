package app.notesmcp.android.ui.feature.item

import androidx.annotation.StringRes
import app.notesmcp.android.R

/** The repeat choices on the item sheet; [rule] is a phrase the server reads (it reads others too), null stops it. */
enum class RepeatChoice(val rule: String?, @StringRes val label: Int) {
    DAILY("daily", R.string.repeat_daily),
    WEEKDAYS("every weekday", R.string.repeat_weekdays),
    WEEKLY("weekly", R.string.repeat_weekly),
    MONTHLY("monthly", R.string.repeat_monthly),
    NONE(null, R.string.repeat_none)
}
