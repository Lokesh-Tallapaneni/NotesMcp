package app.notesmcp.android.domain.format

import app.notesmcp.android.core.result.RecordRuleError
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class RecordBreaksTest {
    private fun error(path: String, rule: String, expected: String? = null, options: List<String> = emptyList()) =
        RecordRuleError(path, rule, expected, null, options)

    @Test
    fun `each break is said under the field it belongs to, and the rest is said once`() {
        val breaks = RecordBreaks.split(
            listOf(
                error("stage", "one_of", options = listOf("new", "won")),
                error("contacts[2]", "reference_not_found"),
                error("stage", "required"),
                error("extra", "unknown_field")
            ),
            setOf("stage", "contacts")
        )
        assertEquals(
            mapOf(
                "stage" to "Stage must be one of: new, won. Stage is required.",
                "contacts" to "Contacts points at a record that does not exist."
            ),
            breaks.byField
        )
        assertEquals("Extra is not a field of this type.", breaks.loose)
    }

    @Test
    fun `a record that breaks nothing has nothing to say`() {
        val breaks = RecordBreaks.split(emptyList(), setOf("stage"))
        assertEquals(emptyMap<String, String>(), breaks.byField)
        assertNull(breaks.loose)
    }
}
