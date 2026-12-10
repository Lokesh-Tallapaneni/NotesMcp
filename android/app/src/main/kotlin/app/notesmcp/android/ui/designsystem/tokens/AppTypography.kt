package app.notesmcp.android.ui.designsystem.tokens

import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.sp
import app.notesmcp.android.R

/** Inter for all UI text; JetBrains Mono only for code, ids and key hints. Both are bundled, never downloaded. */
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

private const val TABULAR = "tnum"

private fun inter(size: TextUnit, line: TextUnit, weight: FontWeight, tabular: Boolean = false) = TextStyle(
    fontFamily = InterFamily,
    fontSize = size,
    lineHeight = line,
    fontWeight = weight,
    fontFeatureSettings = if (tabular) TABULAR else null
)

/** The type scale: 12 / 13 / 14 / 16 / 20 / 28 sp. Nothing in the app is smaller than 12 sp. */
data class AppTypography(
    val pageTitle: TextStyle = inter(28.sp, 36.sp, FontWeight.SemiBold),
    val pageTitleCompact: TextStyle = inter(24.sp, 32.sp, FontWeight.SemiBold),
    val sectionTitle: TextStyle = inter(20.sp, 28.sp, FontWeight.SemiBold),
    val dialogTitle: TextStyle = inter(18.sp, 24.sp, FontWeight.SemiBold),
    val reading: TextStyle = inter(16.sp, 26.sp, FontWeight.Normal),
    val body: TextStyle = inter(14.sp, 20.sp, FontWeight.Normal),
    val bodyStrong: TextStyle = inter(14.sp, 20.sp, FontWeight.Medium),
    val button: TextStyle = inter(14.sp, 20.sp, FontWeight.Medium),
    val tabSelected: TextStyle = inter(14.sp, 20.sp, FontWeight.SemiBold),
    val secondary: TextStyle = inter(13.sp, 20.sp, FontWeight.Normal),
    val caption: TextStyle = inter(12.sp, 16.sp, FontWeight.Normal),
    val captionLabel: TextStyle = inter(12.sp, 20.sp, FontWeight.Medium),
    /** Headings inside a rendered body (Markdown h1/h2, then h3), one level below the page title. */
    val heading: TextStyle = inter(20.sp, 28.sp, FontWeight.Medium),
    val subheading: TextStyle = inter(16.sp, 24.sp, FontWeight.Medium),
    val stat: TextStyle = inter(28.sp, 36.sp, FontWeight.SemiBold, tabular = true),
    val number: TextStyle = inter(14.sp, 20.sp, FontWeight.Normal, tabular = true),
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
