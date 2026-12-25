package app.notesmcp.android.domain.record

import app.notesmcp.android.domain.format.RecordValueText
import app.notesmcp.android.domain.model.RecordFieldDef
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordRef
import java.time.ZoneId
import java.time.ZoneOffset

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

    /** The two inputs of a money field, inside its [FieldInput.Group]. */
    const val AMOUNT = "amount"
    const val CURRENCY = "currency"

    /**
     * The `values` of a write: only what was filled in, with a field that was emptied sent as null so the
     * server clears it. [original] is the stored record being edited, or null for a new one; an edit leaves out the
     * fields [inputs] does not name ([changed]), and the server keeps what they hold.
     */
    fun collect(
        fields: List<RecordFieldDef>,
        inputs: Map<String, FieldInput>,
        original: Map<String, Any?>?
    ): Map<String, Any?> = buildMap {
        for (field in fields) {
            if (original != null && field.name !in inputs) continue
            val stored = original?.get(field.name)
            val had = stored != null
            when (val value = read(field, inputs[field.name], stored)) {
                Absent -> if (had) put(field.name, null)
                else -> put(field.name, value)
            }
        }
    }

    /**
     * The inputs an edit sends: the ones that differ from how the form opened, inside a group too. A stored value the
     * form cannot show (another kind of value, a time with seconds) is then never rewritten by an edit beside it.
     */
    fun changed(
        fields: List<RecordFieldDef>,
        inputs: Map<String, FieldInput>,
        openedWith: Map<String, FieldInput>
    ): Map<String, FieldInput> = buildMap {
        for (field in fields) {
            val input = inputs[field.name]
            val opened = openedWith[field.name]
            if (input == null || input == opened) continue
            val inGroup = field.kind == RecordFieldKind.OBJECT && input is FieldInput.Group
            put(field.name, if (inGroup) changedGroup(field, input as FieldInput.Group, opened) else input)
        }
    }

    private fun changedGroup(field: RecordFieldDef, input: FieldInput.Group, opened: FieldInput?) = FieldInput.Group(
        changed(field.fields, input.fields, (opened as? FieldInput.Group)?.fields.orEmpty())
    )

    /** The required fields [inputs] leaves empty, in the type's order. */
    fun missingRequired(
        fields: List<RecordFieldDef>,
        inputs: Map<String, FieldInput>,
        original: Map<String, Any?>?
    ): List<String> {
        val values = original.orEmpty() + collect(fields, inputs, original)
        return fields.filter { it.required && values[it.name] == null }.map { it.name }
    }

    /** The inputs for an edit form: stored values as text (a datetime on the server's [zone]), and picked records. */
    fun initial(
        fields: List<RecordFieldDef>,
        values: Map<String, Any?>,
        picked: Map<String, List<RecordRef>>,
        zone: ZoneId = ZoneOffset.UTC
    ): Map<String, FieldInput> = fields.associate { field ->
        field.name to inputFor(field, values[field.name], picked[field.name].orEmpty(), zone)
    }

    /** A copy of [inputs] with the input at [path] (a field, or a field inside groups) replaced. */
    fun set(inputs: Map<String, FieldInput>, path: List<String>, input: FieldInput): Map<String, FieldInput> {
        val head = path.first()
        if (path.size == 1) return inputs + (head to input)
        val group = (inputs[head] as? FieldInput.Group)?.fields.orEmpty()
        return inputs + (head to FieldInput.Group(set(group, path.drop(1), input)))
    }

    private fun read(field: RecordFieldDef, input: FieldInput?, stored: Any?): Any = when {
        field.picksRecords -> readPicked(field, input)
        field.kind == RecordFieldKind.OBJECT -> readGroup(field, input, stored as? Map<*, *>)
        field.kind == RecordFieldKind.BOOLEAN -> readFlag(field, input, had = stored != null)
        field.kind == RecordFieldKind.LIST -> readList(field, input)
        field.kind == RecordFieldKind.MONEY -> readMoney(input)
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

    /** The server replaces a group whole, so what [stored] holds in the fields [input] does not name goes with it. */
    private fun readGroup(field: RecordFieldDef, input: FieldInput?, stored: Map<*, *>?): Any {
        val inner = (input as? FieldInput.Group)?.fields.orEmpty()
        val values = buildMap<Any?, Any?> {
            stored?.let(::putAll)
            for (sub in field.fields) {
                if (stored != null && sub.name !in inner) continue
                val value = read(sub, inner[sub.name], (stored?.get(sub.name) as? Map<*, *>))
                if (value == Absent) remove(sub.name) else put(sub.name, value)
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
            field.kind == RecordFieldKind.PERCENT -> RecordValueText.percentValue(raw) ?: raw
            field.kind in TRIMMED -> raw.trim()
            else -> raw
        }
    }

    /** `{"amount": "12.50", "currency": "EUR"}`; a comma decimal is taken as typed, the API itself stays strict. */
    private fun readMoney(input: FieldInput?): Any {
        val parts = (input as? FieldInput.Group)?.fields.orEmpty()
        val typed = (parts[AMOUNT] as? FieldInput.Text)?.value.orEmpty().trim()
        if (typed.isEmpty()) return Absent
        val amount = if ('.' in typed) typed else typed.replace(',', '.')
        val currency = (parts[CURRENCY] as? FieldInput.Text)?.value.orEmpty().trim().uppercase()
        return buildMap {
            put(AMOUNT, amount)
            if (currency.isNotEmpty()) put(CURRENCY, currency)
        }
    }

    /** A number when it reads as one; otherwise the text, so the server's own refusal reaches the person. */
    private fun numberOrText(text: String): Any =
        text.toLongOrNull() ?: text.toBigDecimalOrNull()?.toDouble()?.takeIf(Double::isFinite) ?: text

    private fun inputFor(field: RecordFieldDef, value: Any?, picked: List<RecordRef>, zone: ZoneId): FieldInput = when {
        field.picksRecords -> FieldInput.Picked(picked)
        field.kind == RecordFieldKind.BOOLEAN -> FieldInput.Flag(value == true)
        field.kind == RecordFieldKind.OBJECT -> FieldInput.Group(
            initial(field.fields, (value as? Map<*, *>).orEmpty().mapKeys { it.key.toString() }, emptyMap(), zone)
        )
        field.kind == RecordFieldKind.MONEY -> moneyInput(field, value as? Map<*, *>)
        field.kind == RecordFieldKind.PERCENT && value is Number -> FieldInput.Text(
            RecordValueText.percentInput(value.toDouble())
        )
        field.kind == RecordFieldKind.DATETIME && value is String -> FieldInput.Text(
            RecordValueText.datetimeInput(value, zone)
        )
        field.kind == RecordFieldKind.LIST -> FieldInput.Text(
            (value as? List<*>).orEmpty().joinToString("\n") {
                text(it)
            }
        )
        else -> FieldInput.Text(text(value))
    }

    private fun moneyInput(field: RecordFieldDef, value: Map<*, *>?): FieldInput = FieldInput.Group(
        mapOf(
            AMOUNT to FieldInput.Text(value?.get(AMOUNT)?.toString().orEmpty()),
            CURRENCY to FieldInput.Text(value?.get(CURRENCY)?.toString() ?: field.currency.orEmpty())
        )
    )

    private val TRIMMED = setOf(RecordFieldKind.DATETIME, RecordFieldKind.URL, RecordFieldKind.EMAIL)

    private fun text(value: Any?): String = when (value) {
        null -> ""
        is Double -> if (value % 1.0 == 0.0) value.toLong().toString() else value.toString()
        else -> value.toString()
    }
}
