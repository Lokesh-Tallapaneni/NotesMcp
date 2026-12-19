package app.notesmcp.android.ui.feature.item

import app.notesmcp.android.domain.model.ItemDetail
import java.time.LocalDate
import java.time.format.DateTimeParseException

/** Which Plan sheet choice matches what is set: a plan for another day matches none of them. */
enum class PlanChoice {
    TODAY,
    EVENING,
    TOMORROW;

    companion object {
        fun of(detail: ItemDetail, today: LocalDate): PlanChoice? {
            val day = detail.planDay?.let {
                try {
                    LocalDate.parse(it)
                } catch (_: DateTimeParseException) {
                    null
                }
            } ?: return null
            return when {
                day == today && detail.planEvening -> EVENING
                day == today -> TODAY
                day == today.plusDays(1) && !detail.planEvening -> TOMORROW
                else -> null
            }
        }
    }
}
