package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.dto.SavedViewsDto
import app.notesmcp.android.domain.record.RecordFilter
import app.notesmcp.android.domain.record.RecordSort
import app.notesmcp.android.domain.record.RecordTableQuery
import org.junit.Assert.assertEquals
import org.junit.Test

class RecordViewMapperTest {
    private fun views(text: String) = ApiClient.defaultJson.decodeFromString(SavedViewsDto.serializer(), text)

    @Test
    fun `a recorded record view becomes the list's sort, filters and search`() {
        val view = views(Fixtures.load("saved_views_record")).toRecordViews().single()
        assertEquals("Big EUR deals", view.name)
        assertEquals(
            RecordTableQuery(
                RecordSort("price", descending = true),
                listOf(RecordFilter("price", "gte", "10000"), RecordFilter("name", "contains", "Acme")),
                "renewal"
            ),
            view.query
        )
        assertEquals(0, view.dropped)
    }

    @Test
    fun `what the type lost is counted and a view with nothing set lists everything`() {
        val view = views(
            """{"items":[{"id":"v","name":"Old","scope":"record_type:t","state":{},"dropped":["sort","cols.notes"]}]}"""
        ).toRecordViews().single()
        assertEquals(RecordTableQuery(), view.query)
        assertEquals(2, view.dropped)
    }
}
