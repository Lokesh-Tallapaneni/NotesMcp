package app.notesmcp.android.core.result

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** A refusal written as a sentence is shown without the wire name of the field, as on the web. */
class ValidationTextTest {
    @Test
    fun `a full sentence is shown without its field`() {
        val reason = "A note cannot block a task because a note can never be marked done. Turn it into a task first."
        assertFalse(AppError.Validation("blocker_id", reason).namesField)
    }

    @Test
    fun `a fragment keeps its field`() {
        assertTrue(AppError.Validation("title", "must not be empty").namesField)
        assertTrue(AppError.Validation("title", "Field required").namesField)
    }

    @Test
    fun `no field means nothing to name`() {
        assertFalse(AppError.Validation(null, "must not be empty").namesField)
    }
}
