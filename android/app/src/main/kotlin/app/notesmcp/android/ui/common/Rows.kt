package app.notesmcp.android.ui.common

import android.text.format.DateFormat
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.Dp
import androidx.core.os.ConfigurationCompat
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.ChangeLine
import app.notesmcp.android.domain.format.ChangeSentence
import app.notesmcp.android.domain.format.ChangeSentences
import app.notesmcp.android.domain.format.dueDay
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppIcon
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.LocalRowInset
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.components.TouchTarget
import app.notesmcp.android.ui.designsystem.components.asHeading
import app.notesmcp.android.ui.designsystem.components.divider
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.time.DateTimeException
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale

@Composable
internal fun currentLocale(): Locale =
    ConfigurationCompat.getLocales(LocalConfiguration.current)[0] ?: Locale.getDefault()

/** Hours and minutes as this phone shows them: 24-hour or 12-hour as set in its settings, in its language. */
@Composable
fun clockFormat(): DateTimeFormatter {
    val locale = currentLocale()
    val twentyFour = DateFormat.is24HourFormat(LocalContext.current)
    return remember(locale, twentyFour) {
        DateTimeFormatter.ofPattern(DateFormat.getBestDateTimePattern(locale, if (twentyFour) "Hm" else "hm"), locale)
    }
}

/** "13 Nov" for a server timestamp, on the server's calendar day. Unreadable text is shown as it came. */
@Composable
fun shortDate(iso: String?): String = shortDay(iso, LocalServerZone.current ?: ZoneId.systemDefault(), currentLocale())

/**
 * "13 Nov" for [iso] as a day in [zone]; the server decides days in its own zone, whatever offset it wrote. Day
 * first, as every date in the app and on the web ("Due Fri 18 Dec").
 */
internal fun shortDay(iso: String?, zone: ZoneId, locale: Locale): String {
    if (iso.isNullOrBlank()) return ""
    return try {
        DateTimeFormatter.ofPattern("d MMM", locale).format(OffsetDateTime.parse(iso).atZoneSameInstant(zone))
    } catch (_: DateTimeException) {
        iso
    }
}

/** "18:38" (or "6:38 PM") for a server timestamp, in the server's zone: a row under a day heading. */
@Composable
fun shortTime(iso: String?): String {
    if (iso.isNullOrBlank()) return ""
    val zone = LocalServerZone.current ?: ZoneId.systemDefault()
    val clock = clockFormat()
    return try {
        clock.format(OffsetDateTime.parse(iso).atZoneSameInstant(zone))
    } catch (_: DateTimeException) {
        iso
    }
}

/** "13 Nov 2026, 18:38" (or "6:38 PM") for a server timestamp, in the server's zone like the row dates. */
@Composable
fun dateTime(iso: String?): String {
    if (iso.isNullOrBlank()) return ""
    val zone = LocalServerZone.current ?: ZoneId.systemDefault()
    return dayAndTime(iso, zone, currentLocale(), clockFormat())
}

/** The day first, as every other date in the app, then the time in the phone's 12- or 24-hour [clock]. */
internal fun dayAndTime(iso: String, zone: ZoneId, locale: Locale, clock: DateTimeFormatter): String = try {
    val at = OffsetDateTime.parse(iso).atZoneSameInstant(zone)
    DateTimeFormatter.ofPattern("d MMM yyyy", locale).format(at) + ", " + clock.format(at)
} catch (_: DateTimeException) {
    iso
}

