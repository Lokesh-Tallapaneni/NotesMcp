package app.notesmcp.android.ui.common

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.BasicText
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.rememberCopyText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** The most of a code block's first line a "Copied" note repeats. */
private const val COPIED_CHARS = 60

/** A code block with a Copy button, as on the web: selecting a command by hand is fiddly on a phone. */
@Composable
internal fun CodeBlock(text: String) {
    val colors = AppTheme.colors
    val copy = rememberCopyText()
    val fallback = stringResource(R.string.code_copied_fallback)
    val said = stringResource(R.string.code_copied, copiedLine(text).ifEmpty { fallback })
    val label = stringResource(R.string.code_copy)
    Box(Modifier.fillMaxWidth().clip(Radii.control).background(colors.selected)) {
        Column(
            Modifier.fillMaxWidth()
                .horizontalScroll(rememberScrollState())
                // Room on the right so the Copy button never covers the end of the first line.
                .padding(Spacing.md)
                .padding(end = Sizes.touchTarget)
        ) {
            BasicText(text, style = AppTheme.type.codeBlock.copy(color = colors.ink))
        }
        AppButton(
            stringResource(R.string.action_copy),
            { copy(text, said) },
            Modifier.align(Alignment.TopEnd).semantics { contentDescription = label },
            style = ButtonStyle.QUIET
        )
    }
}

/** What the "Copied" note names: the block's first line, as the web's toast does. */
internal fun copiedLine(text: String): String = text.lineSequence().first().trim().take(COPIED_CHARS)
