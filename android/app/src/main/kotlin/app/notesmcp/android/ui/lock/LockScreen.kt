package app.notesmcp.android.ui.lock

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.core.lock.PinCheck
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.asHeading
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import kotlinx.coroutines.launch

/** How the locked app is opened: the phone's screen lock, the app's PIN, or choosing that PIN first. */
enum class LockMode { SCREEN_LOCK, ENTER_PIN, SET_PIN }

/** Shown instead of the app while it is locked. It reveals nothing from the account. */
@Composable
fun LockScreen(
    mode: LockMode,
    onUnlock: () -> Unit,
    modifier: Modifier = Modifier,
    onCheckPin: suspend (String) -> PinCheck = { PinCheck.Right },
    onSetPin: (String) -> Unit = {}
) {
    Column(
        modifier.fillMaxSize().background(AppTheme.colors.bg).padding(Spacing.xl),
        verticalArrangement = Arrangement.spacedBy(Spacing.lg, Alignment.CenterVertically),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        AppText(stringResource(R.string.lock_title), Modifier.asHeading(), style = AppTheme.type.pageTitleCompact)
        when (mode) {
            LockMode.SCREEN_LOCK -> {
                AppText(stringResource(R.string.lock_body), color = AppTheme.colors.ink2)
                AppButton(stringResource(R.string.lock_unlock), onUnlock, style = ButtonStyle.PRIMARY)
            }
            LockMode.ENTER_PIN -> EnterPin(onCheckPin)
            LockMode.SET_PIN -> {
                AppText(stringResource(R.string.lock_set_pin_body), color = AppTheme.colors.ink2)
                PinSetup(onSetPin, Modifier.widthIn(max = Sizes.contentMaxWidth))
            }
        }
    }
}

@Composable
private fun EnterPin(onCheckPin: suspend (String) -> PinCheck) {
    // In memory only: a lock secret never goes into the saved-state Bundle.
    var pin by remember { mutableStateOf("") }
    var result by remember { mutableStateOf<PinCheck?>(null) }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val field = remember { FocusRequester() }
    // The keyboard is up when the lock shows, so a PIN can be typed straight away.
    LaunchedEffect(Unit) { field.requestFocus() }
    val unlock = {
        if (!busy && pin.isNotEmpty()) {
            scope.launch {
                busy = true
                result = onCheckPin(pin)
                busy = false
                pin = ""
            }
        }
    }
    AppText(stringResource(R.string.lock_pin_body), color = AppTheme.colors.ink2)
    Column(Modifier.widthIn(max = Sizes.contentMaxWidth), verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
        PinField(
            pin,
            { pin = it },
            stringResource(R.string.pin_label),
            error = result?.let { pinError(it) },
            onDone = { unlock() },
            focusRequester = field
        )
        AppButton(
            stringResource(R.string.lock_unlock),
            { unlock() },
            style = ButtonStyle.PRIMARY,
            enabled = !busy && pin.isNotEmpty(),
            loading = busy
        )
    }
}

@Composable
private fun pinError(check: PinCheck): String? = when (check) {
    PinCheck.Right -> null
    is PinCheck.Wrong -> if (check.triesLeft == 0) {
        stringResource(R.string.lock_pin_wrong_last)
    } else {
        pluralStringResource(R.plurals.lock_pin_wrong, check.triesLeft, check.triesLeft)
    }
    is PinCheck.Wait -> stringResource(
        R.string.lock_pin_wait,
        DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT).withZone(ZoneId.systemDefault()).format(check.until)
    )
}
