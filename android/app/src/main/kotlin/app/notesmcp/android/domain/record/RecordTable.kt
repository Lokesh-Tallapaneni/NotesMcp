package app.notesmcp.android.domain.record

import app.notesmcp.android.domain.model.RecordFieldDef
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordTypeDefinition
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private const val PERCENT = 100.0
private const val SORT_PREFIX = "sort="
private const val FILTER_PREFIX = "f="
private const val TEXT_PREFIX = "q="
private const val FILTER_PARTS = 3

data class RecordSort(val field: String, val descending: Boolean = false)

/** One condition on a field; [value] is what the person typed, converted only when it is sent. */
data class RecordFilter(val field: String, val op: String, val value: String)

/** How a type's records are listed: the sort, the filters and a text search, as the web keeps them in its URL. */
data class RecordTableQuery(
    val sort: RecordSort? = null,
    val filters: List<RecordFilter> = emptyList(),
    val text: String = ""
) {
    val isDefault: Boolean get() = sort == null && filters.isEmpty() && text.isBlank()

    /** One line per setting, so it can name a saved answer and survive a process restart. */
    fun encode(): String = buildList {
        sort?.let { add(SORT_PREFIX + it.field + ":" + if (it.descending) "desc" else "asc") }
        filters.forEach { add(FILTER_PREFIX + it.field + ":" + it.op + ":" + it.value.replace('\n', ' ')) }
        if (text.isNotBlank()) add(TEXT_PREFIX + text.replace('\n', ' '))
    }.joinToString("\n")

    /** Without what [definition] no longer offers (a renamed field, an operator its kind lost). */
    fun keepOffered(definition: RecordTypeDefinition): RecordTableQuery = copy(
        sort = sort?.takeIf { it.field in definition.sortable },
        filters = filters.filter { definition.filterable[it.field]?.contains(it.op) == true }
    )

    fun without(filter: RecordFilter) = copy(filters = filters - filter)

    companion object {
        fun decode(text: String): RecordTableQuery {
            val lines = text.lines()
            val sort = lines.firstOrNull { it.startsWith(SORT_PREFIX) }?.removePrefix(SORT_PREFIX)?.split(":")
            val filters = lines.filter { it.startsWith(FILTER_PREFIX) }.mapNotNull { line ->
                line.removePrefix(FILTER_PREFIX).split(":", limit = FILTER_PARTS)
                    .takeIf { it.size == FILTER_PARTS }
                    ?.let { (field, op, value) -> RecordFilter(field, op, value) }
            }
            return RecordTableQuery(
                sort = sort?.takeIf { it.size == 2 }?.let { RecordSort(it[0], descending = it[1] == "desc") },
                filters = filters,
                text = lines.firstOrNull { it.startsWith(TEXT_PREFIX) }?.removePrefix(TEXT_PREFIX).orEmpty()
            )
        }
    }
}

/**
 * A view saved on the web for one record type: its list as a [query] (the web's columns have no place on a phone),
 * and how many of its settings the type no longer has.
 */
data class RecordView(val id: String, val name: String, val query: RecordTableQuery, val dropped: Int = 0)

/** What a filter sends for each kind of field: a number, true or false, or text the server compares. */
object RecordFilterValue {
    private val minute = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm")

    /** The value to send, or null when [text] cannot be one of [field]'s values (the sheet keeps Add off). */
    fun of(field: RecordFieldDef, text: String, zone: ZoneId): Any? {
        val typed = text.trim()
        if (typed.isEmpty()) return null
        return when (field.kind) {
            RecordFieldKind.NUMBER, RecordFieldKind.MONEY -> number(typed)
            RecordFieldKind.PERCENT -> number(typed)?.let { it / PERCENT }
            RecordFieldKind.BOOLEAN -> typed.toBooleanStrictOrNull()
            RecordFieldKind.DATE -> typed.takeIf { runCatching { LocalDate.parse(it) }.isSuccess }
            RecordFieldKind.DATETIME -> instant(typed, zone)
            RecordFieldKind.ENUM -> typed.takeIf { it in field.options }
            else -> typed
        }
    }

    private fun number(text: String): Double? = text.replace(',', '.').toDoubleOrNull()

    /** "2026-12-09 09:30" (or a day, from its start) on the server's clock, sent with its offset in UTC. */
    private fun instant(text: String, zone: ZoneId): String? {
        val local = runCatching { LocalDateTime.parse(text, minute) }.getOrNull()
            ?: runCatching { LocalDate.parse(text).atStartOfDay() }.getOrNull()
            ?: return null
        return local.atZone(zone).toInstant().toString()
    }
}
