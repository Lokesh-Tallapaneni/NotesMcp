package app.notesmcp.android.data.repository

import app.notesmcp.android.data.remote.ApiKeyDto
import app.notesmcp.android.data.remote.ApiKeysDto
import app.notesmcp.android.domain.model.ConnectedKey
import app.notesmcp.android.domain.model.KeyKind
import app.notesmcp.android.domain.model.KeyScope
import org.junit.Assert.assertEquals
import org.junit.Test

class ConnectedKeysTest {
    private fun key(prefix: String, used: String?, revoked: String? = null, expired: Boolean = false) =
        ApiKeyDto(prefix, "Key $prefix", "admin", "person", used, revoked, expired)

    @Test
    fun `only keys that still work are listed, the most recently used first and never-used last`() {
        val listed = connectedKeys(
            ApiKeysDto(
                listOf(
                    key("old", "2026-12-01T10:00:00+00:00"),
                    key("gone", "2026-12-18T10:00:00+00:00", revoked = "2026-12-18T11:00:00+00:00"),
                    key("never", null),
                    key("late", "2026-12-18T09:00:00+00:00", expired = true),
                    key("new", "2026-12-18T10:00:00+00:00")
                )
            )
        )
        assertEquals(listOf("new", "old", "never"), listed.map { it.prefix })
        assertEquals(KeyKind.PERSON, listed.first().kind)
        assertEquals(KeyScope.ADMIN, listed.first().scope)
    }

    @Test
    fun `a phone that signed in with the password is told apart from one paired with the QR code`() {
        val signedIn = ApiKeyDto("p1", ConnectedKey.SIGNED_IN_PHONE_LABEL, "admin", "person", null, null, false)
        val paired = ApiKeyDto("p2", "Phone", "admin", "person", null, null, false)
        val listed = connectedKeys(ApiKeysDto(listOf(signedIn, paired))).associateBy { it.prefix }
        assertEquals(true, listed.getValue("p1").signedInWithPassword)
        assertEquals(false, listed.getValue("p2").signedInWithPassword)
    }
}
