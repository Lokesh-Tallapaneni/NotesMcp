package app.notesmcp.android.ui.designsystem.components

import androidx.compose.foundation.border
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.testTag
import androidx.compose.ui.unit.dp
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

private const val CODE_LENGTH = 2
private const val MULTI_SOURCE = 2

/** How many sources are enabled. Rows show a source tag only when there are two or more to tell apart. */
val LocalSourceCount = compositionLocalOf { 0 }

/** How the server's provider registry names a source: "GitHub" and its tag "GH". */
data class SourceLabel(val title: String, val shortCode: String)

/** The enabled sources' labels by source name. */
val LocalSources = compositionLocalOf { emptyMap<String, SourceLabel>() }

/** Whether a row or page should show where an item comes from, given [sourceCount] enabled sources. */
fun showsSourceTag(sourceCount: Int): Boolean = sourceCount >= MULTI_SOURCE

/** The two-letter source code from the server ("GH"); the first two letters of a source it did not list. */
fun sourceCode(source: String, sources: Map<String, SourceLabel>): String =
    sources[source]?.shortCode ?: source.take(CODE_LENGTH).uppercase()

/** The name people read ("GitHub", "Local notes"); the source's own name when the server did not list it. */
fun sourceName(source: String, sources: Map<String, SourceLabel>): String = sources[source]?.title ?: source

/** An item's id as people quote it ("#123", "repo#42"): quiet mono text that is never cut. */
@Composable
fun ItemRef(ref: String, modifier: Modifier = Modifier) {
    AppText(ref, style = AppTheme.type.mono, color = AppTheme.colors.ink3, maxLines = 1, modifier = modifier)
}

/** Mono two-letter box that says where an item comes from. */
@Composable
fun SourceTag(source: String, modifier: Modifier = Modifier) {
    val sources = LocalSources.current
    AppText(
        text = sourceCode(source, sources),
        style = AppTheme.type.mono,
        color = AppTheme.colors.ink2,
        modifier = modifier
            .semantics { contentDescription = sourceName(source, sources) }
            .border(Sizes.hairline, AppTheme.colors.lineStrong, Radii.small)
            .padding(horizontal = Spacing.xs, vertical = 1.dp)
    )
}

/** The mark is silent for TalkBack (the row reads the source's name); tests find it by this tag. */
fun sourceMarkTag(code: String): String = "source-mark:$code"

/** A source's code as the leading mark of its own row; the row's title already names it, so TalkBack skips it. */
@Composable
fun SourceMark(code: String, modifier: Modifier = Modifier) {
    AppText(
        text = code,
        style = AppTheme.type.mono,
        color = AppTheme.colors.ink2,
        modifier = modifier
            .clearAndSetSemantics { testTag = sourceMarkTag(code) }
            .border(Sizes.hairline, AppTheme.colors.lineStrong, Radii.small)
            .padding(horizontal = Spacing.xs, vertical = 1.dp)
    )
}
