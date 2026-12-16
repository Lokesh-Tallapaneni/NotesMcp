package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.notes.notesContent
import java.time.LocalDate
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Notes hides its filter behind the funnel, as Tasks does, and a note's date always shows on its title line. */
@RunWith(AndroidJUnit4::class)
class NotesFunnelAndDateTest {
    @get:Rule
    val rule = createComposeRule()

    private val long = "word ".repeat(80)
    private val notes = listOf(
        NoteSummary("n1", "Trip plan", long, "2026-11-12T09:00:00Z", "local", false, false, false)
    )

    private fun show(filter: String = "", filtering: Boolean = false) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            Box(Modifier.width(320.dp)) {
                LazyColumn { notesContent(notes, LocalDate.of(2026, 11, 20), filter, {}, {}, filtering = filtering) }
            }
        }
    }

    @Test
    fun theFilterBoxIsHiddenUntilTheFunnelOpensIt() {
        show()
        rule.onNodeWithText("Filter notes").assertDoesNotExist()
    }

    @Test
    fun theFunnelOpensTheFilterBox() {
        show(filtering = true)
        rule.onNodeWithText("Filter notes").assertIsDisplayed()
    }

    @Test
    fun aFilterInUseStaysVisibleSoTheListIsNeverSilentlyNarrowed() {
        show(filter = "trip")
        rule.onNodeWithText("trip").assertIsDisplayed()
    }

    @Test
    fun aLongPreviewNeverPushesTheDateOutOfSight() {
        show()
        rule.onNodeWithText("Nov 12").assertIsDisplayed()
    }
}
