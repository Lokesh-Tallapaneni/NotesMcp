package app.notesmcp.android.ui.common

import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.ActorKind

/** "You" for a person's own change, "NotesMCP" for the server's, else the agent's or provider's label. */
@Composable
fun actorName(label: String, kind: ActorKind): String = when (kind) {
    ActorKind.PERSON -> stringResource(R.string.actor_you)
    ActorKind.SYSTEM -> stringResource(R.string.actor_system)
    ActorKind.AGENT, ActorKind.SOURCE, ActorKind.UNKNOWN -> label
}
