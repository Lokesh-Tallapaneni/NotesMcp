package app.notesmcp.android.di

import android.content.Context
import android.content.ContextWrapper
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.data.local.AppDatabase
import app.notesmcp.android.data.local.ItemEntity
import app.notesmcp.android.data.repository.LocalDataWiper
import java.io.File
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/** What a signed-out account leaves in the phone's files, which its tables do not show. */
@RunWith(AndroidJUnit4::class)
class SignedOutDataTest {
    private val context: Context = ApplicationProvider.getApplicationContext()

    private fun onDisk(name: String, text: String): Boolean = listOf("", "-wal")
        .map { File(context.getDatabasePath(name).path + it) }
        .any { it.exists() && it.readBytes().toString(Charsets.ISO_8859_1).contains(text) }

    @Test
    fun signingOutLeavesNoTitleInTheDatabaseFiles() {
        val id = "wipe-test"
        val container = AccountContainer(AppContainer(context), id, AccountFiles.of(context, id))
        val database = AccountContainer::class.java.getDeclaredMethod("getDatabase").apply { isAccessible = true }
            .invoke(container) as AppDatabase
        val wiper = AccountContainer::class.java.getDeclaredField("wiper").apply { isAccessible = true }
            .get(container) as LocalDataWiper
        try {
            runBlocking {
                database.itemDao().savePending(
                    ItemEntity(
                        id = "a",
                        title = "quarterly layoff plan",
                        isTask = false,
                        done = false,
                        dueAt = null,
                        projectName = null,
                        source = "local",
                        priority = null,
                        updatedAt = "2026-12-27T00:00:00Z",
                        pending = false,
                        syncedAt = 0
                    ),
                    null,
                    emptyList()
                )
                assertTrue("the title was stored", onDisk("notesmcp_$id.db", "quarterly layoff plan"))
                wiper.wipe()
            }
            assertFalse(onDisk("notesmcp_$id.db", "quarterly layoff plan"))
        } finally {
            database.close()
            context.deleteDatabase("notesmcp_$id.db")
            listOf("settings_$id", "notesmcp_session_$id").forEach(context::deleteSharedPreferences)
        }
    }

    @Test
    fun theFirstAccountsFilesGoOnceItHasLeftThePhone() {
        val phone = Phone(context, "notesmcp.db", "notesmcp_b.db", "notesmcp_c.db", "other.db")
        AccountFiles.deleteLeftOver(phone, setOf("b"))
        assertEquals(listOf("notesmcp.db", "notesmcp_c.db"), phone.deleted)
    }

    @Test
    fun theFirstAccountsFilesStayWhileItIsHere() {
        val phone = Phone(context, "notesmcp.db", "notesmcp_b.db")
        AccountFiles.deleteLeftOver(phone, setOf(AccountFiles.FIRST))
        assertEquals(listOf("notesmcp_b.db"), phone.deleted)
    }

    /** A phone with these databases, whose files are listed as deleted and never touched. */
    private class Phone(real: Context, private vararg val databases: String) : ContextWrapper(real) {
        val deleted = mutableListOf<String>()

        override fun databaseList(): Array<String> = arrayOf(*databases)

        override fun deleteDatabase(name: String): Boolean = deleted.add(name)

        override fun deleteSharedPreferences(name: String): Boolean = true

        override fun getCacheDir(): File = File(super.getCacheDir(), "signed-out-test")
    }
}
