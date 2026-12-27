package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.model.RunPage
import app.notesmcp.android.domain.model.RunStatus
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.projects.CatalogActionsViewModel
import app.notesmcp.android.ui.feature.projects.CatalogEvent
import app.notesmcp.android.ui.feature.projects.CatalogToast
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.conflate
import kotlinx.coroutines.launch

/**
 * A run that has not started: what it will tell its agent, with Skip and Run while it waits for you. Once it starts
 * it is its conversation, so [onOpenChat] takes its place.
 */
@Composable
fun AgentRunRoute(
    viewModel: ResourceViewModel<RunPage>,
    catalog: CatalogActionsViewModel,
    changes: Flow<Unit>,
    links: RunLinks,
    onOpenChat: (String) -> Unit,
    onBack: () -> Unit
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val catalogState by catalog.state.collectAsStateWithLifecycle()
    val page = (state as? ResourceState.Content)?.value
    val again = rememberRunAgain(links)
    FollowChanges(viewModel, changes, catalogState.notice?.id)
    LaunchedEffect(page?.run?.chatId) { page?.run?.chatId?.let(onOpenChat) }
    PageWithFoot(
        page?.let { shown ->
            {
                RunAnswer(shown, enabled = !catalogState.busy && !again.busy, onAgain = { again.run(shown.run.id) }) {
                    catalog.onEvent(CatalogEvent.Run(it))
                }
            }
        }
    ) {
        ResourceRoute(viewModel, page?.run?.title.orEmpty(), onBack = onBack) { shown ->
            item(key = "run-of") {
                Row(
                    Modifier.padding(horizontal = Spacing.lg),
                    horizontalArrangement = Arrangement.spacedBy(Spacing.xs),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    LinkText(shown.automationName, Modifier.weight(1f, fill = false)) {
                        links.onAutomation(shown.run.automationId)
                    }
                    RowDetail("· ${shown.run.agentName}", maxLines = 1)
                }
            }
            item(key = "run-told") { ToldBox(shown, toldLine(shown), links, Modifier.padding(horizontal = Spacing.lg)) }
        }
        CatalogToast(catalogState.notice, catalog::onEvent, Modifier.align(Alignment.BottomCenter))
        ToastHost(
            again.error?.let { ToastMessage(again.tries, it.message()) },
            { again.error = null },
            Modifier.align(Alignment.BottomCenter)
        )
    }
}

@Composable
private fun toldLine(page: RunPage): String {
    val agent = page.run.agentName
    return when (page.run.status) {
        RunStatus.WAITING -> stringResource(R.string.run_came_in, agoText(page.queuedAt), agent)
        RunStatus.QUEUED -> stringResource(R.string.run_will_be_told, agent)
        else -> stringResource(R.string.run_was_not_told, agent)
    }
}

/** Until when it waits, or how it stands, with Skip and Run while they still change something. */
@Composable
internal fun RunAnswer(page: RunPage, enabled: Boolean, onAgain: () -> Unit = {}, onAction: (CatalogAction) -> Unit) {
    val run = page.run
    val waits = run.status == RunStatus.WAITING
    val until = page.expiresAt?.takeIf { waits }?.let { stringResource(R.string.run_expires, untilText(it)) }
    RunFoot(until ?: run.statusText) {
        if (waits || run.status == RunStatus.QUEUED) {
            AppButton(
                stringResource(R.string.run_skip),
                { onAction(CatalogAction.SkipRun(run.id, run.title)) },
                enabled = enabled
            )
        }
        if (waits) {
            AppButton(
                stringResource(R.string.run_start),
                { onAction(CatalogAction.StartRun(run.id, run.title)) },
                style = ButtonStyle.PRIMARY,
                enabled = enabled
            )
        }
        if (run.status == RunStatus.FAILED && page.prompt.isNotEmpty()) {
            AppButton(stringResource(R.string.run_again), onAgain, enabled = enabled)
        }
    }
}

/** Run again on a run that never started: opens the new run, or says why there is none. */
private class RunAgain(private val scope: CoroutineScope, private val links: RunLinks) {
    var busy by mutableStateOf(false)
    var error by mutableStateOf<AppError?>(null)
    var tries = 0L

    fun run(runId: String) {
        if (busy) return
        busy = true
        error = null
        tries++
        scope.launch {
            when (val result = links.runAgain(runId)) {
                is AppResult.Success -> links.onRun(result.value)
                is AppResult.Failure -> error = result.error
            }
            busy = false
        }
    }
}

@Composable
private fun rememberRunAgain(links: RunLinks): RunAgain {
    val scope = rememberCoroutineScope()
    return remember { RunAgain(scope, links) }
}

/** Reads the page again on each live change, and when an action ends ([noticeId]), stream or no stream. */
@Composable
internal fun FollowChanges(viewModel: ResourceViewModel<*>, changes: Flow<Unit>, noticeId: Long?) {
    LaunchedEffect(changes) {
        changes.conflate().collect {
            viewModel.refreshNow()
            delay(LIVE_SETTLE_MS)
        }
    }
    LaunchedEffect(noticeId) { if (noticeId != null) viewModel.refreshNow() }
}

/** A page whose [foot] stays under its scrolling content; a toast sits above the foot, never over it. */
@Composable
internal fun PageWithFoot(foot: (@Composable () -> Unit)?, content: @Composable BoxScope.() -> Unit) {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(Modifier.widthIn(max = Sizes.contentMaxWidth).fillMaxSize()) {
            Box(Modifier.weight(1f)) { content() }
            foot?.invoke()
        }
    }
}
