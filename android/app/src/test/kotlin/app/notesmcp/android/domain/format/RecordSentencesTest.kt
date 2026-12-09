package app.notesmcp.android.domain.format

import app.notesmcp.android.core.result.RecordRuleError
import org.junit.Assert.assertEquals
import org.junit.Test

class RecordSentencesTest {
    private fun error(
        path: String,
        rule: String,
        expected: String? = null,
        received: String? = null,
        options: List<String> = emptyList()
    ) = RecordRuleError(path, rule, expected, received, options)

    @Test
    fun `a missing required field says it is required`() {
        assertEquals("Salary is required.", RecordSentences.say(error("salary", "required")))
    }

    @Test
    fun `a wrong type names the type with the right article`() {
        assertEquals("Salary must be a number.", RecordSentences.say(error("salary", "type", "number")))
        assertEquals("Count must be an integer.", RecordSentences.say(error("count", "type", "integer")))
        assertEquals("Extra must be a value.", RecordSentences.say(error("extra", "type", "a value")))
    }

    @Test
    fun `an enum lists what is allowed`() {
        val sentence = RecordSentences.say(error("status", "one_of", options = listOf("applied", "offer")))
        assertEquals("Status must be one of: applied, offer.", sentence)
    }

    @Test
    fun `limits say how far the value may go`() {
        assertEquals("Salary must be at least 1.", RecordSentences.say(error("salary", "minimum", "1")))
        assertEquals("Salary must be at most 9.", RecordSentences.say(error("salary", "maximum", "9")))
        assertEquals("Title needs at least 3 characters.", RecordSentences.say(error("title", "min_length", "3")))
        assertEquals("Title needs at least 1 character.", RecordSentences.say(error("title", "min_length", "1")))
        assertEquals("Tags can have at most 1 item.", RecordSentences.say(error("tags", "max_items", "1")))
        assertEquals("Tags needs at least 2 items.", RecordSentences.say(error("tags", "min_items", "2")))
        assertEquals("Title can have at most 5 characters.", RecordSentences.say(error("title", "max_length", "5")))
        assertEquals("Tags needs at least 2 items.", RecordSentences.say(error("tags", "min_items", "2")))
        assertEquals("Tags can have at most 4 items.", RecordSentences.say(error("tags", "max_items", "4")))
    }

    @Test
    fun `references say what went wrong with the pointed at record`() {
        assertEquals(
            "Company points at a record that does not exist.",
            RecordSentences.say(error("company", "reference_not_found"))
        )
        assertEquals(
            "Company must point at a Company record.",
            RecordSentences.say(error("company", "reference_wrong_type", "Company"))
        )
    }

    @Test
    fun `a nested or listed path reads as one name`() {
        assertEquals("Address city is required.", RecordSentences.say(error("address.city", "required")))
        assertEquals("Tags must be a text.", RecordSentences.say(error("tags[2]", "type", "text")))
        assertEquals("Start date is required.", RecordSentences.say(error("start_date", "required")))
    }

    @Test
    fun `a rule the phone does not know still reads as a sentence`() {
        assertEquals("Salary: odd_rule (expected 5).", RecordSentences.say(error("salary", "odd_rule", "5")))
        assertEquals("Salary: odd_rule.", RecordSentences.say(error("salary", "odd_rule")))
    }

    @Test
    fun `an empty path names the record`() {
        assertEquals("Record is required.", RecordSentences.say(error("", "required")))
    }

    @Test
    fun `the new field kinds say what a valid value looks like`() {
        assertEquals(
            "Closes must be a real date and time, such as 2026-12-09 09:30 or “fri 3pm”.",
            RecordSentences.say(error("closes", "datetime"))
        )
        assertEquals(
            "Site must be a web address starting with http:// or https://.",
            RecordSentences.say(error("site", "url"))
        )
        assertEquals(
            "Contact must be an email address, such as name@example.com.",
            RecordSentences.say(error("contact", "email"))
        )
        assertEquals("Price must be an amount such as 12.50.", RecordSentences.say(error("price", "money")))
        assertEquals("Price must use EUR.", RecordSentences.say(error("price", "currency", "EUR")))
    }
}
