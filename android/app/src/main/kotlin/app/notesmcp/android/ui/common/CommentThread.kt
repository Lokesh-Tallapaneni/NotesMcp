package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.withLink
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.domain.format.Linkify
import app.notesmcp.android.domain.format.Mentions
import app.notesmcp.android.domain.model.ItemComment
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppRichText
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** What a thread's buttons do; [canWrite] is false offline or with a read-only key, and [onExplain] says why. */
class CommentThreadActions(
    val canWrite: Boolean,
    val onAdd: () -> Unit,
    val onEdit: (ItemComment) -> Unit,
    val onDelete: (ItemComment) -> Unit,
    val onExplain: () -> Unit
)

/** Why a thread could not be read, and the Retry that reads it again. */
class ThreadProblem(val error: AppError, val onRetry: () -> Unit)

/** An item's or a record's comments, oldest first; one this key wrote can be edited or deleted (Undo restores it). */
fun LazyListScope.commentThread(
    key: String,
    comments: List<ItemComment>,
    actions: CommentThreadActions,
    problem: ThreadProblem? = null
) {
    // A heading only over comments: "Comments 0" was a section with nothing in it.
    if (comments.isNotEmpty()) {
        item(key = "$key-title", contentType = "section") {
            SectionHeader(stringResource(R.string.item_comments), count = comments.size.toString())
        }
    }
    items(comments.size, key = { "$key-${comments[it].id ?: it}" }, contentType = { "comment" }) { index ->
        CommentRow(comments[index], actions)
    }
    problem?.let { refreshErrorBanner(it.error, "$key-error", it.onRetry) }
    item(key = "$key-add", contentType = "actions") {
        Guarded(actions.canWrite, actions.onExplain) {
            AppButton(
                stringResource(R.string.item_add_comment),
                actions.onAdd,
                Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                enabled = actions.canWrite
            )
        }
    }
}

@Composable
private fun CommentRow(comment: ItemComment, actions: CommentThreadActions) {
    val author = if (comment.byYou) stringResource(R.string.actor_you) else comment.author
    val edited = if (comment.edited) stringResource(R.string.item_comment_edited) else ""
    Column(Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.xs)) {
        AppRichText(linked(Mentions.names(comment.body)))
        AppText(
            listOf(author, dateTime(comment.at), edited).filter { it.isNotBlank() }.joinToString(" · "),
            style = AppTheme.type.caption,
            color = AppTheme.colors.ink3
        )
        if (comment.editable) {
            Row(horizontalArrangement = Arrangement.spacedBy(Spacing.sm)) {
                Guarded(actions.canWrite, actions.onExplain) {
                    AppButton(
                        stringResource(R.string.action_edit),
                        { actions.onEdit(comment) },
                        style = ButtonStyle.QUIET,
                        enabled = actions.canWrite
                    )
                }
                Guarded(actions.canWrite, actions.onExplain) {
                    AppButton(
                        stringResource(R.string.action_delete),
                        { actions.onDelete(comment) },
                        style = ButtonStyle.QUIET,
                        enabled = actions.canWrite
                    )
                }
            }
        }
    }
}

/** A comment's web addresses become links that open in the browser, as on the web; holding one copies it. */
@Composable
private fun linked(text: String): AnnotatedString {
    val style = TextLinkStyles(SpanStyle(color = AppTheme.colors.accent, textDecoration = TextDecoration.Underline))
    return remember(text, style) {
        buildAnnotatedString {
            var at = 0
            Linkify.ranges(text).forEach { range ->
                append(text.substring(at, range.first))
                withLink(LinkAnnotation.Url(text.substring(range), style)) { append(text.substring(range)) }
                at = range.last + 1
            }
            append(text.substring(at))
        }
    }
}
