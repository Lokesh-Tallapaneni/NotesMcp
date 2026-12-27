package app.notesmcp.android.ui.feature.lists

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.Easing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.awaitsAnswer
import app.notesmcp.android.domain.format.chipColours
import app.notesmcp.android.domain.format.elapsedText
import app.notesmcp.android.domain.format.noAnswerFor
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatPost
import app.notesmcp.android.domain.model.HeldReason
import app.notesmcp.android.domain.model.MessageStatus
import app.notesmcp.android.domain.model.Recipient
import app.notesmcp.android.domain.model.StepOutcome
import app.notesmcp.android.domain.model.ToolAsk
import app.notesmcp.android.domain.model.TurnStep
import app.notesmcp.android.ui.common.LocalAppClock
import app.notesmcp.android.ui.common.MarkdownBlocks
import app.notesmcp.android.ui.common.clockFormat
import app.notesmcp.android.ui.common.shortDate
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppRichText
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.designsystem.tokens.agentChip
import java.time.Instant
import java.time.ZoneId
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private const val SWIPE_RESIST = 0.5f

/** "14:05" for today, otherwise the day ("Dec 12"), on this phone's clock as the web uses the browser's. */
@Composable
internal fun postTime(at: Instant): String {
    val zone = ZoneId.systemDefault()
    val local = at.atZone(zone)
    val clock = clockFormat()
    return if (local.toLocalDate() == LocalAppClock.current.now().atZone(zone).toLocalDate()) {
        clock.format(local)
    } else {
        shortDate(local.toOffsetDateTime().toString())
    }
}

/** What a chat post needs besides itself. */
internal class PostActions(
    val onEvent: (ChatEvent) -> Unit,
    val onEdit: (ChatPost) -> Unit,
    val onDecline: (ChatPost) -> Unit,
    /** A long press: Reply, and for an answer, Save as a note or task. */
    val onMore: (ChatPost) -> Unit,
    val onJump: (String) -> Unit,
    val quoteOf: (String) -> ChatPost?
)

/** One post: yours on the right, an agent's on the left ("Planner → Builder" between agents), a notice centred. */
@Composable
internal fun PostBubble(post: ChatPost, chat: Chat, state: AgentChatState, actions: PostActions) {
    if (post.notice) {
        RowDetail(post.body)
        return
    }
    val replyLabel = stringResource(R.string.agents_chat_reply_to, post.author)
    val saveLabels = stringResource(R.string.agents_chat_save_note) to stringResource(R.string.agents_chat_save_task)
    val reply = { actions.onEvent(ChatEvent.ReplyTo(post)) }
    Column(
        Modifier.fillMaxWidth().swipeToReply(enabled = post.queuedOnPhone == null, onReply = reply),
        horizontalAlignment = if (post.mine) Alignment.End else Alignment.Start
    ) {
        Column(
            Modifier.widthIn(max = Sizes.chatBubbleMax)
                .background(if (post.mine) AppTheme.colors.accentSoft else AppTheme.colors.surface, Radii.panel)
                .border(Sizes.hairline, AppTheme.colors.line, Radii.panel)
                .longPressFor { actions.onMore(post) }
                .semantics { customActions = postActions(post, replyLabel, reply, saveLabels, actions.onEvent) }
                .padding(horizontal = Spacing.md, vertical = Spacing.sm),
            verticalArrangement = Arrangement.spacedBy(Spacing.xs)
        ) {
            if (!post.mine) AuthorLine(post, chat)
            post.replyTo?.let { Quote(it, actions) }
            // An agent answers in markdown; the person's own words keep their @names marked.
            if (post.mine) AppRichText(withMentions(post.body, chat)) else MarkdownBlocks(post.body)
            if (post.editedBy != null) RowDetail(stringResource(R.string.agents_chat_edited))
            if (post.afterRestart) RowDetail(stringResource(R.string.agents_chat_after_restart))
            if (post.stopped) RowDetail(stringResource(R.string.agents_chat_stopped))
            if (post.steps > 0) {
                StepsFold(post, state, actions.onEvent)
            } else {
                post.tookS?.let { RowDetail(stringResource(R.string.agents_chat_took, elapsedText(it))) }
            }
            if (post.held == HeldReason.APPROVAL) ApprovalCard(post, post.id in state.busy, actions)
            if (post.held == HeldReason.DECLINED) RowDetail(stringResource(R.string.chat_status_not_sent))
        }
        if (post.mine) StatusLine(post, actions.onEvent)
    }
}

