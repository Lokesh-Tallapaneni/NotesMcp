package app.notesmcp.android.ui.common

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import app.notesmcp.android.domain.edit.ItemAction

/** Completing something gets a light tick, whether it was sent or queued offline (spec B12). */
fun ItemAction.buzzes(): Boolean = this is ItemAction.Complete

/** A light haptic each time [id] changes to a notice about a completed task; the phone's own haptic setting applies. */
@Composable
fun CompleteHaptic(id: Long?, completed: Boolean) {
    val haptic = LocalHapticFeedback.current
    LaunchedEffect(id) {
        if (id != null && completed) haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
    }
}