/** A heading above a group of rows, with an optional muted count. */
@Composable
fun SectionHeader(
    title: String,
    modifier: Modifier = Modifier,
    count: String? = null,
    /** A link at the end of the heading ("See insights"), as the web's section heads carry one. */
    action: Pair<String, () -> Unit>? = null
) {
    Row(
        modifier.fillMaxWidth().padding(start = Spacing.lg, end = Spacing.lg, top = Spacing.xl, bottom = Spacing.xs),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppText(title, Modifier.asHeading(), style = AppTheme.type.bodyStrong)
        if (count != null) AppText(count, style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
        if (action != null) {
            Spacer(Modifier.weight(1f))
            TouchTarget(onClick = action.second) {
                AppText(action.first, style = AppTheme.type.secondary, color = AppTheme.colors.accent)
            }
        }
    }
}

/** Muted one-line text for an empty group. */
@Composable
fun MutedText(text: String, modifier: Modifier = Modifier, inset: Dp = LocalRowInset.current) {
    AppText(
        text,
        modifier = modifier.padding(horizontal = inset, vertical = Spacing.sm),
        style = AppTheme.type.secondary,
        color = AppTheme.colors.ink3
    )
}

@Composable
private fun openTaskDue(note: NoteSummary): String? {
    if (!note.isTask || note.done) return null
    val dueAt = note.dueAt ?: return null
    val words = rowWords()
    val day = dueDay(dueAt, words.zone) ?: return null
    val late = ChronoUnit.DAYS.between(day, words.today).toInt().coerceAtLeast(0)
    return dueWords(late, dueAt, words)
}

@Composable
fun NoteRow(
    note: NoteSummary,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    /** True where notes follow task rows: the glyph takes the tasks' 48 dp lane so the titles line up. */
    lane: Boolean = false
) {
    // An open task says when it is due, first and never cut, as task rows and the web's search do; else its edit date.
    val due = openTaskDue(note)
    val date = if (due != null) "" else shortDate(note.updatedAt)
    val status = when {
        !note.isTask -> ItemStatus.NOTE
        note.done -> ItemStatus.DONE
        else -> ItemStatus.OPEN
    }
    val extraTags = (note.tags.size - ROW_MAX_TAGS).takeIf {
        it > 0
    }?.let { stringResource(R.string.row_more_tags, it) }
    val tags = noteTagLine(note.tags, extraTags)
    // The date ends the title line so a long preview can never push it out; tags come first on the line below.
    val meta = listOfNotNull(tags.takeIf { it.isNotBlank() }, note.preview.takeIf { it.isNotBlank() })
    ListRow(
        RowContent(
            note.title,
            status,
            meta,
            due = due,
            source = note.source,
            done = note.done,
            speakable = (listOf(note.title, due.orEmpty(), date, note.ref.orEmpty()) + meta).filter { it.isNotBlank() }
                .joinToString(", "),
            // The id sits by the date, away from the tags it would otherwise read as.
            aside = listOfNotNull(note.ref, date.takeIf { it.isNotBlank() }).joinToString(" · ").ifBlank { null },
            metaLines = 1
        ),
        onClick,
        modifier.padding(horizontal = Spacing.md),
        selected = note.id == LocalOpenItem.current,
        completeLane = lane
    )
}

/**
 * One entry of the Inbox or Activity list: the item, what happened to it as a sentence, who did it and when.
 * Further sentences (a change that touched several fields) follow underneath, inside the row.
 */
@Composable
fun ChangeRow(
    entry: ChangeEntry,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    trailing: (@Composable () -> Unit)? = null,
    /** Under a day heading the row gives its time, not its date again. */
    timeOnly: Boolean = false
) {
    val sentences = changeSentences(entry)
    val whenText = if (timeOnly) shortTime(entry.at) else shortDate(entry.at)
    Column(modifier.fillMaxWidth().padding(horizontal = Spacing.md)) {
        Row(
            if (trailing != null) Modifier.divider(AppTheme.colors.line) else Modifier,
            verticalAlignment = Alignment.CenterVertically
        ) {
            val meta = listOf(sentences.first(), actorName(entry.actor, entry.kind), whenText)
                .filter { it.isNotBlank() }
            val notes = sentences.drop(1).take(MAX_EXTRA_SENTENCES) +
                listOfNotNull(stringResource(R.string.change_refused).takeIf { entry.refused })
            ListRow(
                RowContent(
                    title = entry.itemTitle,
                    status = changeStatus(entry),
                    meta = meta,
                    source = entry.source,
                    notes = notes,
                    // The merged row is read by its description alone, so it carries every line the row shows.
                    speakable = (listOf(entry.itemTitle) + meta + notes).joinToString(", ")
                ),
                onClick,
                Modifier.weight(1f),
                divider = trailing == null
            )
            trailing?.invoke()
        }
    }
}

/**
 * More than three of the same plain change in a row, as one line: "6 items created", then the first few titles.
 * A tap opens it in place to every item it covers, each opening like any change row, with "Show fewer" to fold it.
 */
@Composable
fun RepeatedChangeRow(
    group: ChangeLine.Repeated,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier,
    timeOnly: Boolean = false
) {
    var open by rememberSaveable(group.first.id) { mutableStateOf(false) }
    val first = group.first
    val count = group.entries.size
    Column(modifier.fillMaxWidth()) {
        Row(Modifier.padding(end = Spacing.md), verticalAlignment = Alignment.CenterVertically) {
            ListRow(
                RowContent(
                    title = stringResource(ChangeSentences.ofOp(first.op).groupRes(), count),
                    status = changeStatus(first),
                    meta = listOf(
                        if (open) "" else groupTitles(group),
                        actorName(first.actor, first.kind),
                        if (timeOnly) shortTime(first.at) else shortDate(first.at)
                    ).filter { it.isNotBlank() }
                ),
                onClick = { open = !open },
                modifier = Modifier.weight(1f).padding(start = Spacing.md)
            )
            val turn = if (open) HALF_TURN else 0f
            AppIcon(R.drawable.ic_chevron_down, tint = AppTheme.colors.ink3, modifier = Modifier.rotate(turn))
        }
        if (open) {
            group.entries.forEach { entry ->
                ChangeRow(
                    entry,
                    onClick = { onOpen(entry.itemId) },
                    modifier = Modifier.padding(start = Spacing.lg),
                    timeOnly = timeOnly
                )
            }
            AppButton(
                stringResource(R.string.change_group_fold),
                { open = false },
                Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.xs),
                style = ButtonStyle.QUIET
            )
        }
    }
}