@Composable
private fun AuthorLine(post: ChatPost, chat: Chat) {
    val agents = chat.members.map { it.prefix }.toSet()
    // A message one agent sends another names both, so it does not read as addressed to you.
    val name = if (post.authorPrefix in agents && post.recipients.any { it.prefix in agents }) {
        stringResource(R.string.agents_chat_between, post.author, post.recipients.joinToString(", ") { it.name })
    } else {
        post.author
    }
    val colour = chipColours(chat.members.map { it.prefix })[post.authorPrefix]
    Row(horizontalArrangement = Arrangement.spacedBy(Spacing.sm), verticalAlignment = Alignment.CenterVertically) {
        NameChip(name, colour, Modifier.weight(1f, fill = false))
        AppText(postTime(post.createdAt), style = AppTheme.type.caption, color = AppTheme.colors.ink3)
    }
}

/** An agent's name in its chip colour ([colour] from chipColours), or plain when it has none. */
@Composable
internal fun NameChip(name: String, colour: Int?, modifier: Modifier = Modifier) {
    if (colour == null) {
        AppText(name, modifier, style = AppTheme.type.captionLabel, maxLines = 1)
        return
    }
    val (text, background) = AppTheme.colors.agentChip(colour)
    AppText(
        name,
        modifier.background(background, Radii.small).padding(horizontal = Spacing.xs),
        style = AppTheme.type.captionLabel,
        color = text,
        maxLines = 1
    )
}

@Composable
private fun Quote(id: String, actions: PostActions) {
    val quoted = actions.quoteOf(id)
    // The prompt of a run stands above its answer, and nobody typed it.
    if (quoted?.run != null) return
    val said = remember(quoted) { quoted?.let { "${it.author}: ${preview(it.body)}" } }
    val text = said ?: stringResource(R.string.agents_chat_reply_earlier)
    AppText(
        text,
        Modifier.fillMaxWidth()
            .clickable(enabled = quoted != null) { quoted?.let { actions.onJump(it.id) } }
            .background(AppTheme.colors.bg, Radii.small)
            .padding(horizontal = Spacing.sm, vertical = Spacing.xs),
        style = AppTheme.type.secondary,
        color = AppTheme.colors.ink2,
        maxLines = 2
    )
}

/** An agent's message to another agent, held for you: Send, Edit (then send) or Don't send. */
@Composable
private fun ApprovalCard(post: ChatPost, busy: Boolean, actions: PostActions) {
    Column(
        Modifier.fillMaxWidth().background(AppTheme.colors.waitSoft, Radii.small).padding(Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.xs)
    ) {
        val why =
            if (post.hopLimit) R.string.chat_status_waiting_hop_limit else R.string.chat_status_waiting_for_approval
        AppText(stringResource(why), style = AppTheme.type.captionLabel)
        Row(horizontalArrangement = Arrangement.spacedBy(Spacing.xs)) {
            AppButton(
                stringResource(R.string.agents_chat_send),
                { actions.onEvent(ChatEvent.Approve(post)) },
                style = ButtonStyle.PRIMARY,
                enabled = !busy
            )
            AppButton(stringResource(R.string.agents_chat_edit), { actions.onEdit(post) }, enabled = !busy)
            AppButton(
                stringResource(R.string.agents_chat_dont_send),
                { actions.onDecline(post) },
                style = ButtonStyle.QUIET,
                enabled = !busy
            )
        }
    }
}

