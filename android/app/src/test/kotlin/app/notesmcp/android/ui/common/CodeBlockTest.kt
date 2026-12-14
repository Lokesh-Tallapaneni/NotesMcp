package app.notesmcp.android.ui.common

import org.junit.Assert.assertEquals
import org.junit.Test

/** The "Copied" note names a code block by its first line, in the web's words. */
class CodeBlockTest {
    @Test
    fun theNoteNamesTheFirstLine() {
        assertEquals("npm run build", copiedLine("  npm run build  \nnpm test"))
    }

    @Test
    fun aLongFirstLineIsCut() {
        assertEquals("x".repeat(60), copiedLine("x".repeat(90)))
    }

    @Test
    fun aBlankFirstLineGivesNothingSoTheNoteSaysCode() {
        assertEquals("", copiedLine("\nmake"))
    }
}