/** The first few titles: "A, B, C and 3 more". */
@Composable
private fun groupTitles(group: ChangeLine.Repeated): String {
    val count = group.entries.size
    val titles = group.entries.take(TITLES_SHOWN).joinToString(", ") { it.itemTitle }
    if (count <= TITLES_SHOWN) return titles
    return stringResource(R.string.change_repeated_more, titles, count - TITLES_SHOWN)
}

private const val HALF_TURN = 180f

private const val TITLES_SHOWN = 3

private fun kindOf(entry: ChangeEntry): Boolean? = entry.isTask ?: ChangeSentences.isTask(entry.op, entry.diff)

/** At most two tags then "+n", the same limit a task row has; a longer list never fills the line. */
internal fun noteTagLine(tags: List<String>, more: String?): String =
    (visibleTags(tags, ROW_MAX_TAGS).map { "#$it" } + listOfNotNull(more)).joinToString(" · ")

/** The glyph for a change row: a task's ring (filled once the change completed it), else the note page. */
internal fun changeStatus(entry: ChangeEntry): ItemStatus = when (kindOf(entry)) {
    true -> if (ChangeSentences.ofOp(entry.op) == ChangeSentence.MarkedDone) ItemStatus.DONE else ItemStatus.OPEN
    else -> ItemStatus.NOTE
}

/**
 * A label with its value on one line, for the item page's details; [problem] says a rule the value breaks. With
 * [onClick] the whole row is the 48 dp target and ends in a chevron, so a value that can change keeps the table's
 * columns instead of a link button under it.
 */
@Composable
fun FieldRow(
    label: String,
    value: String,
    modifier: Modifier = Modifier,
    problem: String? = null,
    /** The row's own side margin: a page's on a page, none inside a dialog, sheet or card (see [LocalRowInset]). */
    inset: Dp = LocalRowInset.current,
    onClick: (() -> Unit)? = null
) {
    val row: @Composable (Modifier) -> Unit = { rowModifier ->
        Row(
            rowModifier.fillMaxWidth().padding(horizontal = inset, vertical = Spacing.xs),
            horizontalArrangement = Arrangement.spacedBy(Spacing.md),
            verticalAlignment = if (onClick != null) Alignment.CenterVertically else Alignment.Top
        ) {
            AppText(
                label,
                modifier = Modifier.weight(FIELD_LABEL_WEIGHT),
                style = AppTheme.type.secondary,
                color = AppTheme.colors.ink3
            )
            Column(Modifier.weight(FIELD_VALUE_WEIGHT)) {
                if (value.isNotEmpty()) AppText(value)
                problem?.let { AppText(it, style = AppTheme.type.secondary, color = AppTheme.colors.signal) }
            }
            if (onClick != null) AppIcon(R.drawable.ic_chevron_right, tint = AppTheme.colors.ink3)
        }
    }
    if (onClick == null) {
        row(modifier)
    } else {
        TouchTarget(onClick, modifier.fillMaxWidth()) { row(Modifier) }
    }
}

private const val MAX_EXTRA_SENTENCES = 3
private const val FIELD_LABEL_WEIGHT = 0.35f
private const val FIELD_VALUE_WEIGHT = 0.65f
