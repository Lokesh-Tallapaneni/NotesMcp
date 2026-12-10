package app.notesmcp.android.domain.format

import org.junit.Assert.assertEquals
import org.junit.Test

class NamesTest {
    @Test
    fun aStoredNameReadsInWords() {
        assertEquals("Review deal", Names.human("review_deal"))
        assertEquals("Company", Names.human("Company"))
        assertEquals("CRM contact", Names.human("CRM_contact"))
    }

    @Test
    fun insideASentenceOnlyALeadingAcronymKeepsItsCapitals() {
        assertEquals("review deal", Names.midSentence("review_deal"))
        assertEquals("job", Names.midSentence("Job"))
        assertEquals("CRM contact", Names.midSentence("CRM_contact"))
    }
}
