package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.ErrorMapper
import app.notesmcp.android.data.remote.dto.BulkResultDto
import app.notesmcp.android.data.remote.dto.RecordBoardDto
import app.notesmcp.android.data.remote.dto.RecordFieldDefDto
import app.notesmcp.android.data.remote.dto.RecordHitDto
import app.notesmcp.android.data.remote.dto.RecordPageDto
import app.notesmcp.android.data.remote.dto.RecordRowsDto
import app.notesmcp.android.data.remote.dto.RecordSearchDto
import app.notesmcp.android.data.remote.dto.RecordTypeDefinitionDto
import app.notesmcp.android.data.remote.dto.RecordTypeDto
import app.notesmcp.android.data.remote.dto.RecordWriteDto
import app.notesmcp.android.data.remote.dto.RecordsOverviewDto
import app.notesmcp.android.domain.format.RecordSentences
import app.notesmcp.android.domain.format.RecordValueText
import app.notesmcp.android.domain.model.RecordCell
import app.notesmcp.android.domain.model.RecordDetail
import app.notesmcp.android.domain.model.RecordHit
import app.notesmcp.android.domain.model.RecordLinkedItem
import app.notesmcp.android.domain.model.RecordProject
import app.notesmcp.android.domain.model.RecordRef
import app.notesmcp.android.domain.model.RecordReference
import app.notesmcp.android.domain.model.RecordReferrers
import app.notesmcp.android.domain.model.RecordRow
import app.notesmcp.android.domain.model.RecordRows
import app.notesmcp.android.domain.model.RecordSaved
import app.notesmcp.android.domain.model.RecordTypeDefinition
import app.notesmcp.android.domain.model.RecordTypeSummary
import app.notesmcp.android.domain.model.RecordsOverview
import app.notesmcp.android.domain.record.RecordBatchResult
import app.notesmcp.android.domain.record.RecordBoard
import app.notesmcp.android.domain.record.RecordBoardCard
import app.notesmcp.android.domain.record.RecordBoardColumn
import app.notesmcp.android.domain.record.RecordRefusal
import java.time.ZoneId
import java.time.ZoneOffset
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull

private const val REPORT_MODE = "report"
private const val ID_KEY = "id"
private const val REFERENCE_KIND = "reference"
private const val COUNT_KEY = "count"
private const val PREVIEW_KEY = "preview"
private const val TRUE_WORD = "yes"
private const val FALSE_WORD = "no"
private const val AMOUNT_KEY = "amount"
private const val CURRENCY_KEY = "currency"
private const val DATETIME_KIND = "datetime"
private const val PERCENT_KIND = "percent"

fun RecordsOverviewDto.toOverview() = RecordsOverview(
    projects.map { project -> RecordProject(project.id, project.name, project.types.map { it.toSummary() }) }
)

private fun RecordTypeDto.toSummary() =
    RecordTypeSummary(name, purpose, records, violations, pointsTo, reportsOnly = mode == REPORT_MODE)

/**
 * A row's first value after its id is its title, or its id when that is empty (as on the web), so a row is never
 * blank; the others stay in the order the server sent them. A row carries no type, so money and a stored instant
 * are known by their shape; times read on the server's [zone].
 */
fun RecordRowsDto.toRows(zone: ZoneId = ZoneOffset.UTC) = RecordRows(
    total = total,
    rows = rows.map { row ->
        val values = row.filterKeys { it != ID_KEY }.entries.toList()
        val id = row.getValue(ID_KEY).jsonPrimitive.content
        RecordRow(
            id = id,
            title = values.firstOrNull()?.value?.let { displayText(it, zone) }.orEmpty().ifBlank { id },
            cells = values.drop(1).mapNotNull { (name, value) -> cellOf(name, displayText(value, zone)) },
            breaks = violations[id]?.size ?: 0
        )
    },
    next = nextCursor
)

/** A column page of the board: each row's title, two of its other values, and its version, which is not shown. */
fun RecordRowsDto.toBoardColumn(field: String, zone: ZoneId = ZoneOffset.UTC): RecordBoardColumn {
    val raw = rows.associateBy { it.getValue(ID_KEY).jsonPrimitive.content }
    fun text(id: String, name: String) = (raw[id]?.get(name) as? JsonPrimitive)?.contentOrNull?.ifEmpty { null }
    val cards = toRows(zone).rows.map { row ->
        val shown = row.cells.filter { it.name != field && it.name != RecordBoard.VERSION_FIELD }
        val detail = shown.take(BOARD_CARD_VALUES).joinToString(" · ") { it.text }.ifEmpty { null }
        RecordBoardCard(row.id, row.title, detail, text(row.id, RecordBoard.VERSION_FIELD), text(row.id, field))
    }
    return RecordBoardColumn(total, cards, nextCursor)
}

/** Every column of a board as the view model keys them: "Other values" (null on the wire) is [RecordBoard.OTHER]. */
fun RecordBoardDto.toBoardColumns(zone: ZoneId = ZoneOffset.UTC): Map<String, RecordBoardColumn> =
    columns.associate { column ->
        val key = column.key ?: RecordBoard.OTHER
        key to RecordRowsDto(column.total, column.nextCursor, column.items).toBoardColumn(field, zone)
    }

private const val BOARD_CARD_VALUES = 2

