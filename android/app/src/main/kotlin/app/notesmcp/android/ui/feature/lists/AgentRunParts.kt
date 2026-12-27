package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.format.changesUnder
import app.notesmcp.android.domain.model.AgentRun
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatPost
import app.notesmcp.android.domain.model.MessageStatus
import app.notesmcp.android.domain.model.RunPage
import app.notesmcp.android.domain.model.RunStatus
import app.notesmcp.android.ui.common.LocalAppClock
import app.notesmcp.android.ui.common.clockFormat
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.Divider
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.time.Duration
import java.time.Instant
import java.time.ZoneId

/** Where a run's pages and its conversation lead: the item it is about, what its automation did, and Review. */
class RunLinks(
    val onItem: (String) -> Unit,
    val onAutomation: (String) -> Unit,
    val onReview: () -> Unit,
    /** A run that was started again: its conversation, or its page while it waits for its turn. */
    val onRun: (AgentRun) -> Unit,
    /** Runs a failed run again: the new run. */
    val runAgain: suspend (String) -> AppResult<AgentRun>
)

private const val HOURS_A_DAY = 24L

/** "just now", "2 min ago", "3 h ago", "2 d ago", as the web says it. */
@Composable
internal fun agoText(at: Instant): String {
    val past = Duration.between(at, LocalAppClock.current.now())
    return when {
        past.toMinutes() < 1 -> stringResource(R.string.ago_now)
        past.toHours() < 1 -> stringResource(R.string.ago_minutes, past.toMinutes())
        past.toHours() < HOURS_A_DAY -> stringResource(R.string.ago_hours, past.toHours())
        else -> stringResource(R.string.ago_days, past.toDays())
    }
}

/** "in 40 min", "in 23 h": the time left until [at], never less than a minute. */
@Composable
internal fun untilText(at: Instant): String {
    val left = Duration.between(LocalAppClock.current.now(), at)
    return if (left.toHours() < 1) {
        stringResource(R.string.until_minutes, left.toMinutes().coerceAtLeast(1))
    } else {
        stringResource(R.string.until_hours, left.toHours())
    }
}

/** A word that opens a page: accent text with a full-height tap target. */
@Composable
internal fun LinkText(text: String, modifier: Modifier = Modifier, onOpen: () -> Unit) {
    Box(
        modifier.heightIn(min = Sizes.touchTarget).clickable(role = Role.Button, onClick = onOpen),
        contentAlignment = Alignment.CenterStart
    ) {
        AppText(text, style = AppTheme.type.secondary, color = AppTheme.colors.accent)
    }
}

/**
 * What the agent is or was told: the prompt, then the item or record it is about, marked as information. A box of its
 * own, not a message of yours. [brief] folds the prompt, which one ongoing chat repeats.
 */
@Composable
internal fun ToldBox(
    page: RunPage,
    line: String,
    links: RunLinks,
    modifier: Modifier = Modifier,
    brief: Boolean = false
) {
    var open by rememberSaveable(page.run.id) { mutableStateOf(false) }
    Column(
        modifier.fillMaxWidth().border(Sizes.hairline, AppTheme.colors.line, Radii.control).padding(Spacing.md),
        verticalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        RowDetail(line)
        if (brief) {
            RunTitle(page, links)
            Fold(stringResource(R.string.run_prompt), open) { open = !open }
            if (open) {
                AppText(page.prompt)
                if (page.about.isNotBlank()) AppText(page.about, color = AppTheme.colors.ink2)
            }
        } else {
            AppText(page.prompt)
            Divider()
            val source = if (page.run.recordId != null) R.string.run_with_record else R.string.run_with_item
            RowDetail(stringResource(source))
            RunTitle(page, links)
            if (page.about.isNotBlank()) AppText(page.about, color = AppTheme.colors.ink2)
        }
    }
}