/** The mark and words under your message; with several agents, tap to see each one's. */
@Composable
internal fun StatusLine(post: ChatPost, onEvent: (ChatEvent) -> Unit) {
    val status = post.status ?: return
    var open by rememberSaveable(post.id) { mutableStateOf(false) }
    val several = post.recipients.size > 1 && post.queuedOnPhone == null
    val words = if (several) statusPhrases(post.recipients) else statusWords(status, post.recipients.singleOrNull())
    val line = words + noAnswerText(post)
    Column(horizontalAlignment = Alignment.End) {
        Row(
            Modifier.heightIn(min = Sizes.touchTarget).clickable(enabled = several) { open = !open },
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
            verticalAlignment = Alignment.CenterVertically
        ) {
            AppText(
                "${status.mark()} $line",
                color = if (status == MessageStatus.FAILED) AppTheme.colors.signal else AppTheme.colors.ink3,
                style = AppTheme.type.caption
            )
            if (status.canSendAgain() && post.queuedOnPhone == null) AgainButton(post, onEvent)
        }
        if (open) {
            post.recipients.forEach { r ->
                AppText(
                    "${r.name}: ${statusWords(r.status, r)}",
                    style = AppTheme.type.caption,
                    color = AppTheme.colors.ink3
                )
            }
        }
    }
}

/** Send again; the prompt of a run would lose its item and its automation that way, so it runs again as a run. */
@Composable
private fun AgainButton(post: ChatPost, onEvent: (ChatEvent) -> Unit) {
    val told = post.run
    if (told == null) {
        AppButton(
            stringResource(R.string.agents_chat_send_again),
            { onEvent(ChatEvent.SendAgain(post)) },
            style = ButtonStyle.QUIET
        )
    } else if (told.prompt.isNotEmpty()) {
        AppButton(
            stringResource(R.string.run_again),
            { onEvent(ChatEvent.RunAgain(post, told.run.id)) },
            style = ButtonStyle.QUIET
        )
    }
}

/** A message that failed or that you stopped can be sent again, as on the web. */
private fun MessageStatus.canSendAgain() = this == MessageStatus.FAILED || this == MessageStatus.STOPPED

/** The marks the web uses: ✓ sent, ✓✓ read or answered, ◷ waiting, ✕ not sent, ! failed, ■ stopped. */
private fun MessageStatus.mark(): String = when (this) {
    MessageStatus.SENT -> "✓"
    MessageStatus.READ, MessageStatus.ANSWERED -> "✓✓"
    MessageStatus.FAILED -> "!"
    MessageStatus.STOPPED -> "■"
    MessageStatus.NOT_SENT -> "✕"
    MessageStatus.UNKNOWN -> ""
    else -> "◷"
}

// "no answer for 12 min" grows while the chat is open; the clock runs only while an answer is still due.
private const val NO_ANSWER_TICK_MS = 30_000L

@Composable
private fun noAnswerText(post: ChatPost): String {
    val due = awaitsAnswer(post)
    val clock = LocalAppClock.current
    var now by remember { mutableStateOf(clock.now()) }
    LaunchedEffect(due) {
        now = clock.now()
        while (due) {
            delay(NO_ANSWER_TICK_MS)
            now = clock.now()
        }
    }
    val waited = noAnswerFor(post, now) ?: return ""
    val hours = waited.toHours()
    val minutes = waited.minusHours(hours).toMinutes().toInt()
    return when {
        hours == 0L -> stringResource(R.string.agents_chat_no_answer_min, waited.toMinutes())
        minutes == 0 -> stringResource(R.string.agents_chat_no_answer_h, hours)
        else -> stringResource(R.string.agents_chat_no_answer_h_min, hours, minutes)
    }
}

