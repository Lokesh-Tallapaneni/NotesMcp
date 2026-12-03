package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.dto.RecordHitDto
import app.notesmcp.android.data.remote.dto.RecordPageDto
import app.notesmcp.android.data.remote.dto.RecordRowsDto
import app.notesmcp.android.data.remote.dto.RecordSearchDto
import app.notesmcp.android.data.remote.dto.RecordTypeDefinitionDto
import app.notesmcp.android.data.remote.dto.RecordTypeDto
import app.notesmcp.android.data.remote.dto.RecordWriteDto
import app.notesmcp.android.data.remote.dto.RecordsOverviewDto
import app.notesmcp.android.domain.model.RecordCell
import app.notesmcp.android.domain.model.RecordDetail
import app.notesmcp.android.domain.model.RecordFieldKind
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
import app.notesmcp.android.domain.model.RecordViolation
import app.notesmcp.android.domain.model.RecordsOverview
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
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
private const val SUMMARY_COLUMNS = 3
private val PLAIN_KINDS = setOf(
    RecordFieldKind.TEXT,
    RecordFieldKind.NUMBER,
    RecordFieldKind.DATE,
    RecordFieldKind.ENUM,
    RecordFieldKind.BOOLEAN
)

fun RecordsOverviewDto.toOverview() = RecordsOverview(
    projects.map { project -> RecordProject(project.id, project.name, project.types.map { it.toSummary() }) }
)

private fun RecordTypeDto.toSummary() =
    RecordTypeSummary(name, purpose, records, violations, pointsTo, reportsOnly = mode == REPORT_MODE)

/** A row's first value after its id is its title; the others stay in the order the server sent them. */
fun RecordRowsDto.toRows() = RecordRows(
    total = total,
    rows = rows.map { row ->
        val values = row.filterKeys { it != ID_KEY }.entries.toList()
        RecordRow(
            id = row.getValue(ID_KEY).jsonPrimitive.content,
            title = values.firstOrNull()?.value?.let(::displayText).orEmpty(),
            cells = values.drop(1).mapNotNull { (name, value) -> cellOf(name, value) }
        )
    },
    next = nextCursor
)

fun RecordPageDto.toDetail(): RecordDetail {
    val shown = type.fields.filter { it.kind != REFERENCE_KIND }
    return RecordDetail(
        id = id,
        title = title,
        projectId = project.id,
        projectName = project.name,
        typeName = type.name,
        fields = shown.mapNotNull { field -> record[field.name]?.let { cellOf(field.name, it) } },
        references = references.flatMap { (field, targets) ->
            targets.map { RecordReference(field, it.id, it.title, it.type) }
        },
        referencedBy = referencedBy.map { group ->
            RecordReferrers(group.type, group.field, group.count, group.items.map { RecordRef(it.id, it.title) })
        },
        links = links.map { RecordLinkedItem(it.itemId, it.title, it.linkType) },
        violations = violations.map { RecordViolation(it.path, it.rule) },
        definition = RecordTypeDefinitionDto(type.name, type.fields, type.summaryFields).toDefinition(),
        values = record.mapValues { (_, value) -> plainValue(value) },
        picked = references.mapValues { (_, targets) -> targets.map { RecordRef(it.id, it.title) } }
    )
}

/** A saved record's name: its first filled summary column, else its id (the web does the same). */
fun RecordWriteDto.toSaved(definition: RecordTypeDefinition): RecordSaved {
    val id = record.getValue(ID_KEY).jsonPrimitive.content
    val title = columnsOf(definition).firstNotNullOfOrNull { name ->
        (record[name] as? JsonPrimitive)?.takeIf { it.isString }?.content?.takeIf { it.isNotEmpty() }
    }
    return RecordSaved(id, title ?: id, created)
}

private fun columnsOf(definition: RecordTypeDefinition): List<String> =
    definition.summaryFields.ifEmpty {
        definition.fields.filter { it.kind in PLAIN_KINDS && !it.long }.take(SUMMARY_COLUMNS).map { it.name }
    }

private fun plainValue(value: JsonElement): Any? = when (value) {
    is JsonNull -> null
    is JsonArray -> value.map(::plainValue)
    is JsonObject -> value.mapValues { (_, inner) -> plainValue(inner) }
    is JsonPrimitive -> value.booleanOrNull ?: value.longOrNull ?: value.doubleOrNull ?: value.content
}

fun RecordSearchDto.toHits(): List<RecordHit> = rows.map { it.toHit() }

private fun RecordHitDto.toHit() = RecordHit(id, title, type, project.id, project.name)

private fun cellOf(name: String, value: JsonElement): RecordCell? =
    displayText(value).takeIf { it.isNotEmpty() }?.let { RecordCell(name, it) }

/** Booleans read as yes/no; a long reference list reads "a, b +2" (the server sends a few titles and a count). */
private fun displayText(value: JsonElement): String = when (value) {
    is JsonNull -> ""
    is JsonPrimitive -> primitiveText(value)
    is JsonArray -> value.joinToString(", ") { displayText(it) }
    is JsonObject -> previewText(value)
}

private fun primitiveText(value: JsonPrimitive): String = when (value.booleanOrNull) {
    true -> TRUE_WORD
    false -> FALSE_WORD
    null -> value.content
}

private fun previewText(value: JsonObject): String {
    val titles = (value[PREVIEW_KEY] as? JsonArray).orEmpty().map { displayText(it) }
    val rest = (value[COUNT_KEY]?.jsonPrimitive?.intOrNull ?: titles.size) - titles.size
    return titles.joinToString(", ") + if (rest > 0) " +$rest" else ""
}

private fun JsonArray?.orEmpty(): List<JsonElement> = this ?: emptyList()
