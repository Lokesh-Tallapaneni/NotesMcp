package app.notesmcp.android.data.local

import android.content.Context
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ItemDaoTest {
    private lateinit var db: AppDatabase
    private lateinit var dao: ItemDao

    @Before
    fun open() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        db = Room.inMemoryDatabaseBuilder(context, AppDatabase::class.java).allowMainThreadQueries().build()
        dao = db.itemDao()
    }

    @After
    fun close() {
        db.close()
    }

    private fun row(
        id: String,
        title: String = id,
        pending: Boolean = false,
        tags: List<String> = emptyList(),
        status: String = "OPEN",
        project: String? = "P",
        partial: Boolean = false,
        ref: String? = null
    ) = SyncedItem(
        item = ItemEntity(
            id = id,
            title = title,
            isTask = true,
            done = false,
            dueAt = null,
            projectName = project,
            source = "local",
            priority = null,
            updatedAt = "2026-11-13T00:00:00+00:00",
            pending = pending,
            syncedAt = 1L,
            ref = ref
        ),
        status = if (partial) null else ItemStatusEntity(id, status, 0, 0, 0),
        tags = tags,
        partial = partial
    )

    private fun count(id: String): Int =
        db.openHelper.readableDatabase.query("SELECT COUNT(*) FROM items WHERE id = '$id'").use {
            it.moveToFirst()
            it.getInt(0)
        }

    private fun ids(scope: String) = runBlocking { dao.observeScope(scope).first().map { it.item.id } }

    @Test
    fun scopeKeepsServerOrder() = runBlocking {
        dao.replaceScopes(mapOf("s" to listOf(row("c"), row("a"), row("b"))))
        assertEquals(listOf("c", "a", "b"), ids("s"))
    }

    @Test
    fun rowsTheServerNoLongerReturnsDisappear() = runBlocking {
        dao.replaceScopes(mapOf("s" to listOf(row("a"), row("b"))))
        dao.replaceScopes(mapOf("s" to listOf(row("a"))))
        assertEquals(listOf("a"), ids("s"))
        assertEquals(0, count("b"))
    }

    @Test
    fun aRowStillListedByAnotherScopeSurvives() = runBlocking {
        dao.replaceScopes(mapOf("one" to listOf(row("a")), "two" to listOf(row("a"))))
        dao.replaceScopes(mapOf("one" to emptyList()))
        assertEquals(listOf("a"), ids("two"))
        assertTrue(ids("one").isEmpty())
    }

    @Test
    fun updatesChangeTheRowAndReplaceItsTags() = runBlocking {
        dao.replaceScopes(mapOf("s" to listOf(row("a", "Old", tags = listOf("x", "y")))))
        dao.replaceScopes(mapOf("s" to listOf(row("a", "New", tags = listOf("z"), status = "OVERDUE"))))
        val shown = dao.observeScope("s").first().single()
        assertEquals("New", shown.item.title)
        assertEquals(listOf("z"), shown.tags.map { it.tagName })
        assertEquals("OVERDUE", shown.status?.status)
    }

    @Test
    fun pendingRowsAreNeverChangedByARefresh() = runBlocking {
        val typed = row("local-1", "Typed on the phone", pending = true, tags = listOf("mine"))
        val fromServer = row("local-1", "Server overwrote it", pending = false, tags = listOf("theirs"))
        dao.replaceScopes(mapOf("s" to listOf(typed)))
        dao.replaceScopes(mapOf("s" to listOf(fromServer)))
        val shown = dao.observeScope("s").first().single()
        assertEquals("Typed on the phone", shown.item.title)
        assertTrue(shown.item.pending)
        assertEquals(listOf("mine"), shown.tags.map { it.tagName })
    }

    @Test
    fun pendingRowsSurviveEvenWhenNoScopeListsThem() = runBlocking {
        dao.replaceScopes(mapOf("s" to listOf(row("local-1", pending = true))))
        dao.replaceScopes(mapOf("s" to emptyList()))
        assertEquals(1, count("local-1"))
    }

    @Test
    fun partialRowsKeepTheColumnsOfAKnownItem() = runBlocking {
        val full = row("a", "Full title", project = "Payments", tags = listOf("t"))
        val slim = row("a", "Renamed", partial = true)
        dao.replaceScopes(mapOf("full" to listOf(full)))
        dao.replaceScopes(mapOf("full" to listOf(full), "slim" to listOf(slim)))
        val shown = dao.observeScope("slim").first().single()
        assertEquals("Renamed", shown.item.title)
        assertEquals("Payments", shown.item.projectName)
        assertEquals(listOf("t"), shown.tags.map { it.tagName })
    }

    @Test
    fun aPartialRowFillsInTheRefOfAKnownItemThatHadNone() = runBlocking {
        // An item stored before version 10 has no ref; Today's slim "holding up" row brings it.
        dao.replaceScopes(mapOf("full" to listOf(row("a", "Full title"))))
        dao.replaceScopes(mapOf("slim" to listOf(row("a", partial = true, ref = "#12"))))
        assertEquals("#12", dao.observeScope("slim").first().single().item.ref)
    }

    @Test
    fun aPartialRowWithoutARefKeepsTheKnownOne() = runBlocking {
        dao.replaceScopes(mapOf("full" to listOf(row("a", "Full title", ref = "#12"))))
        dao.replaceScopes(mapOf("slim" to listOf(row("a", partial = true))))
        assertEquals("#12", dao.observeScope("slim").first().single().item.ref)
    }

    @Test
    fun aPartialRowForAnUnknownItemIsStoredWithDefaults() = runBlocking {
        dao.replaceScopes(mapOf("slim" to listOf(row("z", "Only a title", partial = true))))
        val shown = dao.observeScope("slim").first().single()
        assertEquals("Only a title", shown.item.title)
        assertNull(shown.status)
    }

    @Test
    fun manyRowsAreChunkedPastTheSqlVariableLimit() = runBlocking {
        val rows = (1..2000).map { row("id-%04d".format(it)) }
        dao.replaceScopes(mapOf("big" to rows))
        assertEquals(2000, ids("big").size)
        dao.replaceScopes(mapOf("big" to rows.take(10)))
        assertEquals(10, ids("big").size)
    }

    @Test
    fun observeScopesGroupsRowsUnderTheirScope() = runBlocking {
        dao.replaceScopes(mapOf("one" to listOf(row("a")), "two" to listOf(row("b"), row("a"))))
        val rows = dao.observeScopes(listOf("one", "two")).first()
        assertEquals(listOf("one" to "a", "two" to "b", "two" to "a"), rows.map { it.scope to it.item.id })
    }
}
