package app.notesmcp.android.domain.attachment

import org.junit.Assert.assertEquals
import org.junit.Test

class AttachmentKindsTest {
    @Test
    fun `images pdf markdown and text are recognised by name or type`() {
        assertEquals(AttachmentKind.IMAGE, AttachmentKinds.of("photo.JPG", ""))
        assertEquals(AttachmentKind.IMAGE, AttachmentKinds.of("scan", "image/png"))
        assertEquals(AttachmentKind.PDF, AttachmentKinds.of("spec.pdf", "application/octet-stream"))
        assertEquals(AttachmentKind.MARKDOWN, AttachmentKinds.of("readme.md", ""))
        assertEquals(AttachmentKind.TEXT, AttachmentKinds.of("data.csv", ""))
        assertEquals(AttachmentKind.TEXT, AttachmentKinds.of("Main.kt", ""))
        assertEquals(AttachmentKind.TEXT, AttachmentKinds.of("payload", "application/json"))
    }

    @Test
    fun `html svg and xml are never treated as images or documents`() {
        assertEquals(AttachmentKind.MARKUP, AttachmentKinds.of("page.html", "text/html"))
        assertEquals(AttachmentKind.MARKUP, AttachmentKinds.of("icon.svg", "image/svg+xml"))
        assertEquals(AttachmentKind.MARKUP, AttachmentKinds.of("innocent.png", "image/svg+xml"))
        assertEquals(AttachmentKind.MARKUP, AttachmentKinds.of("feed", "application/xml"))
        assertEquals(AttachmentKind.MARKUP, AttachmentKinds.of("index.HTM", ""))
    }

    @Test
    fun `office files archives and unknown files get the file card`() {
        assertEquals(AttachmentKind.OTHER, AttachmentKinds.of("report.docx", ""))
        assertEquals(AttachmentKind.OTHER, AttachmentKinds.of("archive.zip", "application/zip"))
        assertEquals(AttachmentKind.OTHER, AttachmentKinds.of("blob.bin", ""))
        assertEquals(AttachmentKind.OTHER, AttachmentKinds.of("noextension", ""))
    }

    @Test
    fun `huge images are sampled down to the side limit`() {
        assertEquals(1, AttachmentKinds.sampleSize(1200, 900))
        assertEquals(2, AttachmentKinds.sampleSize(4000, 3000))
        assertEquals(8, AttachmentKinds.sampleSize(12000, 100))
    }

    @Test
    fun `cache file names cannot escape their folder`() {
        assertEquals("_.._secret", AttachmentKinds.safeFileName("/../secret"))
        assertEquals("a_b_c.txt", AttachmentKinds.safeFileName("a/b\\c.txt"))
        assertEquals("env", AttachmentKinds.safeFileName("..env"))
        assertEquals("file", AttachmentKinds.safeFileName(""))
    }
}
