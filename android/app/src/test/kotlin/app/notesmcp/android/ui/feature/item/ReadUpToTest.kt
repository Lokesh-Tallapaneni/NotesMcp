package app.notesmcp.android.ui.feature.item

import java.io.ByteArrayInputStream
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Test

class ReadUpToTest {
    private fun stream(size: Int) = ByteArrayInputStream(ByteArray(size) { (it % BYTE_RANGE).toByte() })

    @Test
    fun `a stream shorter than the limit is read whole`() {
        val bytes = stream(10).readUpTo(100)
        assertArrayEquals(ByteArray(10) { it.toByte() }, bytes)
    }

    @Test
    fun `a stream exactly at the limit is read whole`() {
        assertEquals(100, stream(100).readUpTo(100).size)
    }

    @Test
    fun `a longer stream stops at the limit so one byte over can be told from a full read`() {
        assertEquals(101, stream(5_000).readUpTo(101).size)
    }

    @Test
    fun `an empty stream gives no bytes`() {
        assertEquals(0, stream(0).readUpTo(100).size)
    }

    @Test
    fun `a limit larger than the chunk size reads across several chunks without loss`() {
        val source = ByteArray(20_000) { (it % BYTE_RANGE).toByte() }
        assertArrayEquals(source, ByteArrayInputStream(source).readUpTo(30_000))
    }

    private companion object {
        const val BYTE_RANGE = 251
    }
}
