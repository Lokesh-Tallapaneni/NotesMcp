package app.notesmcp.android.ui.lock

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import app.notesmcp.android.R
import app.notesmcp.android.core.lock.PIN_MAX_LENGTH
import app.notesmcp.android.core.lock.PIN_MIN_LENGTH
import app.notesmcp.android.core.lock.isValidPin
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.tokens.Spacing

private val PIN_KEYBOARD = KeyboardOptions(keyboardType = KeyboardType.NumberPassword)

/** One PIN field: digits only, never shown, at most [PIN_MAX_LENGTH] long. */
@Composable
fun PinField(value: String, onValueChange: (String) -> Unit, label: String, error: String? = null) {
    AppTextField(
        value,
        { typed -> onValueChange(typed.filter { it in '0'..'9' }.take(PIN_MAX_LENGTH)) },
        label = label,
        error = error,
        keyboardOptions = PIN_KEYBOARD,
        visualTransformation = PasswordVisualTransformation()
    )
}

/** Choose a new app PIN: typed twice, so a slip of the finger does not lock you out. */
@Composable
fun PinSetup(onSave: (String) -> Unit, modifier: Modifier = Modifier, saveLabel: String? = null) {
    var pin by rememberSaveable { mutableStateOf("") }
    var again by rememberSaveable { mutableStateOf("") }
    var tried by rememberSaveable { mutableStateOf(false) }
    val tooShort = !isValidPin(pin)
    val differs = again != pin
    Column(modifier, verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
        PinField(
            pin,
            { pin = it },
            stringResource(R.string.pin_new),
            error = if (tried && tooShort) stringResource(R.string.pin_length, PIN_MIN_LENGTH, PIN_MAX_LENGTH) else null
        )
        PinField(
            again,
            { again = it },
            stringResource(R.string.pin_again),
            error = if (tried && !tooShort && differs) stringResource(R.string.pin_mismatch) else null
        )
        AppButton(saveLabel ?: stringResource(R.string.pin_save), {
            tried = true
            if (!tooShort && !differs) onSave(pin)
        }, style = ButtonStyle.PRIMARY)
    }
}
