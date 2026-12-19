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
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.error
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.state.ToggleableState
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import app.notesmcp.android.R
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
    label: String? = null
) {
    val colors = AppTheme.colors
    val track by animateColorAsState(if (checked) colors.ink else colors.lineStrong, Motion.feedback(), label = "track")
    val travel = SWITCH_WIDTH - SWITCH_KNOB - SWITCH_INSET * 2
    val knobX by animateDpAsState(
        targetValue = if (checked) SWITCH_INSET + travel else SWITCH_INSET,
        animationSpec = Motion.movement(reduced = AppTheme.reduceMotion),
        label = "knob"
    )
    TouchTarget(
        { onCheckedChange(!checked) },
        modifier,
        enabled,
        Role.Switch,
        toggleState = ToggleableState(checked),
        description = label
    ) {
        SwitchTrack(track, knobX, enabled)
    }
}

/**
 * A label and a switch where the whole row (at least 56 dp tall) is the switch: one target, read as the label
 * with on or off, so a small track is never the only place to tap. A [hint] under the label is part of the target.
 */
@Composable
fun SwitchRow(
    label: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    hint: String? = null
) {
    val colors = AppTheme.colors
    val track by animateColorAsState(if (checked) colors.ink else colors.lineStrong, Motion.feedback(), label = "track")
    val travel = SWITCH_WIDTH - SWITCH_KNOB - SWITCH_INSET * 2
    val knobX by animateDpAsState(
        targetValue = if (checked) SWITCH_INSET + travel else SWITCH_INSET,
        animationSpec = Motion.movement(reduced = AppTheme.reduceMotion),
        label = "knob"
    )
    TouchTarget(
        { onCheckedChange(!checked) },
        modifier.fillMaxWidth(),
        enabled,
        Role.Switch,
        toggleState = ToggleableState(checked),
        description = label
    ) {
        Row(
            Modifier.fillMaxWidth().heightIn(min = Sizes.listRow),
            horizontalArrangement = Arrangement.spacedBy(Spacing.md),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column(
                Modifier.weight(1f).padding(vertical = Spacing.xs),
                verticalArrangement = Arrangement.spacedBy(Spacing.xs)
            ) {
                // Only the label dims when off: the hint often says why, so it stays readable.
                AppText(label, modifier = Modifier.disabledLook(enabled))
                hint?.let { AppText(it, style = AppTheme.type.secondary, color = colors.ink3) }
            }
            SwitchTrack(track, knobX, enabled)
        }
    }
}

@Composable
private fun SwitchTrack(track: Color, knobX: Dp, enabled: Boolean) {
    Box(
        Modifier
            .disabledLook(enabled)
            .size(SWITCH_WIDTH, SWITCH_HEIGHT)
            .clip(CircleShape)
            .background(track)
    ) {
        Box(
            Modifier
                .offset(x = knobX, y = (SWITCH_HEIGHT - SWITCH_KNOB) / 2)
                .size(SWITCH_KNOB)
                .clip(CircleShape)
                .background(AppTheme.colors.surface)
        )
    }
}

/** Square checkbox with a drawn tick. [label] is what TalkBack reads for it, with checked or not checked. */
@Composable
fun AppCheckbox(
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    label: String? = null
) {
    TouchTarget(
        { onCheckedChange(!checked) },
        modifier,
        enabled,
        Role.Checkbox,
        toggleState = ToggleableState(checked),
        description = label
    ) { CheckboxMark(checked, enabled) }
}

/**
 * A checkbox with its words: the whole row toggles it, and TalkBack reads it once, as the label (and [hint]) with
 * checked or not checked. Use it wherever a checkbox has visible text beside it.
 */
@Composable
fun CheckboxRow(
    label: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    hint: String? = null
) {
    TouchTarget(
        { onCheckedChange(!checked) },
        modifier.fillMaxWidth(),
        enabled,
        Role.Checkbox,
        toggleState = ToggleableState(checked),
        description = listOfNotNull(label, hint).joinToString(". ")
    ) {
        Row(
            Modifier.fillMaxWidth().padding(vertical = Spacing.xxs),
            horizontalArrangement = Arrangement.spacedBy(Spacing.md),
            verticalAlignment = Alignment.CenterVertically
        ) {
            CheckboxMark(checked, enabled)
            Column(Modifier.weight(1f)) {
                AppText(label)
                hint?.let { AppText(it, style = AppTheme.type.secondary, color = AppTheme.colors.ink3) }
            }
        }
    }
}

/** The drawn box of [AppCheckbox], for a row that is itself the checkbox (its label is part of the target). */
@Composable
fun CheckboxMark(checked: Boolean, enabled: Boolean = true) {
    val colors = AppTheme.colors
    val fill by animateColorAsState(if (checked) colors.ink else colors.surface, Motion.feedback(), label = "box")
    Box(
        Modifier
            .disabledLook(enabled)
            .size(BOX_SIZE)
            .clip(Radii.small)
            .background(fill)
            .border(Sizes.hairline, if (checked) colors.ink else colors.lineStrong, Radii.small),
        contentAlignment = Alignment.Center
    ) {
        if (checked) AppIcon(app.notesmcp.android.R.drawable.ic_check, tint = colors.onInk, size = 14.dp)
    }
}

/** Round radio button. [label] is what TalkBack reads for it, with selected or not selected. */
@Composable
fun AppRadio(
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    label: String? = null
) {
    val colors = AppTheme.colors
    TouchTarget(onClick, modifier, enabled, Role.RadioButton, selected = selected, description = label) {
        Box(
            Modifier
                .disabledLook(enabled)
                .size(BOX_SIZE)
                .clip(CircleShape)
                .background(colors.surface)
                .border(Sizes.hairline, if (selected) colors.ink else colors.lineStrong, CircleShape),
            contentAlignment = Alignment.Center
        ) {
            if (selected) Box(Modifier.size(10.dp).clip(CircleShape).background(colors.ink))
        }
    }
}

