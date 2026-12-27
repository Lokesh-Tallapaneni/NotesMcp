package app.notesmcp.android.core.device

import org.junit.Assert.assertEquals
import org.junit.Test

class DeviceNameTest {
    @Test
    fun `the name set on the phone comes first`() {
        assertEquals("Work phone", phoneName(" Work phone ", "Google", "Pixel 8"))
    }

    @Test
    fun `without one it is the maker and the model, the maker once`() {
        assertEquals("Google Pixel 8", phoneName(null, "Google", "Pixel 8"))
        assertEquals("Xiaomi 13", phoneName("  ", "xiaomi", "Xiaomi 13"))
        assertEquals("Samsung SM-S911B", phoneName("", "samsung", "SM-S911B"))
    }

    @Test
    fun `a long name is cut to what the server keeps`() {
        assertEquals(60, phoneName("x".repeat(80), "Google", "Pixel 8").length)
    }
}
