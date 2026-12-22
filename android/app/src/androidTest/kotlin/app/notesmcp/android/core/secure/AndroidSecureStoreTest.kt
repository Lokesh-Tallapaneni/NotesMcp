package app.notesmcp.android.core.secure

import android.content.Context
import androidx.security.crypto.MasterKey
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import java.security.KeyStore
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class AndroidSecureStoreTest {
    private val session =
        StoredSession(
            "https://notes.example.com",
            "nmcp_ab.secret",
            "ab",
            "Phone",
            "write",
            "person",
            "Asia/Kolkata",
            false
        )
    private lateinit var context: Context

    @Before
    fun clean() {
        context = ApplicationProvider.getApplicationContext()
        AndroidSecureStore(context).clear()
    }

    @After
    fun cleanAfter() {
        AndroidSecureStore(context).clear()
    }

    @Test
    fun startsEmpty() {
        assertNull(AndroidSecureStore(context).read())
    }

    @Test
    fun savedSessionComesBackFromANewInstance() {
        AndroidSecureStore(context).save(session)
        assertEquals(session, AndroidSecureStore(context).read())
    }

    @Test
    fun clearRemovesEverything() {
        val store = AndroidSecureStore(context)
        store.save(session)
        store.clear()
        assertNull(store.read())
        assertNull(AndroidSecureStore(context).read())
    }

    @Test
    fun theKeyIsNotInThePlainFile() {
        AndroidSecureStore(context).save(session)
        val dir = java.io.File(context.applicationInfo.dataDir, "shared_prefs")
        val text = dir.listFiles().orEmpty().joinToString("\n") { it.readText() }
        check("nmcp_ab.secret" !in text) { "the key was stored in clear text" }
        check("notes.example.com" !in text) { "the address was stored in clear text" }
    }

    @Test
    fun aFileWhoseKeyIsGoneStartsSignedOutInsteadOfCrashing() {
        // What a device-to-device copy or a damaged Keystore leaves: the file without its key.
        AndroidSecureStore(context).save(session)
        KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
            .deleteEntry(MasterKey.DEFAULT_MASTER_KEY_ALIAS)
        val store = AndroidSecureStore(context)
        assertNull(store.read())
        store.save(session)
        assertEquals(session, AndroidSecureStore(context).read())
    }
}
