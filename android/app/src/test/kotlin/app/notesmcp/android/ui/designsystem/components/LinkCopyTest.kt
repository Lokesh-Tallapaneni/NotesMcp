package app.notesmcp.android.ui.designsystem.components

import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.withLink
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class LinkCopyTest {
    private val text = buildAnnotatedString {
        append("see ")
        withLink(LinkAnnotation.Url("https://example.com/a")) { append("the page") }
        append(" or ")
        withLink(LinkAnnotation.Clickable("wiki") {}) { append("a note") }
        append(" or mail ")
        withLink(LinkAnnotation.Url("mailto:me@example.com")) { append("me") }
    }

    @Test
    fun aWebLinkGivesItsAddressFromAnyCharacterOfItsLabel() {
        val start = text.text.indexOf("the page")
        (start until start + "the page".length).forEach {
            assertEquals("https://example.com/a", text.linkAddressAt(it))
        }
    }

    @Test
    fun aMailLinkGivesItsAddress() {
        assertEquals("mailto:me@example.com", text.linkAddressAt(text.text.indexOf("me", text.text.indexOf("mail"))))
    }

    @Test
    fun plainTextGivesNothing() {
        assertNull(text.linkAddressAt(0))
        assertNull(text.linkAddressAt(text.text.indexOf(" or ")))
    }

    @Test
    fun anInAppLinkGivesNothingBecauseThereIsNoAddressToCopy() {
        assertNull(text.linkAddressAt(text.text.indexOf("a note")))
    }

    @Test
    fun positionsOutsideTheTextGiveNothing() {
        assertNull(text.linkAddressAt(-1))
        assertNull(text.linkAddressAt(text.length))
    }
}
