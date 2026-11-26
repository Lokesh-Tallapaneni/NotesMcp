package app.notesmcp.android.ui.designsystem.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** A bordered surface: the card used for grouped content. */
@Composable
fun Panel(
    modifier: Modifier = Modifier,
    padding: PaddingValues = PaddingValues(Spacing.lg),
    content: @Composable ColumnScope.() -> Unit
) {
    Column(
        modifier = modifier
            .clip(Radii.panel)
            .background(AppTheme.colors.surface)
            .border(Sizes.hairline, AppTheme.colors.line, Radii.panel)
            .padding(padding),
        content = content
    )
}

/** A 1 dp divider in the line colour. */
@Composable
fun Divider(modifier: Modifier = Modifier) {
    Box(modifier.fillMaxWidth().height(Sizes.hairline).background(AppTheme.colors.line))
}

/** Pill-shaped chip. When [onClick] is set it is tappable; [selected] fills it with ink. */
@Composable
fun Chip(
    label: String,
    modifier: Modifier = Modifier,
    selected: Boolean = false,
    onClick: (() -> Unit)? = null,
    trailing: String? = null,
    /** What TalkBack reads instead of the label, for a chip whose tap does something else ("Remove tag #x"). */
    description: String? = null
) {
    val colors = AppTheme.colors
    val source = remember { MutableInteractionSource() }
    val pressed = source.pressed()
    val fill by animateColorAsState(
        if (selected || pressed) colors.ink else colors.surface,
        Motion.feedback(),
        label = "chipFill"
    )
    val text = if (selected || pressed) colors.onInk else colors.ink
    // The count sits on ink when selected, where the quiet grey would be unreadable.
    val trailingColor = if (selected || pressed) colors.onInk else colors.ink3
    val body: @Composable () -> Unit = {
        Row(
            modifier = Modifier
                .heightIn(min = Sizes.touchTarget - 16.dp)
                .clip(Radii.control)
                .background(fill)
                .border(Sizes.hairline, colors.lineCtl, Radii.control)
                .padding(horizontal = Spacing.md),
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
            verticalAlignment = Alignment.CenterVertically
        ) {
            AppText(label, style = AppTheme.type.secondary, color = text, maxLines = 1)
            if (trailing != null) AppText(trailing, style = AppTheme.type.secondary, color = trailingColor)
        }
    }
    if (onClick ==
        null
    ) {
        Box(modifier) { body() }
    } else {
        TouchTarget(onClick, modifier, role = Role.Button, interactionSource = source, description = description) {
            body()
        }
    }
}

/** Round avatar for a person (initials) or a square one for an agent (mono). */
@Composable
fun Avatar(initials: String, isAgent: Boolean, modifier: Modifier = Modifier) {
    val colors = AppTheme.colors
    Box(
        modifier = modifier
            .size(24.dp)
            .clip(if (isAgent) Radii.small else CircleShape)
            .background(if (isAgent) colors.agentBg else colors.selected),
        contentAlignment = Alignment.Center
    ) {
        AppText(
            text = initials,
            style = (if (isAgent) AppTheme.type.mono else AppTheme.type.caption).copy(fontWeight = FontWeight.SemiBold),
            color = if (isAgent) colors.agent else colors.ink2
        )
    }
}

/** Badge that marks something created offline and not yet sent. */
@Composable
fun PendingBadge(modifier: Modifier = Modifier, label: String = "Pending") {
    val colors = AppTheme.colors
    AppText(
        text = label,
        style = AppTheme.type.caption.copy(fontWeight = FontWeight.Medium),
        color = colors.wait,
        modifier = modifier
            .clip(Radii.small)
            .background(colors.waitSoft)
            .border(Sizes.hairline, colors.wait, Radii.small)
            .padding(horizontal = 6.dp, vertical = 1.dp)
    )
}

/** Count shown after a tab label or in a nav row. Uses tabular figures so widths do not jump. */
@Composable
fun CountText(count: Int, modifier: Modifier = Modifier, color: Color = AppTheme.colors.ink3) {
    AppText(count.toString(), modifier, AppTheme.type.number, color)
}