@Composable
private fun statusWords(status: MessageStatus, recipient: Recipient?): String {
    val word = stringResource(status.word())
    val reason = recipient?.reason
    return if (reason.isNullOrBlank()) word else stringResource(R.string.chat_status_reason, word, reason)
}

private fun MessageStatus.word(): Int = when (this) {
    MessageStatus.SENDING -> R.string.chat_status_sending
    MessageStatus.FAILED -> R.string.chat_status_failed
    MessageStatus.STOPPED -> R.string.chat_status_stopped
    MessageStatus.WAITING_FOR_APPROVAL -> R.string.chat_status_waiting_for_approval
    MessageStatus.NOT_SENT -> R.string.chat_status_not_sent
    MessageStatus.WAITING -> R.string.chat_status_waiting
    MessageStatus.QUEUED -> R.string.chat_status_queued
    MessageStatus.SENT, MessageStatus.UNKNOWN -> R.string.chat_status_sent
    MessageStatus.READ -> R.string.chat_status_read
    MessageStatus.ANSWERED -> R.string.chat_status_answered
}

private fun MessageStatus.phrase(): Int? = when (this) {
    MessageStatus.FAILED -> R.string.chat_phrase_failed
    MessageStatus.STOPPED -> R.string.chat_phrase_stopped
    MessageStatus.WAITING_FOR_APPROVAL -> R.string.chat_phrase_waiting_for_approval
    MessageStatus.NOT_SENT -> R.string.chat_phrase_not_sent
    MessageStatus.WAITING -> R.string.chat_phrase_waiting
    MessageStatus.QUEUED -> R.string.chat_phrase_queued
    MessageStatus.SENT -> R.string.chat_phrase_sent
    MessageStatus.READ -> R.string.chat_phrase_read
    MessageStatus.ANSWERED -> R.string.chat_phrase_answered
    MessageStatus.SENDING, MessageStatus.UNKNOWN -> null
}

/** "Read by Planner · queued for Builder": one phrase per status, the one that most needs you first. */
@Composable
private fun statusPhrases(recipients: List<Recipient>): String {
    val parts = recipients.groupBy { it.status }.toSortedMap().mapNotNull { (status, who) ->
        status.phrase()?.let { stringResource(it, who.joinToString(", ") { r -> r.name }) }
    }
    return parts.joinToString(" · ").replaceFirstChar { it.uppercase() }
}

/** "n steps" under an answer; opening it reads the stored steps once. */
@Composable
private fun StepsFold(post: ChatPost, state: AgentChatState, onEvent: (ChatEvent) -> Unit) {
    var open by rememberSaveable(post.id) { mutableStateOf(false) }
    val count = pluralStringResource(R.plurals.agents_chat_steps, post.steps, post.steps)
    val took = post.tookS?.let { stringResource(R.string.agents_chat_took, elapsedText(it)) }
    Fold(listOfNotNull(took, count).joinToString(" · "), open) {
        open = !open
        if (open) onEvent(ChatEvent.LoadSteps(post.id))
    }
    if (open) state.steps[post.id]?.let { steps -> StepRows(steps, more = 0) }
}

/** A tap target that opens what is under it, read by TalkBack as expanded or collapsed: every fold uses it. */
@Composable
internal fun Modifier.foldable(open: Boolean, onToggle: () -> Unit): Modifier {
    val stateWords = stringResource(if (open) R.string.a11y_expanded else R.string.a11y_collapsed)
    return heightIn(min = Sizes.touchTarget)
        .clickable(onClick = onToggle)
        .semantics { stateDescription = stateWords }
}

/** A line that opens what is under it, read by TalkBack as expanded or collapsed. */
@Composable
internal fun Fold(label: String, open: Boolean, onToggle: () -> Unit) {
    Row(Modifier.foldable(open, onToggle), verticalAlignment = Alignment.CenterVertically) {
        AppText((if (open) "▾ " else "▸ ") + label, style = AppTheme.type.caption, color = AppTheme.colors.ink3)
    }
}

