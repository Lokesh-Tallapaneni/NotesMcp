package app.notesmcp.android.ui.designsystem.tokens

import androidx.compose.ui.text.ExperimentalTextApi
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.sp
import app.notesmcp.android.R
import app.notesmcp.android.core.settings.Palette

/** Inter for UI text; JetBrains Mono only for code, ids and key hints. Every face is bundled, never downloaded. */
val InterFamily = FontFamily(
    Font(R.font.inter_regular, FontWeight.Normal),
    Font(R.font.inter_medium, FontWeight.Medium),
    Font(R.font.inter_semibold, FontWeight.SemiBold),
    Font(R.font.inter_bold, FontWeight.Bold)
)

val MonoFamily = FontFamily(
    Font(R.font.jetbrains_mono_regular, FontWeight.Normal),
    Font(R.font.jetbrains_mono_medium, FontWeight.Medium)
)

/** A variable font (one file with a weight axis) as the four weights the app uses. */
@OptIn(ExperimentalTextApi::class)
private fun variable(font: Int) = FontFamily(
    listOf(FontWeight.Normal, FontWeight.Medium, FontWeight.SemiBold, FontWeight.Bold).map { weight ->
        Font(font, weight, variationSettings = FontVariation.Settings(FontVariation.weight(weight.weight)))
    }
)

/** Console's faces, as on the web: Inter Tight for the interface, Fraunces titles, IBM Plex Mono labels and figures. */
val InterTightFamily = variable(R.font.inter_tight_variable)
val FrauncesFamily = variable(R.font.fraunces_variable)
val PlexMonoFamily = FontFamily(
    Font(R.font.ibm_plex_mono_regular, FontWeight.Normal),
    Font(R.font.ibm_plex_mono_medium, FontWeight.Medium)
)

/** The web's font roles (`--font-ui`, `--font-display`, `--font-meta`, `--font-num`) for one palette. */
data class Faces(
    val ui: FontFamily = InterFamily,
    val display: FontFamily = ui,
    val meta: FontFamily = ui,
    val num: FontFamily = ui
) {
    companion object {
        fun forPalette(palette: Palette): Faces = when (palette) {
            Palette.CONSOLE -> Faces(
                ui = InterTightFamily,
                display = FrauncesFamily,
                meta = PlexMonoFamily,
                num = PlexMonoFamily
            )
            Palette.GRAPHITE, Palette.PAPER -> Faces()
        }
    }
}

private const val TABULAR = "tnum"

private fun face(
    family: FontFamily,
    size: TextUnit,
    line: TextUnit,
    weight: FontWeight,
    tabular: Boolean = false
) = TextStyle(
    fontFamily = family,
    fontSize = size,
    lineHeight = line,
    fontWeight = weight,
    fontFeatureSettings = if (tabular) TABULAR else null
)

/**
 * The type scale: 12 / 13 / 14 / 16 / 20 / 28 sp, the web roles in ds.css (tests/web/test_design_tokens.py).
 * Every page title is [pageTitle], on a phone too; a dialog's title is 20 sp in the interface face.
 */
data class AppTypography(
    val faces: Faces = Faces(),
    val pageTitle: TextStyle = face(faces.display, 28.sp, 36.sp, FontWeight.Medium),
    val sectionTitle: TextStyle = face(faces.display, 20.sp, 28.sp, FontWeight.Medium),
    val dialogTitle: TextStyle = face(faces.ui, 20.sp, 28.sp, FontWeight.Medium),
    val reading: TextStyle = face(faces.ui, 16.sp, 26.sp, FontWeight.Normal),
    val body: TextStyle = face(faces.ui, 14.sp, 20.sp, FontWeight.Normal),
    val bodyStrong: TextStyle = face(faces.ui, 14.sp, 20.sp, FontWeight.Medium),
    val button: TextStyle = face(faces.ui, 14.sp, 20.sp, FontWeight.Medium),
    /** A chosen tab: 500, as the web's; the sliding mark already says which one. */
    val tabSelected: TextStyle = face(faces.ui, 14.sp, 20.sp, FontWeight.Medium),
    val secondary: TextStyle = face(faces.ui, 13.sp, 20.sp, FontWeight.Normal),
    val caption: TextStyle = face(faces.meta, 12.sp, 16.sp, FontWeight.Normal),
    val captionLabel: TextStyle = face(faces.meta, 12.sp, 16.sp, FontWeight.Medium),
    /** Headings inside a rendered body (Markdown h1/h2, then h3), one level below the page title. */
    val heading: TextStyle = face(faces.display, 20.sp, 28.sp, FontWeight.Medium),
    val subheading: TextStyle = face(faces.display, 16.sp, 24.sp, FontWeight.Medium),
    val stat: TextStyle = face(faces.num, 28.sp, 36.sp, FontWeight.Medium, tabular = true),
    val number: TextStyle = face(faces.ui, 14.sp, 20.sp, FontWeight.Normal, tabular = true),
    val mono: TextStyle = TextStyle(
        fontFamily = MonoFamily,
        fontSize = 12.sp,
        lineHeight = 16.sp,
        fontWeight = FontWeight.Medium
    ),
    val codeBlock: TextStyle = TextStyle(
        fontFamily = MonoFamily,
        fontSize = 14.sp,
        lineHeight = 22.sp,
        fontWeight = FontWeight.Normal
    ),
    val codeInline: TextStyle = TextStyle(fontFamily = MonoFamily, fontSize = 13.sp, fontWeight = FontWeight.Normal)
)
