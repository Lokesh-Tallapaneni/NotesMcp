package app.notesmcp.android.domain.record

import app.notesmcp.android.domain.model.RecordFieldDef
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordRef

/** What the person has typed or picked for one field. The phone never judges it: the server does. */
sealed interface FieldInput {
    data class Text(val value: String) : FieldInput

    data class Flag(val checked: Boolean) : FieldInput

    data class Picked(val records: List<RecordRef> = emptyList()) : FieldInput

    data class Group(val fields: Map<String, FieldInput>) : FieldInput
}

/** Turns form inputs into the values a record write sends, and a stored record back into inputs. */
object RecordForm {
    private object Absent

    /**
     * The `values` of a write: only what was filled in, with a field that was emptied sent as null so the
     * server clears it. [original] is the stored record being edited, or null for a new one.
     */
    fun collect(
        fields: List<RecordFieldDef>,
        inputs: Map<String, FieldInput>,
        original: Map<String, Any?>?
    ): Map<String, Any?> = buildMap {
        for (field in fields) {
            val had = original?.get(field.name) != null
            when (val value = read(field, inputs[field.name], had)) {
                Absent -> if (had) put(field.name, null)
                else -> put(field.name, value)
            }
        }
    }

    /** The required fields [inputs] leaves empty, in the type's order. */
    fun missingRequired(
        fields: List<RecordFieldDef>,
        inputs: Map<String, FieldInput>,
        original: Map<String, Any?>?
    ): List<String> {
        val values = collect(fields, inputs, original)
        return fields.filter { it.required && values[it.name] == null }.map { it.name }
    }

    /** The inputs for an edit form: stored values as text, and the records already picked. */
    fun initial(
        fields: List<RecordFieldDef>,
        values: Map<String, Any?>,
        picked: Map<String, List<RecordRef>>
    ): Map<String, FieldInput> = fields.associate { field ->
        field.name to inputFor(field, values[field.name], picked[field.name].orEmpty())
    }

    /** A copy of [inputs] with the input at [path] (a field, or a field inside groups) replaced. */
    fun set(inputs: Map<String, FieldInput>, path: List<String>, input: FieldInput): Map<String, FieldInput> {
        val head = path.first()
        if (path.size == 1) return inputs + (head to input)
        val group = (inputs[head] as? FieldInput.Group)?.fields.orEmpty()
        return inputs + (head to FieldInput.Group(set(group, path.drop(1), input)))
    }

    private fun read(field: RecordFieldDef, input: FieldInput?, had: Boolean): Any = when {
        field.picksRecords -> readPicked(field, input)
        field.kind == RecordFieldKind.OBJECT -> readGroup(field, input)
        field.kind == RecordFieldKind.BOOLEAN -> readFlag(field, input, had)
        field.kind == RecordFieldKind.LIST -> readList(field, input)
        else -> readScalar(field, input)
    }

    private fun readPicked(field: RecordFieldDef, input: FieldInput?): Any {
        val ids = (input as? FieldInput.Picked)?.records.orEmpty().map { it.id }
        return when {
            ids.isEmpty() -> Absent
            field.picksMany -> ids
            else -> ids.first()
        }
    }

    private fun readGroup(field: RecordFieldDef, input: FieldInput?): Any {
        val inner = (input as? FieldInput.Group)?.fields.orEmpty()
        val values = buildMap {
            for (sub in field.fields) {
                val value = read(sub, inner[sub.name], had = false)
                if (value != Absent) put(sub.name, value)
            }
        }
        return if (values.isEmpty()) Absent else values
    }

    private fun readFlag(field: RecordFieldDef, input: FieldInput?, had: Boolean): Any = when {
        (input as? FieldInput.Flag)?.checked == true -> true
        had || field.required -> false
        else -> Absent
    }

    private fun readList(field: RecordFieldDef, input: FieldInput?): Any {
        val lines = (input as? FieldInput.Text)?.value.orEmpty().lines().map { it.trim() }.filter { it.isNotEmpty() }
        if (lines.isEmpty()) return Absent
        return if (field.item?.kind == RecordFieldKind.NUMBER) lines.map(::numberOrText) else lines
    }

    private fun readScalar(field: RecordFieldDef, input: FieldInput?): Any {
        val raw = (input as? FieldInput.Text)?.value.orEmpty()
        return when {
            raw.isEmpty() -> Absent
            field.kind == RecordFieldKind.NUMBER -> numberOrText(raw)
            else -> raw
        }
    }

    /** A number when it reads as one; otherwise the text, so the server's own refusal reaches the person. */
    private fun numberOrText(text: String): Any = text.toLongOrNull() ?: text.toDoubleOrNull() ?: text

    private fun inputFor(field: RecordFieldDef, value: Any?, picked: List<RecordRef>): FieldInput = when {
        field.picksRecords -> FieldInput.Picked(picked)
        field.kind == RecordFieldKind.BOOLEAN -> FieldInput.Flag(value == true)
        field.kind == RecordFieldKind.OBJECT -> FieldInput.Group(
            initial(field.fields, (value as? Map<*, *>).orEmpty().mapKeys { it.key.toString() }, emptyMap())
        )
        field.kind == RecordFieldKind.LIST -> FieldInput.Text(
            (value as? List<*>).orEmpty().joinToString("\n") {
                text(it)
            }
        )
        else -> FieldInput.Text(text(value))
    }

    private fun text(value: Any?): String = when (value) {
        null -> ""
        is Double -> if (value % 1.0 == 0.0) value.toLong().toString() else value.toString()
        else -> value.toString()
    }
}
