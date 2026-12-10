package app.notesmcp.android.domain.format

import java.math.BigDecimal
import java.text.NumberFormat
import java.time.DateTimeException
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Currency
import java.util.Locale

/** Record values of the datetime, money and percent kinds as a person reads them (the web formats them the same). */
object RecordValueText {
    private const val DEFAULT_PRECISION = 2
    private const val PERCENT = 100
    private val canonicalInstant = Regex("""\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z""")
    private val formInput = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm")

    /** True for the one form the server stores a datetime in, so a row without its type can still show the time. */
    fun isStoredInstant(text: String): Boolean = canonicalInstant.matches(text)

    /** "Wed 9 Dec 2026, 10:30" on the server's clock; text that is not an instant is returned as it is. */
    fun datetime(iso: String, zone: ZoneId, locale: Locale = Locale.getDefault()): String =
        instant(iso)?.atZone(zone)?.format(DateTimeFormatter.ofPattern("EEE d MMM yyyy, HH:mm", locale)) ?: iso

    /** "2026-12-09 10:30" on the server's clock: what the form shows, and what the server reads back the same. */
    fun datetimeInput(iso: String, zone: ZoneId): String = instant(iso)?.atZone(zone)?.format(formInput) ?: iso

    /** "€12.50" in the currency's usual decimals; an unknown code reads "12.50 XYZ". */
    fun money(amount: String, currency: String, locale: Locale = Locale.getDefault()): String {
        val number = amount.toBigDecimalOrNull()
        val code = runCatching { Currency.getInstance(currency) }.getOrNull()
        if (number == null || code == null) return "$amount $currency"
        val digits = code.defaultFractionDigits.takeIf { it >= 0 } ?: DEFAULT_PRECISION
        val format = NumberFormat.getCurrencyInstance(locale).apply {
            this.currency = code
            minimumFractionDigits = digits
            maximumFractionDigits = digits
        }
        return format.format(number)
    }

    /** 0.25 with one decimal reads "25.0%": exactly [precision] decimals, two when the field does not say. */
    fun percent(value: Double, precision: Int?, locale: Locale = Locale.getDefault()): String =
        String.format(locale, "%.${precision ?: DEFAULT_PRECISION}f%%", value * PERCENT)

    /** The number a person types for a stored fraction: 0.25 is "25". */
    fun percentInput(value: Double): String =
        BigDecimal.valueOf(value).movePointRight(2).stripTrailingZeros().toPlainString()

    /** The stored fraction for what a person typed ("25", "25%", "12,5"), or null when it is not a number. */
    fun percentValue(typed: String): Double? =
        typed.replace(',', '.').removeSuffix("%").trim().toBigDecimalOrNull()?.movePointLeft(2)?.toDouble()

    private fun instant(iso: String): Instant? = try {
        Instant.parse(iso)
    } catch (_: DateTimeException) {
        null
    }
}