/**
 * An answer's steps in order, each helper agent's own tool calls folded under it. While a helper runs, its row says
 * what it is doing now, so you can tell it is still working.
 */
@Composable
private fun StepRows(steps: List<TurnStep>, more: Int) {
    val helpers = steps.filter { it.helper }.map { it.id }.toSet()
    val own = steps.filter { it.parent in helpers }.groupBy { it.parent }
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.xxs)) {
        steps.filterNot { it.parent in helpers }.forEach { step ->
            val helperSteps = own[step.id].orEmpty()
            StepRow(step, now = helperSteps.lastOrNull()?.label?.takeIf { step.outcome == StepOutcome.RUNNING })
            if (helperSteps.isNotEmpty()) HelperSteps(step.id, helperSteps)
        }
        if (more > 0) RowDetail(stringResource(R.string.agents_chat_steps_more, more))
    }
}

@Composable
private fun StepRow(step: TurnStep, now: String? = null) {
    val spoken = "${step.label}, ${stringResource(step.outcome.word())}" + now?.let { ", $it" }.orEmpty()
    AppText(
        "${step.outcome.mark()} ${step.label}" + now?.let { " · $it" }.orEmpty(),
        Modifier.semantics { contentDescription = spoken },
        style = AppTheme.type.caption,
        color = if (step.outcome == StepOutcome.FAILED) AppTheme.colors.signal else AppTheme.colors.ink2
    )
}

/** A helper's own steps behind "n steps", indented under its row; opening it survives the live answer redrawing. */
@Composable
private fun HelperSteps(helperId: String, steps: List<TurnStep>) {
    var open by rememberSaveable(helperId) { mutableStateOf(false) }
    Column(Modifier.padding(start = Spacing.md), verticalArrangement = Arrangement.spacedBy(Spacing.xxs)) {
        Fold(pluralStringResource(R.plurals.agents_chat_steps, steps.size, steps.size), open) { open = !open }
        if (open) steps.forEach { StepRow(it) }
    }
}

/** "5 steps, 2 helpers working, 1 running" over the steps of an answer being written. */
@Composable
private fun stepsLine(steps: List<TurnStep>): String {
    val helpers = steps.count { it.helper && it.outcome == StepOutcome.RUNNING }
    val running = steps.count { !it.helper && it.parent.isEmpty() && it.outcome == StepOutcome.RUNNING }
    var line = pluralStringResource(R.plurals.agents_chat_steps, steps.size, steps.size)
    if (helpers > 0) line = pluralStringResource(R.plurals.agents_chat_helpers_working, helpers, line, helpers)
    if (running > 0) line = stringResource(R.string.agents_chat_steps_running, line, running)
    return line
}

private fun StepOutcome.mark(): String = when (this) {
    StepOutcome.DONE -> "✓"
    StepOutcome.FAILED -> "✕"
    StepOutcome.STOPPED -> "■"
    else -> "⟳"
}

private fun StepOutcome.word(): Int = when (this) {
    StepOutcome.DONE -> R.string.agents_step_done
    StepOutcome.FAILED -> R.string.agents_step_failed
    StepOutcome.STOPPED -> R.string.agents_step_stopped
    else -> R.string.agents_step_running
}

/**
 * The answer an agent is writing: "Planner is answering… 0:12 · Stop this answer", its thinking folded, its steps
 * open while it works, and the text with a caret. The text grows in place; nothing above it moves.
 */
