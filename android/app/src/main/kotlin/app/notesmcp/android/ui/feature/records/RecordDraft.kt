package app.notesmcp.android.ui.feature.records

import app.notesmcp.android.domain.model.RecordRef
import app.notesmcp.android.domain.record.FieldInput
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * What was typed into a record form, as the text its saved state keeps. [version] is when the record was last changed
 * as the form read it, so a save after the app was killed still finds a change made elsewhere meanwhile.
 */
internal data class RecordDraft(val typed: Map<String, FieldInput>, val version: String?) {
    fun encode(): String = buildJsonObject {
        put(VERSION, version)
        put(TYPED, write(typed))
    }.toString()

    companion object {
        fun decode(text: String): RecordDraft {
            val saved = Json.parseToJsonElement(text).jsonObject
            return RecordDraft(
                read(saved.getValue(TYPED).jsonObject),
                saved.getValue(VERSION).jsonPrimitive.contentOrNull
            )
        }
    }
}

private const val VERSION = "version"
private const val TYPED = "typed"
private const val TEXT = "text"
private const val FLAG = "flag"
private const val PICKED = "picked"
private const val GROUP = "group"
private const val ID = "id"
private const val TITLE = "title"

private fun write(inputs: Map<String, FieldInput>): JsonObject = JsonObject(inputs.mapValues { write(it.value) })

private fun write(input: FieldInput): JsonObject = when (input) {
    is FieldInput.Text -> tagged(TEXT, JsonPrimitive(input.value))
    is FieldInput.Flag -> tagged(FLAG, JsonPrimitive(input.checked))
    is FieldInput.Group -> tagged(GROUP, write(input.fields))
    is FieldInput.Picked -> tagged(
        PICKED,
        buildJsonArray {
            input.records.forEach { ref ->
                add(
                    buildJsonObject {
                        put(ID, ref.id)
                        put(TITLE, ref.title)
                    }
                )
            }
        }
    )
}

private fun tagged(kind: String, value: JsonElement) = JsonObject(mapOf(kind to value))

private fun read(inputs: JsonObject): Map<String, FieldInput> = inputs.mapValues { read(it.value) }

private fun read(input: JsonElement): FieldInput {
    val (kind, value) = input.jsonObject.entries.single()
    return when (kind) {
        TEXT -> FieldInput.Text(value.jsonPrimitive.content)
        FLAG -> FieldInput.Flag(value.jsonPrimitive.boolean)
        GROUP -> FieldInput.Group(read(value.jsonObject))
        PICKED -> FieldInput.Picked(value.jsonArray.map { reference(it.jsonObject) })
        else -> error("unknown input kind in a saved record form: $kind")
    }
}

private fun reference(saved: JsonObject) =
    RecordRef(saved.getValue(ID).jsonPrimitive.content, saved.getValue(TITLE).jsonPrimitive.content)
