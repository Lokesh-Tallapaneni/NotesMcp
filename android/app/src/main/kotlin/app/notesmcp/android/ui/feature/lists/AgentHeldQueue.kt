package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.HeldMessage
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.LocalCloseDialog
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** A group chat's id starts with this; its name is added to who a message is between. */
private const val GROUP_PREFIX = "group:"

/** The longest reason the server takes. */
private const val REASON_MAX = 500

/**
 * What the Waiting for you queue can do with a held message. While [enabled] is false (another action is on its way)
 * nothing that sends can be tapped, so no tap is silently dropped.
 */
internal class HeldActions(
    val onSend: (List<HeldMessage>) -> Unit,
    val onDecline: (HeldMessage) -> Unit,
    val onOpen: (String) -> Unit,
    val enabled: Boolean = true
)

/** The held message whose Don't send is open, kept by id: it survives a rotation and closes once it is gone. */
internal class DeclineTarget(private val id: MutableState<String?>, private val held: List<HeldMessage>) {
    val message: HeldMessage? get() = id.value?.let { open -> held.firstOrNull { it.messageId == open } }

    fun open(message: HeldMessage) {
        id.value = message.messageId
    }

    fun close() {
        id.value = null
    }
}

@Composable
internal fun rememberDeclineTarget(held: List<HeldMessage>): DeclineTarget =
    DeclineTarget(rememberSaveable { mutableStateOf<String?>(null) }, held)

/** Every agent message waiting for you, across chats, above the chat list, as on the web. */
internal fun LazyListScope.heldQueue(held: List<HeldMessage>, actions: HeldActions) {
    if (held.isEmpty()) return
    item(key = "held-head", contentType = "held-head") { QueueHeader(held, actions) }
    items(held.size, key = { "held:${held[it].messageId}" }, contentType = { "held" }) { index ->
        HeldRow(held[index], actions)
    }
}

@Composable
private fun QueueHeader(held: List<HeldMessage>, actions: HeldActions) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = Spacing.lg).heightIn(min = Sizes.touchTarget),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppText(
            stringResource(R.string.agents_queue_title, held.size),
            Modifier.weight(1f).semantics { heading() },
            style = AppTheme.type.captionLabel,
            color = AppTheme.colors.wait
        )
        if (held.size > 1) {
            AppButton(
                stringResource(R.string.agents_queue_send_all, held.size),
                { actions.onSend(held) },
                style = ButtonStyle.QUIET,
                enabled = actions.enabled
            )
        }
    }
}

@Composable
private fun HeldRow(held: HeldMessage, actions: HeldActions) {
    Column(
        Modifier.fillMaxWidth()
            .padding(horizontal = Spacing.lg, vertical = Spacing.xs)
            .background(AppTheme.colors.waitSoft, Radii.small)
            .padding(Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.xs)
    ) {
        // Tapping who it is between opens the chat it was written in.
        AppButton(
            if (held.chatId.startsWith(GROUP_PREFIX)) {
                stringResource(R.string.agents_queue_where_group, held.author, held.to, held.chatTitle)
            } else {
                stringResource(R.string.agents_chat_between, held.author, held.to)
            },
            { actions.onOpen(held.chatId) },
            style = ButtonStyle.LINK
        )
        AppText(held.body, style = AppTheme.type.body, maxLines = 2)
        if (held.hopLimit) AppText(stringResource(R.string.chat_hop_limit), style = AppTheme.type.caption)
        Row(horizontalArrangement = Arrangement.spacedBy(Spacing.xs)) {
            AppButton(
                stringResource(R.string.agents_chat_send),
                { actions.onSend(listOf(held)) },
                style = ButtonStyle.PRIMARY,
                enabled = actions.enabled
            )
            AppButton(
                stringResource(R.string.agents_chat_dont_send),
                { actions.onDecline(held) },
                style = ButtonStyle.QUIET
            )
        }
    }
}

/**
 * Don't send asks why; the reason, if any, reaches [author] so it does not try the same again. Its confirm waits
 * while [enabled] is false, keeping the reason, rather than closing on a decline that would not be sent.
 */
@Composable
internal fun DeclineDialog(
    author: String,
    to: String,
    enabled: Boolean,
    onDismiss: () -> Unit,
    onDecline: (String) -> Unit
) {
    var reason by rememberSaveable { mutableStateOf("") }
    AppDialog(stringResource(R.string.agents_decline_title, author, to), onDismiss) {
        AppTextField(
            reason,
            { reason = it.take(REASON_MAX) },
            label = stringResource(R.string.agents_decline_reason, author),
            singleLine = false
        )
        val close = LocalCloseDialog.current ?: onDismiss
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Spacing.sm, Alignment.End)) {
            AppButton(stringResource(R.string.action_cancel), close, style = ButtonStyle.QUIET)
            AppButton(
                stringResource(R.string.agents_chat_dont_send),
                {
                    onDecline(reason.trim())
                    onDismiss()
                },
                style = ButtonStyle.PRIMARY,
                enabled = enabled
            )
        }
    }
}