@Composable
internal fun AnswerInProgress(
    name: String,
    colour: Int?,
    answer: LiveAnswer,
    onStop: (() -> Unit)?,
    pinned: Boolean = false,
    answered: Boolean = false,
    onAnswer: (ToolAsk, Boolean) -> Unit = { _, _ -> }
) {
    Column(
        Modifier.fillMaxWidth()
            .widthIn(max = Sizes.chatBubbleMax)
            .background(AppTheme.colors.surface, Radii.panel)
            .border(Sizes.hairline, AppTheme.colors.line, Radii.panel)
            .padding(horizontal = Spacing.md, vertical = Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.xs)
    ) {
        // While it is pinned over the chat this copy keeps its place but is neither seen nor read out.
        AnswerHeadline(
            name,
            colour,
            answer,
            onStop,
            if (pinned) {
                Modifier.alpha(0f).clearAndSetSemantics {
                }
            } else {
                Modifier
            }
        )
        if (answer.thinking.isNotBlank()) {
            var open by rememberSaveable(answer.turnId) { mutableStateOf(false) }
            Fold(stringResource(R.string.agents_chat_thinking), open) { open = !open }
            if (open) AppText(answer.thinking, style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
        }
        if (answer.steps.isNotEmpty()) {
            RowDetail(stepsLine(answer.steps))
            StepRows(answer.steps, answer.moreSteps)
        }
        if (answer.text.isNotEmpty()) LiveText(answer)
        answer.asking?.let { AskCard(name, it, answered, onAnswer) }
    }
}

/**
 * Permissions "Ask me": the tool call this agent waits on, with Deny and Allow. The agent does nothing until
 * you answer; while an answer is on its way, or once it arrived, both buttons are greyed until the next live event
 * takes the card away. An answer that failed to send leaves them on, so you can try again. The detail is shown
 * whole, however long: the buttons come after it, so nothing you allow is left out of sight.
 */
@Composable
private fun AskCard(name: String, ask: ToolAsk, answered: Boolean, onAnswer: (ToolAsk, Boolean) -> Unit) {
    val described = stringResource(R.string.agents_chat_ask_group, name)
    Column(
        Modifier.fillMaxWidth()
            .background(AppTheme.colors.waitSoft, Radii.control)
            .border(Sizes.hairline, AppTheme.colors.wait, Radii.control)
            .padding(Spacing.sm)
            .semantics { contentDescription = described },
        verticalArrangement = Arrangement.spacedBy(Spacing.xs)
    ) {
        AppRichText(
            buildAnnotatedString {
                pushStyle(SpanStyle(fontWeight = FontWeight.SemiBold))
                append(stringResource(R.string.agents_chat_asks_to, name))
                pop()
                append(" ")
                append(ask.label)
            }
        )
        if (ask.detail.isNotEmpty() && ask.detail != ask.label) {
            AppText(
                ask.detail,
                Modifier.fillMaxWidth()
                    .background(AppTheme.colors.surface, Radii.small)
                    .padding(Spacing.xs),
                style = AppTheme.type.mono
            )
        }
        Row(Modifier.align(Alignment.End), horizontalArrangement = Arrangement.spacedBy(Spacing.sm)) {
            AppButton(stringResource(R.string.agents_chat_deny), { onAnswer(ask, false) }, enabled = !answered)
            AppButton(
                stringResource(R.string.agents_chat_allow),
                { onAnswer(ask, true) },
                style = ButtonStyle.PRIMARY,
                enabled = !answered
            )
        }
    }
}

/** Finished blocks as markdown, so a table or list does not jump when the answer ends; the open block grows as text. */
@Composable
private fun LiveText(answer: LiveAnswer) {
    val lines = answer.text.split('\n')
    val stable = answer.stableLines.coerceAtMost(lines.size)
    if (stable > 0) MarkdownBlocks(lines.take(stable).joinToString("\n"))
    val tail = lines.drop(stable).joinToString("\n")
    if (tail.isNotEmpty() || stable == 0) GrowingText(tail)
}

/** "Planner is answering… 0:12" and Stop this answer, when this server runs the agent. */
@Composable
private fun AnswerHeadline(
    name: String,
    colour: Int?,
    answer: LiveAnswer,
    onStop: (() -> Unit)?,
    modifier: Modifier = Modifier
) {
    Row(
        modifier,
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        val elapsed = elapsedText(secondsSince(answer.since) ?: 0)
        NameChip(name, colour)
        AppText(
            stringResource(R.string.agents_chat_answering, elapsed),
            Modifier.weight(1f),
            style = AppTheme.type.caption,
            color = AppTheme.colors.ink3
        )
        onStop?.let {
            AppButton(stringResource(R.string.agents_chat_stop_answer), it, style = ButtonStyle.QUIET)
        }
    }
}

/**
 * The answer's headline pinned over the top of the chat while its text has grown past it, so Stop this answer
 * stays in reach however long the answer gets.
 */
@Composable
internal fun PinnedAnswerHeadline(
    name: String,
    colour: Int?,
    answer: LiveAnswer,
    onStop: (() -> Unit)?,
    modifier: Modifier
) {
    Box(
        modifier.fillMaxWidth()
            .padding(horizontal = Spacing.lg)
            .widthIn(max = Sizes.chatBubbleMax)
            .background(AppTheme.colors.surface, Radii.panel)
            .border(Sizes.hairline, AppTheme.colors.line, Radii.panel)
            .padding(horizontal = Spacing.md, vertical = Spacing.xs)
    ) {
        AnswerHeadline(name, colour, answer, onStop)
    }
}

/** The answer so far and a caret that blinks on the shared loop; with reduced motion it stays still. */
@Composable
private fun GrowingText(text: String) {
    val caret = if (AppTheme.reduceMotion) {
        1f
    } else {
        val blink by rememberInfiniteTransition(label = "caret").animateFloat(
            initialValue = 1f,
            targetValue = 0f,
            animationSpec = infiniteRepeatable(tween(Motion.SHIMMER_LOOP / 2, easing = STEP), RepeatMode.Reverse),
            label = "caret"
        )
        blink
    }
    val shown = buildAnnotatedString {
        append(text)
        pushStyle(SpanStyle(color = AppTheme.colors.ink.copy(alpha = caret)))
        append(" ▍")
        pop()
    }
    AppRichText(shown)
}

private val STEP = Easing { if (it < 1f) 0f else 1f }

/** @names of the chat's agents and @all in the accent colour, so who is asked stands out. */
@Composable
private fun withMentions(body: String, chat: Chat): AnnotatedString {
    val accent = SpanStyle(color = AppTheme.colors.accent, fontWeight = FontWeight.Medium)
    val names = (chat.members.map { it.name } + "all").sortedByDescending { it.length }.map { "@$it" }
    return buildAnnotatedString {
        var i = 0
        while (i < body.length) {
            val name = names.firstOrNull { body.startsWith(it, i) && (i == 0 || body[i - 1].isWhitespace()) }
            if (name != null) {
                pushStyle(accent)
                append(name)
                pop()
                i += name.length
            } else {
                append(body[i])
                i++
            }
        }
    }
}

/** Two or more agents answering here get one Stop all; a single answer has its own Stop in its bubble. */
@Composable
internal fun AnsweringRow(state: AgentChatState, chat: Chat, onEvent: (ChatEvent) -> Unit) {
    val names = chat.members.filter { it.agentId != null && it.agentId in state.answers }.map { it.name }
    if (names.size < 2) return
    Row(
        Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.xs),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        val who = stringResource(
            R.string.agents_chat_names_and,
            names.dropLast(1).joinToString(", "),
            names.last()
        )
        Box(Modifier.weight(1f)) { RowDetail(stringResource(R.string.agents_chat_several_answering, who)) }
        AppButton(
            stringResource(R.string.agents_chat_stop_all),
            { onEvent(ChatEvent.StopAll) },
            style = ButtonStyle.QUIET,
            loading = state.chatBusy
        )
    }
}

