package app.notesmcp.android.ui.feature.item

import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.model.ItemDetail
import app.notesmcp.android.ui.designsystem.components.MenuGroupTitle
import app.notesmcp.android.ui.designsystem.components.MenuItem

// The groups of the item's More sheet, drawn by ActionSheets in ItemActionBar.kt.

/** Edit: the words and the links between items. */
@Composable
internal fun MoreEdit(detail: ItemDetail, open: (ItemSheet) -> Unit, openLocal: (ItemSheet) -> Unit) {
    MenuGroupTitle(stringResource(R.string.more_group_edit))
    MenuItem(stringResource(R.string.action_edit), R.drawable.ic_edit, { openLocal(ItemSheet.EDIT) })
    MenuItem(stringResource(R.string.item_add_link), R.drawable.ic_link, { open(ItemSheet.PICK_LINK) })
    if (detail.isTask) {
        MenuItem(stringResource(R.string.item_add_dependency), R.drawable.ic_waits_on, { open(ItemSheet.PICK_WAITS) })
    }
}

/** Organise: where the item lives, its tags, pin and priority. */
@Composable
internal fun MoreOrganise(
    detail: ItemDetail,
    state: ItemActionsUiState,
    open: (ItemSheet) -> Unit,
    openLocal: (ItemSheet) -> Unit,
    choose: (ItemAction) -> Unit,
    archive: () -> Unit
) {
    MenuGroupTitle(stringResource(R.string.more_group_organise))
    MenuItem(stringResource(R.string.item_move), R.drawable.ic_projects, { openLocal(ItemSheet.MOVE) })
    MenuItem(stringResource(R.string.item_add_tag), R.drawable.ic_tags, { openLocal(ItemSheet.TAG) })
    MenuItem(
        stringResource(if (state.pinned) R.string.action_unpin else R.string.action_pin),
        R.drawable.ic_pin,
        { choose(if (state.pinned) ItemAction.Unpin else ItemAction.Pin) }
    )
    if (detail.isTask) {
        MenuItem(stringResource(R.string.more_priority), R.drawable.ic_priority, { open(ItemSheet.PRIORITY) })
    }
    if (!archiveIsAButton(detail)) {
        MenuItem(stringResource(R.string.action_archive), R.drawable.ic_archive, { archive() })
    }
}

/** Archive (or Restore) is a button beside More except on an open task, whose row is already full. */
internal fun archiveIsAButton(detail: ItemDetail): Boolean = !detail.isTask || detail.done || detail.archived

/** Schedule: due date, the plan for a day, and repeating. One place for every "when". */
@Composable
internal fun MoreSchedule(open: (ItemSheet) -> Unit) {
    MenuGroupTitle(stringResource(R.string.more_group_schedule))
    MenuItem(stringResource(R.string.due_title), R.drawable.ic_upcoming, { open(ItemSheet.DUE) })
    MenuItem(stringResource(R.string.more_plan), R.drawable.ic_today, { open(ItemSheet.PLAN) })
    MenuItem(stringResource(R.string.more_repeat), R.drawable.ic_repeat, { open(ItemSheet.REPEAT) })
}