/** The item's title, opening it; a record's is read here. */
@Composable
private fun RunTitle(page: RunPage, links: RunLinks) {
    val item = page.run.itemId
    if (item == null) {
        AppText(page.run.title, style = AppTheme.type.bodyStrong)
        return
    }
    Box(
        Modifier.fillMaxWidth()
            .heightIn(min = Sizes.touchTarget)
            .clickable(role = Role.Button) { links.onItem(item) },
        contentAlignment = Alignment.CenterStart
    ) {
        AppText(page.run.title, style = AppTheme.type.bodyStrong)
    }
}

/** The prompt of a run in its conversation; with several runs there it is folded under when it was sent. */
@Composable
internal fun RunPrompt(post: ChatPost, page: RunPage, several: Boolean, links: RunLinks) {
    val line = if (several) {
        dayAndClock(post.createdAt)
    } else {
        stringResource(R.string.run_was_told, page.run.agentName, agoText(post.createdAt))
    }
    ToldBox(page, line, links, brief = several)
}

/** "14:05" today, "26 Dec 14:05" on another day. */
@Composable
private fun dayAndClock(at: Instant): String {
    val day = postTime(at)
    val time = clockFormat().format(at.atZone(ZoneId.systemDefault()))
    return if (day == time) time else "$day $time"
}

/** Under a run's first answer: how many changes it made, leading to where they can be undone. */
@Composable
internal fun RunChanges(changes: Int, links: RunLinks) {
    if (changes > 0) {
        LinkText(pluralStringResource(R.plurals.run_changes, changes, changes), onOpen = links.onReview)
    }
}

/** Under the title of a run's conversation: its automation, unless the title already names it. */
@Composable
internal fun ChatAutomationLink(chat: Chat, links: RunLinks) {
    val automation = chat.automation ?: return
    val words = if (chat.title == automation.name) stringResource(R.string.run_what_it_did) else automation.name
    LinkText(words, Modifier.padding(horizontal = Spacing.lg)) { links.onAutomation(automation.id) }
}

/** The bar under a run or an automation: how it stands, and its buttons. */
@Composable
internal fun RunFoot(text: String, buttons: @Composable RowScope.() -> Unit) {
    Column {
        Divider()
        Row(
            Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Box(Modifier.weight(1f).heightIn(min = Sizes.touchTarget), contentAlignment = Alignment.CenterStart) {
                RowDetail(text)
            }
            buttons()
        }
    }
}

/**
 * How a run that failed or was stopped ended, with Run again. The run's own status decides: one stopped part way has
 * an answer, so its message reads as answered.
 */
@Composable
private fun RunEnd(post: ChatPost, told: RunPage, onEvent: (ChatEvent) -> Unit) {
    val failed = told.run.status == RunStatus.FAILED
    if (post.status == MessageStatus.FAILED || post.status == MessageStatus.STOPPED) {
        StatusLine(post, onEvent)
    } else if (failed) {
        RowDetail(told.run.statusText)
    }
    // Sent again as a message it would lose its item and its automation, so it runs again as a run.
    if (failed && told.prompt.isNotEmpty()) {
        AppButton(
            stringResource(R.string.run_again),
            { onEvent(ChatEvent.RunAgain(post, told.run.id)) },
            style = ButtonStyle.QUIET
        )
    }
}

/**
 * One post of a chat. A run's prompt is a box of its own, with its line when it did not get through, and the run's
 * first answer leads to what it changed; any other post is its bubble.
 */
@Composable
internal fun ChatPostRow(index: Int, chat: Chat, state: AgentChatState, actions: PostActions, links: RunLinks) {
    val posts = state.posts
    val post = posts[index]
    val told = post.run
    if (told != null) {
        val several = state.hasEarlier || posts.count { it.run != null } > 1
        Column {
            RunPrompt(post, told, several, links)
            RunEnd(post, told, actions.onEvent)
        }
        return
    }
    Column {
        PostBubble(post, chat, state, actions)
        RunChanges(changesUnder(posts, index), links)
    }
}