/** Your messages waiting while the agent works, oldest first and numbered, each with Edit and Remove. */
@Composable
internal fun QueuedStrip(state: AgentChatState, onEvent: (ChatEvent) -> Unit, onEdit: (ChatPost) -> Unit) {
    val queued = state.queued
    if (queued.isEmpty()) return
    val who = queued.flatMap { it.recipients }.map { it.name }.distinct().joinToString(", ")
    Column(
        Modifier.fillMaxWidth()
            .padding(horizontal = Spacing.lg, vertical = Spacing.xs)
            .border(Sizes.hairline, AppTheme.colors.lineCtl, Radii.small)
            .background(AppTheme.colors.bg, Radii.small)
            .padding(Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.xxs)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.weight(1f)) { RowDetail(stringResource(R.string.agents_chat_queued_title, who)) }
            // Only an answer being written in this chat can be stopped from here.
            if (state.answers.isNotEmpty()) {
                AppButton(
                    stringResource(R.string.agents_chat_send_now),
                    { onEvent(ChatEvent.SendNow) },
                    style = ButtonStyle.QUIET,
                    loading = state.chatBusy
                )
            }
        }
        queued.forEachIndexed { index, post ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                AppText(
                    "${index + 1}. ${preview(post.body)}",
                    Modifier.weight(1f),
                    style = AppTheme.type.secondary,
                    maxLines = 2
                )
                val busy = post.id in state.busy
                AppButton(
                    stringResource(R.string.agents_chat_edit),
                    { onEdit(post) },
                    style = ButtonStyle.QUIET,
                    enabled = !busy
                )
                AppButton(
                    stringResource(R.string.agents_chat_remove),
                    { onEvent(ChatEvent.RemoveQueued(post)) },
                    style = ButtonStyle.QUIET,
                    enabled = !busy
                )
            }
        }
    }
}

