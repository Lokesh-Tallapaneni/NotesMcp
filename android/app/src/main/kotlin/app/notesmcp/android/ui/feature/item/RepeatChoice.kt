package app.notesmcp.android.ui.feature.item

import androidx.annotation.StringRes
import app.notesmcp.android.R

/** The repeat choices on the item sheet, the web's (`NM.REPEATS`); [rule] is the server's stored key, null stops it. */
enum class RepeatChoice(val rule: String?, @StringRes val label: Int) {
    DAILY("days:1", R.string.repeat_daily),
    WEEKDAYS("weekdays:1", R.string.repeat_weekdays),
    WEEKLY("weeks:1", R.string.repeat_weekly),
    EVERY_OTHER_WEEK("weeks:2", R.string.repeat_every_other_week),
    MONTHLY("months:1", R.string.repeat_monthly),
    YEARLY("years:1", R.string.repeat_yearly),
    NONE(null, R.string.repeat_none)
}