fun RecordPageDto.toDetail(zone: ZoneId = ZoneOffset.UTC): RecordDetail {
    val shown = type.fields.filter { it.kind != REFERENCE_KIND }
    return RecordDetail(
        id = id,
        title = title,
        projectId = project.id,
        projectName = project.name,
        typeName = type.name,
        fields = shown.mapNotNull { field ->
            record[field.name]?.let { cellOf(field.name, fieldText(field, it, zone)) }
        },
        references = references.flatMap { (field, targets) ->
            targets.map { RecordReference(field, it.id, it.title, it.type, it.archived) }
        },
        referencedBy = referencedBy.map { group ->
            RecordReferrers(group.type, group.field, group.count, group.items.map { RecordRef(it.id, it.title) })
        },
        links = links.map { RecordLinkedItem(it.itemId, it.title, it.linkType) },
        violations = violations.map(ErrorMapper::ruleError),
        definition = RecordTypeDefinitionDto(
            name = type.name,
            fields = type.fields,
            shownFields = type.shownFields
        ).toDefinition(),
        values = record.mapValues { (_, value) -> plainValue(value) },
        picked = references.mapValues { (_, targets) -> targets.map { RecordRef(it.id, it.title) } },
        updatedAt = (record["updated_at"] as? JsonPrimitive)?.contentOrNull
    )
}

/** A saved record's name: its first filled shown field, else its id (the web does the same). */
fun RecordWriteDto.toSaved(definition: RecordTypeDefinition): RecordSaved {
    val id = record.getValue(ID_KEY).jsonPrimitive.content
    val title = definition.shownFields.firstNotNullOfOrNull { name ->
        (record[name] as? JsonPrimitive)?.takeIf { it.isString }?.content?.takeIf { it.isNotEmpty() }
    }
    return RecordSaved(id, title ?: id, created, violations.size)
}

private fun plainValue(value: JsonElement): Any? = when (value) {
    is JsonNull -> null
    is JsonArray -> value.map(::plainValue)
    is JsonObject -> value.mapValues { (_, inner) -> plainValue(inner) }
    is JsonPrimitive -> value.booleanOrNull ?: value.longOrNull ?: value.doubleOrNull ?: value.content
}

/** A batch's answer: what each changed record had before, and why each refused one was left alone. */
fun BulkResultDto.toRecordBatch(): RecordBatchResult = RecordBatchResult(
    changed = results.filter { it.ok }.associate { row ->
        row.id to row.previous.orEmpty().mapValues { (_, value) -> plainValue(value) }
    },
    refused = results.filterNot { it.ok }.map { row ->
        val error = row.error
        val rule = error?.details?.let(ErrorMapper::ruleErrors)?.first()
        RecordRefusal(
            row.id,
            rule?.let(RecordSentences::say) ?: error?.message?.ifBlank { null } ?: error?.code.orEmpty()
        )
    }
)

fun RecordSearchDto.toHits(): List<RecordHit> = rows.map { it.toHit() }

private fun RecordHitDto.toHit() = RecordHit(id, title, type, project.id, project.name)

private fun cellOf(name: String, text: String): RecordCell? =
    text.takeIf { it.isNotEmpty() }?.let { RecordCell(name, it) }

/** A value whose field is known: a percent reads "25.0%" and any datetime reads on the server's clock. */
private fun fieldText(field: RecordFieldDefDto, value: JsonElement, zone: ZoneId): String {
    val primitive = value as? JsonPrimitive
    return when {
        field.kind == PERCENT_KIND && primitive?.doubleOrNull != null ->
            RecordValueText.percent(primitive.doubleOrNull ?: 0.0, field.precision)
        field.kind == DATETIME_KIND && primitive?.isString == true -> RecordValueText.datetime(primitive.content, zone)
        else -> displayText(value, zone)
    }
}

/** Booleans read as yes/no; a long reference list reads "a, b +2" (the server sends a few titles and a count). */
private fun displayText(value: JsonElement, zone: ZoneId = ZoneOffset.UTC): String = when (value) {
    is JsonNull -> ""
    is JsonPrimitive -> primitiveText(value, zone)
    is JsonArray -> value.joinToString(", ") { displayText(it, zone) }
    is JsonObject -> moneyText(value) ?: previewText(value)
}

private fun primitiveText(value: JsonPrimitive, zone: ZoneId): String = when {
    value.booleanOrNull == true -> TRUE_WORD
    value.booleanOrNull == false -> FALSE_WORD
    value.isString && RecordValueText.isStoredInstant(value.content) -> RecordValueText.datetime(value.content, zone)
    else -> value.content
}

/** `{"amount": "12.50", "currency": "EUR"}` reads "€12.50"; any other object is not money. */
private fun moneyText(value: JsonObject): String? {
    if (value.keys != setOf(AMOUNT_KEY, CURRENCY_KEY)) return null
    val amount = (value[AMOUNT_KEY] as? JsonPrimitive)?.takeIf { it.isString }?.content ?: return null
    val currency = (value[CURRENCY_KEY] as? JsonPrimitive)?.takeIf { it.isString }?.content ?: return null
    return RecordValueText.money(amount, currency)
}

private fun previewText(value: JsonObject): String {
    val titles = (value[PREVIEW_KEY] as? JsonArray).orEmpty().map { displayText(it) }
    val rest = (value[COUNT_KEY]?.jsonPrimitive?.intOrNull ?: titles.size) - titles.size
    return titles.joinToString(", ") + if (rest > 0) " +$rest" else ""
}

private fun JsonArray?.orEmpty(): List<JsonElement> = this ?: emptyList()
