package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.dto.RecordFieldDefDto
import app.notesmcp.android.data.remote.dto.RecordTypeDefinitionDto
import app.notesmcp.android.domain.model.RecordFieldDef
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordTypeDefinition
import kotlinx.serialization.SerializationException

fun RecordTypeDefinitionDto.toDefinition() =
    RecordTypeDefinition(name, fields.map { it.toField() }, shownFields, filterable, sortable)

private fun RecordFieldDefDto.toField(): RecordFieldDef = RecordFieldDef(
    name = name,
    kind = kindOf(kind),
    required = required,
    long = long,
    many = many,
    options = options,
    item = item?.toField(),
    fields = fields.map { it.toField() },
    targetType = targetType,
    currency = currency,
    precision = precision
)

/** A kind the phone cannot draw is an error, not a silently missing input. */
private fun kindOf(wire: String): RecordFieldKind =
    RecordFieldKind.entries.firstOrNull { it.name.equals(wire, ignoreCase = true) }
        ?: throw SerializationException("Unknown record field kind: $wire")
