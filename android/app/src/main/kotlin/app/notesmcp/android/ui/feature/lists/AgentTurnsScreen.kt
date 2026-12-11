package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.elapsedText
import app.notesmcp.android.domain.model.AgentTurn
import app.notesmcp.android.domain.model.TurnOutcome
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.dateTime
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.time.Duration
import java.time.Instant

/** One running agent's turns, newest first: who asked, when, how it ended, the message and the reply. */
@Composable
fun AgentTurnsRoute(
    viewModel: ResourceViewModel<List<AgentTurn>>,
    agentName: String,
    onBack: () -> Unit,
    modifier: Modifier = Modifier
) {
    val title = stringResource(R.string.agents_turns_title, agentName)
    ResourceRoute(viewModel, title, modifier, onBack = onBack) { turns ->
        if (turns.isEmpty()) {
            item(key = "empty") {
                MutedText(stringResource(R.string.agents_turns_empty), Modifier.padding(Spacing.lg))
            }
        }
        items(turns.size, key = { turns[it].id }, contentType = { "turn" }) { index -> TurnRow(turns[index]) }
    }
}

@Composable
private fun TurnRow(turn: AgentTurn) {
    Column(
        Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.xs)
    ) {
        MutedText(
            listOfNotNull(
                stringResource(R.string.agents_turn_from, turn.peerName),
                dateTime(turn.startedAt.toString()),
                outcomeText(turn),
                turn.attempt.takeIf { it > 1 }?.let { stringResource(R.string.agents_turn_try, it) }
            ).joinToString(" · ")
        )
        MessageBox(turn.incoming ?: stringResource(R.string.agents_turn_deleted), muted = turn.incoming == null)
        turn.reply?.let { reply ->
            MutedText(stringResource(R.string.agents_turn_reply))
            MessageBox(reply, muted = false)
        }
    }
}

@Composable
private fun MessageBox(text: String, muted: Boolean) {
    AppText(
        text,
        modifier = Modifier.fillMaxWidth()
            .background(AppTheme.colors.hover, Radii.small)
            .padding(horizontal = Spacing.md, vertical = Spacing.sm),
        color = if (muted) AppTheme.colors.ink3 else AppTheme.colors.ink
    )
}

/** "Answered in 0:12", as the web says it. */
@Composable
private fun outcomeText(turn: AgentTurn): String {
    val took = elapsedText(Duration.between(turn.startedAt, turn.endedAt ?: Instant.now()).seconds)
    return when (turn.outcome) {
        TurnOutcome.DONE -> stringResource(R.string.agents_turn_done, took)
        TurnOutcome.TIMED_OUT -> stringResource(R.string.agents_turn_timed_out, took)
        TurnOutcome.FAILED -> stringResource(
            R.string.agents_turn_failed,
            turn.error ?: stringResource(R.string.agents_turn_no_reason)
        )
        TurnOutcome.WORKING -> stringResource(R.string.agents_turn_working, took)
    }
}
