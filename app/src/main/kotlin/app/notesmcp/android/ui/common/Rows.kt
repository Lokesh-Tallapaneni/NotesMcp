package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.stringResource
import androidx.core.os.ConfigurationCompat
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.time.DateTimeException
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.util.Locale

@Composable
private fun currentLocale(): Locale =
    ConfigurationCompat.getLocales(LocalConfiguration.current)[0] ?: Locale.getDefault()

/** "Nov 13" for a server timestamp, in the offset the server wrote. Unreadable text is shown as it came. */
@Composable
fun shortDate(iso: String?): String {
    if (iso.isNullOrBlank()) return ""
    val locale = currentLocale()
    return try {
        DateTimeFormatter.ofPattern("MMM d", locale).format(OffsetDateTime.parse(iso))
    } catch (_: DateTimeException) {
        iso
    }
}

/** "13 Nov 2026, 18:38" for a server timestamp. */
@Composable
fun dateTime(iso: String?): String {
    if (iso.isNullOrBlank()) return ""
    val locale = currentLocale()
    return try {
        DateTimeFormatter.ofLocalizedDateTime(FormatStyle.MEDIUM, FormatStyle.SHORT).withLocale(locale)
            .format(OffsetDateTime.parse(iso).toZonedDateTime().withZoneSameInstant(java.time.ZoneId.systemDefault()))
    } catch (_: DateTimeException) {
        iso
    }
}

/** A heading above a group of rows, with an optional muted count. */
@Composable
fun SectionHeader(title: String, modifier: Modifier = Modifier, count: String? = null) {
    Row(
        modifier.fillMaxWidth().padding(start = Spacing.lg, end = Spacing.lg, top = Spacing.xl, bottom = Spacing.xs),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppText(title, style = AppTheme.type.bodyStrong)
        if (count != null) AppText(count, style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
    }
}

/** Muted one-line text for an empty group. */
@Composable
fun MutedText(text: String, modifier: Modifier = Modifier) {
    AppText(
        text,
        modifier = modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        style = AppTheme.type.secondary,
        color = AppTheme.colors.ink3
    )
}

@Composable
fun NoteRow(note: NoteSummary, onClick: () -> Unit, modifier: Modifier = Modifier) {
    val date = shortDate(note.updatedAt)
    val status = when {
        !note.isTask -> ItemStatus.NOTE
        note.done -> ItemStatus.DONE
        else -> ItemStatus.OPEN
    }
    val tags = note.tags.joinToString(" ") { "#$it" }
    val meta = listOfNotNull(
        note.preview.takeIf { it.isNotBlank() },
        tags.takeIf { it.isNotBlank() },
        date.takeIf { it.isNotBlank() }
    )
    ListRow(
        RowContent(
            note.title,
            status,
            meta,
            source = note.source,
            done = note.done,
            speakable = (
                listOf(note.title) +
                    meta
                ).joinToString(", ")
        ),
        onClick,
        modifier.padding(horizontal = Spacing.md)
    )
}

/** What the change did, in plain words: "set due", "set body". */
@Composable
fun opLabel(op: String): String = op.replace('_', ' ')

/** One entry of the Inbox or Activity list: who did what to which item, with the changed fields underneath. */
@Composable
fun ChangeRow(
    entry: ChangeEntry,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    actions: (@Composable () -> Unit)? = null
) {
    Column(modifier.fillMaxWidth().padding(horizontal = Spacing.md)) {
        ListRow(
            RowContent(
                title = entry.itemTitle,
                status = ItemStatus.NOTE,
                meta = listOf(entry.actor, opLabel(entry.op), shortDate(entry.at)).filter { it.isNotBlank() },
                source = entry.source
            ),
            onClick
        )
        entry.diff.take(MAX_DIFF_LINES).forEach { line ->
            val text = when {
                line.from != null && line.to != null ->
                    stringResource(
                        R.string.diff_changed,
                        line.field,
                        line.from.take(DIFF_TEXT),
                        line.to.take(DIFF_TEXT)
                    )
                else -> stringResource(R.string.diff_set, line.field, (line.to ?: "").take(DIFF_TEXT))
            }
            MutedText(text)
        }
        if (entry.refused) MutedText(stringResource(R.string.change_refused))
        actions?.invoke()
    }
}

/** A label with its value on one line, for the item page's details. */
@Composable
fun FieldRow(label: String, value: String, modifier: Modifier = Modifier) {
    Row(
        modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.xs),
        horizontalArrangement = Arrangement.spacedBy(Spacing.md)
    ) {
        AppText(
            label,
            modifier = Modifier.weight(FIELD_LABEL_WEIGHT),
            style = AppTheme.type.secondary,
            color = AppTheme.colors.ink3
        )
        AppText(value, modifier = Modifier.weight(FIELD_VALUE_WEIGHT))
    }
}

private const val MAX_DIFF_LINES = 4
private const val DIFF_TEXT = 90
private const val FIELD_LABEL_WEIGHT = 0.35f
private const val FIELD_VALUE_WEIGHT = 0.65f
