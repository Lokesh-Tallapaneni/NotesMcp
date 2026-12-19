package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.dto.RecordBoardDto
import app.notesmcp.android.data.remote.dto.RecordPageDto
import app.notesmcp.android.data.remote.dto.RecordRowsDto
import app.notesmcp.android.data.remote.dto.RecordSearchDto
import app.notesmcp.android.data.remote.dto.RecordWriteDto
import app.notesmcp.android.data.remote.dto.RecordsOverviewDto
import app.notesmcp.android.domain.format.RecordValueText
import app.notesmcp.android.domain.model.RecordFieldDef
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordRef
import app.notesmcp.android.domain.model.RecordTypeDefinition
import app.notesmcp.android.domain.record.RecordBoard
import java.time.ZoneId
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RecordMapperTest {
    private val json = ApiClient.defaultJson

    @Test
    fun `an overview lists each project with its types, counts and broken records`() {
        val dto = json.decodeFromString(
            RecordsOverviewDto.serializer(),
            """{"projects":[{"id":"p1","name":"Job hunt","types":[
              {"name":"Job","purpose":"A role","records":3,"points_to":["Company"],"violations":1,"mode":"enforce"},
              {"name":"Company","purpose":"","records":2,"points_to":[],"mode":"report"}]}]}"""
        )
        val project = dto.toOverview().projects.single()
        assertEquals("Job hunt", project.name)
        assertEquals(listOf("Job", "Company"), project.types.map { it.name })
        assertEquals(3, project.types[0].records)
        assertEquals(1, project.types[0].violations)
        assertEquals(0, project.types[1].violations)
        assertEquals(listOf("Company"), project.types[0].pointsTo)
        assertTrue(project.types[1].reportsOnly)
    }

    @Test
    fun `a row is titled by its first summary value and keeps the rest in order`() {
        val dto = json.decodeFromString(
            RecordRowsDto.serializer(),
            """{"total":30,"next_cursor":"c1","items":[
              {"id":"r1","title":"Backend Engineer","salary":120000,"remote":true,
               "company":"Acme","tags":{"count":4,"preview":["a","b"]}},
              {"id":"r2","title":"SRE"}]}"""
        )
        val page = dto.toRows()
        assertEquals(30, page.total)
        assertTrue(page.hasMore)
        val first = page.rows[0]
        assertEquals("Backend Engineer", first.title)
        assertEquals(
            listOf("salary" to "120000", "remote" to "yes", "company" to "Acme", "tags" to "a, b +2"),
            first.cells.map { it.name to it.text }
        )
        assertEquals("SRE", page.rows[1].title)
        assertTrue(page.rows[1].cells.isEmpty())
    }

    @Test
    fun `a row with no summary values is titled by its id, never blank`() {
        val page = json.decodeFromString(
            RecordRowsDto.serializer(),
            """{"total":2,"next_cursor":null,"items":[{"id":"r1"},{"id":"r2","name":null}]}"""
        ).toRows()
        assertEquals(listOf("r1", "r2"), page.rows.map { it.title })
    }

    @Test
    fun `a last page has no more`() {
        val page = json.decodeFromString(
            RecordRowsDto.serializer(),
            """{"total":1,"next_cursor":null,"items":[]}"""
        )
            .toRows()
        assertTrue(!page.hasMore)
        assertNull(page.next)
    }

    @Test
    fun `a record page shows fields in the type's order, then what it points at and what points at it`() {
        val dto = json.decodeFromString(
            RecordPageDto.serializer(),
            """{"id":"r1","project":{"id":"p1","name":"Job hunt"},
              "type":{"name":"Job","purpose":"A role","version":2,"mode":"enforce","archived":false,
                "key_fields":["title"],"shown_fields":["title"],
                "fields":[{"name":"title","kind":"text"},{"name":"salary","kind":"number"},
                          {"name":"company","kind":"reference"}]},
              "title":"Backend Engineer",
              "record":{"id":"r1","title":"Backend Engineer","salary":120000,"company":"c1",
                "archived":false,"created_at":"x","updated_at":"y"},
              "references":{"company":[{"id":"c1","title":"Acme","type":"Company"}]},
              "referenced_by":[{"type":"Contact","field":"works_at","count":12,
                "items":[{"id":"k1","title":"Sam"}]}],
              "links":[{"item_id":"i1","title":"Send CV","link_type":"related"}],
              "violations":[{"path":"salary","rule":"min","expected":">= 1","received":"-5"}]}"""
        )
        val detail = dto.toDetail()
        assertEquals("Backend Engineer", detail.title)
        assertEquals("Job hunt", detail.projectName)
        assertEquals("Job", detail.typeName)
        assertEquals(listOf("title", "salary"), detail.fields.map { it.name })
        assertEquals("120000", detail.fields[1].text)
        assertEquals("Acme", detail.references.single().title)
        assertEquals("company", detail.references.single().field)
        val group = detail.referencedBy.single()
        assertEquals(12, group.count)
        assertEquals(listOf("Sam"), group.items.map { it.title })
        assertEquals("Send CV", detail.links.single().title)
        assertEquals("salary", detail.violations.single().path)
        assertEquals("min", detail.violations.single().rule)
        assertEquals(">= 1", detail.violations.single().expected)
    }

    @Test
    fun `a record page keeps its version for the edit to send`() {
        val dto = json.decodeFromString(
            RecordPageDto.serializer(),
            """{"id":"r1","project":{"id":"p1","name":"P"},"type":{"name":"Job","fields":[]},"title":"T",
              "record":{"id":"r1","updated_at":"2026-12-10T10:00:00+00:00"}}"""
        )
        assertEquals("2026-12-10T10:00:00+00:00", dto.toDetail().updatedAt)
    }

    @Test
    fun `a board card shows two values, never its version or the column's own field`() {
        val page = json.decodeFromString(
            RecordRowsDto.serializer(),
            """{"total":3,"next_cursor":"n","items":[{"id":"r1","title":"Acme","stage":"Won","owner":"Sam",
              "city":"Oslo","size":"L","updated_at":"v1"}]}"""
        )
        val column = page.toBoardColumn("stage")
        val card = column.cards.single()
        assertEquals("Acme", card.title)
        assertEquals("Sam · Oslo", card.detail)
        assertEquals("v1", card.updatedAt)
        assertEquals(3, column.total)
        assertEquals("n", column.next)
    }

    @Test
    fun `a reference to an archived record is marked archived`() {
        val dto = json.decodeFromString(
            RecordPageDto.serializer(),
            """{"id":"r1","project":{"id":"p1","name":"Job hunt"},
              "type":{"name":"Job","purpose":"","version":1,"mode":"enforce","archived":false,
                "key_fields":["title"],"shown_fields":["title"],
                "fields":[{"name":"title","kind":"text"},{"name":"company","kind":"reference"},
                          {"name":"agency","kind":"reference"}]},
              "title":"Backend Engineer",
              "record":{"id":"r1","title":"Backend Engineer","company":"c1","agency":"a1",
                "archived":false,"created_at":"x","updated_at":"y"},
              "references":{"company":[{"id":"c1","title":"Acme","type":"Company","archived":true}],
                "agency":[{"id":"a1","title":"Hire Co","type":"Company","archived":false}]},
              "referenced_by":[],"links":[],"violations":[]}"""
        )
        val byField = dto.toDetail().references.associateBy { it.field }
        assertTrue(byField.getValue("company").archived)
        assertEquals(false, byField.getValue("agency").archived)
    }

    @Test
    fun `a missing required field fails loudly instead of defaulting`() {
        val result = runCatching {
            json.decodeFromString(RecordPageDto.serializer(), """{"id":"r1"}""").toDetail()
        }
        assertTrue(result.isFailure)
    }

    @Test
    fun `search rows name the record, its type and its project`() {
        val dto = json.decodeFromString(
            RecordSearchDto.serializer(),
            """{"total":1,"next_cursor":null,"items":[{"id":"r1","title":"Backend Engineer","type":"Job",
              "project":{"id":"p1","name":"Job hunt"}}]}"""
        )
        val hit = dto.toHits().single()
        assertEquals("r1", hit.id)
        assertEquals("Job", hit.typeName)
        assertEquals("Job hunt", hit.projectName)
    }

    @Test
    fun `a record page carries the type definition, stored values and picked records for editing`() {
        val dto = json.decodeFromString(
            RecordPageDto.serializer(),
            """{"id":"r1","project":{"id":"p1","name":"Job hunt"},
              "type":{"name":"Job","mode":"enforce","shown_fields":["title"],
                "fields":[{"name":"title","kind":"text","required":true},{"name":"salary","kind":"number"},
                          {"name":"remote","kind":"boolean"},{"name":"tags","kind":"list","item":{"name":"i","kind":"text"}},
                          {"name":"company","kind":"reference","target_type":"Company"}]},
              "title":"Backend","record":{"id":"r1","title":"Backend","salary":120000,"remote":true,
                "tags":["a","b"],"company":"c1","gone":null},
              "references":{"company":[{"id":"c1","title":"Acme","type":"Company"}]}}"""
        ).toDetail()
        assertEquals(true, dto.definition.fields.first().required)
        assertEquals("Company", dto.definition.fields.last().referenceTarget)
        assertEquals(120000L, dto.values["salary"])
        assertEquals(true, dto.values["remote"])
        assertEquals(listOf("a", "b"), dto.values["tags"])
        assertEquals(null, dto.values["gone"])
        assertEquals(listOf(RecordRef("c1", "Acme")), dto.picked["company"])
    }

    @Test
    fun `a saved record is named by the fields the server shows, else by its id`() {
        val def = RecordTypeDefinition(
            "Job",
            listOf(
                RecordFieldDef("notes", RecordFieldKind.TEXT, long = true),
                RecordFieldDef("title", RecordFieldKind.TEXT)
            ),
            shownFields = listOf("title")
        )
        val named =
            RecordWriteDto(json.parseToJsonElement("""{"id":"r1","title":"Backend","notes":"long"}""").jsonObject, true)
        assertEquals("Backend", named.toSaved(def).title)
        assertEquals(true, named.toSaved(def).created)
        val bare = RecordWriteDto(json.parseToJsonElement("""{"id":"r2","notes":"long"}""").jsonObject, false)
        assertEquals("r2", bare.toSaved(def).title)
    }

    @Test
    fun `a record page and a type definition carry the server's shown fields`() {
        val page = json.decodeFromString(
            RecordPageDto.serializer(),
            """{"id":"r1","project":{"id":"p1","name":"People"},
              "type":{"name":"Contact","mode":"report","summary_fields":[],"shown_fields":["name","email"],
                "fields":[{"name":"name","kind":"text"},{"name":"email","kind":"text","required":true}]},
              "title":"Priya","record":{"id":"r1","name":"Priya","email":"priya@example.com"}}"""
        ).toDetail()
        assertEquals(listOf("name", "email"), page.definition.shownFields)
    }

    @Test
    fun `a record page formats the new kinds by their field, times on the server's clock`() {
        val dto = json.decodeFromString(
            RecordPageDto.serializer(),
            """{"id":"r1","project":{"id":"p1","name":"Sales"},
              "type":{"name":"Deal","purpose":"","version":1,"mode":"enforce","archived":false,
                "key_fields":[],"shown_fields":["name"],
                "fields":[{"name":"name","kind":"text"},{"name":"closes","kind":"datetime"},
                          {"name":"price","kind":"money","currency":"EUR"},
                          {"name":"share","kind":"percent","precision":1},{"name":"ratio","kind":"number"}]},
              "title":"Acme",
              "record":{"id":"r1","name":"Acme","closes":"2026-12-09T09:30:00Z",
                "price":{"amount":"12.50","currency":"EUR"},"share":0.25,"ratio":0.25},
              "references":{},"referenced_by":[],"links":[],"violations":[]}"""
        )
        val berlin = ZoneId.of("Europe/Berlin")
        val text = dto.toDetail(berlin).fields.associate { it.name to it.text }
        assertEquals(RecordValueText.datetime("2026-12-09T09:30:00Z", berlin), text["closes"])
        assertTrue(text.getValue("closes").contains("10:30"))
        assertEquals(RecordValueText.money("12.50", "EUR"), text["price"])
        assertEquals(RecordValueText.percent(0.25, 1), text["share"])
        assertEquals("0.25", text["ratio"])
    }

    @Test
    fun `a row knows money and a stored instant by their shape`() {
        val dto = json.decodeFromString(
            RecordRowsDto.serializer(),
            """{"total":1,"items":[{"id":"r1","name":"Acme","closes":"2026-12-09T09:30:00Z",
              "price":{"amount":"5","currency":"USD"},"note":"2026-12-09"}]}"""
        )
        val utc = ZoneId.of("UTC")
        val cells = dto.toRows(utc).rows.single().cells.associate { it.name to it.text }
        assertEquals(RecordValueText.datetime("2026-12-09T09:30:00Z", utc), cells["closes"])
        assertEquals(RecordValueText.money("5", "USD"), cells["price"])
        assertEquals("2026-12-09", cells["note"])
    }

    @Test
    fun `a row says how many rules it breaks when find was asked for violations`() {
        val page = json.decodeFromString(RecordRowsDto.serializer(), Fixtures.load("records_find_violations")).toRows()
        assertEquals(
            mapOf("Acme" to 0, "Beta" to 0, "Cobalt" to 1, "Dune" to 1),
            page.rows.associate { it.title to it.breaks }
        )
    }

    @Test
    fun `a write stored with broken rules says how many it breaks`() {
        val deal = RecordTypeDefinition(
            "pipeline_deal",
            listOf(RecordFieldDef("name", RecordFieldKind.TEXT)),
            shownFields = listOf("name")
        )
        val saved = json.decodeFromString(RecordWriteDto.serializer(), Fixtures.load("record_write_violations"))
            .toSaved(deal)
        assertEquals("Echo", saved.title)
        assertEquals(1, saved.breaks)
    }

    @Test
    fun `a board answer keys Other values as OTHER and keeps each column's count, cards and versions`() {
        val board = json.decodeFromString(RecordBoardDto.serializer(), Fixtures.load("record_board")).toBoardColumns()
        assertEquals(listOf("new", "won", "", RecordBoard.OTHER), board.keys.toList())
        val other = board.getValue(RecordBoard.OTHER)
        assertEquals(1, other.total)
        assertEquals("lost", other.cards.single().value)
        assertEquals("2026-12-19T09:30:00+00:00", board.getValue("new").cards.single().updatedAt)
        assertNull(board.getValue("").cards.single().value)
    }
}
