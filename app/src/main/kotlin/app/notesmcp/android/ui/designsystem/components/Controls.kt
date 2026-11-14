package app.notesmcp.android.ui.designsystem.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

private val SWITCH_WIDTH = 48.dp
private val SWITCH_HEIGHT = 28.dp
private val SWITCH_KNOB = 20.dp
private val SWITCH_INSET = 4.dp
private val BOX_SIZE = 20.dp

/** On/off switch: 48 by 28 track, the knob slides in 120 ms (colour only when reduced motion is on). */
@Composable
fun AppSwitch(
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
) {
    val colors = AppTheme.colors
    val track by animateColorAsState(if (checked) colors.ink else colors.lineStrong, Motion.feedback(), label = "track")
    val travel = SWITCH_WIDTH - SWITCH_KNOB - SWITCH_INSET * 2
    val knobX by animateDpAsState(
        targetValue = if (checked) SWITCH_INSET + travel else SWITCH_INSET,
        animationSpec = Motion.movement(reduced = AppTheme.reduceMotion),
        label = "knob",
    )
    TouchTarget({ onCheckedChange(!checked) }, modifier, enabled, Role.Switch) {
        Box(
            Modifier
                .disabledLook(enabled)
                .size(SWITCH_WIDTH, SWITCH_HEIGHT)
                .clip(CircleShape)
                .background(track),
        ) {
            Box(
                Modifier
                    .offset(x = knobX, y = (SWITCH_HEIGHT - SWITCH_KNOB) / 2)
                    .size(SWITCH_KNOB)
                    .clip(CircleShape)
                    .background(colors.surface),
            )
        }
    }
}

/** Square checkbox with a drawn tick. */
@Composable
fun AppCheckbox(
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
) {
    val colors = AppTheme.colors
    val fill by animateColorAsState(if (checked) colors.ink else colors.surface, Motion.feedback(), label = "box")
    TouchTarget({ onCheckedChange(!checked) }, modifier, enabled, Role.Checkbox) {
        Box(
            Modifier
                .disabledLook(enabled)
                .size(BOX_SIZE)
                .clip(Radii.small)
                .background(fill)
                .border(Sizes.hairline, if (checked) colors.ink else colors.lineStrong, Radii.small),
            contentAlignment = Alignment.Center,
        ) {
            if (checked) AppIcon(app.notesmcp.android.R.drawable.ic_check, tint = colors.onInk, size = 14.dp)
        }
    }
}

/** Round radio button. */
@Composable
fun AppRadio(
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
) {
    val colors = AppTheme.colors
    TouchTarget(onClick, modifier, enabled, Role.RadioButton) {
        Box(
            Modifier
                .disabledLook(enabled)
                .size(BOX_SIZE)
                .clip(CircleShape)
                .background(colors.surface)
                .border(Sizes.hairline, if (selected) colors.ink else colors.lineStrong, CircleShape),
            contentAlignment = Alignment.Center,
        ) {
            if (selected) Box(Modifier.size(10.dp).clip(CircleShape).background(colors.ink))
        }
    }
}

/** Labelled single-line text field: 44 dp tall, ink focus border, optional error line under it. */
@Composable
fun AppTextField(
    value: String,
    onValueChange: (String) -> Unit,
    modifier: Modifier = Modifier,
    label: String? = null,
    placeholder: String = "",
    error: String? = null,
    enabled: Boolean = true,
    singleLine: Boolean = true,
    mono: Boolean = false,
    keyboardOptions: KeyboardOptions = KeyboardOptions.Default,
    keyboardActions: KeyboardActions = KeyboardActions.Default,
    visualTransformation: VisualTransformation = VisualTransformation.None,
) {
    val colors = AppTheme.colors
    val source = remember { MutableInteractionSource() }
    val focused by source.collectIsFocusedAsState()
    val borderColor = when {
        error != null -> colors.signal
        focused -> colors.ink
        else -> colors.lineCtl
    }
    val textStyle = (if (mono) AppTheme.type.mono else AppTheme.type.body).copy(color = colors.ink)
    Column(modifier, verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        if (label != null) AppText(label, style = AppTheme.type.secondary, color = colors.ink2)
        BasicTextField(
            value = value,
            onValueChange = onValueChange,
            enabled = enabled,
            singleLine = singleLine,
            textStyle = textStyle,
            cursorBrush = SolidColor(colors.ink),
            keyboardOptions = keyboardOptions,
            keyboardActions = keyboardActions,
            visualTransformation = visualTransformation,
            interactionSource = source,
            decorationBox = { inner ->
                Box(
                    Modifier
                        .disabledLook(enabled)
                        .fillMaxWidth()
                        .height(if (singleLine) Sizes.control else Sizes.control * 3)
                        .clip(Radii.control)
                        .background(colors.surface)
                        .border(if (focused) Sizes.focusRing else Sizes.hairline, borderColor, Radii.control)
                        .padding(horizontal = Spacing.md, vertical = if (singleLine) 0.dp else Spacing.sm),
                    contentAlignment = if (singleLine) Alignment.CenterStart else Alignment.TopStart,
                ) {
                    if (value.isEmpty()) AppText(placeholder, style = textStyle, color = colors.ink3)
                    inner()
                }
            },
            modifier = Modifier.fillMaxWidth(),
        )
        if (error != null) AppText(error, style = AppTheme.type.secondary, color = colors.signal)
    }
}

/** Row with a leading control and a label; the whole row toggles, as on the web. */
@Composable
fun LabeledRow(label: String, modifier: Modifier = Modifier, trailing: @Composable () -> Unit) {
    Row(
        modifier.fillMaxWidth().padding(vertical = Spacing.xs),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        AppText(label, modifier = Modifier.weight(1f))
        trailing()
    }
}
