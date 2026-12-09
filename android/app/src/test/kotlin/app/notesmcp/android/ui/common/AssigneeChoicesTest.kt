package app.notesmcp.android.ui.common

import app.notesmcp.android.domain.model.Person
import app.notesmcp.android.domain.model.ProjectPeople
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class AssigneeChoicesTest {
    private val people = listOf(Person("u-1", "Ana Lima"), Person("u-2", "Sam Okafor", "sam@example.com"))

    @Test
    fun `typing filters the people by name or detail`() {
        assertEquals(listOf("Sam Okafor"), assigneeChoices(ProjectPeople(people), "example").first.map { it.name })
        assertEquals(2, assigneeChoices(ProjectPeople(people), "").first.size)
    }

    @Test
    fun `a project with its own list offers to add a new name`() {
        assertEquals("Rui", assigneeChoices(ProjectPeople(people, canAdd = true), " Rui ").second)
    }

    @Test
    fun `a listed name or a synced project never offers add`() {
        assertNull(assigneeChoices(ProjectPeople(people, canAdd = true), "ana lima").second)
        assertNull(assigneeChoices(ProjectPeople(people, canAdd = false), "Rui").second)
    }

    @Test
    fun `a name longer than the server keeps is not offered`() {
        assertNull(assigneeChoices(ProjectPeople(people, canAdd = true), "x".repeat(MAX_ASSIGNEE + 1)).second)
    }
}