/**
 * Labelled single-line text field: 44 dp tall, ink focus border, optional error line under it.
 * [focusRequester] lets the screen put the cursor in it (capture sheet, filter). [announceError] reads a new error
 * aloud as it appears, for errors that come back from a save rather than from typing.
 */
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
    focusRequester: FocusRequester? = null,
    announceError: Boolean = false,
    /** Drawn at the end inside the box (a clear button); its slot is kept so the field never changes height. */
    trailing: (@Composable () -> Unit)? = null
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
    var typed by remember { mutableStateOf(TextFieldValue(value, TextRange(value.length))) }
    // Text the screen replaced (a picked @ mention) puts the cursor after it, not at the old offset.
    val field = if (typed.text == value) typed else TextFieldValue(value, TextRange(value.length))
    Column(modifier, verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        if (label != null) AppText(label, style = AppTheme.type.secondary, color = colors.ink2)
        BasicTextField(
            value = field,
            onValueChange = { next ->
                typed = next
                if (next.text != field.text) onValueChange(next.text)
            },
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
                        .heightIn(min = if (singleLine) Sizes.control else Sizes.control * 3)
                        .clip(Radii.control)
                        .background(colors.surface)
                        .border(if (focused) Sizes.focusRing else Sizes.hairline, borderColor, Radii.control)
                        .padding(
                            start = Spacing.md,
                            end = if (trailing != null) 0.dp else Spacing.md,
                            top = if (singleLine) 0.dp else Spacing.sm,
                            bottom = if (singleLine) 0.dp else Spacing.sm
                        ),
                    contentAlignment = if (singleLine) Alignment.CenterStart else Alignment.TopStart
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.weight(1f)) {
                            if (value.isEmpty()) AppText(placeholder, style = textStyle, color = colors.ink3)
                            inner()
                        }
                        trailing?.invoke()
                    }
                }
            },
            modifier = Modifier.fillMaxWidth()
                .then(if (focusRequester != null) Modifier.focusRequester(focusRequester) else Modifier)
                .semantics {
                    // TalkBack reads the label with the text, and the error as a field error.
                    (label ?: placeholder.ifBlank { null })?.let { contentDescription = it }
                    error?.let { error(it) }
                }
        )
        if (error != null) {
            AppText(
                error,
                modifier = if (announceError) Modifier.semantics { liveRegion = LiveRegionMode.Polite } else Modifier,
                style = AppTheme.type.secondary,
                color = colors.signal
            )
        }
    }
}

/** Row with a leading control and a label; the whole row toggles, as on the web. */
@Composable
fun LabeledRow(label: String, modifier: Modifier = Modifier, trailing: @Composable () -> Unit) {
    Row(
        modifier.fillMaxWidth().padding(vertical = Spacing.xs),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppText(label, modifier = Modifier.weight(1f))
        trailing()
    }
}

/**
 * A settings row: label on the left, the current value and a chevron on the right, the whole row one 48 dp target.
 * Reads as something to tap, unlike centred text in a box.
 */
@Composable
fun ValueRow(
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    value: String? = null,
    /** The row opens a list of choices here, so it shows a down arrow, not the > of a row that opens a page. */
    opensMenu: Boolean = false
) {
    TouchTarget(onClick, modifier.fillMaxWidth(), role = Role.Button) {
        Row(
            Modifier.fillMaxWidth().heightIn(min = Sizes.touchTarget),
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
            verticalAlignment = Alignment.CenterVertically
        ) {
            AppText(label, modifier = Modifier.weight(1f))
            if (value != null) AppText(value, color = AppTheme.colors.ink3, maxLines = 1)
            val arrow = if (opensMenu) R.drawable.ic_chevron_down else R.drawable.ic_chevron_right
            AppIcon(arrow, tint = AppTheme.colors.ink3)
        }
    }
}

/**
 * A row in a menu sheet: icon (when there is one) and label left-aligned, the whole row one 48 dp target. [selected]
 * marks the current choice with the selection tint and a check, as the web's open dropdown does.
 */
@Composable
fun MenuItem(
    label: String,
    iconRes: Int?,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    selected: Boolean = false
) {
    TouchTarget(onClick, modifier.fillMaxWidth().semantics { this.selected = selected }, role = Role.Button) {
        Row(
            Modifier.fillMaxWidth()
                .heightIn(min = Sizes.touchTarget)
                .clip(Radii.control)
                .background(if (selected) AppTheme.colors.selected else Color.Transparent)
                .padding(horizontal = Spacing.xs),
            horizontalArrangement = Arrangement.spacedBy(Spacing.md),
            verticalAlignment = Alignment.CenterVertically
        ) {
            if (iconRes != null) AppIcon(iconRes, tint = AppTheme.colors.ink2, size = Sizes.statusIcon)
            AppText(label, modifier = Modifier.weight(1f))
            if (selected) AppIcon(R.drawable.ic_check, tint = AppTheme.colors.ink, size = Sizes.statusIcon)
        }
    }
}

/** A small heading over a group of [MenuItem]s ("Edit", "Organise", "Schedule"). */
@Composable
fun MenuGroupTitle(text: String, modifier: Modifier = Modifier) {
    AppText(
        text,
        modifier.padding(top = Spacing.sm).semantics { heading() },
        style = AppTheme.type.secondary,
        color = AppTheme.colors.ink3
    )
}
