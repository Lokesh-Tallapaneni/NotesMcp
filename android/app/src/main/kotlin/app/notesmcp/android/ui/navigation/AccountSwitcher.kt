package app.notesmcp.android.ui.navigation

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.core.accounts.AccountList
import app.notesmcp.android.di.AppContainer
import app.notesmcp.android.domain.format.AccountNames
import app.notesmcp.android.domain.model.NavCounts
import app.notesmcp.android.ui.designsystem.components.AppIcon
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.components.TouchTarget
import app.notesmcp.android.ui.designsystem.components.asHeading
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.designsystem.tokens.agentChip
import app.notesmcp.android.ui.feature.settings.ThisAccount
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.withLock

/** One account as the switcher lists it; [address] is null when the name already is the address. */
data class AccountRow(
    val id: String,
    val name: String,
    val address: String?,
    val open: Boolean,
    val signInAgain: Boolean = false,
    /** 1 to 5, the same for as long as the account is here. */
    val colour: Int = 1,
    /** Agent changes to review or agent messages to approve wait in it: what the Menu badges for the open one. */
    val needsYou: Boolean = false,
    val canWrite: Boolean = true
)

/** The accounts and what can be done with them; [onAdd] is null when the phone holds as many as it may. */
class AccountSwitch(
    val rows: List<AccountRow>,
    val onSwitch: (String) -> Unit,
    val onAdd: (() -> Unit)?,
    /** Asks the servers of the accounts that are not open what waits in them. */
    val onLook: suspend () -> Unit = {}
) {
    val open: AccountRow? get() = rows.firstOrNull { it.open }
    val otherNeedsYou: Boolean get() = rows.any { !it.open && it.needsYou }
}

@Composable
internal fun accountSwitch(phone: AppContainer): AccountSwitch {
    val list by phone.accounts.list.collectAsStateWithLifecycle()
    val rows = list.accounts.mapNotNull { saved ->
        val container = remember(saved.id) { phone.accounts.find(saved.id) } ?: return@mapNotNull null
        val ready by container.ready.collectAsStateWithLifecycle()
        val account by produceAccount(container, ready)
        val rejected by remember(container, ready) {
            if (ready) container.sessionRepository.keyRejected else MutableStateFlow(false)
        }.collectAsStateWithLifecycle()
        val counts by remember(container, ready) { if (ready) container.sync.counts.observe() else flowOf(null) }
            .collectAsStateWithLifecycle(initialValue = null)
        AccountRow(
            saved.id,
            AccountNames.of(saved.name, account),
            account?.let(AccountNames::address).takeIf { saved.name != null },
            open = saved.id == list.openId,
            signInAgain = rejected || (ready && account == null),
            colour = saved.colour,
            needsYou = needsYou(counts),
            canWrite = account?.canWrite == true && !rejected
        )
    }
    return AccountSwitch(rows, phone.accounts::switchTo, phone.accounts::startAdding.takeIf { list.canAdd }) {
        lookAtOthers(phone)
    }
}

/** The kinds of waiting the Menu badges; Today and Inbox nearly always hold something, so they say nothing here. */
internal fun needsYou(counts: NavCounts?): Boolean =
    badgeCount(Destination.REVIEW, counts) + badgeCount(Destination.AGENTS, counts) > 0

/** An account whose server does not answer keeps the counts it had. */
private suspend fun lookAtOthers(phone: AppContainer) = coroutineScope {
    phone.accounts.all().filter { it.id != phone.accounts.list.value.openId }.forEach { other ->
        launch {
            other.awaitReady()
            other.accountWork.withLock {
                if (other.sessionRepository.account.value != null) other.sync.counts.refresh()
            }
        }
    }
}

/** What Settings shows about the open account, once there are others to tell it from. */
@Composable
internal fun thisAccount(phone: AppContainer): ThisAccount? {
    val list by phone.accounts.list.collectAsStateWithLifecycle()
    val name = accountSwitch(phone).takeIf { it.rows.size > 1 }?.open?.name ?: return null
    val id = list.openId
    return ThisAccount(
        name,
        muted = phone.accounts.saved(id)?.muted == true,
        rename = { phone.accounts.rename(id, it) },
        setMuted = { phone.accounts.setMuted(id, it) }
    )
}

