package app.notesmcp.android.ui.feature.connect

import org.junit.Assert.assertEquals
import org.junit.Test

class QrScannerTest {
    @Test
    fun `a connect link fills in the address and the key`() {
        val text = "notesmcp://connect?url=http%3A%2F%2F192.0.2.10%3A8765&key=nmcp_AbC123.sec-ret_9"
        assertEquals(ScanResult.Link("http://192.0.2.10:8765", "nmcp_AbC123.sec-ret_9"), interpretScan(text))
    }

    @Test
    fun `anything else is not ours`() {
        listOf(null, "", "https://example.com", "notesmcp://item/abc", "notesmcp://connect?evil=1", "WIFI:S:x;;")
            .forEach { assertEquals(it.toString(), ScanResult.NotOurs, interpretScan(it)) }
    }

    @Test
    fun `a key that is not a NotesMCP key is refused`() {
        assertEquals(ScanResult.NotOurs, interpretScan("notesmcp://connect?url=http%3A%2F%2Fa.b&key=notakey"))
    }
}
