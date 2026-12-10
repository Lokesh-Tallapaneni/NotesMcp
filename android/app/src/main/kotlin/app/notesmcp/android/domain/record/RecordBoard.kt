package app.notesmcp.android.domain.record

import app.notesmcp.android.domain.model.RecordFieldDef
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordTypeDefinition

/**
 * A record on the board: [updatedAt] goes with a move so a change made elsewhere meanwhile is not overwritten;
 * [value] is its grouping field's value (null when empty).
 */
data class RecordBoardCard(
    val id: String,
    val title: String,
    val detail: String?,
    val updatedAt: String?,
    val value: String? = null
)

/** What one board column asks: the grouping [field], every condition (the table's and its own) and the page. */
data class RecordColumnRead(val field: String, val filters: List<Triple<String, String, Any>>, val cursor: String?)

/** A move: [value] null clears the field; [expectedUpdatedAt] is the version the board read. */
data class RecordFieldChange(
    val recordId: String,
    val field: String,
    val value: String?,
    val expectedUpdatedAt: String?
)

/** One column's records read so far; [total] counts all of them and [next] reads the next page. */
data class RecordBoardColumn(val total: Int, val cards: List<RecordBoardCard>, val next: String?)

/**
 * Records as a board, with the web's rules: one column per option of an enum field, then "No value" (key "", always
 * shown when the field may be empty, else only while a record has none) and "Other values" ([OTHER]: a value outside
 * the options, kept in report mode, shown only while a record has one), so the board holds every record the table
 * does. Each column is its own query, so a long column pages on its own.
 */
object RecordBoard {
    const val NO_VALUE = ""
    const val OTHER = "\u0000other"
    const val PAGE = 25
    const val VERSION_FIELD = "updated_at"

    fun groupable(definition: RecordTypeDefinition): List<RecordFieldDef> =
        definition.fields.filter { it.kind == RecordFieldKind.ENUM && it.options.isNotEmpty() }

    /** The field asked for when the type still has it as an enum, else the first enum field; null when it has none. */
    fun fieldFor(definition: RecordTypeDefinition, asked: String?): RecordFieldDef? {
        val fields = groupable(definition)
        return fields.firstOrNull { it.name == asked } ?: fields.firstOrNull()
    }

    fun keys(field: RecordFieldDef): List<String> = field.options + NO_VALUE + OTHER

    /** The columns drawn: every option, then "No value" or "Other values" when needed or holding a record. */
    fun shown(field: RecordFieldDef, columns: Map<String, RecordBoardColumn>): List<String> =
        keys(field).filter { key -> !isExtra(field, key) || (columns[key]?.total ?: 0) > 0 }

    private fun isExtra(field: RecordFieldDef, key: String): Boolean =
        key == OTHER || (key == NO_VALUE && field.required)

    /**
     * The conditions that read one column. An empty field is matched by `is_empty`, whose value is not read; "Other
     * values" is every value that is none of the options, and since `ne` also matches an empty field, [kept] drops
     * those rows and [settled] takes them out of its count.
     */
    fun filters(field: RecordFieldDef, key: String): List<Triple<String, String, Any>> = when (key) {
        OTHER -> field.options.map { Triple(field.name, "ne", it) }
        NO_VALUE -> listOf(Triple(field.name, "is_empty", true))
        else -> listOf(Triple(field.name, "eq", key))
    }

    /** The cards a page of column [key] keeps: "Other values" leaves the empty ones to "No value". */
    fun kept(key: String, cards: List<RecordBoardCard>): List<RecordBoardCard> =
        if (key == OTHER) cards.filterNot { it.value.isNullOrEmpty() } else cards

    /** The columns as first read: "Other values" counts only what "No value" does not. */
    fun settled(columns: Map<String, RecordBoardColumn>): Map<String, RecordBoardColumn> {
        val other = columns[OTHER] ?: return columns
        val empty = columns[NO_VALUE]?.total ?: 0
        val kept = other.copy(total = (other.total - empty).coerceAtLeast(0), cards = kept(OTHER, other.cards))
        return columns + (OTHER to kept)
    }

    /** Why a move into [to] is not sent: no option is "Other values", and a required field cannot be emptied. */
    enum class Refusal { PICK_AN_OPTION, REQUIRED }

    fun refusal(field: RecordFieldDef, to: String): Refusal? = when {
        to == OTHER -> Refusal.PICK_AN_OPTION
        to == NO_VALUE && field.required -> Refusal.REQUIRED
        else -> null
    }

    /** What a column's rows carry: the type's shown fields, the field itself, and each row's version. */
    fun fields(definition: RecordTypeDefinition, field: String): List<String> =
        (definition.shownFields + field + VERSION_FIELD).distinct()

    /** The value a move writes: the option, or null (which clears the field) for "No value". */
    fun valueOf(key: String): String? = key.ifEmpty { null }

    /** The board after [card] moved from [from] to [to]: it leads its new column and both counts follow. */
    fun moved(
        columns: Map<String, RecordBoardColumn>,
        card: RecordBoardCard,
        from: String,
        to: String
    ): Map<String, RecordBoardColumn> = columns.mapValues { (key, column) ->
        when (key) {
            from -> column.copy(total = column.total - 1, cards = column.cards.filterNot { it.id == card.id })
            to -> column.copy(total = column.total + 1, cards = listOf(card) + column.cards)
            else -> column
        }
    }

    /** The column [cardId] is in, or null when no column holds it. */
    fun columnOf(columns: Map<String, RecordBoardColumn>, cardId: String): String? =
        columns.entries.firstOrNull { (_, column) -> column.cards.any { it.id == cardId } }?.key
}
