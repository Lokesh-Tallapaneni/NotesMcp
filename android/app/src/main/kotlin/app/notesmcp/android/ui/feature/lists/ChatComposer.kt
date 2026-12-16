package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.unit.dp
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.reachableMembers
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatMember
import app.notesmcp.android.ui.designsystem.components.AppIcon
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.Divider
import app.notesmcp.android.ui.designsystem.components.TouchTarget
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** One line of the @ list: an agent of the chat, or [ALL] for everyone in it. */
data class MentionSuggestion(val name: String, val member: ChatMember?) {
    companion object {
        val ALL = MentionSuggestion("all", null)
    }
}

/** The name being typed after an @ at the end of [draft]: the @ starts a word and no space follows it yet. */
internal fun mentionQuery(draft: String): String? {
    val at = draft.lastIndexOf('@')
    if (at < 0 || at > 0 && !draft[at - 1].isWhitespace()) return null
    return draft.substring(at + 1).takeIf { word -> word.none { it.isWhitespace() } }
}

/** The chat's agents whose name starts with what follows the @, then @all when the chat has more than one. */
internal fun mentionSuggestions(members: List<ChatMember>, draft: String): List<MentionSuggestion> {
    val query = mentionQuery(draft) ?: return emptyList()
    val agents = members.filter { it.name.startsWith(query, ignoreCase = true) }.map { MentionSuggestion(it.name, it) }
    val all = MentionSuggestion.ALL.takeIf { members.size > 1 && it.name.startsWith(query, ignoreCase = true) }
    return agents + listOfNotNull(all)
}

/** The title being typed after the last "[[" of [draft], until it is closed or the line ends. */
internal fun linkQuery(draft: String): String? {
    val open = draft.lastIndexOf("[[")
    if (open < 0) return null
    return draft.substring(open + 2).takeIf { typed -> typed.none { it == ']' || it == '\n' } }
}

/** [draft] with the title being typed replaced by "[[title]] ". */
internal fun completeLink(draft: String, title: String): String =
    draft.substring(0, draft.lastIndexOf("[[")) + "[[$title]] "

/** [draft] with the @word being typed replaced by "@[name] ". */
internal fun completeMention(draft: String, name: String): String =
    draft.substring(0, draft.lastIndexOf('@')) + "@$name "

/**
 * The box at the foot of a chat: the @ suggestions above it while a name is typed, the message being replied to,
 * then the text and Send. On a phone Enter is a new line and Send sends, so a long message is easy to write.
 */
@Composable
internal fun ChatComposer(state: AgentChatState, onEvent: (ChatEvent) -> Unit, modifier: Modifier = Modifier) {
    val chat = state.chat ?: return
    Column(modifier.fillMaxWidth()) {
        Divider()
        state.suggestions.forEach { suggestion ->
            SuggestionRow(suggestion) { onEvent(ChatEvent.Mention(suggestion.name)) }
        }
        NoteSuggestions(state.notes) { onEvent(ChatEvent.LinkNote(it.title)) }
        state.replyTo?.let { ReplyBar(it.author, preview(it.body)) { onEvent(ChatEvent.CancelReply) } }
        Row(
            Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
            verticalAlignment = Alignment.Bottom
        ) {
            AppTextField(
                value = state.draft,
                onValueChange = { onEvent(ChatEvent.Typed(it)) },
                modifier = Modifier.weight(1f),
                placeholder = placeholder(state),
                enabled = reachableMembers(chat).isNotEmpty(),
                singleLine = false,
                keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences)
            )
            SendButton(state.draft.isNotBlank() && reachableMembers(chat).isNotEmpty()) { onEvent(ChatEvent.Send) }
        }
    }
}

/** A round icon Send, so the message box keeps the width a text button took. */
@Composable
private fun SendButton(enabled: Boolean, onSend: () -> Unit) {
    val colors = AppTheme.colors
    TouchTarget(onSend, enabled = enabled, description = stringResource(R.string.agents_chat_send)) {
        Box(
            Modifier.size(SEND_SIZE).background(if (enabled) colors.accent else colors.lineStrong, CircleShape),
            contentAlignment = Alignment.Center
        ) {
            AppIcon(R.drawable.ic_send, tint = colors.onAccent, size = SEND_ICON)
        }
    }
}

private val SEND_SIZE = 40.dp
private val SEND_ICON = 20.dp

/** "Message Planner", "Send queues it while Planner works", or why nobody can get a message. */
@Composable
private fun placeholder(state: AgentChatState): String {
    val chat = state.chat ?: return ""
    if (reachableMembers(chat).isEmpty()) {
        val gone = chat.members.singleOrNull()?.takeIf { chat.kind == ChatKind.DIRECT }
        return gone?.let { stringResource(R.string.agents_chat_removed, it.name) }
            ?: stringResource(R.string.agents_chat_no_agents_left)
    }
    val busy = chat.members.singleOrNull()?.takeIf { it.state == AgentState.WORKING }
    return if (busy != null) {
        stringResource(R.string.agents_chat_queues_while, busy.name)
    } else {
        stringResource(R.string.agents_chat_message_to, chat.title)
    }
}

@Composable
private fun SuggestionRow(suggestion: MentionSuggestion, onPick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth()
            .heightIn(min = Sizes.touchTarget)
            .clickable(onClick = onPick)
            .padding(horizontal = Spacing.lg, vertical = Spacing.xs),
        horizontalArrangement = Arrangement.spacedBy(Spacing.md),
        verticalAlignment = Alignment.CenterVertically
    ) {
        suggestion.member?.state?.let { AgentStateMark(it) }
        AppText("@${suggestion.name}", style = AppTheme.type.bodyStrong)
        val detail = suggestion.member?.stateText ?: stringResource(R.string.agents_chat_everyone)
        AppText(detail, style = AppTheme.type.secondary, color = AppTheme.colors.ink3, maxLines = 1)
    }
}

@Composable
private fun ReplyBar(author: String, text: String, onCancel: () -> Unit) {
    val cancel = stringResource(R.string.agents_chat_reply_cancel)
    Row(
        Modifier.fillMaxWidth().padding(start = Spacing.lg, end = Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppText(
            stringResource(R.string.agents_chat_replying, author, text),
            modifier = Modifier.weight(1f),
            style = AppTheme.type.secondary,
            color = AppTheme.colors.ink2,
            maxLines = 1
        )
        TouchTarget(onCancel, Modifier.semantics { contentDescription = cancel }) {
            AppIcon(R.drawable.ic_close, tint = AppTheme.colors.ink3)
        }
    }
}
