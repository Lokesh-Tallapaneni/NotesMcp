package app.notesmcp.android.domain.record

import app.notesmcp.android.domain.model.RecordFieldDef
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordTypeDefinition

/** A record on the board: [updatedAt] goes with a move so a change made elsewhere meanwhile is not overwritten. */
data class RecordBoardCard(val id: String, val title: String, val detail: String?, val updatedAt: String?)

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
 * Records as a board, with the web's rules: one column per option of an enum field, plus "No value" (key "") when the
 * field may be left empty; each column is its own query, so a long column pages on its own.
 */
object RecordBoard {
    const val NO_VALUE = ""
    const val PAGE = 25
    const val VERSION_FIELD = "updated_at"

    fun groupable(definition: RecordTypeDefinition): List<RecordFieldDef> =
        definition.fields.filter { it.kind == RecordFieldKind.ENUM && it.options.isNotEmpty() }

    /** The field asked for when the type still has it as an enum, else the first enum field; null when it has none. */
    fun fieldFor(definition: RecordTypeDefinition, asked: String?): RecordFieldDef? {
        val fields = groupable(definition)
        return fields.firstOrNull { it.name == asked } ?: fields.firstOrNull()
    }

    fun keys(field: RecordFieldDef): List<String> = if (field.required) field.options else field.options + NO_VALUE

    /** The condition that reads one column; an empty field is matched by `is_empty`, whose value is not read. */
    fun filter(field: String, key: String): Triple<String, String, Any> =
        if (key == NO_VALUE) Triple(field, "is_empty", true) else Triple(field, "eq", key)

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
