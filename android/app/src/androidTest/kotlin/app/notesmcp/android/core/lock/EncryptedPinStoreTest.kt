package app.notesmcp.android.core.lock

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import java.io.File
import java.time.Instant
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class EncryptedPinStoreTest {
    private val record = PinRecord("hash-value", "salt-value", 2, Instant.ofEpochMilli(1_700_000_000_000))
    private lateinit var context: Context

    @Before
    fun clean() {
        context = ApplicationProvider.getApplicationContext()
        wipe()
    }

    @After
    fun cleanAfter() = wipe()

    private fun wipe() {
        EncryptedPinStore(context).write(null)
        context.deleteSharedPreferences("app_pin")
    }

    private fun prefsText(): String =
        File(context.applicationInfo.dataDir, "shared_prefs").listFiles().orEmpty().joinToString("\n") { it.readText() }

    @Test
    fun aRecordComesBackFromANewInstanceAndIsNotInPlainText() {
        EncryptedPinStore(context).write(record)
        assertEquals(record, EncryptedPinStore(context).read())
        assertFalse("the PIN hash was stored in clear text", "hash-value" in prefsText())
    }

    @Test
    fun aRecordFromTheOldPlainFileMovesOnceAndTheOldFileIsGone() {
        SharedPrefsPinStore(context.getSharedPreferences("app_pin", Context.MODE_PRIVATE)).write(record)
        assertEquals(record, EncryptedPinStore(context).read())
        assertFalse(File(context.applicationInfo.dataDir, "shared_prefs/app_pin.xml").exists())
        assertEquals(record, EncryptedPinStore(context).read())
    }

    @Test
    fun clearingRemovesThePin() {
        val store = EncryptedPinStore(context)
        store.write(record)
        store.write(null)
        assertNull(EncryptedPinStore(context).read())
    }
}
