package app.notesmcp.android.ui.designsystem.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** Look of a button. Primary is the one main action on a screen; quiet has no border. */
/** [LINK] reads as a link: no fill or border, underlined text ("Open project"). */
enum class ButtonStyle { DEFAULT, PRIMARY, QUIET, DANGER, LINK }

/** The design system button: 44 dp tall with a 48 dp tap target, weight 500, 1 dp press offset, 50% when disabled. */
@Composable
fun AppButton(
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    style: ButtonStyle = ButtonStyle.DEFAULT,
    enabled: Boolean = true,
    iconRes: Int? = null,
    fillWidth: Boolean = false,
    loading: Boolean = false
) {
    val colors = AppTheme.colors
    val source = remember { MutableInteractionSource() }
    val pressed = source.pressed()
    val primary = style == ButtonStyle.PRIMARY
    val fill by animateColorAsState(
        targetValue = when {
            pressed && primary -> colors.accentHover
            primary -> colors.accent
            pressed -> colors.selected
            style == ButtonStyle.QUIET || style == ButtonStyle.LINK -> Color.Transparent
            else -> colors.surface
        },
        animationSpec = Motion.feedback(),
        label = "buttonFill"
    )
    val content = when {
        primary -> colors.onAccent
        style == ButtonStyle.DANGER -> colors.signal
        else -> colors.ink
    }
    val border = when (style) {
        ButtonStyle.QUIET, ButtonStyle.LINK -> Color.Transparent
        ButtonStyle.PRIMARY -> colors.accent
        ButtonStyle.DANGER -> colors.signal
        ButtonStyle.DEFAULT -> colors.lineCtl
    }
    TouchTarget(
        onClick,
        modifier,
        enabled && !loading,
        Role.Button,
        source,
        pressFeedback = false,
        showFocusRing = false
    ) {
        Row(
            modifier = Modifier
                .pressOffset(pressed)
                .disabledLook(enabled && !loading)
                .heightIn(min = Sizes.control)
                .then(if (fillWidth) Modifier.fillMaxWidth() else Modifier)
                .defaultMinSize(minWidth = 64.dp)
                .focusRing(source, Radii.control)
                .clip(Radii.control)
                .background(fill)
                .border(Sizes.hairline, border, Radii.control)
                .padding(horizontal = Spacing.md),
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm, Alignment.CenterHorizontally),
            verticalAlignment = Alignment.CenterVertically
        ) {
            if (loading) {
                Spinner(color = content)
            } else if (iconRes != null) {
                AppIcon(iconRes, tint = content)
            }
            val text = if (style == ButtonStyle.LINK) {
                AppTheme.type.button.copy(textDecoration = TextDecoration.Underline)
            } else {
                AppTheme.type.button
            }
            AppText(label, style = text, color = content, maxLines = 1)
        }
    }
}
