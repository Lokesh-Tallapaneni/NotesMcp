package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.dto.SavedViewsDto
import app.notesmcp.android.domain.record.RecordFilter
import app.notesmcp.android.domain.record.RecordSort
import app.notesmcp.android.domain.record.RecordTableQuery
import app.notesmcp.android.domain.record.RecordView
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonArray

/** A record type's views as the phone's list query: sort "field:dir", filters {field, op, value} and q. */
fun SavedViewsDto.toRecordViews(): List<RecordView> = views.map { view ->
    val sort = view.state["sort"].text()?.let { raw ->
        RecordSort(raw.substringBeforeLast(':'), descending = raw.substringAfterLast(':') == "desc")
    }
    val filters = runCatching { view.state["filters"]?.jsonArray.orEmpty() }.getOrDefault(emptyList()).mapNotNull {
        val condition = it as? JsonObject ?: return@mapNotNull null
        val field = condition["field"].text() ?: return@mapNotNull null
        val op = condition["op"].text() ?: return@mapNotNull null
        RecordFilter(field, op, condition["value"].text().orEmpty())
    }
    RecordView(view.id, view.name, RecordTableQuery(sort, filters, view.state["q"].text().orEmpty()), view.dropped.size)
}

private fun JsonElement?.text(): String? = (this as? JsonPrimitive)?.takeIf { it.isString }?.content