/** The open account's name at the top of the Menu and the sidebar; it opens the list of accounts. */
@Composable
internal fun OpenAccountRow(accounts: AccountSwitch, onClick: () -> Unit) {
    LaunchedEffect(Unit) { accounts.onLook() }
    val account = accounts.open ?: return
    val several = accounts.rows.size > 1
    val words = if (accounts.otherNeedsYou) R.string.accounts_open_waiting else R.string.accounts_open
    SwitcherRow(onClick, description = stringResource(words, account.name)) {
        AppIcon(R.drawable.ic_person, tint = if (several) accountColour(account) else AppTheme.colors.ink2)
        AppText(account.name, Modifier.weight(1f), style = AppTheme.type.bodyStrong, maxLines = 1)
        if (accounts.otherNeedsYou) WaitingDot()
        AppIcon(R.drawable.ic_chevron_down, tint = AppTheme.colors.ink3)
    }
}

/** Every account on this phone, the open one checked, then Add account (or why there is none). */
@Composable
internal fun ColumnScope.AccountsSheetContent(accounts: AccountSwitch, onDone: () -> Unit) {
    AppText(stringResource(R.string.accounts_title), Modifier.asHeading(), style = AppTheme.type.bodyStrong)
    accounts.rows.forEach { row ->
        SwitcherRow(
            onClick = {
                onDone()
                if (!row.open) accounts.onSwitch(row.id)
            },
            selected = row.open
        ) {
            AppIcon(R.drawable.ic_person, tint = accountColour(row))
            Column(Modifier.weight(1f)) {
                AppText(row.name, maxLines = 1)
                val detail = if (row.signInAgain) stringResource(R.string.accounts_sign_in_again) else row.address
                detail?.let {
                    val colour = if (row.signInAgain) AppTheme.colors.signal else AppTheme.colors.ink3
                    AppText(it, style = AppTheme.type.secondary, color = colour, maxLines = 1)
                }
            }
            if (row.needsYou) WaitingDot(stringResource(R.string.accounts_waiting))
            if (row.open) AppIcon(R.drawable.ic_check, tint = AppTheme.colors.ink)
        }
    }
    val add = accounts.onAdd
    if (add == null) {
        AppText(
            stringResource(R.string.accounts_full, AccountList.MAX_ACCOUNTS),
            Modifier.padding(horizontal = Spacing.md),
            style = AppTheme.type.secondary,
            color = AppTheme.colors.ink3
        )
    } else {
        SwitcherRow(onClick = {
            onDone()
            add()
        }) {
            AppIcon(R.drawable.ic_plus, tint = AppTheme.colors.ink2)
            AppText(stringResource(R.string.accounts_add), Modifier.weight(1f), maxLines = 1)
        }
    }
}

@Composable
private fun accountColour(account: AccountRow): Color = AppTheme.colors.agentChip(account.colour).first

/** Something waits for you in the account; [description] says so where the row's own words do not. */
@Composable
private fun WaitingDot(description: String? = null) {
    val colour = AppTheme.colors.signal
    val said = description?.let { words -> Modifier.semantics { contentDescription = words } } ?: Modifier
    Canvas(said.size(Sizes.dot)) { drawCircle(colour) }
}

@Composable
private fun SwitcherRow(
    onClick: () -> Unit,
    selected: Boolean = false,
    description: String? = null,
    content: @Composable RowScope.() -> Unit
) {
    TouchTarget(
        onClick = onClick,
        role = Role.Button,
        modifier = Modifier.fillMaxWidth().semantics { this.selected = selected },
        description = description
    ) {
        Row(
            Modifier
                .fillMaxWidth()
                .heightIn(min = Sizes.touchTarget)
                .clip(Radii.control)
                .background(if (selected) AppTheme.colors.selected else Color.Transparent)
                .padding(horizontal = Spacing.md),
            horizontalArrangement = Arrangement.spacedBy(Spacing.md),
            verticalAlignment = Alignment.CenterVertically,
            content = content
        )
    }
}

/** After signing out of one of several accounts while its server could not be reached: the key was not ended. */
@Composable
internal fun KeyStillWorksToast(phone: AppContainer) {
    val name by phone.keyLeftWorking.collectAsStateWithLifecycle()
    val text = name?.let { stringResource(R.string.accounts_key_still_works, it) }
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.BottomCenter) {
        ToastHost(
            message = text?.let { ToastMessage(KEY_STILL_WORKS_TOAST_ID, it) },
            onDismiss = { phone.keyLeftWorking.value = null }
        )
    }
}

private const val KEY_STILL_WORKS_TOAST_ID = -3L
