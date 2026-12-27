package app.notesmcp.android.domain.address

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ServerAddressTest {
    private fun valid(input: String, allowInsecure: Boolean = false) =
        (ServerAddress.parse(input, allowInsecure) as AddressResult.Valid).baseUrl

    private fun reason(input: String) = (ServerAddress.parse(input) as AddressResult.Invalid).reason

    @Test
    fun `adds https when there is no scheme`() {
        assertEquals("https://notes.example.com", valid("notes.example.com"))
    }

    @Test
    fun `trims spaces and trailing slashes`() {
        assertEquals("https://notes.example.com", valid("  https://notes.example.com///  "))
    }

    @Test
    fun `removes a pasted api path`() {
        assertEquals("https://notes.example.com", valid("https://notes.example.com/api/v1"))
        assertEquals("https://notes.example.com", valid("https://notes.example.com/api/"))
        assertEquals("https://notes.example.com", valid("https://notes.example.com/API"))
    }

    @Test
    fun `keeps a sub path that is not the api`() {
        assertEquals("https://example.com/notes", valid("https://example.com/notes/api/v1"))
    }

    @Test
    fun `keeps the port`() {
        assertEquals("http://100.64.0.5:8765", valid("http://100.64.0.5:8765"))
    }

    @Test
    fun `lower cases the scheme only`() {
        assertEquals("https://Notes.Example.com", valid("HTTPS://Notes.Example.com"))
    }

    @Test
    fun `empty and blank are refused`() {
        assertEquals(AddressResult.Reason.EMPTY, reason(""))
        assertEquals(AddressResult.Reason.EMPTY, reason("   "))
    }

    @Test
    fun `malformed input is refused`() {
        assertEquals(AddressResult.Reason.MALFORMED, reason("https://exa mple.com"))
        assertEquals(AddressResult.Reason.MALFORMED, reason("https://example.com:99999"))
        assertEquals(AddressResult.Reason.MALFORMED, reason("https://example.com:0"))
        assertEquals(AddressResult.Reason.MALFORMED, reason("https://example.com?x=1"))
        assertEquals(AddressResult.Reason.MALFORMED, reason("ftp://example.com"))
        assertEquals(AddressResult.Reason.MALFORMED, reason("https://"))
    }

    @Test
    fun `plain http is allowed for private hosts`() {
        listOf(
            "http://localhost:8765",
            "http://127.0.0.1:8765",
            "http://10.1.2.3",
            "http://172.16.0.1",
            "http://172.31.255.255",
            "http://192.168.1.10:8765",
            "http://100.64.0.5",
            "http://100.127.255.254",
            "http://mybox.local:8765",
            "http://mybox.tail1a2b.ts.net:8765",
            "http://MyBox.Tail1a2b.TS.net",
            "http://[::1]:8765",
            "http://[fd12:3456::1]:8765",
            "http://[fc00::5]",
            "http://[fe80::1]:8765",
            "http://[febf::1]"
        ).forEach { assertTrue("$it should be allowed", ServerAddress.parse(it) is AddressResult.Valid) }
    }

    @Test
    fun `plain http is refused for public hosts`() {
        listOf(
            "http://notes.example.com",
            "http://8.8.8.8",
            "http://172.15.0.1",
            "http://172.32.0.1",
            "http://100.63.0.1",
            "http://100.128.0.1",
            "http://192.169.1.1",
            "http://localhost.evil.com",
            "http://ts.net",
            "http://box.ts.net.evil.com",
            "http://notts.net",
            "http://[2001:db8::1]",
            "http://[fec0::1]",
            "http://[fe00::1]",
            "http://[::ffff:8.8.8.8]"
        ).forEach { assertEquals("$it", AddressResult.Reason.PLAIN_HTTP_PUBLIC, reason(it)) }
    }

    @Test
    fun `the user can accept the risk for one server`() {
        assertEquals("http://notes.example.com", valid("http://notes.example.com", allowInsecure = true))
    }

    @Test
    fun `plain http flag is set only for http`() {
        assertTrue((ServerAddress.parse("http://localhost") as AddressResult.Valid).isPlainHttp)
        assertFalse((ServerAddress.parse("https://localhost") as AddressResult.Valid).isPlainHttp)
    }
}