/** Pull a message right to reply to it, as chat apps do; it springs back when let go. */
@Composable
private fun Modifier.swipeToReply(enabled: Boolean, onReply: () -> Unit): Modifier {
    if (!enabled) return this
    val offset = remember { Animatable(0f) }
    val scope = rememberCoroutineScope()
    val haptics = LocalHapticFeedback.current
    val reduced = AppTheme.reduceMotion
    val trigger = with(LocalDensity.current) { Sizes.replyPull.toPx() }
    return this
        .graphicsLayer { translationX = offset.value }
        .draggable(
            orientation = Orientation.Horizontal,
            state = rememberDraggableState { delta ->
                scope.launch { offset.snapTo((offset.value + delta * SWIPE_RESIST).coerceIn(0f, trigger * 2)) }
            },
            onDragStopped = {
                if (offset.value >= trigger) {
                    haptics.performHapticFeedback(HapticFeedbackType.LongPress)
                    onReply()
                }
                offset.animateTo(0f, Motion.movement(Motion.FAST, reduced))
            }
        )
}

/** Touch and hold a message to reply to it. */
@Composable
private fun Modifier.longPressFor(onLongPress: () -> Unit): Modifier {
    val haptics = LocalHapticFeedback.current
    val current by rememberUpdatedState(onLongPress)
    // Keyed on nothing that changes while a message streams, so a press in progress is not restarted.
    return pointerInput(Unit) {
        detectTapGestures(onLongPress = {
            haptics.performHapticFeedback(HapticFeedbackType.LongPress)
            current()
        })
    }
}

/** The long-press choices as screen-reader actions, so they need no gesture. */
private fun postActions(
    post: ChatPost,
    replyLabel: String,
    reply: () -> Unit,
    saveLabels: Pair<String, String>,
    onEvent: (ChatEvent) -> Unit
): List<CustomAccessibilityAction> {
    val replyAction = CustomAccessibilityAction(replyLabel) {
        reply()
        true
    }
    if (!post.isAnswer) return listOf(replyAction)
    return listOf(
        replyAction,
        CustomAccessibilityAction(saveLabels.first) {
            onEvent(ChatEvent.Save(post, asTask = false))
            true
        },
        CustomAccessibilityAction(saveLabels.second) {
            onEvent(ChatEvent.Save(post, asTask = true))
            true
        }
    )
}
