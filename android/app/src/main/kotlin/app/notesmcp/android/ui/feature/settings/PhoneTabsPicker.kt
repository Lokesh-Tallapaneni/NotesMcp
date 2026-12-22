package app.notesmcp.android.ui.feature.settings

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.state.ToggleableState
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.core.settings.PhoneTabs
import app.notesmcp.android.ui.common.FieldRow
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.CheckboxMark
import app.notesmcp.android.ui.designsystem.components.TouchTarget
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import kotlinx.coroutines.launch

/**
 * The phone bar's tabs: [options] are each tab's wire name and label in the Menu's order, [chosen] the wire names on
 * the bar; [choose] is null while they cannot be changed (offline, view-only key), and [unavailable] says why.
 */
class TabsChoice(
    val options: List<Pair<String, String>>,
    val chosen: List<String>,
    val choose: (suspend (List<String>) -> AppResult<Unit>)?,
    val unavailable: Int? = null
)

/**
 * Ticks not yet confirmed by the server. Each save carries every pick so far (the repository sends them in order), so
 * a second tick made before the first is saved cannot drop it; the server's list shows again once all have answered.
 */
@Stable
internal class TabPicks {
    private var pending by mutableStateOf<List<String>?>(null)
    private var sending by mutableIntStateOf(0)

    fun shown(server: List<String>): List<String> = pending ?: server

    /** The list to save after ticking or clearing [tab]. */
    fun tap(server: List<String>, tab: String): List<String> {
        val now = shown(server)
        val next = if (tab in now) now - tab else now + tab
        pending = next
        sending++
        return next
    }

    fun answered() {
        sending--
        if (sending == 0) pending = null
    }
}

/** Up to four tabs, ticked in two columns; at four the rest cannot be ticked, and the last tab cannot be cleared. */
@Composable
fun PhoneTabsPicker(choice: TabsChoice, modifier: Modifier = Modifier) {
    var error by remember { mutableStateOf<AppError?>(null) }
    var saved by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val picks = remember { TabPicks() }
    val chosen = picks.shown(choice.chosen)
    val choose = choice.choose
    Column(modifier, verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        if (choose == null) {
            val labels = choice.options.filter { it.first in choice.chosen }.joinToString(", ") { it.second }
            FieldRow(stringResource(R.string.phone_tabs_title), labels)
            choice.unavailable?.let { MutedText(stringResource(it)) }
            return@Column
        }
        AppText(stringResource(R.string.phone_tabs_hint), style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
        choice.options.chunked(2).forEach { pair ->
            Row(Modifier.fillMaxWidth()) {
                pair.forEach { (wire, label) ->
                    val on = wire in chosen
                    val locked = if (on) chosen.size == 1 else chosen.size >= PhoneTabs.MAX
                    TouchTarget(
                        onClick = {
                            val next = picks.tap(choice.chosen, wire)
                            scope.launch {
                                error = choose(next).errorOrNull()
                                saved = error == null
                                picks.answered()
                            }
                        },
                        modifier = Modifier.weight(1f),
                        enabled = !locked,
                        role = Role.Checkbox,
                        toggleState = ToggleableState(on),
                        description = label
                    ) {
                        Row(
                            Modifier.fillMaxWidth().padding(vertical = Spacing.xxs),
                            horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            CheckboxMark(on, !locked)
                            AppText(label, color = if (locked) AppTheme.colors.ink3 else AppTheme.colors.ink)
                        }
                    }
                }
                if (pair.size == 1) Spacer(Modifier.weight(1f))
            }
        }
        val status = error?.let { stringResource(R.string.settings_palette_not_saved, it.message()) }
            ?: if (saved) stringResource(R.string.settings_palette_saved) else null
        status?.let {
            AppText(
                it,
                style = AppTheme.type.secondary,
                color = if (error != null) AppTheme.colors.signal else AppTheme.colors.ink3,
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite }
            )
        }
    }
}
