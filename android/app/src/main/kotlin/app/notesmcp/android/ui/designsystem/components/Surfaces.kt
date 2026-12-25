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
import androidx.compose.foundation.layout.calculateStartPadding
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import app.notesmcp.android.R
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
    val padded = padding.calculateStartPadding(LocalLayoutDirection.current) > 0.dp
    Column(
        modifier = modifier
            .clip(Radii.panel)
            .background(AppTheme.colors.surface)
            .border(Sizes.hairline, AppTheme.colors.line, Radii.panel)
            .padding(padding)
    ) {
        if (padded) InsetApplied { content() } else content()
    }
}

/**
 * The side margin a page-level row (a hint, a label and its value) adds of its own: the page's on a page, none inside
 * a dialog, a sheet or a card, which already have theirs, so the row lines up with the title above it.
 */
val LocalRowInset = compositionLocalOf { Spacing.lg }

/** Marks [content] as already inside a container's side margin. */
@Composable
fun InsetApplied(content: @Composable () -> Unit) {
    CompositionLocalProvider(LocalRowInset provides 0.dp, content = content)
}

/** A 1 dp divider in the line colour. */
@Composable
fun Divider(modifier: Modifier = Modifier) {
    Box(modifier.fillMaxWidth().height(Sizes.hairline).background(AppTheme.colors.line))
}

/**
 * Pill-shaped chip. When [onClick] is set it is tappable; [selected] fills it with ink and is said by a screen reader
 * (null, the default, for a chip that is not a choice, which says nothing about being selected). With [onRemove] it
 * ends in an x that is a second button of its own (an input chip): the x is drawn 16 dp but takes a 48 dp target, so
 * the chip's layout is 48 dp tall around its 32 dp pill.
 */
@Composable
fun Chip(
    label: String,
    modifier: Modifier = Modifier,
    selected: Boolean? = null,
    onClick: (() -> Unit)? = null,
    trailing: String? = null,
    /** What TalkBack reads instead of the label, for a chip whose tap does something else ("Remove tag #x"). */
    description: String? = null,
    onRemove: (() -> Unit)? = null,
    /** What TalkBack reads for the x ("Remove tag #x"). */
    removeDescription: String? = null
) {
    val colors = AppTheme.colors
    val source = remember { MutableInteractionSource() }
    val filled = source.pressed() || selected == true
    val fill by animateColorAsState(
        if (filled) colors.ink else colors.surface,
        Motion.feedback(),
        label = "chipFill"
    )
    val text = if (filled) colors.onInk else colors.ink
    // The count sits on ink when selected, where the quiet grey would be unreadable.
    val trailingColor = if (filled) colors.onInk else colors.ink3
    val body: @Composable () -> Unit = {
        Row(
            modifier = Modifier
                .heightIn(min = Sizes.touchTarget - 16.dp)
                .clip(Radii.control)
                .background(fill)
                .border(Sizes.hairline, colors.lineCtl, Radii.control)
                .padding(start = Spacing.md, end = if (onRemove != null) Spacing.lg else Spacing.md),
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
            verticalAlignment = Alignment.CenterVertically
        ) {
            AppText(label, style = AppTheme.type.secondary, color = text, maxLines = 1)
            if (trailing != null) AppText(trailing, style = AppTheme.type.secondary, color = trailingColor)
            if (onRemove != null) {
                // With the row's gap, the x sits centred in a 48 dp slot of its own: its target never covers the label.
                AppIcon(
                    R.drawable.ic_close,
                    Modifier.padding(start = REMOVE_SLOT_GAP),
                    tint = trailingColor,
                    size = REMOVE_ICON
                )
            }
        }
    }
    val pill: @Composable (Modifier) -> Unit = { at ->
        if (onClick == null) {
            Box(at) { body() }
        } else {
            TouchTarget(
                onClick,
                at,
                role = Role.Button,
                interactionSource = source,
                selected = selected,
                description = description,
                pressFeedback = false
            ) {
                body()
            }
        }
    }
    if (onRemove == null) {
        pill(modifier)
        return
    }
    Box(modifier.heightIn(min = Sizes.touchTarget), contentAlignment = Alignment.CenterStart) {
        // The x's 48 dp target ends with the pill and is centred on the drawn x (16 dp of padding plus half of 16 dp).
        pill(Modifier)
        TouchTarget(
            onRemove,
            Modifier.align(Alignment.CenterEnd).size(Sizes.touchTarget),
            description = removeDescription,
            showFocusRing = true
        ) {}
    }
}

private val REMOVE_ICON = 16.dp

/** Added to the row's 8 dp gap so the x has 16 dp each side: 16 + 16 + 16 = the 48 dp target. */
private val REMOVE_SLOT_GAP = 8.dp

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
fun PendingBadge(modifier: Modifier = Modifier, label: String = stringResource(R.string.row_pending_badge)) {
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
