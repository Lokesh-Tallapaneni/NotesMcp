package app.notesmcp.android.ui.designsystem.components

import androidx.compose.foundation.border
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes

private val CODES = mapOf("azure" to "AZ", "github" to "GH", "todoist" to "TD", "notion" to "NT", "local" to "MD")
private const val CODE_LENGTH = 2
private const val MULTI_SOURCE = 2

/** How many sources are enabled. Rows show a source tag only when there are two or more to tell apart. */
val LocalSourceCount = compositionLocalOf { 0 }

/** Whether a row or page should show where an item comes from, given [sourceCount] enabled sources. */
fun showsSourceTag(sourceCount: Int): Boolean = sourceCount >= MULTI_SOURCE

/** The two-letter source code: AZ, GH, TD, NT, MD for local notes, else the first two letters. */
fun sourceCode(source: String): String = CODES[source] ?: source.take(CODE_LENGTH).uppercase()

/** Friendly source name: "Local notes", "GitHub" and so on. */
fun sourceName(source: String): String = when (source) {
    "azure" -> "Azure DevOps"
    "github" -> "GitHub"
    "todoist" -> "Todoist"
    "notion" -> "Notion"
    "local" -> "Local notes"
    else -> source
}

/** Mono two-letter box that says where an item comes from. */
@Composable
fun SourceTag(source: String, modifier: Modifier = Modifier) {
    AppText(
        text = sourceCode(source),
        style = AppTheme.type.mono,
        color = AppTheme.colors.ink2,
        modifier = modifier
            .semantics { contentDescription = sourceName(source) }
            .border(Sizes.hairline, AppTheme.colors.lineStrong, Radii.small)
            .padding(horizontal = 5.dp, vertical = 1.dp)
    )
}
