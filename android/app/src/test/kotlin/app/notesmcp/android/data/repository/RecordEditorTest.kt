package app.notesmcp.android.data.repository

import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Connection
import app.notesmcp.android.data.remote.RecordsApi
import app.notesmcp.android.domain.model.RecordDetail
import app.notesmcp.android.domain.model.RecordFieldDef
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordRef
import app.notesmcp.android.domain.model.RecordSaved
import app.notesmcp.android.domain.model.RecordTypeDefinition
import app.notesmcp.android.domain.record.FieldInput
import app.notesmcp.android.domain.record.RecordBatchAction
import app.notesmcp.android.domain.record.RecordRefusal
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.test.runTest
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class RecordEditorTest {
    private lateinit var server: MockWebServer
    private var canWrite = true
    private var online = true
    private val saved = mutableListOf<String>()
    private val batched = mutableListOf<String>()
    private lateinit var editor: RecordEditor

    private val dispatchers = object : AppDispatchers {
        override val main: CoroutineDispatcher = Dispatchers.Unconfined
        override val io: CoroutineDispatcher = Dispatchers.Unconfined
        override val default: CoroutineDispatcher = Dispatchers.Unconfined
    }

    private val job = RecordTypeDefinition(
        "Job",
        listOf(
            RecordFieldDef("title", RecordFieldKind.TEXT, required = true),
            RecordFieldDef("notes", RecordFieldKind.TEXT, long = true)
        ),
        shownFields = listOf("title")
    )

    @Before
    fun setUp() {
        server = MockWebServer().apply { start() }
        val connection = object : Connection {
            override fun baseUrl(): String = server.url("/").toString()

            override fun apiKey(): String = "nmcp_abc.secret"
        }
        val api = RecordsApi(ApiClient(OkHttpClient(), connection, dispatchers))
        editor = DefaultRecordEditor(
            api,
            { canWrite },
            { online },
            { project, type, id -> saved += "$project/$type/$id" },
            { project, type -> batched += "$project/$type" }
        )
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private fun existing() = RecordDetail(
        id = "r1",
        title = "Backend",
        projectId = "p1",
        projectName = "Jobs",
        typeName = "Job",
        fields = emptyList(),
        references = emptyList(),
        referencedBy = emptyList(),
        links = emptyList(),
        violations = emptyList(),
        definition = job,
        values = mapOf("title" to "Backend", "notes" to "old"),
        picked = emptyMap()
    )

    @Test
    fun `a view only key is refused before anything is sent`() = runTest {
        canWrite = false
        val result = editor.save("p1", job, mapOf("title" to FieldInput.Text("x")), null)
        assertEquals(AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY), result.errorOrNull())
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `being offline is refused before anything is sent`() = runTest {
        online = false
        val result = editor.save("p1", job, mapOf("title" to FieldInput.Text("x")), null)
        assertEquals(AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE), result.errorOrNull())
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `a new record sends only what was filled in and answers with its name`() = runTest {
        server.enqueue(
            MockResponse().setBody("""{"record":{"id":"r9","title":"Backend"},"created":true,"violations":[]}""")
        )
        val inputs = mapOf("title" to FieldInput.Text("Backend"), "notes" to FieldInput.Text(""))
        val result = editor.save("p1", job, inputs, null)
        assertEquals(AppResult.Success(RecordSaved("r9", "Backend", true)), result)
        val body = server.takeRequest().body.readUtf8()
        assertTrue(body, body.contains("\"values\":{\"title\":\"Backend\"}"))
        assertTrue(body, !body.contains("record_id"))
        assertEquals(listOf("p1/Job/r9"), saved)
    }

    @Test
    fun `an edit names the record and clears a field that was emptied`() = runTest {
        server.enqueue(
            MockResponse().setBody("""{"record":{"id":"r1","title":"Backend"},"created":false,"violations":[]}""")
        )
        val inputs = mapOf("title" to FieldInput.Text("Backend"), "notes" to FieldInput.Text(""))
        editor.save("p1", job, inputs, existing())
        val body = server.takeRequest().body.readUtf8()
        assertTrue(body, body.contains("\"record_id\":\"r1\""))
        assertTrue(body, body.contains("\"notes\":null"))
    }

    @Test
    fun `a rejected write keeps every error and refreshes nothing`() = runTest {
        server.enqueue(
            MockResponse().setResponseCode(422).setBody(
                """{"code":"record_invalid","message":"x","details":{"errors":[{"path":"title","rule":"required"}]}}"""
            )
        )
        val error = editor.save("p1", job, emptyMap(), null).errorOrNull()
        assertTrue(error is AppError.RecordRejected)
        assertTrue(saved.isEmpty())
    }

    @Test
    fun `a batch sends the ids and the field, keeps what each had and says why one was refused`() = runTest {
        server.enqueue(
            MockResponse().setBody(
                """{"matched":2,"applied":1,"skipped":1,"results":[""" +
                    """{"id":"r1","ok":true,"previous":{"stage":"Lead"}},""" +
                    """{"id":"r2","ok":false,"error":{"code":"record_invalid","message":"x",""" +
                    """"details":{"errors":[{"path":"stage","rule":"one_of","options":["Lead","Won"]}]}}}]}"""
            )
        )
        val result = editor.bulk("p1", "Deal", RecordBatchAction.SetField("stage", "Won"), listOf("r1", "r2"))
        val batch = (result as AppResult.Success).value
        assertEquals(mapOf("r1" to mapOf("stage" to "Lead")), batch.changed)
        assertEquals("r2", batch.refused.single().id)
        assertTrue(batch.refused.single().message, batch.refused.single().message.contains("Lead"))
        val request = server.takeRequest()
        assertTrue(request.path!!.endsWith("/records/bulk"))
        val body = request.body.readUtf8()
        assertTrue(body, body.contains("\"action\":\"set_field\""))
        assertTrue(body, body.contains("\"ids\":[\"r1\",\"r2\"]"))
        assertTrue(body, body.contains("\"field\":\"stage\",\"value\":\"Won\""))
        assertEquals(listOf("p1/Deal"), batched)
    }

    @Test
    fun `a batch that changed nothing refreshes nothing and a plain refusal keeps the server's message`() = runTest {
        server.enqueue(
            MockResponse().setBody(
                """{"matched":1,"applied":0,"skipped":1,"results":[""" +
                    """{"id":"r1","ok":false,"error":{"code":"conflict","message":"Deal r1 is in use."}}]}"""
            )
        )
        val batch = (editor.bulk("p1", "Deal", RecordBatchAction.Delete, listOf("r1")) as AppResult.Success).value
        assertEquals(listOf(RecordRefusal("r1", "Deal r1 is in use.")), batch.refused)
        assertTrue(batched.isEmpty())
        assertTrue(server.takeRequest().body.readUtf8().contains("\"action\":\"delete\""))
    }

    @Test
    fun `a batch offline is refused before anything is sent`() = runTest {
        online = false
        val error = editor.bulk("p1", "Deal", RecordBatchAction.Archive, listOf("r1")).errorOrNull()
        assertEquals(AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE), error)
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `a type's definition is read from the server by project and name`() = runTest {
        server.enqueue(
            MockResponse().setBody(
                """{"name":"Job","shown_fields":["title"],"fields":[{"name":"title","kind":"text","required":true}]}"""
            )
        )
        val result = editor.definition("p1", "Job") as AppResult.Success
        assertEquals("Job", result.value.name)
        assertTrue(result.value.fields.single().required)
        val url = server.takeRequest().requestUrl!!
        assertEquals("/api/v1/projects/p1/record-types/Job", url.encodedPath)
    }

    @Test
    fun `picking a record gives the matches as titled references`() = runTest {
        server.enqueue(
            MockResponse().setBody(
                """{"total":2,"next_cursor":null,"items":[{"id":"c1","name":"Google"},{"id":"c2","name":"Gojek"}]}"""
            )
        )
        val result = editor.pick("p1", "Company", "go") as AppResult.Success
        assertEquals(listOf(RecordRef("c1", "Google"), RecordRef("c2", "Gojek")), result.value)
    }
}
