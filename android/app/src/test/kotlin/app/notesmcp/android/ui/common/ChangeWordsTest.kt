package app.notesmcp.android.ui.common

import app.notesmcp.android.domain.format.ChangeSentence
import app.notesmcp.android.domain.model.Priority
import java.io.File
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Test

/** Due and priority changes read word for word as on the web: what it was, when there was something before. */
class ChangeWordsTest {
    private val xml = File("src/main/res/values/strings.xml").readText()
    private val old = LocalDate.of(2026, 12, 30)
    private val new = LocalDate.of(2027, 1, 10)

    private fun words(name: String) =
        Regex("<string name=\"$name\">(.*?)</string>").find(xml)?.groupValues?.get(1)

    @Test
    fun `the words are the web's`() {
        assertEquals("Due set to %1\$s", words("change_due_set"))
        assertEquals("Due changed from %1\$s to %2\$s", words("change_due_changed_from_to"))
        assertEquals("Due date removed, was %1\$s", words("change_due_removed_was"))
        assertEquals("Priority set to %1\$s", words("change_priority_set"))
        assertEquals("Priority changed from %1\$s to %2\$s", words("change_priority_changed_from_to"))
        assertEquals("Priority removed, was %1\$s", words("change_priority_removed_was"))
    }

    @Test
    fun `a due change picks its words by what was there before`() {
        assertEquals("change_due_set", ChangeSentence.DueChanged(new, first = true).wordsName())
        assertEquals("change_due_changed_from_to", ChangeSentence.DueChanged(new, old).wordsName())
        // Only the time moved, or the old value could not be read: a day beside itself would say nothing.
        assertEquals("change_due_changed_to", ChangeSentence.DueChanged(new, new).wordsName())
        assertEquals("change_due_changed_to", ChangeSentence.DueChanged(new).wordsName())
        assertEquals("change_due_changed", ChangeSentence.DueChanged(null).wordsName())
        assertEquals("change_due_removed_was", ChangeSentence.DueRemoved(old).wordsName())
        assertEquals("change_due_removed", ChangeSentence.DueRemoved().wordsName())
    }

    @Test
    fun `a priority change picks its words by what was there before`() {
        assertEquals("change_priority_set", ChangeSentence.PriorityChanged(Priority.HIGH).wordsName())
        assertEquals(
            "change_priority_changed_from_to",
            ChangeSentence.PriorityChanged(Priority.HIGH, Priority.LOW).wordsName()
        )
        assertEquals("change_priority_changed", ChangeSentence.PriorityChanged(null).wordsName())
        assertEquals("change_priority_removed_was", ChangeSentence.PriorityRemoved(Priority.HIGH).wordsName())
        assertEquals("change_priority_removed", ChangeSentence.PriorityRemoved().wordsName())
    }

    private fun ChangeSentence.wordsName(): String =
        app.notesmcp.android.R.string::class.java.fields.first { it.getInt(null) == valueRes() }.name
}
