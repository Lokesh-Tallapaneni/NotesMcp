package app.notesmcp.android.domain.outbox

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ProblemTest {
    private val all = listOf(
        Problem.Scope("write"),
        Problem.Refused("held by your rule: no deletes"),
        Problem.ProjectGone,
        Problem.NotFound,
        Problem.Conflict("a view named x already exists"),
        Problem.Invalid("title", "must not be empty"),
        Problem.Invalid(null, "bad"),
        Problem.MaybeExists,
        Problem.ReadOnly,
        Problem.ServerFailed(500)
    )

    @Test
    fun `every problem survives being stored as text`() {
        all.forEach { assertEquals(it, Problem.decode(Problem.encode(it))) }
    }

    @Test
    fun `details that contain colons are kept whole`() {
        val problem = Problem.Refused("rule: hold deletes: really")
        assertEquals(problem, Problem.decode(Problem.encode(problem)))
        val invalid = Problem.Invalid("due", "unrecognized date: 'blah: blah'")
        assertEquals(invalid, Problem.decode(Problem.encode(invalid)))
    }

    @Test
    fun `nothing stored or an unknown code is no problem`() {
        assertNull(Problem.decode(null))
        assertNull(Problem.decode(""))
        assertNull(Problem.decode("   "))
        assertNull(Problem.decode("SOMETHING_NEW:x"))
        assertNull(Problem.decode("SERVER:not-a-status"))
    }
}
